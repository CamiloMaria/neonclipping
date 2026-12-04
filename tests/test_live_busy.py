"""A live session counts as busy for updates and folder moves; only one session starts at a time; finished sessions are pruned."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PC = 'http://127.0.0.1:8770'


class Fake:
    def __init__(self, sid, status, pending=0):
        self.id = sid
        self.state = {'status': status, 'pending': pending}
        self.start = Mock()
        self.stop = Mock()


class LiveBusy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A
        from fastapi.testclient import TestClient
        cls.pc = TestClient(A.app, client=('127.0.0.1', 40001), base_url=PC)

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def setUp(self):
        self.install = Mock(side_effect=AssertionError('must not run'))
        self.restart = Mock(side_effect=AssertionError('must not run'))
        self.save_folder = Mock(side_effect=AssertionError('must not run'))
        for p in (patch('updater.is_checkout', return_value=False), patch('updater.latest', return_value='f' * 40),
                  patch('updater._install', self.install), patch('updater.restart', self.restart),
                  patch('storage.save_folder', self.save_folder), patch('threading.Timer', Mock()), patch('updater.threading', Mock())):
            p.start()
            self.addCleanup(p.stop)
        for p in (patch('live_transcript.Transcriber'), patch('live_moments.Moments.start')):      # start_live must not leave a transcriber or finder thread behind
            p.start()
            self.addCleanup(p.stop)
        self.A.LIVE.clear()
        self.addCleanup(self.A.LIVE.clear)

    def tearDown(self):
        self.install.assert_not_called()
        self.restart.assert_not_called()
        self.save_folder.assert_not_called()

    def add(self, sid, status, pending=0):
        self.A.LIVE[sid] = Fake(sid, status, pending)

    def test_update_refuses_while_live_records(self):
        self.add('a', 'recording')
        r = self.pc.post('/update/apply')
        self.assertEqual(r.status_code, 409)
        self.assertIn('Finish or stop', r.json()['detail'])
        self.assertIs(self.pc.get('/update/status').json()['busy'], True)

    def test_storage_folder_and_clean_refuse_while_live_records(self):
        self.add('a', 'recording')
        self.assertEqual(self.pc.post('/storage/folder', json={'path': self.tmp.name, 'restart': False}).status_code, 409)
        self.assertEqual(self.pc.post('/storage/clean', json={'action': 'temp', 'confirm': True}).status_code, 409)

    def test_stopped_session_still_cutting_is_busy(self):
        self.add('a', 'stopped', pending=1)
        self.assertEqual(self.pc.post('/update/apply').status_code, 409)

    def test_idle_when_nothing_runs(self):
        self.add('a', 'stopped')
        self.assertIs(self.pc.get('/update/status').json()['busy'], False)

    def test_two_starts_at_once_make_one_session(self):
        import live_session
        real_init = live_session.LiveSession.__init__

        def slow_init(sess, *a, **k):
            real_init(sess, *a, **k)
            time.sleep(0.05)
        barrier = threading.Barrier(2)
        out = []

        def go():
            barrier.wait()
            try:
                out.append(self.A.start_live(('twitch', 'abcde', 'https://twitch.tv/abcde'), {}, None))
            except RuntimeError as e:
                out.append(e)
        with patch.object(live_session.LiveSession, 'start', lambda self: None), \
                patch.object(live_session.LiveSession, '__init__', slow_init):
            threads = [threading.Thread(target=go) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        ids = [x for x in out if isinstance(x, str)]
        errs = [x for x in out if isinstance(x, RuntimeError)]
        self.assertEqual((len(ids), len(errs)), (1, 1))
        self.assertIn('A live session is already running', str(errs[0]))
        self.assertEqual(len(self.A.LIVE), 1)

    def test_finished_sessions_are_pruned(self):
        import live_session
        for i in range(5):
            self.add(f'f{i}', 'stopped')
            if i == 1:
                self.add('p', 'ended', pending=2)
        live = self.A.LIVE
        with patch.object(live_session.LiveSession, 'start', lambda self: None):
            sid = self.A.start_live(('twitch', 'abcde', 'https://twitch.tv/abcde'), {}, None)
        self.assertIs(self.A.LIVE, live)
        self.assertEqual(set(self.A.LIVE), {'f2', 'f3', 'f4', 'p', sid})

    def test_running_session_survives_pruning(self):
        self.add('r', 'recording')
        self.A.prune_live(0)
        self.assertIn('r', self.A.LIVE)


if __name__ == '__main__':
    unittest.main()

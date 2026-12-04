"""Live clips are recorded before they are cut, the cut is removed afterwards, a crash mid-render is reconciled on the next start,
and nothing touches the data folder at import time."""
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import live_session
import live_store
import llm
from fastapi import HTTPException
from fastapi.testclient import TestClient

TARGET = ('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')
SESSION = 'f' * 32


def write_record(data, clip_id, status='done'):
    (Path(data) / (clip_id + '.json')).write_text(json.dumps({'source': 's', 'settings': {}, 'result': {'status': status}}), encoding='utf-8')


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / 'data'
        self.data.mkdir()
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)

    def test_reconcile_after_a_crash(self):
        a, cut_a, b, cut_b, d, live = 'a' * 32, 'c' * 32, 'b' * 32, 'd' * 32, '1' * 32, '2' * 32
        write_record(self.data, a)
        (self.data / (cut_a + '.mp4')).write_bytes(b'cut')
        (self.data / (b + '.mp4')).write_bytes(b'partial')
        (self.data / (cut_b + '.mp4')).write_bytes(b'cut')
        outside = Path(self.tmp.name) / 'escape.mp4'
        outside.write_bytes(b'not ours')
        for clip_id, cut in ((a, cut_a), (b, cut_b), (d, '../escape')):
            self.store.reserve_clip(clip_id, 's1', None, 'live_x/recording.ts', 0, 20, cut)
        self.store.session_started('open', 'live_open', False)
        self.store.session_started(live, 'live_' + live, False)
        result = live_store.reconcile(self.store, self.data, live_ids=(live,), now=5000.0)
        self.assertEqual(result, {'done': 1, 'failed': 2, 'ended': 1})
        self.assertEqual({r['id']: r['status'] for r in self.store.clips()}, {a: 'done', b: 'failed', d: 'failed'})
        self.assertFalse((self.data / (cut_a + '.mp4')).exists())
        self.assertFalse((self.data / (b + '.mp4')).exists())
        self.assertFalse((self.data / (cut_b + '.mp4')).exists())
        self.assertTrue(outside.exists())
        log = sorted((r['clip'], r['path'], r['reason']) for r in self.store.deletions())
        self.assertEqual(log, sorted([(a, cut_a + '.mp4', 'cut'), (b, b + '.mp4', 'unfinished'), (b, cut_b + '.mp4', 'unfinished')]))
        ended = {s['id']: s['ended_at'] for s in self.store.sessions()}
        self.assertEqual(ended, {'open': 5000.0, live: None})


class Wired(unittest.TestCase):
    """The app module with its data folder and clip database swapped for temporary ones."""
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        import app as A
        importlib.reload(A)
        cls.A = A

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.base.cleanup()

    def setUp(self):
        A = self.A
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name).resolve()      # the app compares resolved paths; a temp folder under a symlink must not change that
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)
        for p in (patch.object(A, 'DATA', self.data), patch.object(A, 'STORE', self.store), patch.object(A, 'STORE_TRIED', False),
                  patch('report.log_error'), patch('live_store.start_janitor')):      # the janitor thread has its own tests
            p.start()
            self.addCleanup(p.stop)
        A.LIVE.clear()
        self.addCleanup(A.LIVE.clear)


class LiveRender(Wired):
    def setUp(self):
        super().setUp()
        A = self.A
        self.seen = {}
        self.cut_name = None
        self.sess = Mock(id=SESSION, rec=self.data / ('live_' + SESSION) / 'recording.ts', opts={'language': 'es', 'cam': {}, 'game': {}, 'captions': True},
                         state={'title': ''}, transcriber=None)
        self.sess.now.return_value = 100
        self.words = [{'text': t, 'start': i, 'end': i + .5} for i, t in enumerate('uno dos tres cuatro cinco'.split())]
        self.export = Mock(side_effect=self.fake_export)
        self.cut = Mock(side_effect=self.fake_cut)
        for p in (patch('subprocess.run', self.cut), patch('encoders.h264', return_value=[['-c:v', 'libx264']]),
                  patch.object(A, '_dur', return_value=20.0), patch.object(A, 'transcribe', return_value={'words': self.words, 'language': 'es'}),
                  patch('highlights._audio', side_effect=RuntimeError('no audio')), patch('smart._model', return_value=None),
                  patch.object(A, 'start_export', self.export)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: [A.state.pop(k, None) for k in list(A.state) if len(k) == 32])

    def rendering(self):
        return [r for r in self.store.clips('rendering')]

    def fake_cut(self, cmd, **kw):
        out = Path(cmd[-1])
        self.cut_name = out.stem
        self.seen['cut'] = [(r['cut'], r['session']) for r in self.rendering()]
        self.seen['cut_in_use'] = self.store.in_use(self.sess.rec)
        (self.data / (out.stem + '-0.00-20.00-es-x-v3.words.json')).write_text('{}')
        out.write_bytes(b'0' * 20000)
        return Mock(returncode=0, stderr='')

    def fake_export(self, body, job=None):
        self.seen['export'] = [r['id'] for r in self.rendering()]
        self.seen['export_in_use'] = self.store.in_use(self.sess.rec)
        (self.data / (job + '.mp4')).write_bytes(b'clip')
        self.A.state[job] = {'status': 'done'}
        return {'job': job}

    def test_live_render_records_the_clip_and_deletes_the_cut(self):
        out = self.A.live_render(self.sess, 0, 21, 'why', 0.5)
        clip = out['file']
        self.assertEqual(self.seen['cut'], [(self.cut_name, SESSION)])
        self.assertEqual(self.seen['export'], [clip])
        self.assertTrue(self.seen['cut_in_use'])        # the janitor must leave the recording alone while it is read
        self.assertTrue(self.seen['export_in_use'])
        self.assertFalse(self.store.in_use(self.sess.rec))
        row = self.store.clip(clip)
        self.assertEqual((row['status'], row['session'], row['recording'], row['rec_start'], row['rec_end'], row['cut']),
                         ('done', SESSION, 'live_' + SESSION + '/recording.ts', 0, 20.0, self.cut_name))
        self.assertFalse((self.data / (self.cut_name + '.mp4')).exists())
        self.assertFalse(list(self.data.glob(self.cut_name + '-*.words.json')))
        self.assertTrue((self.data / (clip + '.mp4')).exists())
        self.assertEqual(self.export.call_args.args[0]['id'], self.cut_name)
        log = [(r['clip'], r['path'], r['reason']) for r in self.store.deletions()]
        self.assertIn((clip, self.cut_name + '.mp4', 'cut'), log)
        self.assertTrue([x for x in log if x[1].startswith(self.cut_name + '-') and x[2] == 'cut'])

    def run_failing(self, how):
        A = self.A
        before = {r['id'] for r in self.store.clips()}
        if how == 'export error':
            def export(body, job=None):
                (self.data / (job + '.mp4')).write_bytes(b'partial')
                A.state[job] = {'status': 'error', 'error': 'render broke'}
                return {'job': job}
            self.export.side_effect = export
            error = RuntimeError
        elif how == 'export refused':
            self.export.side_effect = HTTPException(400, 'Choose a valid layout.')
            error = HTTPException
        else:
            def cut(cmd, **kw):
                Path(cmd[-1]).write_bytes(b'partial')
                self.cut_name = Path(cmd[-1]).stem
                return Mock(returncode=1, stderr='boom')
            self.cut.side_effect = cut
            error = RuntimeError
        with self.assertRaises(error):
            A.live_render(self.sess, 0, 21, 'why', 0.5)
        return [r for r in self.store.clips() if r['id'] not in before]

    def test_live_render_failure_marks_the_row_failed(self):
        for how in ('export error', 'export refused', 'cut failed'):
            with self.subTest(how):
                rows = self.run_failing(how)
                self.assertEqual([r['status'] for r in rows], ['failed'])
                clip = rows[0]['id']
                self.assertEqual(self.rendering(), [])
                self.assertFalse((self.data / (rows[0]['cut'] + '.mp4')).exists())
                self.assertFalse((self.data / (clip + '.mp4')).exists())
                log = {(r['path'], r['reason']) for r in self.store.deletions() if r['clip'] == clip}
                self.assertIn((rows[0]['cut'] + '.mp4', 'cut'), log)
                if how == 'export error':
                    self.assertIn((clip + '.mp4', 'failed'), log)

    def test_kill_during_the_cut_is_reconciled(self):
        def cut(cmd, **kw):
            Path(cmd[-1]).write_bytes(b'partial')
            raise SystemExit
        self.cut.side_effect = cut
        with self.assertRaises(SystemExit):
            self.A.live_render(self.sess, 0, 21, 'why', 0.5)
        (row,) = self.rendering()       # SystemExit passes the guard, so the row still says rendering
        leftover = self.data / (row['cut'] + '.mp4')
        cache = self.data / (row['cut'] + '-0.00-20.00-es-x-v3.words.json')
        audio = self.data / (row['cut'] + '-0.00-20.00-es-x-v3.wav')      # the captions' temporary audio, left when the kill came during captions
        other = self.data / ('9' * 32 + '-0.00-20.00-es-x-v3.wav')      # another clip's audio is not ours
        leftover.write_bytes(b'partial')    # a real kill never runs the clean-up, so put the files back as the kill left them
        cache.write_text('{}')
        audio.write_bytes(b'RIFF')
        other.write_bytes(b'RIFF')
        live_store.reconcile(self.store, self.data)
        self.assertFalse(leftover.exists())
        self.assertFalse(cache.exists())
        self.assertFalse(audio.exists())
        self.assertTrue(other.exists())
        log = [(r['clip'], r['path'], r['reason']) for r in self.store.deletions()]
        self.assertIn((row['id'], cache.name, 'cut'), log)
        self.assertIn((row['id'], audio.name, 'cut'), log)
        self.assertEqual(self.store.clip(row['id'])['status'], 'failed')

    def test_a_symlinked_data_folder_still_gives_a_relative_recording(self):
        link = self.data.parent / (self.data.name + '-link')
        try:
            link.symlink_to(self.data, target_is_directory=True)
        except OSError:
            self.skipTest('symbolic links are not available here')
        self.addCleanup(link.unlink)
        with patch.object(self.A, 'DATA', link):
            out = self.A.live_render(self.sess, 0, 21, 'why', 0.5)
        self.assertEqual(self.store.clip(out['file'])['recording'], 'live_' + SESSION + '/recording.ts')

    def test_a_recording_outside_the_data_folder_is_stored_as_none_and_logged(self):
        self.sess.rec = self.data.parent / 'elsewhere' / 'recording.ts'
        out = self.A.live_render(self.sess, 0, 21, 'why', 0.5)
        self.assertIsNone(self.store.clip(out['file'])['recording'])
        self.assertTrue(self.A.report.log_error.called)

    def test_live_render_survives_a_broken_store(self):
        class Broken:
            def __getattr__(self, name):
                def fail(*a, **k):
                    raise sqlite3.OperationalError('database is locked')
                return fail
        with patch.object(self.A, 'STORE', Broken()):
            out = self.A.live_render(self.sess, 0, 21, 'why', 0.5)
        self.assertEqual(out['title'], 'uno')      # no model: the provisional title is the clip's key line (each word is its own sentence here)
        self.assertTrue(out['file'])
        self.assertFalse((self.data / (self.cut_name + '.mp4')).exists())
        self.assertTrue(self.A.report.log_error.called)


class StartLive(Wired):
    def setUp(self):
        super().setUp()
        for p in (patch.object(live_session.LiveSession, 'start', lambda self: None), patch('live_moments.Moments.start')):      # no recorder, no finder thread
            p.start()
            self.addCleanup(p.stop)
        self.store.set_setting('live_transcript', 'off')      # no rolling transcriber thread here

    def test_start_live_records_the_session(self):
        A = self.A
        sid = A.start_live(TARGET, {}, creator='c1')
        row = next(s for s in self.store.sessions() if s['id'] == sid)
        self.assertEqual((row['auto'], row['folder'], row['ended_at']), (1, 'live_' + sid, None))
        A.LIVE[sid].on_end(A.LIVE[sid])
        self.assertIsNotNone(next(s for s in self.store.sessions() if s['id'] == sid)['ended_at'])
        A.LIVE.clear()
        sid = A.start_live(TARGET, {})
        self.assertEqual(next(s for s in self.store.sessions() if s['id'] == sid)['auto'], 0)


class StartUp(Wired):
    def setUp(self):
        super().setUp()
        self.store.close()      # the app opens its own handle on this folder during start-up
        self.A.STORE = None

    def test_importing_app_touches_no_data(self):
        with tempfile.TemporaryDirectory() as folder:
            code = 'import app, threading, json; print(json.dumps({"store": app.STORE is None, "threads": [t.name for t in threading.enumerate()]}))'
            r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=120,
                               env={**os.environ, 'NEONCLIPPING_DATA_DIR': folder, 'NEONCLIPPING_NO_AUTOUPDATE': '1', 'PYTHONUTF8': '1'})
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            seen = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertFalse((Path(folder) / 'live.db').exists())
            self.assertTrue(seen['store'])
            self.assertFalse([t for t in seen['threads'] if 'janitor' in t.lower()])

    def test_start_up_reconciles_and_survives_a_garbage_database(self):
        A = self.A
        (self.data / 'live.db').write_bytes(os.urandom(4096))
        with TestClient(A.app):
            self.assertIs(llm.METER, A.live_meter)      # the meter lives exactly as long as the app
        self.assertIsNone(llm.METER)
        self.assertTrue(A.report.log_error.called)
        self.assertIsNone(A.STORE)
        (self.data / 'live.db').unlink()
        for ext in ('-wal', '-shm'):
            (self.data / ('live.db' + ext)).unlink(missing_ok=True)
        A.STORE_TRIED = False
        seed = live_store.open_store(self.data)
        clip = 'a' * 32
        seed.reserve_clip(clip, 's1', None, 'live_x/recording.ts', 0, 20, 'b' * 32)
        seed.close()
        (self.data / ('b' * 32 + '.mp4')).write_bytes(b'partial')
        with TestClient(A.app):
            pass
        try:
            self.assertEqual(A.STORE.clip(clip)['status'], 'failed')
            self.assertFalse((self.data / ('b' * 32 + '.mp4')).exists())
        finally:
            A.STORE.close()


    def test_start_up_survives_a_database_that_opens_but_cannot_be_read(self):
        A = self.A
        for name in ('live.db', 'live.db-wal', 'live.db-shm'):     # setUp already made a full store here
            (self.data / name).unlink(missing_ok=True)
        db = sqlite3.connect(self.data / 'live.db')
        db.execute('CREATE TABLE other(a)')
        db.execute('PRAGMA user_version=%d' % live_store.VERSION)     # a current version without the clip tables: it opens, the first query fails
        db.close()
        with TestClient(A.app):
            pass
        self.assertEqual([c.args[1][:8] for c in A.report.log_error.call_args_list], ['start-up'])
        if A.STORE:
            A.STORE.close()

    def test_a_database_that_cannot_open_is_logged_once(self):
        A = self.A
        (self.data / 'live.db').write_bytes(os.urandom(4096))
        self.assertIsNone(A.live_store_handle())
        self.assertIsNone(A.live_store_handle())
        self.assertEqual(A.report.log_error.call_count, 1)


class SessionEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.sess = live_session.LiveSession(TARGET, Path(self.tmp.name), lambda *a: None)

    def run_session(self):
        with patch.object(self.sess, '_spawn', side_effect=RuntimeError('offline')):
            self.sess._run()

    def test_session_end_calls_on_end_once(self):
        self.sess.on_end = Mock()
        self.run_session()
        self.sess.on_end.assert_called_once_with(self.sess)
        self.assertTrue(self.sess.dir.exists())
        broken = live_session.LiveSession(TARGET, Path(self.tmp.name), lambda *a: None)
        broken.on_end = Mock(side_effect=sqlite3.OperationalError('locked'))
        with patch.object(broken, '_spawn', side_effect=RuntimeError('offline')):
            broken._run()
        broken.on_end.assert_called_once()


if __name__ == '__main__':
    unittest.main()

"""The live recorder survives a network drop: Streamlink exiting with an error is restarted and keeps appending to the same recording."""
import json
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

import live_session

FAKE = textwrap.dedent('''
    import sys, time
    counter, plan = sys.argv[1], sys.argv[2].split(',')
    try:
        n = int(open(counter).read())
    except OSError:
        n = 0
    open(counter, 'w').write(str(n + 1))
    step = plan[min(n, len(plan) - 1)]
    out = sys.stdout.buffer
    if step == 'drop':            # some data, then the network dies: Streamlink exits with an error
        out.write(b'FIRST' * 400); out.flush(); time.sleep(1); sys.exit(1)
    if step == 'end':             # the broadcast really ended: Streamlink exits cleanly
        out.write(b'FIRST' * 400); out.flush(); time.sleep(1); sys.exit(0)
    if step == 'slow':            # slow to produce the first bytes, then records like 'run'
        time.sleep(3)
    if step == 'hang':            # connects but never delivers anything
        time.sleep(60)
    if step == 'fail':            # cannot reach the stream at all
        sys.exit(1)
    while True:                   # 'run': keep recording until terminated
        out.write(b'AGAIN' * 400); out.flush(); time.sleep(0.2)
''')


class Reconnect(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.script = self.tmp / 'fake_streamlink.py'
        self.script.write_text(FAKE)
        self.counter = self.tmp / 'runs'
        self.saved = live_session.recorder_cmd, live_session.RETRY_PAUSE, live_session.RECONNECTS, live_session.MIN_FREE_GB
        live_session.RETRY_PAUSE = 0
        live_session.MIN_FREE_GB = 0                # the disk guard must not depend on the test machine's free space
        self.sess = None

    def tearDown(self):
        live_session.recorder_cmd, live_session.RETRY_PAUSE, live_session.RECONNECTS, live_session.MIN_FREE_GB = self.saved
        if self.sess:
            self.sess.stop()

    def make(self, plan):
        live_session.recorder_cmd = lambda url: [sys.executable, str(self.script), str(self.counter), plan]
        s = live_session.LiveSession(('youtube', 'x', 'https://www.youtube.com/watch?v=x'), self.tmp, lambda *a: None)
        s._youtube_chat = s._fetch_title = lambda: None
        self.sess = s
        return s

    def start(self, plan):
        s = self.make(plan)
        s.start()
        return s

    def runs(self):
        return int(self.counter.read_text()) if self.counter.exists() else 0

    def wait(self, cond, secs=20):
        end = time.time() + secs
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.2)
        return False

    def test_dropped_connection_reconnects_and_appends(self):
        s = self.start('drop,run')
        self.assertTrue(self.wait(lambda: s.state.get('reconnects') == 1), s.state)
        self.assertTrue(self.wait(lambda: b'AGAIN' in s.rec.read_bytes()))
        data = s.rec.read_bytes()
        self.assertTrue(data.startswith(b'FIRST'), 'the reconnect must append, not overwrite what was recorded')
        self.assertEqual(s.state['status'], 'recording')
        self.assertFalse(s.state['reconnecting'])

    def test_stream_that_really_ended_is_not_reconnected(self):
        s = self.start('end,run')
        self.assertTrue(self.wait(lambda: s.state['status'] == 'ended'), s.state)
        self.assertEqual(self.runs(), 1)

    def test_lost_connection_becomes_an_error_after_the_retries(self):
        live_session.RECONNECTS = 2
        s = self.start('drop,fail')
        self.assertTrue(self.wait(lambda: s.state['status'] == 'error', 40), s.state)
        self.assertIn('connection', s.state['error'].lower())
        self.assertEqual(self.runs(), 3)

    def test_stop_during_startup_is_a_stop(self):
        s = self.make('slow')
        run = threading.Thread(target=s._run, daemon=True)
        run.start()
        time.sleep(0.5)
        s.stop()
        run.join(10)
        self.assertFalse(run.is_alive(), s.state)
        self.assertEqual(s.state['status'], 'stopped')
        self.assertIsNone(s.state['error'])
        self.assertIsNotNone(s.proc.returncode)

    def test_length_limit_reaps_the_recorder(self):
        s = self.make('run')
        s.auto, s.max_seconds = True, 1
        s.start()
        self.assertTrue(self.wait(lambda: s.state['status'] == 'ended', 15), s.state)
        self.assertIsNotNone(s.proc.returncode)

    def test_stop_then_startup_error_is_a_stop(self):
        s = self.make('run')

        def spawn(append=False):
            s.stop()
            raise OSError('boom')
        s._spawn = spawn
        s._run()
        self.assertEqual(s.state['status'], 'stopped')
        self.assertIsNone(s.state['error'])

    def test_stop_right_after_first_bytes_stays_stopped(self):
        s = self.make('run')
        seen = []
        real_set = s._set
        s._set = lambda **kw: (seen.append(kw.get('status')), real_set(**kw))[1]
        s._fetch_title = s.stop
        real_thread = threading.Thread

        class TitleInline(real_thread):
            def start(self):                         # the stop lands before the loop sets 'recording', not by luck of scheduling
                if self._target == s._fetch_title:
                    self.run()
                else:
                    super().start()
        with mock.patch.object(threading, 'Thread', TitleInline):
            s.start()
            self.assertTrue(self.wait(lambda: s.stop_ev.is_set() and s.proc.returncode is not None, 10), s.state)
            time.sleep(1.5)
        self.assertEqual(s.state['status'], 'stopped')
        self.assertNotIn('recording', seen[seen.index('stopped'):])

    def test_manual_stop_that_races_a_limit_keeps_its_status(self):
        s = self.make('run')
        s.stop()
        s.limit = 'disk'
        s._note_limit()
        self.assertEqual(s.state['status'], 'stopped')
        self.assertIsNone(s.state['error'])

    def test_length_limit_during_reconnect_ends_the_session(self):
        s = self.make('drop,hang')
        s.auto, s.max_seconds = True, 2
        s.start()
        self.assertTrue(self.wait(lambda: s.state['status'] in ('ended', 'error'), 15), s.state)
        self.assertEqual(s.state['status'], 'ended')
        self.assertIsNone(s.state['error'])
        self.assertNotIn('Lost the connection', s.state['stage'])

    def test_disk_guard_during_reconnect(self):
        usage = namedtuple('usage', 'total used free')
        s = self.make('drop,hang')
        s.auto = True
        s.max_seconds = 3600
        live_session.MIN_FREE_GB = 8
        with mock.patch('live_session.shutil.disk_usage',
                        lambda path: usage(0, 0, 1024 ** 3) if self.runs() >= 2 else usage(0, 0, 1024 ** 4)):
            s.start()
            self.assertTrue(self.wait(lambda: s.state['status'] in ('ended', 'error'), 15), s.state)
        self.assertEqual(s.state['status'], 'error')
        self.assertIn('GB free', s.state['error'])

    def chat_log(self):
        files = list((self.tmp / 'chatlogs').glob('*.jsonl'))
        return [json.loads(line) for line in files[0].read_text(encoding='utf-8').splitlines()] if files else []

    def chatty(self):
        s = self.make('run')

        def chat():
            for _ in range(3):
                s._note_chat('UCa', 'jajaja', 'text', '')
            s.stop_ev.wait()
        s._youtube_chat = chat
        return s

    def test_chat_log_is_written_while_recording(self):
        s = self.chatty()
        s.start()
        self.assertTrue(self.wait(lambda: s.t0, 10), s.state)
        self.assertTrue(self.wait(lambda: len(self.chat_log()) == 4, 3), self.chat_log())
        self.assertEqual(self.chat_log()[0]['session'], s.id)

    def test_last_messages_are_flushed_on_stop(self):
        s = self.chatty()
        run = threading.Thread(target=s._run, daemon=True)
        run.start()
        self.assertTrue(self.wait(lambda: len(self.chat_log()) == 4, 15), self.chat_log())
        s._note_chat('UCa', 'ultimo', 'text', '')
        s.stop()
        run.join(10)
        self.assertFalse(run.is_alive(), s.state)
        self.assertEqual(len(self.chat_log()), 5)


if __name__ == '__main__':
    unittest.main()

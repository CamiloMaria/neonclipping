"""The live recorder survives a network drop: Streamlink exiting with an error is restarted and keeps appending to the same recording."""
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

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
        self.saved = live_session.recorder_cmd, live_session.RETRY_PAUSE, live_session.RECONNECTS
        live_session.RETRY_PAUSE = 0
        self.sess = None

    def tearDown(self):
        live_session.recorder_cmd, live_session.RETRY_PAUSE, live_session.RECONNECTS = self.saved
        if self.sess:
            self.sess.stop()

    def start(self, plan):
        live_session.recorder_cmd = lambda url: [sys.executable, str(self.script), str(self.counter), plan]
        s = live_session.LiveSession(('youtube', 'x', 'https://www.youtube.com/watch?v=x'), self.tmp, lambda *a: None)
        s._youtube_chat = s._fetch_title = lambda: None
        s.start()
        self.sess = s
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


if __name__ == '__main__':
    unittest.main()

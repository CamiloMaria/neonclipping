"""The live state exposes the last completed chat bucket and whether the spike detector is armed, computed by the gate that decides the auto clips."""
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path

import live_session

FAKE = textwrap.dedent('''
    import sys, time
    out = sys.stdout.buffer
    while True:
        out.write(b'DATA' * 400); out.flush(); time.sleep(0.2)
''')


class ChatGate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / 'fake.py').write_text(FAKE)
        self.saved = live_session.recorder_cmd, live_session.BUCKET
        live_session.recorder_cmd = lambda url: [sys.executable, str(self.tmp / 'fake.py')]
        live_session.BUCKET = 1                      # one second per bucket keeps the run short
        self.sess = None

    def tearDown(self):
        live_session.recorder_cmd, live_session.BUCKET = self.saved
        if self.sess:
            self.sess.stop()

    def run_session(self, chat_seconds, wait):
        """Chat fills `chat_seconds` buckets, then goes quiet; return the state samples seen during `wait` seconds."""
        s = live_session.LiveSession(('youtube', 'x', 'https://www.youtube.com/watch?v=x'), self.tmp, lambda *a: None)
        s._youtube_chat = s._fetch_title = lambda: None
        s.start()
        self.sess = s
        while s.t0 is None:
            time.sleep(0.05)
        begin = time.time()

        def chat():
            while time.time() - begin < chat_seconds and not s.stop_ev.is_set():
                s._note_chat('a', 'hola')
                time.sleep(0.1)
        threading.Thread(target=chat, daemon=True).start()
        seen = []
        while time.time() - begin < wait:
            with s.lock:
                seen.append(dict(s.state))
            time.sleep(0.1)
        return seen

    def test_keys_exist_before_any_chat(self):
        s = live_session.LiveSession(('youtube', 'x', 'https://www.youtube.com/watch?v=x'), self.tmp, lambda *a: None)
        self.assertEqual((s.state['chat_bucket'], s.state['chat_last'], s.state['chat_ready'], s.state['chat_armed']), (None, 0, 0, False))
        self.assertIsNone(s.state['started'])

    def test_armed_only_after_six_non_empty_buckets(self):
        seen = self.run_session(chat_seconds=60, wait=11)
        armed = [x for x in seen if x['chat_armed']]
        self.assertTrue(armed, 'six buckets of chat never armed the detector')
        for x in seen:
            self.assertEqual(x['chat_armed'], x['chat_ready'] >= live_session.ARMED_AT, x)
        self.assertGreaterEqual(armed[0]['chat_ready'], 6)
        self.assertAlmostEqual(armed[0]['started'], self.sess.t0)   # second 0 of the session, for the clip marks
        self.assertGreater(armed[0]['chat_last'], 0)          # a completed bucket's count, not a running one
        self.assertIsInstance(armed[0]['chat_bucket'], int)

    def test_a_short_burst_does_not_arm_it(self):
        seen = self.run_session(chat_seconds=4, wait=11)
        last = seen[-1]
        self.assertFalse(any(x['chat_armed'] for x in seen), last)
        self.assertIn(last['chat_ready'], (3, 4, 5), last)       # the burst's buckets, counted by the same gate
        self.assertEqual(last['chat_last'], 0)                   # the last completed bucket is quiet

    def test_completed_bucket_index_only_moves_forward(self):
        seen = self.run_session(chat_seconds=60, wait=5)
        buckets = [x['chat_bucket'] for x in seen if x['chat_bucket'] is not None]
        self.assertTrue(buckets)
        self.assertEqual(buckets, sorted(buckets))


if __name__ == '__main__':
    unittest.main()

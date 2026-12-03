"""The YouTube chat reader shows fetch errors, backs off between attempts and ends when the session stops."""
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import live_session


class FakeChat:
    """Like a real pytchat chat: alive when created, and a failed fetch inside get() stores the error,
    stops being alive and returns an empty batch. raise_for_status() is the only place the error comes out."""
    def __init__(self, fake):
        self.fake, self.alive, self.error = fake, True, None

    def is_alive(self):
        return self.alive

    def get(self):
        if self.fake.raises is not None:
            self.error, self.alive = self.fake.raises, False
            return types.SimpleNamespace(sync_items=lambda: [])
        return types.SimpleNamespace(sync_items=lambda: list(self.fake.items))

    def raise_for_status(self):
        if self.error is not None:
            raise self.error


class FakePytchat:
    """Stands in for the pytchat package while a test runs; `raises` is the error every fetch fails with (None: no failure)."""
    def __init__(self, make_error):
        self.module = types.ModuleType('pytchat')
        self.module.exceptions = types.ModuleType('pytchat.exceptions')
        self.module.exceptions.ChatDataFinished = type('ChatDataFinished', (Exception,), {})
        self.module.exceptions.NoContents = type('NoContents', (Exception,), {})
        self.module.create = self.create
        self.raises, self.items, self.creates = make_error(self.module.exceptions), [], 0

    def create(self, **kw):
        self.creates += 1
        return FakeChat(self)

    def install(self, test):
        patch = mock.patch.dict(sys.modules, {'pytchat': self.module, 'pytchat.exceptions': self.module.exceptions})
        patch.start()
        test.addCleanup(patch.stop)


class YoutubeChat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.patch(CHAT_BACKOFF=0.05, CHAT_BACKOFF_MAX=0.2)

    def patch(self, **consts):
        for name, value in consts.items():
            p = mock.patch.object(live_session, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_chat(self, make_error, waits_wanted=1):
        """Runs the reader until it has waited `waits_wanted` times, then stops it.
        -> (timeouts passed to stop_ev.wait, state snapshot taken at each wait, seconds the thread took to end after the stop)."""
        fake = FakePytchat(make_error)
        fake.install(self)
        s = live_session.LiveSession(('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk'), Path(self.tmp), lambda *a: None)
        waits, states, real_wait = [], [], s.stop_ev.wait

        def wait(timeout=None):
            with s.lock:
                states.append(dict(s.state))
            waits.append(timeout)
            return real_wait(timeout)
        s.stop_ev.wait = wait
        t = threading.Thread(target=s._youtube_chat, daemon=True)
        t.start()
        end = time.time() + 10
        while len(waits) < waits_wanted and time.time() < end:
            time.sleep(0.01)
        stopped = time.time()
        s.stop_ev.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        return waits, states, time.time() - stopped

    def test_chat_error_is_shown(self):
        _, states, _ = self.run_chat(lambda exc: RuntimeError('HTTP 403 Forbidden'))
        self.assertIn('403', states[0]['chat_error'])
        self.assertGreaterEqual(states[0]['chat_errors'], 1)
        self.assertIn('reconnecting', states[0]['chat'])
        self.assertIn('403', states[0]['chat'])

    def test_chat_backs_off_and_caps(self):
        waits, _, _ = self.run_chat(lambda exc: RuntimeError('HTTP 403 Forbidden'), waits_wanted=5)
        self.assertEqual(waits[:5], [0.05, 0.1, 0.2, 0.2, 0.2])

    def test_chat_stops_promptly(self):
        self.patch(CHAT_BACKOFF=30)
        _, _, took = self.run_chat(lambda exc: RuntimeError('HTTP 403 Forbidden'))
        self.assertLess(took, 0.3)

    def test_finished_chat_is_not_an_error(self):
        for name in ('ChatDataFinished', 'NoContents'):
            with self.subTest(name):
                waits, states, _ = self.run_chat(lambda exc: getattr(exc, name)('done'), waits_wanted=3)
                self.assertEqual(waits[:3], [0.05, 0.1, 0.2])
                for state in states:
                    self.assertEqual(state['chat_errors'], 0)
                    self.assertIsNone(state['chat_error'])
                    self.assertEqual(state['chat'], 'ended')


if __name__ == '__main__':
    unittest.main()

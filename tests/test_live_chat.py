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
    """Alive on the first is_alive() call of the whole run only; afterwards every call, on every object, is dead."""
    def __init__(self, fake):
        self.fake = fake

    def is_alive(self):
        self.fake.alive_calls += 1
        return self.fake.alive_calls == 1

    def get(self):
        return types.SimpleNamespace(sync_items=lambda: list(self.fake.items))

    def raise_for_status(self):
        raise self.fake.raises


class FakePytchat:
    """Stands in for the pytchat package while a test runs; `raises` is the error the chat object stored."""
    def __init__(self, make_error):
        self.module = types.ModuleType('pytchat')
        self.module.exceptions = types.ModuleType('pytchat.exceptions')
        self.module.exceptions.ChatDataFinished = type('ChatDataFinished', (Exception,), {})
        self.module.exceptions.NoContents = type('NoContents', (Exception,), {})
        self.module.create = self.create
        self.raises, self.items, self.creates, self.alive_calls = make_error(self.module.exceptions), [], 0, 0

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
        patch = mock.patch.object(live_session, 'CHAT_BACKOFF', 0.2, create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def run_chat(self, make_error, secs=1.5):
        """Runs the reader for `secs`, then stops it. -> (state, creates, seconds the thread took to end, still alive)."""
        fake = FakePytchat(make_error)
        fake.install(self)
        s = live_session.LiveSession(('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk'), Path(self.tmp), lambda *a: None)
        t = threading.Thread(target=s._youtube_chat, daemon=True)
        t.start()
        time.sleep(secs)
        with s.lock:
            state = dict(s.state)
        creates, stopped = fake.creates, time.time()
        s.stop_ev.set()
        t.join(5)
        return state, creates, time.time() - stopped, t.is_alive()

    def test_chat_error_is_shown(self):
        state = self.run_chat(lambda exc: RuntimeError('HTTP 403 Forbidden'))[0]
        self.assertIn('403', state['chat_error'])
        self.assertGreaterEqual(state['chat_errors'], 1)
        self.assertIn('reconnecting', state['chat'])

    def test_chat_backs_off(self):
        creates = self.run_chat(lambda exc: RuntimeError('HTTP 403 Forbidden'))[1]
        self.assertLessEqual(creates, 4)

    def test_chat_stops_promptly(self):
        _, _, took, alive = self.run_chat(lambda exc: RuntimeError('HTTP 403 Forbidden'))
        self.assertFalse(alive)
        self.assertLess(took, 1)

    def test_finished_chat_is_not_an_error(self):
        for name in ('ChatDataFinished', 'NoContents'):
            with self.subTest(name):
                state = self.run_chat(lambda exc: getattr(exc, name)('done'), secs=1.0)[0]
                self.assertEqual(state['chat_errors'], 0)
                self.assertIsNone(state['chat_error'])
                self.assertEqual(state['chat'], 'ended')


if __name__ == '__main__':
    unittest.main()

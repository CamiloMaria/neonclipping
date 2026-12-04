"""The YouTube chat reader shows fetch errors, backs off between attempts and ends when the session stops; every session keeps a chat log."""
import json
import os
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
import storage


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


class ChatLog(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sess = live_session.LiveSession(('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk'), self.tmp, lambda *a: None)

    def lines(self):
        files = list((self.tmp / 'chatlogs').glob('*.jsonl'))
        self.assertEqual(len(files), 1)
        return [json.loads(line) for line in files[0].read_text(encoding='utf-8').splitlines()]

    def test_chat_log_has_header_and_every_message(self):
        s = self.sess
        s.t0 = time.time()
        s._note_chat('UCa', 'jajaja', 'text', '')
        s._note_chat('UCb', 'tremendo', 'superchat', 'US$5.00')
        s._flush_chatlog()
        lines = self.lines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]['session'], s.id)
        self.assertEqual((lines[0]['platform'], lines[0]['target'], lines[0]['t0']), ('youtube', 'abcdefghijk', s.t0))
        self.assertEqual((lines[1]['k'], lines[1]['x'], lines[1]['m']), ('text', 'jajaja', ''))
        self.assertEqual((lines[2]['k'], lines[2]['m']), ('superchat', 'US$5.00'))

    def test_youtube_items_map_to_kinds(self):
        fake = FakePytchat(lambda exc: None)
        fake.install(self)
        kinds = {'textMessage': 'text', 'superChat': 'superchat', 'superSticker': 'sticker', 'newSponsor': 'member'}
        fake.items = [types.SimpleNamespace(type=t, amountString='RD$100' if t != 'textMessage' else '', message='hola',
                                            author=types.SimpleNamespace(channelId='UC' + t)) for t in kinds]
        s = self.sess
        s.t0 = time.time()
        t = threading.Thread(target=s._youtube_chat, daemon=True)
        t.start()
        end = time.time() + 10
        while len(s.chatlog) < len(kinds) and time.time() < end:
            time.sleep(0.01)
        s.stop_ev.set()
        t.join(5)
        s._flush_chatlog()
        got = {line['k']: line['m'] for line in self.lines()[1:len(kinds) + 1]}
        self.assertEqual(got, {'text': '', 'superchat': 'RD$100', 'sticker': 'RD$100', 'member': 'RD$100'})

    def test_authors_are_not_stored_raw(self):
        s = self.sess
        s.t0 = time.time()
        for author in ('UCrealchannelid', 'UCrealchannelid', 'UCother'):
            s._note_chat(author, 'hola')
        s._flush_chatlog()
        raw = next((self.tmp / 'chatlogs').glob('*.jsonl')).read_text(encoding='utf-8')
        self.assertNotIn('UCrealchannelid', raw)
        self.assertNotIn('UCother', raw)
        self.assertNotIn(s.chat_salt.hex(), raw)
        a = [line['a'] for line in self.lines()[1:]]
        self.assertEqual(a[0], a[1])
        self.assertNotEqual(a[0], a[2])
        self.assertNotEqual(live_session.LiveSession(('youtube', 'abcdefghijk', ''), self.tmp, lambda *a: None).chat_salt, s.chat_salt)

    def test_storage_recordings_cleanup_skips_chat_logs(self):
        (self.tmp / 'chatlogs').mkdir()
        (self.tmp / 'chatlogs' / 'x.jsonl').write_text('{}\n')
        rec = self.tmp / 'live_abc'
        rec.mkdir()
        (rec / 'recording.ts').write_bytes(b'x')
        listed = storage.plan(self.tmp, 'recordings', now=time.time() + 7200)['files']
        self.assertIn(rec, listed)
        self.assertFalse([f for f in listed if 'chatlogs' in f.parts])

    def test_old_chat_logs_are_pruned(self):
        folder = self.tmp / 'chatlogs'
        folder.mkdir()
        old, fresh = folder / 'old.jsonl', folder / 'fresh.jsonl'
        old.write_text('{}\n')
        fresh.write_text('{}\n')
        os.utime(old, (time.time() - 8 * 86400,) * 2)
        self.assertEqual(live_session.prune_chatlogs(folder), 1)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())

    def test_starting_a_session_prunes_old_chat_logs(self):
        folder = self.tmp / 'chatlogs'
        folder.mkdir()
        old = folder / 'old.jsonl'
        old.write_text('{}\n')
        os.utime(old, (time.time() - 8 * 86400,) * 2)
        live_session.LiveSession(('youtube', 'abcdefghijk', ''), self.tmp, lambda *a: None)
        self.assertFalse(old.exists())

    def test_folder_and_chat_log_outlive_an_unattended_session(self):
        s = self.sess
        s.auto, s.t0 = True, time.time()
        s._note_chat('UCa', 'hola')
        s._flush_chatlog()
        s.t0 = None
        s.stop_ev.set()
        before = set(threading.enumerate())
        with mock.patch.object(s, '_spawn'), mock.patch('time.sleep'):
            s._run()
            for t in set(threading.enumerate()) - before:
                t.join(5)
        self.assertTrue(s.dir.exists())
        self.assertEqual(len(self.lines()), 2)

    def test_unwritable_log_does_not_stop_the_session(self):
        s = self.sess
        s.t0 = time.time()
        (self.tmp / 'chatlogs').write_text('a file where the folder should be')
        s._note_chat('UCa', 'hola')
        s._flush_chatlog()
        self.assertTrue(s.state['chatlog_error'])
        self.assertNotIn(str(self.tmp), s.state['chatlog_error'])

    def test_odd_unicode_in_chat_is_logged_line_by_line(self):
        s = self.sess
        s.t0 = time.time()
        s._note_chat('UCa\ud83d', 'broken \ud83d emoji')
        s._note_chat('UCb', 'one\u2028two\u0085three')
        s._flush_chatlog()
        rows = self.lines()
        self.assertEqual(len(rows), 3)
        self.assertIn('two', rows[2]['x'])
        self.assertIsNone(s.state['chatlog_error'])


if __name__ == '__main__':
    unittest.main()

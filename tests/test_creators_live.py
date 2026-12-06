"""Creator sessions keep clip length, captions and hook settings; a failed live check shows why instead of reading as offline."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import creators
import ytdl

PC = 'http://127.0.0.1:8770'
TARGET = ('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')
# What the installed yt-dlp raises for a channel with no live stream.
OFFLINE_YT = 'ERROR: [youtube:tab] @x: The channel is not currently live'
# What `streamlink --json` prints on stdout (exit 1) for a Twitch channel that is offline or does not exist.
OFFLINE_TWITCH = {'error': 'No playable streams found on this URL: https://twitch.tv/zzzqqq_nobody_9'}


def youtube_raises(failure):
    import yt_dlp
    if isinstance(failure, str):
        failure = yt_dlp.utils.DownloadError(failure)
    ydl = Mock()
    ydl.__enter__ = Mock(return_value=ydl)
    ydl.__exit__ = Mock(return_value=False)
    ydl.extract_info = Mock(side_effect=failure)
    return patch('ytdl.yt_dlp.YoutubeDL', return_value=ydl)


def twitch_prints(body, code=1):
    return patch.object(creators.subprocess, 'run',
                        return_value=subprocess.CompletedProcess([], code, stdout=json.dumps(body), stderr=''))


class CreatorsLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A
        from fastapi.testclient import TestClient
        cls.pc = TestClient(A.app, client=('127.0.0.1', 40002), base_url=PC)

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def setUp(self):
        self.A.LIVE.clear()
        self.addCleanup(self.A.LIVE.clear)
        store = Path(self.tmp.name) / 'creators.store'
        self.addCleanup(lambda: store.unlink(missing_ok=True))
        store.unlink(missing_ok=True)
        # Whatever the test machine's disk holds, a start is not blocked unless the test says so.
        free = patch.object(creators.shutil, 'disk_usage', return_value=SimpleNamespace(free=2 ** 60))
        self.disk_usage = free.start()
        self.addCleanup(free.stop)

    def seed(self, platform='youtube', auto=True, opts=None, cid='c1'):
        ref = '@sample' if platform == 'youtube' else 'sample'
        row = {'id': cid, 'platform': platform, 'ref': ref, 'name': 'sample', 'auto': auto, 'added': 1, 'opts': opts or {},
               'url': ('https://www.youtube.com/' if platform == 'youtube' else 'https://twitch.tv/') + ref}
        (Path(self.tmp.name) / 'creators.store').write_text(json.dumps([row]), encoding='utf-8')
        return row

    def row(self):
        return self.pc.get('/creators').json()['creators'][0]

    def add(self, **body):
        with patch.object(creators, 'live_target', return_value=None), patch.object(creators, 'threading', Mock()):
            return self.pc.post('/creators', json={'url': 'https://twitch.tv/sample', 'auto': False, **body})

    def test_creator_options_survive_a_save(self):
        body = {'captions': False, 'hook_mode': 'custom', 'hook_text': 'x' * 90, 'before': 12, 'after': 8, 'live_language': 'en'}
        r = self.add(**body)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.row()['opts'], {**body, 'hook_text': 'x' * 70})
        self.assertEqual(self.pc.post('/creators/%s/layout' % r.json()['id'], json={'live_language': 'auto'}).status_code, 200)
        self.assertEqual(self.row()['opts']['live_language'], 'auto')
        self.assertEqual(self.row()['opts']['before'], 12)

    def test_language_route_sets_and_clears(self):
        self.seed(opts={'before': 12})
        for value in ('en', 'auto', 'hinglish'):
            r = self.pc.post('/creators/c1/language', json={'live_language': value})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(self.row()['opts'], {'before': 12, 'live_language': value})
        r = self.pc.post('/creators/c1/language', json={'live_language': ''})      # "like the PC": the key goes away
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.row()['opts'], {'before': 12})
        self.assertEqual(self.pc.post('/creators/nope/language', json={'live_language': 'en'}).status_code, 404)

    def test_language_route_rejects_unknown(self):
        self.seed(opts={'live_language': 'en'})
        for bad in ({'live_language': 'xx'}, {'live_language': 5}, {'live_language': None}, {}):
            with self.subTest(bad=bad):
                self.assertEqual(self.pc.post('/creators/c1/language', json=bad).status_code, 400)
        self.assertEqual(self.row()['opts'], {'live_language': 'en'})

    def test_bad_creator_options_are_refused_when_saved(self):
        for bad in ({'before': 'x'}, {'after': 'x'}, {'live_language': 'xx'}, {'hook_mode': 'loud'}):
            with self.subTest(bad=bad):
                self.assertEqual(self.add(**bad).status_code, 400)
        self.assertEqual(self.pc.get('/creators').json()['creators'], [])

    def test_creator_session_uses_saved_length(self):
        self.seed(opts={'before': 12, 'after': 8, 'captions': False})
        start = Mock(return_value='sid')
        with patch.object(self.A, 'start_live', start), patch.object(creators, 'live_target', return_value=TARGET):
            self.assertTrue(self.pc.post('/creators/c1/check').json()['live'])
        start.assert_called_once_with(TARGET, {'before': 12, 'after': 8, 'captions': False}, 'c1', 12.0, 8.0)

    def test_offline_channel_is_not_an_error(self):
        self.seed()
        with youtube_raises(OFFLINE_YT):
            self.assertIsNone(creators.live_target(creators.parse_creator('https://www.youtube.com/@sample')))
            self.assertFalse(self.pc.post('/creators/c1/check').json()['live'])
        self.assertIsNone(self.row()['check_error'])
        self.assertEqual(self.row()['status'], 'offline')

    def test_bot_check_is_reported(self):
        self.seed()
        with youtube_raises('Sign in to confirm you’re not a bot'):
            self.assertFalse(self.pc.post('/creators/c1/check').json()['live'])
        self.assertIsNotNone(self.row()['checked'])
        self.assertIsNotNone(self.row()['check_error'])
        self.assertTrue(self.row()['check_error'].startswith(ytdl.GUIDE[:40]))

    def test_failure_without_a_message_is_still_reported(self):
        self.seed()
        with youtube_raises(TimeoutError()):
            self.assertFalse(self.pc.post('/creators/c1/check').json()['live'])
        self.assertIsNotNone(self.row()['check_error'])
        self.assertIn('TimeoutError', self.row()['check_error'])

    def test_failed_check_with_empty_text_is_not_taken_for_success(self):
        self.seed()
        with patch.object(creators, 'live_target', side_effect=creators.CheckFailed('')):
            self.assertFalse(self.pc.post('/creators/c1/check').json()['live'])
        self.assertIsNotNone(self.row()['check_error'])

    def test_twitch_offline_is_not_an_error(self):
        self.seed('twitch')
        with twitch_prints(OFFLINE_TWITCH):
            self.assertFalse(self.pc.post('/creators/c1/check').json()['live'])
        self.assertIsNone(self.row()['check_error'])

    def test_twitch_api_error_is_reported(self):
        self.seed('twitch')
        with twitch_prints({'error': 'Unable to open URL: https://gql.twitch.tv (Connection refused)'}):
            self.assertFalse(self.pc.post('/creators/c1/check').json()['live'])
        self.assertIn('Connection refused', self.row()['check_error'])

    def test_twitch_timeout_and_unreadable_answer_are_reported(self):
        self.seed('twitch')
        for fail in (subprocess.TimeoutExpired('streamlink', 40), OSError('no python')):
            with self.subTest(fail=fail), patch.object(creators.subprocess, 'run', side_effect=fail):
                self.pc.post('/creators/c1/check')
                self.assertTrue(self.row()['check_error'])
        with patch.object(creators.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, stdout='', stderr='')):
            self.pc.post('/creators/c1/check')
            self.assertTrue(self.row()['check_error'])

    def test_failed_check_keeps_live_flag_and_success_clears_error(self):
        self.seed()
        with patch.object(self.A, 'start_live', Mock(return_value='sid')), patch.object(creators, 'live_target', return_value=TARGET):
            self.pc.post('/creators/c1/check')
        self.assertEqual(self.row()['status'], 'live')
        with youtube_raises('HTTP Error 503'):
            self.pc.post('/creators/c1/check')
        self.assertEqual(self.row()['status'], 'live')
        self.assertIn('503', self.row()['check_error'])
        with patch.object(creators, 'live_target', return_value=None):
            self.pc.post('/creators/c1/check')
        self.assertIsNone(self.row()['check_error'])

    def test_failed_start_is_shown(self):
        self.seed()
        with patch.object(self.A, 'start_live', Mock(side_effect=RuntimeError('disk full'))), \
                patch.object(creators, 'live_target', return_value=TARGET):
            self.pc.post('/creators/c1/check')
        self.assertEqual(self.row()['start_error'], 'disk full')

    def test_watcher_skips_recording_creator(self):
        from fastapi import FastAPI
        busy = SimpleNamespace(id='s1', creator='c1', state={'status': 'recording'})
        with tempfile.TemporaryDirectory() as folder, patch.object(creators.threading, 'Thread', Mock()), \
                patch.object(creators.time, 'sleep', Mock()), patch.object(creators, 'live_target', return_value=None) as probe:
            live = {'s1': busy}
            watch_once = creators.attach(FastAPI(), Path(folder), live, Mock())
            rows = [{'id': 'c1', 'platform': 'youtube', 'ref': '@sample', 'name': 'sample', 'auto': True, 'opts': {},
                     'url': 'https://www.youtube.com/@sample'}]
            watch_once(rows)
            probe.assert_not_called()
            live.clear()
            watch_once(rows)
            probe.assert_called_once()

    def test_failed_checks_report_since_when(self):
        self.seed(cid='f1')
        self.assertEqual(self.A.WATCHER.failing(), [])
        with youtube_raises('HTTP Error 503'):
            self.pc.post('/creators/f1/check')
            first = self.A.WATCHER.failing()
            self.pc.post('/creators/f1/check')
        self.assertEqual([(f['name'], f['error'][-3:]) for f in first], [('sample', '503')])
        self.assertAlmostEqual(first[0]['since'], time.time(), delta=60)
        self.assertEqual(self.A.WATCHER.failing(), first)
        with patch.object(creators, 'live_target', return_value=None):
            self.pc.post('/creators/f1/check')
        self.assertEqual(self.A.WATCHER.failing(), [])

    def test_failing_creator_switched_to_manual_is_no_longer_reported(self):
        self.seed(cid='m1')
        with youtube_raises('HTTP Error 503'):
            self.pc.post('/creators/m1/check')
        self.assertEqual(len(self.A.WATCHER.failing()), 1)
        with patch.object(creators.threading, 'Thread', Mock()):
            self.pc.post('/creators/m1/auto', json={'auto': False})
        self.assertEqual(self.A.WATCHER.failing(), [])

    def test_no_start_while_disk_is_below_the_floor(self):
        import live_session
        self.seed(cid='d1')
        start = Mock(return_value='sid')

        def check_with(free_gb):
            self.disk_usage.return_value = SimpleNamespace(free=free_gb * 1024 ** 3)
            with patch.object(self.A, 'start_live', start), patch.object(creators, 'live_target', return_value=TARGET):
                self.pc.post('/creators/d1/check')

        self.assertEqual(live_session.MIN_FREE_GB, 8)
        check_with(7)
        start.assert_not_called()
        self.disk_usage.assert_called_with(Path(self.tmp.name))
        self.assertEqual(self.row()['start_error'], 'disco lleno de clips guardados')
        self.assertTrue(self.A.WATCHER.disk_blocked())
        with patch.object(live_session, 'MIN_FREE_GB', 5):
            check_with(7)
        start.assert_called_once()
        self.assertFalse(self.A.WATCHER.disk_blocked())
        self.A.LIVE.clear()
        self.pc.post('/creators/d1/remove')
        self.seed(cid='d1')
        start.reset_mock()
        check_with(9)
        start.assert_called_once()
        self.assertIsNone(self.row()['start_error'])

    def test_disk_block_clears_when_space_returns_and_a_failing_probe_does_not_block(self):
        self.seed(cid='r1')
        with patch.object(creators, 'live_target', return_value=TARGET):
            self.disk_usage.return_value = SimpleNamespace(free=7 * 1024 ** 3)
            self.pc.post('/creators/r1/check')
            self.assertTrue(self.A.WATCHER.disk_blocked())
            self.disk_usage.return_value = SimpleNamespace(free=2 ** 60)
        with patch.object(creators, 'live_target', return_value=None):
            self.pc.post('/creators/r1/check')
        self.assertFalse(self.A.WATCHER.disk_blocked())
        self.assertIsNone(self.row()['start_error'])
        start = Mock(return_value='sid')
        self.disk_usage.side_effect = OSError('gone')
        with patch.object(self.A, 'start_live', start), patch.object(creators, 'live_target', return_value=TARGET):
            self.assertEqual(self.pc.post('/creators/r1/check').status_code, 200)
        start.assert_called_once()

    def test_followed_session_gets_the_manual_stop_cooldown(self):
        self.seed(cid='w1')
        start = Mock(return_value='other')
        self.A.WATCHER.follow('w1', 'new')
        self.A.LIVE['new'] = SimpleNamespace(id='new', creator='w1', state={'status': 'recording'})
        self.assertEqual(self.row()['session'], 'new')
        self.A.LIVE['new'].state['status'] = 'stopped'
        with patch.object(self.A, 'start_live', start), patch.object(creators, 'live_target', return_value=TARGET):
            self.pc.post('/creators/w1/check')
        start.assert_not_called()
        self.assertAlmostEqual(self.row()['paused_until'], time.time() + creators.MANUAL_STOP_COOLDOWN, delta=60)


class LiveWindow(unittest.TestCase):
    def test_window_clamps_and_defaults(self):
        import live_session
        self.assertEqual(live_session.live_window({}), (24.0, 14.0))
        self.assertEqual(live_session.live_window({'before': 1, 'after': 99}), (4.0, 40.0))
        self.assertEqual(live_session.live_window({'before': '70', 'after': 0}), (60.0, 2.0))
        for bad in ({'before': 'x'}, {'after': None}, {'before': []}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                live_session.live_window(bad)


if __name__ == '__main__':
    unittest.main()

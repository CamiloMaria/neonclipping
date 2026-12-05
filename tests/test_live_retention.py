"""The retention janitor deletes only what the live clip database recorded: discarded and superseded clips, old watcher
recordings. Legacy clips, kept clips and folders without a row are never touched, and every deletion is logged."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import live_store
from fastapi.testclient import TestClient

NOW = 1_000_000.0
HOUR = 3600
DAY = 86400
PLENTY = lambda: live_store.DISK_FLOOR * 10     # noqa: E731 - plenty of free space
NONE_FREE = lambda: 0                           # noqa: E731


def hexid(n):
    return f'{n:032x}'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()        # a temp folder under a symlink must not change what is "inside"
        self.data = self.root / 'data'
        self.data.mkdir()
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)

    def files(self, clip_id):
        return [self.data / (clip_id + ext) for ext in ('.mp4', '.json')]

    def write_files(self, clip_id, superseded_by=None):
        record = {'source': 's', 'settings': {}, 'result': {'status': 'done'}}
        if superseded_by:
            record['superseded_by'] = superseded_by
        (self.data / (clip_id + '.mp4')).write_bytes(b'video')
        (self.data / (clip_id + '.json')).write_text(json.dumps(record), encoding='utf-8')

    def clip(self, n, age=HOUR, review='new', status='done', write=True, superseded_by=None):
        """A store clip created `age` seconds before NOW, with its files on disk."""
        clip_id = hexid(n)
        self.store.reserve_clip(clip_id, 's1', None, 'live_x/recording.ts', 0, 20, hexid(n + 1000), now=NOW - age)
        if status != 'rendering':
            self.store.finish_clip(clip_id, status == 'done')
        if review != 'new':
            self.store.set_review(clip_id, review, now=NOW - age)
        if write:
            self.write_files(clip_id, superseded_by)
        return clip_id

    def legacy(self, n, superseded_by=None):
        clip_id = hexid(n)
        self.write_files(clip_id, superseded_by)
        return clip_id

    def run_pass(self, now=NOW, free=PLENTY, **kw):
        return live_store.janitor_pass(self.store, self.data, now=now, free_bytes=free, **kw)

    def exist(self, clip_id):
        return [f.exists() for f in self.files(clip_id)]

    def status(self, clip_id):
        return self.store.clip(clip_id)['status']

    def reasons(self, clip_id=None):
        return sorted((r['reason'] for r in self.store.deletions(1000) if clip_id is None or r['clip'] == clip_id))

    def auto_session(self, n, ended_ago, auto=True, folder=None, make=True):
        sid = hexid(n)
        folder = folder or 'live_' + sid
        self.store.session_started(sid, folder, auto, now=NOW - ended_ago - 100)
        self.store.session_ended(sid, now=NOW - ended_ago)
        if make:
            (self.data / folder).mkdir(exist_ok=True)
            (self.data / folder / 'recording.ts').write_bytes(b'ts')
        return sid, self.data / folder


class Clips(Base):
    def test_discarded_clip_is_deleted_only_after_the_grace_period(self):
        c = self.clip(1, review='discarded')       # discarded at NOW - HOUR
        t = NOW - HOUR
        self.run_pass(now=t + live_store.DISCARD_GRACE - 1)
        self.assertEqual(self.exist(c), [True, True])
        self.assertEqual(self.status(c), 'done')
        result = self.run_pass(now=t + live_store.DISCARD_GRACE)
        self.assertEqual(self.exist(c), [False, False])
        self.assertEqual(self.status(c), 'deleted')
        self.assertEqual(result['clips'], 1)
        self.assertEqual(self.reasons(c), ['discarded', 'discarded'])
        self.assertEqual(sorted(r['path'] for r in self.store.deletions()), [c + '.json', c + '.mp4'])

    def test_superseded_new_clip_is_deleted_but_a_kept_one_never(self):
        old, kept = self.clip(1), self.clip(2, review='kept')
        self.assertTrue(self.store.mark_superseded(old))
        with self.store._lock, self.store._db:        # the guard must hold even for a row the API would never produce
            self.store._db.execute('UPDATE clips SET superseded=1 WHERE id=?', (kept,))
        self.run_pass()
        self.assertEqual(self.exist(old), [False, False])
        self.assertEqual(self.status(old), 'deleted')
        self.assertEqual(self.reasons(old), ['superseded', 'superseded'])
        self.assertEqual(self.exist(kept), [True, True])
        self.assertEqual(self.status(kept), 'done')

    def test_legacy_and_vod_records_are_never_touched(self):
        lone = self.legacy(10)
        folder = self.data / ('live_' + hexid(11))
        folder.mkdir()
        (folder / 'recording.ts').write_bytes(b'ts')
        store_clip = self.clip(12, age=30 * DAY, review='discarded')
        ancestor = self.legacy(13, superseded_by=store_clip)      # a legacy clip the discarded store clip replaced
        self.store.set_setting('expiry_since', '0')
        with patch.object(live_store, 'CLIP_EXPIRY', True):
            self.run_pass(now=NOW + 30 * DAY, free=NONE_FREE)
        self.assertEqual(self.exist(store_clip), [False, False])
        self.assertEqual(self.exist(lone), [True, True])
        self.assertTrue((folder / 'recording.ts').exists())
        self.assertEqual(self.exist(ancestor), [True, True])
        self.assertEqual([r['clip'] for r in self.store.deletions(1000) if r['clip'] != store_clip], [])

    def test_kept_clip_and_kept_ancestor_survive_expiry(self):
        kept = self.clip(1, age=30 * DAY, review='kept')
        ancestor = self.clip(2, age=31 * DAY, review='kept')
        newer = self.clip(3, age=30 * DAY, superseded_by=None)
        self.write_files(ancestor, superseded_by=newer)           # the kept clip is an older version of `newer`
        self.store.set_setting('expiry_since', '0')
        with patch.object(live_store, 'CLIP_EXPIRY', True):
            self.run_pass(free=NONE_FREE)
        self.assertEqual(self.exist(newer), [False, False])
        self.assertEqual(self.status(newer), 'deleted')
        self.assertEqual(self.exist(ancestor), [True, True])
        self.assertEqual(self.exist(kept), [True, True])
        self.assertEqual((self.status(kept), self.status(ancestor)), ('done', 'done'))

    def test_expiry_waits_for_grace_on_first_pass(self):
        old = self.clip(1, age=30 * DAY)
        self.run_pass(free=NONE_FREE)
        self.assertEqual(self.exist(old), [True, True])
        self.assertEqual(self.status(old), 'done')
        self.assertEqual(float(self.store.get_setting('expiry_since')), NOW)

    def test_expiry_counts_from_grace_start(self):
        c = self.clip(1, age=0)
        self.store.set_setting('expiry_since', str(NOW + 2 * DAY))
        self.run_pass(now=NOW + 4.9 * DAY)
        self.assertEqual(self.exist(c), [True, True])
        self.run_pass(now=NOW + 5 * DAY)
        self.assertEqual(self.exist(c), [False, False])
        self.assertEqual(self.reasons(c), ['expired', 'expired'])

    def test_expiry_since_written_once(self):
        self.run_pass(now=NOW)
        self.run_pass(now=NOW + DAY)
        self.assertEqual(float(self.store.get_setting('expiry_since')), NOW)

    def test_disk_pressure_respects_grace(self):
        since = NOW
        self.store.set_setting('expiry_since', str(since))
        before = self.clip(1, age=10 * DAY)         # created before the grace started
        self.run_pass(now=since + DAY, free=NONE_FREE)
        self.assertEqual(self.exist(before), [True, True])
        self.assertEqual(self.store.deletions(), [])
        self.run_pass(now=since + 3 * DAY, free=NONE_FREE)      # the grace is over: the clip is past its expiry
        self.assertEqual(self.exist(before), [False, False])
        self.assertEqual(self.reasons(before), ['expired', 'expired'])      # expiry runs before disk pressure
        after = self.clip(2, age=-0.5 * DAY)        # created after the grace started
        self.run_pass(now=since + DAY, free=NONE_FREE)
        self.assertEqual(self.exist(after), [False, False])
        self.assertEqual(self.reasons(after), ['disk', 'disk'])

    def test_expiry_skips_a_clip_decided_during_the_pass(self):
        self.store.set_setting('expiry_since', '0')
        c = self.clip(1, age=30 * DAY)
        real = live_store.storage.delete_clips

        def decided(data, ids, **kw):
            self.store.set_review(c, 'discarded', now=NOW)      # the person discards it just before the delete reads the row
            return real(data, ids, **kw)
        with patch.object(live_store.storage, 'delete_clips', decided):
            self.run_pass()
        self.assertEqual(self.exist(c), [True, True])
        self.assertEqual(self.status(c), 'done')
        self.assertEqual(self.reasons(c), [])
        self.assertEqual(self.store.clip(c)['review'], 'discarded')

    def test_keep_racing_the_delete_never_ends_kept_with_its_files_gone(self):
        self.store.set_setting('expiry_since', '0')
        c = self.clip(1, age=30 * DAY)
        real, outcome, started = Path.unlink, [], []

        def keep():
            try:
                self.store.change_review(c, 'kept', now=NOW)
                outcome.append('kept')
            except ValueError:
                outcome.append('refused')

        def unlink(path, *a, **k):
            if not started:     # the first file about to go: a keep arrives from another thread right now
                started.append(threading.Thread(target=keep, daemon=True))
                started[0].start()
                started[0].join(0.3)
            return real(path, *a, **k)
        with patch.object(Path, 'unlink', unlink):
            self.run_pass()
        started[0].join(5)
        self.assertEqual(len(outcome), 1)
        if outcome[0] == 'kept':
            self.assertEqual(self.exist(c), [True, True])
            self.assertEqual(self.status(c), 'done')
        else:
            self.assertEqual(self.status(c), 'deleted')
            self.assertEqual(self.store.clip(c)['review'], 'new')

    def test_a_pass_reads_the_data_folder_once_however_many_clips_expire(self):
        self.store.set_setting('expiry_since', '0')
        ids = [self.clip(n, age=30 * DAY) for n in range(1, 5)]
        with patch.object(live_store.storage, 'clip_records', wraps=live_store.storage.clip_records) as records, \
                patch('reedit.ancestors') as older:
            self.run_pass()
        self.assertEqual([self.exist(i) for i in ids], [[False, False]] * 4)
        self.assertEqual(records.call_count, 1)
        older.assert_not_called()

    def test_locked_clip_is_tried_once_across_loops(self):
        self.store.set_setting('expiry_since', '0')
        c = self.clip(1, age=30 * DAY)
        real, attempts = Path.unlink, []

        def locked(path, *a, **k):
            if path.name == c + '.mp4':
                attempts.append(path)
                raise PermissionError('in use')
            return real(path, *a, **k)
        with patch.object(Path, 'unlink', locked):
            result = self.run_pass(free=NONE_FREE)
        self.assertEqual(len(attempts), 1)
        self.assertEqual(result['pending'], 1)
        self.assertEqual(self.status(c), 'done')

    def test_disk_pressure_deletes_oldest_new_first(self):
        self.store.set_setting('expiry_since', '0')
        with patch.object(live_store, 'CLIP_EXPIRY', True):
            with self.subTest('stops once there is room'):
                a, b, c = self.clip(1, age=3 * HOUR), self.clip(2, age=2 * HOUR), self.clip(3, age=HOUR)
                room = lambda: live_store.DISK_FLOOR if not (self.data / (a + '.mp4')).exists() else 0     # noqa: E731
                self.run_pass(free=room)
                self.assertEqual([self.exist(i) for i in (a, b, c)], [[False, False], [True, True], [True, True]])
                self.assertEqual(self.reasons(a), ['disk', 'disk'])
            with self.subTest('a locked clip is counted once and the rest still go'):
                self.clear_clips()
                oldest = self.clip(11, age=3 * HOUR)
                others = [self.clip(12, age=2 * HOUR), self.clip(13, age=HOUR)]
                real = Path.unlink

                def locked(path, *a, **k):
                    if path.name == oldest + '.mp4':
                        raise PermissionError('in use')
                    return real(path, *a, **k)
                with patch.object(Path, 'unlink', locked):
                    result = self.run_pass(free=NONE_FREE)
                self.assertEqual(result['pending'], 1)
                self.assertEqual(self.status(oldest), 'done')
                self.assertTrue((self.data / (oldest + '.mp4')).exists())
                self.assertEqual([self.status(i) for i in others], ['deleted', 'deleted'])
            with self.subTest('kept clips are never a candidate'):
                self.clear_clips()
                kept = [self.clip(21, review='kept'), self.clip(22, review='kept')]
                result = self.run_pass(free=NONE_FREE)
                self.assertEqual(result, {'clips': 0, 'sessions': 0, 'pending': 0})
                self.assertEqual([self.exist(i) for i in kept], [[True, True]] * 2)

    def clear_clips(self):
        for row in self.store.clips():
            for f in self.files(row['id']):
                f.unlink(missing_ok=True)
            self.store.finish_clip(row['id'], False)

    def test_locked_file_stays_pending_and_is_retried(self):
        c = self.clip(1, review='discarded')
        real = Path.unlink

        def locked(path, *a, **k):
            if path.name == c + '.mp4':
                raise PermissionError('in use')
            return real(path, *a, **k)
        with patch.object(Path, 'unlink', locked):
            first = self.run_pass()
        self.assertEqual(first['pending'], 1)
        self.assertEqual(self.status(c), 'done')
        self.assertTrue((self.data / (c + '.json')).exists())      # the record stays so the clip is still listed
        second = self.run_pass()
        self.assertEqual(second['pending'], 0)
        self.assertEqual(self.status(c), 'deleted')
        self.assertEqual(self.exist(c), [False, False])

    def test_library_deleted_clip_is_closed_as_gone(self):
        c = self.clip(1, write=False)      # the Library already removed its files
        self.run_pass()
        self.assertEqual(self.status(c), 'deleted')
        self.assertEqual(self.reasons(c), ['gone'])
        self.run_pass()
        self.assertEqual(self.reasons(c), ['gone'])


class Sessions(Base):
    def test_auto_session_folder_kept_six_hours_manual_never(self):
        keep = live_store.SESSION_KEEP
        _, young = self.auto_session(1, keep - 60)
        self.run_pass()
        self.assertTrue(young.exists())
        sid, folder = self.auto_session(2, keep)
        self.run_pass()
        self.assertFalse(folder.exists())
        self.assertTrue(young.exists())
        self.assertEqual([(r['clip'], r['path'], r['reason']) for r in self.store.deletions()], [('', folder.name, 'session')])
        self.assertIsNotNone([s for s in self.store.sessions() if s['id'] == sid][0]['removed_at'])
        self.run_pass()
        self.assertEqual(self.reasons(), ['session'])
        _, manual = self.auto_session(3, 2 * DAY, auto=False)
        self.run_pass()
        self.assertTrue(manual.exists())
        # a folder whose recording a clip is still cutting from waits for the next pass; the registry counts re-entrant uses
        _, busy = self.auto_session(4, 7 * HOUR)
        with self.store.using(busy / 'recording.ts'):
            with self.store.using(busy / 'recording.ts'):
                self.assertTrue(self.store.in_use(busy))
            self.assertTrue(self.store.in_use(busy))
            self.run_pass()
            self.assertTrue(busy.exists())
        self.assertFalse(self.store.in_use(busy))
        self.run_pass()
        self.assertFalse(busy.exists())
        # a folder that is already gone is closed once, as gone
        gone, _ = self.auto_session(5, 7 * HOUR, make=False)
        self.run_pass()
        self.run_pass()
        self.assertIsNotNone([s for s in self.store.sessions() if s['id'] == gone][0]['removed_at'])
        self.assertEqual(self.reasons(), ['gone', 'session', 'session'])

    def test_paths_outside_the_data_folder_are_never_removed(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'keep.txt').write_bytes(b'x')
        self.auto_session(1, 8 * HOUR, folder='../outside', make=False)
        self.auto_session(2, 8 * HOUR, folder='live_x', make=False)
        linked = 'live_' + hexid(3)
        try:
            os.symlink(outside, self.data / linked, target_is_directory=True)
        except (OSError, NotImplementedError):
            linked = None
        if linked:
            self.auto_session(3, 8 * HOUR, folder=linked, make=False)
        self.run_pass()
        self.assertTrue((outside / 'keep.txt').exists())
        self.assertEqual([s['removed_at'] for s in self.store.sessions()], [None] * len(self.store.sessions()))
        self.assertEqual(self.store.deletions(), [])


class Hook(Base):
    def test_janitor_calls_the_transcript_prune_hook(self):
        spy = Mock()
        self.run_pass(transcripts_prune=spy)
        spy.assert_called_once_with(NOW)

    def test_janitor_thread_survives_a_failed_pass_and_stops_on_request(self):
        calls, second = [], threading.Event()

        def fake(store, data, transcripts_prune=None, report=None):
            calls.append((store, data, transcripts_prune))
            if len(calls) == 1:
                raise RuntimeError('boom')
            second.set()
        with patch.object(live_store, 'janitor_pass', fake), patch.object(live_store, 'JANITOR_EVERY', 0.01), \
                patch('report.log_error') as log:
            thread = live_store.start_janitor(self.store, self.data)
            try:
                self.assertEqual(thread.name, 'live-janitor')
                self.assertTrue(thread.daemon)
                self.assertTrue(second.wait(10))
            finally:
                thread.halt.set()
                thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(calls[0][:2], (self.store, self.data))
        self.assertIn('boom', log.call_args_list[0].args[1])


class DataFolderLock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)

    def test_a_second_acquisition_on_the_same_folder_is_refused_until_the_first_lets_go(self):
        first = live_store.acquire_lock(self.data)
        self.assertIsNotNone(first)
        self.assertIsNone(live_store.acquire_lock(self.data))
        live_store.release_lock(first)
        again = live_store.acquire_lock(self.data)
        self.assertIsNotNone(again)
        live_store.release_lock(again)

    def test_another_folder_is_not_blocked(self):
        other = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(other.cleanup)
        first, second = live_store.acquire_lock(self.data), live_store.acquire_lock(other.name)
        self.addCleanup(live_store.release_lock, first)
        self.addCleanup(live_store.release_lock, second)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)

    def test_the_windows_branch_locks_one_byte_without_waiting(self):
        fake = Mock(LK_NBLCK=2)
        with patch.dict(sys.modules, {'msvcrt': fake}):
            handle = live_store.acquire_lock(self.data)
            self.addCleanup(live_store.release_lock, handle)
            self.assertIsNotNone(handle)
            self.assertEqual(fake.locking.call_args.args[1:], (2, 1))
            fake.locking.side_effect = OSError(13, 'locked')
            self.assertIsNone(live_store.acquire_lock(self.data))


class StartUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.base.cleanup()

    def test_start_up_starts_the_janitor(self):
        A = self.A
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name).resolve()
        reconcile, start = Mock(), Mock()
        patches = (patch.object(A, 'DATA', data), patch.object(A, 'STORE', None), patch.object(A, 'STORE_TRIED', False),
                   patch('report.log_error'), patch('live_store.reconcile', reconcile), patch('live_store.start_janitor', start))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with TestClient(A.app):
            store = A.STORE
        try:
            self.assertIsNotNone(store)
            reconcile.assert_called_once()
            self.assertEqual(reconcile.call_args.args[:2], (store, data))
            start.assert_called_once()
            self.assertEqual(start.call_args.args, (store, data))
            self.assertTrue(callable(start.call_args.kwargs['transcripts_prune']))
        finally:
            store.close()


    def test_a_copy_that_does_not_hold_the_data_folder_settles_nothing_and_starts_no_janitor(self):
        A = self.A
        data, start, log = self.start_up(Mock())
        reconcile = live_store.reconcile
        held = live_store.acquire_lock(data)       # the first copy of the app holds the lock
        try:
            with TestClient(A.app):
                self.assertIsNone(A.STORE)
            reconcile.assert_not_called()
            start.assert_not_called()
            self.assertEqual(log.call_count, 1)
            self.assertNotIn(str(data), log.call_args.args[1])
        finally:
            live_store.release_lock(held)
        taken = []
        real = live_store.acquire_lock
        with patch.object(live_store, 'acquire_lock', lambda d: taken.append(real(d)) or taken[-1]):
            with TestClient(A.app):
                store = A.STORE
                self.assertIsNone(real(data), 'the running copy holds the lock')
        self.assertTrue(taken[0].closed)      # kept alive by the list, so only an explicit release closes it
        try:
            reconcile.assert_called_once()
            start.assert_called_once()
        finally:
            store.close()
        live_store.release_lock(live_store.acquire_lock(data))      # the lock is released when the app shuts down

    def start_up(self, reconcile=None):
        """Enter the app with the janitor start spied on; returns (store, janitor spy, error log)."""
        A = self.A
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name).resolve()
        start = Mock()
        patches = [patch.object(A, 'DATA', data), patch.object(A, 'STORE', None), patch.object(A, 'STORE_TRIED', False), patch('live_store.start_janitor', start)]
        if reconcile:
            patches.append(patch('live_store.reconcile', reconcile))
        log_patch = patch('report.log_error')
        mocks = [p.start() for p in patches + [log_patch]]
        for p in patches + [log_patch]:
            self.addCleanup(p.stop)
        return data, start, mocks[-1]

    def test_a_failing_reconcile_still_starts_the_janitor(self):
        A = self.A
        data, start, log = self.start_up(Mock(side_effect=RuntimeError('boom')))
        with TestClient(A.app):
            store = A.STORE
        try:
            start.assert_called_once()
            self.assertIn('boom', log.call_args_list[0].args[1])
        finally:
            store.close()

    def test_the_transcript_prune_survives_a_deletion_log_that_fails(self):
        A = self.A
        data, start, log = self.start_up()
        with TestClient(A.app):
            store = A.STORE
        try:
            old = data / 'transcripts_live' / '2020-01-01.jsonl'
            old.parent.mkdir()
            old.write_text('{}\n')
            os.utime(old, (1, 1))
            with patch.object(store, 'log_deletion', side_effect=ValueError('outside the data folder')):
                self.assertEqual(start.call_args.kwargs['transcripts_prune'](time.time()), 1)
            self.assertFalse(old.exists())
            self.assertTrue([c for c in log.call_args_list if 'transcript deletion' in c.args[1]])
        finally:
            store.close()


if __name__ == '__main__':
    unittest.main()

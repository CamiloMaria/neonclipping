"""The live clip store: a clip's state, its place in the recording, review transitions and the deletion log."""
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import live_store

CLIP = 'a' * 32
REC = 'live_' + 'b' * 32 + '/recording.ts'


class LiveStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.store = live_store.open_store(self.data)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def reserve(self, clip_id=CLIP):
        self.store.reserve_clip(clip_id, 's1', 'creator', REC, 12.5, 47.25, 'clip.mp4', now=1000.0)

    def test_reserve_then_finish_round_trips_the_recording_interval(self):
        self.reserve()
        row = self.store.clip(CLIP)
        self.assertEqual((row['status'], row['recording'], row['rec_start'], row['rec_end']), ('rendering', REC, 12.5, 47.25))
        self.store.update_clip_end(CLIP, 50.0)
        self.store.finish_clip(CLIP, True)
        row = self.store.clip(CLIP)
        self.assertEqual((row['status'], row['rec_end'], row['review']), ('done', 50.0, 'new'))
        self.assertEqual([r['id'] for r in self.store.clips('done')], [CLIP])
        self.assertEqual(self.store.clips('failed'), [])

    def test_review_transitions(self):
        self.reserve()
        s = self.store
        row = s.set_review(CLIP, 'discarded', now=200)
        self.assertEqual((row['review'], row['discarded_at']), ('discarded', 200))
        row = s.set_review(CLIP, 'new', now=200 + 599)
        self.assertEqual((row['review'], row['discarded_at']), ('new', None))
        s.set_review(CLIP, 'discarded', now=1000)
        with self.assertRaises(ValueError):
            s.set_review(CLIP, 'new', now=1000 + 600)
        with self.assertRaises(ValueError):
            s.set_review(CLIP, 'new', now=1000 + 601)
        s.set_review(CLIP, 'new', now=1000 + 599)
        s.set_review(CLIP, 'kept', now=2000)
        with self.assertRaises(ValueError):
            s.set_review(CLIP, 'discarded', now=2000)
        with self.assertRaises(ValueError):
            s.set_review(CLIP, 'bogus')

    def test_kept_clip_cannot_go_back_to_new(self):
        self.reserve()
        s = self.store
        s.set_review(CLIP, 'kept', now=100)
        with self.assertRaises(ValueError):
            s.set_review(CLIP, 'new', now=101)
        row = s.clip(CLIP)
        self.assertEqual((row['review'], row['reviewed_at']), ('kept', 100))

    def test_change_review_reports_the_state_it_replaced(self):
        self.reserve()
        s = self.store
        self.assertEqual(s.change_review(CLIP, 'kept', now=100)[0], 'new')
        was, row = s.change_review(CLIP, 'kept', now=200)
        self.assertEqual((was, row['reviewed_at']), ('kept', 100))

    def test_double_tap_is_idempotent(self):
        self.reserve()
        first = self.store.set_review(CLIP, 'kept', now=100)
        self.assertEqual(self.store.set_review(CLIP, 'kept', now=200), first)

    def test_supersede_only_while_new(self):
        self.reserve()
        self.reserve('c' * 32)
        s = self.store
        self.assertTrue(s.mark_superseded(CLIP))
        self.assertEqual(s.clip(CLIP)['superseded'], 1)
        s.set_review('c' * 32, 'kept')
        self.assertFalse(s.mark_superseded('c' * 32))
        self.assertEqual(s.clip('c' * 32)['superseded'], 0)
        row = s.set_review(CLIP, 'kept')
        self.assertEqual((row['review'], row['superseded']), ('kept', 0))

    def test_keep_during_supersede_waits_for_the_lock(self):
        self.reserve()
        store = self.store
        real = live_store.Store._read_review
        read_done, go, b_started, b_done = (threading.Event() for _ in range(4))
        superseder = []

        class YieldingLock:
            """Whenever the superseding thread lets go of the lock, a waiting keep runs to the end before it goes on."""

            def __init__(self, lock):
                self.lock = lock

            def __enter__(self):
                self.lock.acquire()

            def __exit__(self, *exc):
                self.lock.release()
                if superseder and threading.current_thread() is superseder[0] and b_started.is_set():
                    b_done.wait(1)

        store._lock = YieldingLock(store._lock)

        def paused(s, clip_id):
            value = real(s, clip_id)
            read_done.set()
            go.wait(5)
            return value

        def keep():
            b_started.set()
            store.set_review(CLIP, 'kept')
            b_done.set()

        self.addCleanup(go.set)
        with patch.object(live_store.Store, '_read_review', paused):
            a = threading.Thread(target=store.mark_superseded, args=(CLIP,), daemon=True)
            superseder.append(a)
            a.start()
            self.assertTrue(read_done.wait(5))
            b = threading.Thread(target=keep, daemon=True)
            b.start()
            self.assertFalse(b_done.wait(0.3))
            go.set()
            a.join(5)
            b.join(5)
        row = store.clip(CLIP)
        self.assertEqual((row['review'], row['superseded']), ('kept', 0))

    def test_store_survives_reopen(self):
        self.reserve()
        self.store.session_started('s1', 'live_' + 'b' * 32, 1, now=5.0)
        self.store.set_setting('speed_test', 'on')
        self.store.log_deletion(CLIP, self.data / 'x.mp4', 'deleted', now=9.0)
        self.store.close()
        self.store = live_store.open_store(self.data)
        self.assertEqual(self.store.clip(CLIP)['recording'], REC)
        self.assertEqual(self.store.sessions()[0]['id'], 's1')
        self.assertEqual(self.store.get_setting('speed_test'), 'on')
        self.assertIsNone(self.store.get_setting('missing'))
        self.assertEqual(len(self.store.deletions()), 1)
        self.assertEqual(self.store._db.execute('PRAGMA user_version').fetchone()[0], 2)

    def test_deletion_paths_are_stored_relative(self):
        self.store.log_deletion('a' * 32, self.data / 'sub' / 'x.mp4', 'deleted')
        self.assertEqual(self.store.deletions()[0]['path'], 'sub/x.mp4')

    def test_deletion_outside_the_data_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as other:
            for path in (Path(other) / 'y.mp4', self.data / '..' / 'y.mp4', '../y.mp4'):
                with self.assertRaises(ValueError):
                    self.store.log_deletion(CLIP, path, 'deleted')
        self.assertEqual(self.store.deletions(), [])
        self.store.log_deletion(CLIP, self.data / '..' / self.data.name / 'z.mp4', 'deleted')
        self.assertEqual(self.store.deletions()[0]['path'], 'z.mp4')

    def test_reserve_records_the_origin_and_rejects_unknown_ones(self):
        self.store.reserve_clip(CLIP, 's1', 'creator', REC, 1.0, 2.0, 'clip.mp4', origin='whole')
        self.assertEqual(self.store.clip(CLIP)['origin'], 'whole')
        with self.assertRaises(ValueError):
            self.store.reserve_clip('c' * 32, 's1', 'creator', REC, 1.0, 2.0, 'clip.mp4', origin='bogus')
        self.assertIsNone(self.store.clip('c' * 32))

    def test_clip_text_keeps_a_fixed_category_set(self):
        self.reserve()
        self.store.set_clip_text(CLIP, category='pelea')
        self.assertEqual(self.store.clip(CLIP)['category'], 'otro')
        self.store.set_clip_text(CLIP, category='morbo')
        self.assertEqual(self.store.clip(CLIP)['category'], 'morbo')
        self.store.set_clip_text(CLIP, key_line='x' * 300, provisional=True, judge_error='e' * 120)
        row = self.store.clip(CLIP)
        self.assertEqual((row['category'], len(row['key_line']), row['provisional'], len(row['judge_error'])), ('morbo', 200, 1, 80))

    def test_usage_counts_calls_attempts_and_unknown_tokens(self):
        day = '2026-12-04'
        self.store.add_usage(day, 2, 100, 20)
        self.store.add_usage(day, 1)
        self.store.add_usage(day, 3, limited=True)
        self.store.add_usage(day, 1)
        row = self.store.usage(day)
        self.assertEqual((row['calls'], row['attempts'], row['tokens_in'], row['tokens_out'], row['unknown'], row['limited']),
                         (4, 7, 100, 20, 3, 1))
        self.assertEqual(self.store.usage('2026-12-05'),
                         dict(day='2026-12-05', calls=0, attempts=0, tokens_in=0, tokens_out=0, unknown=0, limited=0))


class ReviewedAt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        # a version 2 file as it was before the review time existed
        old = live_store.SCHEMA.replace(', reviewed_at REAL', '')
        self.assertNotEqual(old, live_store.SCHEMA)
        db = sqlite3.connect(self.data / 'live.db')
        db.executescript(old)
        db.execute("INSERT INTO clips(id, session, creator, created_at, status, review) VALUES(?, 's1', 'creator', 1.0, 'done', 'kept')", (CLIP,))
        db.execute("INSERT INTO settings(key, value) VALUES('speed_test', 'on')")
        db.execute('PRAGMA user_version=2')
        db.commit()
        db.close()

    def columns(self):
        db = sqlite3.connect(self.data / 'live.db')
        try:
            return [r[1] for r in db.execute('PRAGMA table_info(clips)')], db.execute('PRAGMA user_version').fetchone()[0]
        finally:
            db.close()

    def test_open_adds_reviewed_at_once(self):
        self.assertNotIn('reviewed_at', self.columns()[0])
        live_store.open_store(self.data).close()
        columns, version = self.columns()
        self.assertEqual((columns.count('reviewed_at'), version), (1, 2))
        live_store.open_store(self.data).close()
        columns, version = self.columns()
        self.assertEqual((columns.count('reviewed_at'), version), (1, 2))

    def test_concurrent_open_tolerates_duplicate_column(self):
        first = live_store.open_store(self.data)
        self.addCleanup(first.close)
        with patch.object(live_store.Store, '_columns', lambda s: {'id'}):     # both openers saw the column missing
            second = live_store.open_store(self.data)
        self.addCleanup(second.close)
        self.assertEqual(self.columns()[0].count('reviewed_at'), 1)
        self.assertEqual(second.clip(CLIP)['id'], CLIP)

    def test_a_different_alter_error_is_not_swallowed(self):
        db = sqlite3.connect(self.data / 'live.db')
        db.execute('DROP TABLE clips')
        db.commit()
        db.close()
        with patch.object(live_store.Store, '_columns', lambda s: {'id'}):
            with self.assertRaises(sqlite3.OperationalError):      # the add fails for a reason other than a duplicate
                live_store.open_store(self.data)

    def test_old_version_rows_survive_column_add(self):
        store = live_store.open_store(self.data)
        self.addCleanup(store.close)
        row = store.clip(CLIP)
        self.assertEqual((row['review'], row['created_at'], row['reviewed_at']), ('kept', 1.0, None))
        self.assertEqual(store.get_setting('speed_test'), 'on')

    def test_set_review_stamps_reviewed_at(self):
        store = live_store.open_store(self.data)
        self.addCleanup(store.close)
        with store._lock, store._db:      # the old row starts kept, and a kept clip cannot be moved by review
            store._db.execute("UPDATE clips SET review='new' WHERE id=?", (CLIP,))
        self.assertEqual(store.set_review(CLIP, 'new', now=50)['reviewed_at'], None)
        self.assertEqual(store.set_review(CLIP, 'discarded', now=200)['reviewed_at'], 200)
        self.assertEqual(store.set_review(CLIP, 'new', now=300)['reviewed_at'], None)
        self.assertEqual(store.set_review(CLIP, 'kept', now=400)['reviewed_at'], 400)

    def test_fresh_file_has_the_column_and_expiry_since_is_written_once(self):
        with tempfile.TemporaryDirectory() as other:
            store = live_store.open_store(other)
            try:
                self.assertIn('reviewed_at', store._columns())
                self.assertEqual(store.expiry_since(now=10.0), 10.0)
                self.assertEqual(store.expiry_since(now=99.0), 10.0)
                store.set_setting('expiry_since', 'garbage')
                self.assertEqual(store.expiry_since(now=20.0), 20.0)
                self.assertEqual(store.expiry_since(now=30.0), 20.0)
            finally:
                store.close()
        self.assertEqual(live_store.expires_at({'created_at': 5.0}, 10.0), 10.0 + live_store.CLIP_DAYS * 86400)
        self.assertEqual(live_store.expires_at({'created_at': 15.0}, 10.0), 15.0 + live_store.CLIP_DAYS * 86400)


# the schema exactly as version 1 wrote it
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS clips(id TEXT PRIMARY KEY, session TEXT, creator TEXT, created_at REAL, status TEXT,
  review TEXT DEFAULT 'new', discarded_at REAL, category TEXT, superseded INTEGER DEFAULT 0,
  recording TEXT, rec_start REAL, rec_end REAL, cut TEXT);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, folder TEXT, auto INTEGER, started_at REAL, ended_at REAL, removed_at REAL);
CREATE TABLE IF NOT EXISTS deletions(at REAL, clip TEXT, path TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        db = sqlite3.connect(self.data / 'live.db')
        db.executescript(SCHEMA_V1)
        db.execute("INSERT INTO clips(id, session, creator, created_at, status) VALUES(?, 's1', 'creator', 1.0, 'done')", (CLIP,))
        db.execute('PRAGMA user_version=1')
        db.commit()
        db.close()

    def columns(self, name):
        db = sqlite3.connect(self.data / name)
        try:
            return ({r[1] for r in db.execute('PRAGMA table_info(clips)')}, db.execute('PRAGMA user_version').fetchone()[0])
        finally:
            db.close()

    def test_version_one_database_is_upgraded_in_place(self):
        (self.data / 'live.db.v1.part').write_bytes(bytes(range(256)) * 16)    # a leftover from an interrupted copy
        seen = []
        real = live_store.sqlite3.connect
        def connect(*a, **k):
            seen.append(real(*a, **k))
            return seen[-1]
        with patch.object(live_store.sqlite3, 'connect', connect):
            store = live_store.open_store(self.data)
        for helper in seen[1:]:     # the first is the store's own; every connection the upgrade added is closed again
            with self.assertRaises(sqlite3.ProgrammingError):
                helper.execute('SELECT 1')
        self.assertGreater(len(seen), 1)
        self.addCleanup(store.close)
        row = store.clip(CLIP)
        self.assertIsNone(row['origin'])
        self.assertEqual(row['provisional'], 0)
        self.assertEqual(store._db.execute('PRAGMA user_version').fetchone()[0], 2)
        self.assertEqual(store.usage('2026-12-04')['calls'], 0)
        columns, version = self.columns('live.db.v1')
        self.assertEqual(version, 1)
        self.assertNotIn('origin', columns)
        db = sqlite3.connect(self.data / 'live.db.v1')
        self.addCleanup(db.close)
        self.assertEqual(db.execute('SELECT id FROM clips').fetchall(), [(CLIP,)])

    def test_a_second_opener_cannot_replace_the_backup_with_an_upgraded_copy(self):
        real, state = live_store.sqlite3.connect, {'depth': 0, 'n': 0}
        def connect(*a, **k):
            state['n'] += 1
            db = real(*a, **k)
            if state['n'] == 2 and not state['depth']:      # the copy's connection of the first opener: another opener runs through now
                state['depth'] = 1
                live_store.open_store(self.data).close()
            return db
        with patch.object(live_store.sqlite3, 'connect', connect):
            store = live_store.open_store(self.data)
        self.addCleanup(store.close)
        self.assertEqual(store._db.execute('PRAGMA user_version').fetchone()[0], 2)
        self.assertEqual(store.clip(CLIP)['id'], CLIP)
        columns, version = self.columns('live.db.v1')
        self.assertEqual(version, 1)
        self.assertNotIn('origin', columns)
        self.assertEqual(sorted(p.name for p in self.data.glob('live.db.v1*')), ['live.db.v1'])

    def test_an_upgrade_finished_by_another_opener_meanwhile_is_not_repeated(self):
        real, state = live_store.os.replace, {'done': False}
        def replace(*a, **k):
            real(*a, **k)
            if not state['done']:       # the backup is in place; another opener upgrades before this one begins its transaction
                state['done'] = True
                live_store.open_store(self.data).close()
        with patch.object(live_store.os, 'replace', replace):
            store = live_store.open_store(self.data)
        self.addCleanup(store.close)
        self.assertEqual(store._db.execute('PRAGMA user_version').fetchone()[0], 2)

    def test_a_version_two_file_set_back_to_version_one_upgrades_again(self):
        live_store.open_store(self.data).close()
        db = sqlite3.connect(self.data / 'live.db')
        db.execute('PRAGMA user_version=1')
        db.close()
        store = live_store.open_store(self.data)
        self.addCleanup(store.close)
        self.assertEqual(store._db.execute('PRAGMA user_version').fetchone()[0], 2)
        self.assertEqual(store.clip(CLIP)['id'], CLIP)

    def test_failed_upgrade_leaves_version_one_intact(self):
        broken = live_store.UPGRADE_1_2[:2] + ('ALTER TABLE no_such_table ADD COLUMN x TEXT',) + live_store.UPGRADE_1_2[3:]
        with patch.object(live_store, 'UPGRADE_1_2', broken):
            with self.assertRaises(sqlite3.Error):
                live_store.open_store(self.data)
        columns, version = self.columns('live.db')
        self.assertEqual(version, 1)
        self.assertTrue(columns.isdisjoint({'origin', 'key_line', 'provisional', 'judge_error'}))
        store = live_store.open_store(self.data)
        self.addCleanup(store.close)
        self.assertEqual(store._db.execute('PRAGMA user_version').fetchone()[0], 2)
        self.assertEqual(store.clip(CLIP)['id'], CLIP)


class OpenFailure(unittest.TestCase):
    """A live.db that cannot be used must not stay open: on Windows an open handle keeps the file from being deleted or replaced."""

    def opened(self, data):
        seen = []
        real = live_store.sqlite3.connect
        target = (Path(data) / 'live.db').resolve()
        def connect(*a, **k):
            db = real(*a, **k)
            name = a[0] if a else k.get('database')
            # Other threads of the process also use sqlite3.connect: count only this test's file.
            if isinstance(name, (str, bytes, os.PathLike)) and Path(os.fsdecode(name)).resolve() == target:
                seen.append(db)
            return db
        with patch.object(live_store.sqlite3, 'connect', connect):
            with self.assertRaises(Exception):
                live_store.open_store(data)
        self.assertEqual(len(seen), 1)
        return seen[0]

    def assert_closed(self, db):
        with self.assertRaises(live_store.sqlite3.ProgrammingError):
            db.execute('SELECT 1')

    def test_a_garbage_file_is_closed_after_the_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'live.db').write_bytes(bytes(range(256)) * 16)
            self.assert_closed(self.opened(folder))

    def test_a_database_from_another_version_is_closed_after_the_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            db = live_store.sqlite3.connect(Path(folder) / 'live.db')
            db.execute('PRAGMA user_version=%d' % (live_store.VERSION + 1))
            db.close()
            self.assert_closed(self.opened(folder))


if __name__ == '__main__':
    unittest.main()

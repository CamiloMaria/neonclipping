"""The live clip store: one small SQLite file in the data folder with each live clip's state, its place in the recording,
the live sessions and a log of deletions. Standard library, storage and the error log only; every call is serialised on one lock."""
import contextlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import storage

VERSION = 2
UNDO_WINDOW = 600   # seconds a discarded clip can still be brought back
REVIEWS = ('new', 'kept', 'discarded')
DISCARD_GRACE = 600         # seconds a discarded clip is kept before the janitor deletes it
SESSION_KEEP = 6 * 3600     # seconds a watcher session's recording is kept after the session ends
CLIP_DAYS = 3
DISK_FLOOR = 8 * 1024**3
JANITOR_EVERY = 600
CLIP_EXPIRY = True
EXPIRY_SINCE = 'expiry_since'     # setting: when expiry first ran; older clips are counted from then
SESSION_FOLDER = re.compile(r'live_[0-9a-f]{32}')
ORIGINS = ('manual', 'timer', 'spike', 'keyword', 'whole', 'fallback')
CATEGORIES = ('gracioso', 'interesante', 'morbo', 'acción', 'otro')
KEY_LINE_MAX = 200
JUDGE_ERROR_MAX = 80

SCHEMA = """
CREATE TABLE IF NOT EXISTS clips(id TEXT PRIMARY KEY, session TEXT, creator TEXT, created_at REAL, status TEXT,
  review TEXT DEFAULT 'new', discarded_at REAL, category TEXT, superseded INTEGER DEFAULT 0,
  recording TEXT, rec_start REAL, rec_end REAL, cut TEXT,
  origin TEXT, key_line TEXT, provisional INTEGER DEFAULT 0, judge_error TEXT, reviewed_at REAL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, folder TEXT, auto INTEGER, started_at REAL, ended_at REAL, removed_at REAL);
CREATE TABLE IF NOT EXISTS deletions(at REAL, clip TEXT, path TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS ai_usage(day TEXT PRIMARY KEY, calls INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0,
  tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, unknown INTEGER DEFAULT 0, limited INTEGER DEFAULT 0);
"""

UPGRADE_1_2 = (
    'ALTER TABLE clips ADD COLUMN origin TEXT',
    'ALTER TABLE clips ADD COLUMN key_line TEXT',
    'ALTER TABLE clips ADD COLUMN provisional INTEGER DEFAULT 0',
    'ALTER TABLE clips ADD COLUMN judge_error TEXT',
    """CREATE TABLE IF NOT EXISTS ai_usage(day TEXT PRIMARY KEY, calls INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0,
  tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, unknown INTEGER DEFAULT 0, limited INTEGER DEFAULT 0)""",
)
ADD_COLUMN = re.compile(r'ALTER TABLE clips ADD COLUMN (\w+)')


def open_store(data):
    return Store(Path(data) / 'live.db')


def acquire_lock(data):
    """Take the exclusive OS lock on live.lock in the data folder for as long as the returned file stays open. None means
    another process holds it: only the copy that holds it may settle clips or run the janitor."""
    handle = open(Path(data) / 'live.lock', 'a+b')
    try:
        try:
            import msvcrt
        except ImportError:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def release_lock(handle):
    if handle:
        handle.close()      # closing the file drops the lock on both platforms


class Store:
    def __init__(self, path):
        self.root = Path(path).parent   # the data folder: deletion paths are stored relative to it
        self._lock = threading.RLock()      # re-entrant so one clip's check and delete can hold it while the store's own methods run
        self._in_use = {}
        self._db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        try:
            self._db.row_factory = sqlite3.Row
            self._db.execute('PRAGMA journal_mode=WAL')
            with self._lock:
                version = self._db.execute('PRAGMA user_version').fetchone()[0]
                if version == 0:
                    with self._db:
                        self._db.executescript(SCHEMA)
                        self._db.execute(f'PRAGMA user_version={VERSION}')
                elif version == 1:
                    self._upgrade(path)
                elif version != VERSION:
                    raise RuntimeError('live.db was written by a different version')
                self._add_reviewed_at()
        except BaseException:
            self._db.close()    # on Windows a handle left open keeps live.db from being deleted or replaced
            raise

    def _columns(self):
        return {r[1] for r in self._db.execute('PRAGMA table_info(clips)')}

    def _add_reviewed_at(self):
        """The review time is an additive column, so the version stays 2 and the old code ignores it. A second opener that
        loses the race gets a duplicate-column error, which means the work is done."""
        have = self._columns()
        if not have or 'reviewed_at' in have:      # no clips table at all: nothing to add to, the first query reports it
            return
        self._db.execute('BEGIN IMMEDIATE')
        try:
            if 'reviewed_at' not in self._columns():
                try:
                    self._db.execute('ALTER TABLE clips ADD COLUMN reviewed_at REAL')
                except sqlite3.OperationalError as e:
                    if 'duplicate column' not in str(e).lower():
                        raise
            self._db.execute('COMMIT')
        except BaseException:
            self._db.rollback()
            raise

    def _upgrade(self, path):
        """Version 1 to 2 in one transaction (the driver opens none before DDL, so the BEGIN is explicit). The version-1 file
        is copied to live.db.v1 first, once, through a temporary name so a half-written copy is never mistaken for a backup."""
        keep = Path(str(path) + '.v1')
        if not keep.exists():
            # a name of its own per opener, and only a copy that still reads version 1 is kept: a second opener that copies
            # after the first one upgraded must not replace the version-1 backup with a version-2 file
            fd, part = tempfile.mkstemp(prefix=keep.name + '.', suffix='.part', dir=keep.parent)
            os.close(fd)
            try:
                copy = sqlite3.connect(part)
                try:
                    self._db.backup(copy)
                    old = copy.execute('PRAGMA user_version').fetchone()[0] == 1
                finally:
                    copy.close()
                if old and not keep.exists():
                    os.replace(part, keep)
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(part)
        self._db.execute('BEGIN IMMEDIATE')
        try:
            version = self._db.execute('PRAGMA user_version').fetchone()[0]     # another process may have upgraded meanwhile
            if version == 1:
                # a rollback to version 1 keeps the columns, so each one is added only when it is missing
                have = {r[1] for r in self._db.execute('PRAGMA table_info(clips)')}
                for statement in UPGRADE_1_2:
                    added = ADD_COLUMN.match(statement)
                    if not (added and added[1] in have):
                        self._db.execute(statement)
                self._db.execute(f'PRAGMA user_version={VERSION}')
            elif version != VERSION:
                raise RuntimeError('live.db was written by a different version')
            self._db.execute('COMMIT')
        except BaseException:
            self._db.rollback()
            raise

    def exclusive(self):
        """The store's lock, for a caller that must keep reviews from changing across several steps."""
        return self._lock

    def close(self):
        with self._lock:
            self._db.close()

    def _one(self, sql, args=()):
        row = self._db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql, args=()):
        return [dict(r) for r in self._db.execute(sql, args)]

    def reserve_clip(self, clip_id, session, creator, recording, rec_start, rec_end, cut, now=None, origin=None):
        if origin is not None and origin not in ORIGINS:
            raise ValueError(f'unknown clip origin: {origin!r}')
        with self._lock, self._db:
            self._db.execute('INSERT INTO clips(id, session, creator, created_at, status, recording, rec_start, rec_end, cut, origin) '
                             "VALUES(?,?,?,?,'rendering',?,?,?,?,?)",
                             (clip_id, session, creator, time.time() if now is None else now, recording, rec_start, rec_end, cut, origin))

    def set_clip_text(self, clip_id, category=None, key_line=None, provisional=None, judge_error=None):
        """Update only the given fields; a category outside the fixed set becomes 'otro'."""
        fields = {}
        if category is not None:
            fields['category'] = category if category in CATEGORIES else 'otro'
        if key_line is not None:
            fields['key_line'] = key_line[:KEY_LINE_MAX]
        if provisional is not None:
            fields['provisional'] = int(bool(provisional))
        if judge_error is not None:
            fields['judge_error'] = judge_error[:JUDGE_ERROR_MAX]
        if not fields:
            return
        with self._lock, self._db:
            self._db.execute('UPDATE clips SET ' + ', '.join(k + '=?' for k in fields) + ' WHERE id=?', (*fields.values(), clip_id))

    def add_usage(self, day, attempts, tokens_in=None, tokens_out=None, limited=False):
        """Count one logical AI call and its attempts on a day; tokens that are not both integers count as unknown."""
        known = isinstance(tokens_in, int) and isinstance(tokens_out, int)
        with self._lock, self._db:
            self._db.execute('INSERT OR IGNORE INTO ai_usage(day) VALUES(?)', (day,))
            self._db.execute('UPDATE ai_usage SET calls=calls+1, attempts=attempts+?, tokens_in=tokens_in+?, tokens_out=tokens_out+?, '
                             'unknown=unknown+?, limited=MAX(limited, ?) WHERE day=?',
                             (attempts, tokens_in if known else 0, tokens_out if known else 0, 0 if known else 1,
                              1 if limited else 0, day))

    def usage(self, day):
        with self._lock:
            return self._one('SELECT * FROM ai_usage WHERE day=?', (day,)) or dict(
                day=day, calls=0, attempts=0, tokens_in=0, tokens_out=0, unknown=0, limited=0)

    def update_clip_end(self, clip_id, rec_end):
        with self._lock, self._db:
            self._db.execute('UPDATE clips SET rec_end=? WHERE id=?', (rec_end, clip_id))

    def finish_clip(self, clip_id, ok):
        with self._lock, self._db:
            self._db.execute('UPDATE clips SET status=? WHERE id=?', ('done' if ok else 'failed', clip_id))

    def mark_deleted(self, clip_id):
        with self._lock, self._db:
            self._db.execute("UPDATE clips SET status='deleted' WHERE id=?", (clip_id,))

    @contextlib.contextmanager
    def using(self, path):
        """Marks a file as being read (a clip cut from a recording) so the janitor leaves its folder alone; re-entrant."""
        key = Path(path).resolve()
        with self._lock:
            self._in_use[key] = self._in_use.get(key, 0) + 1
        try:
            yield
        finally:
            with self._lock:
                self._in_use[key] -= 1
                if not self._in_use[key]:
                    del self._in_use[key]

    def in_use(self, path):
        """True when the path, or a file inside it, is registered by using()."""
        key = Path(path).resolve()
        with self._lock:
            return any(p == key or key in p.parents for p in self._in_use)

    def clip(self, clip_id):
        with self._lock:
            return self._one('SELECT * FROM clips WHERE id=?', (clip_id,))

    def clips(self, status=None):
        with self._lock:
            if status is None:
                return self._all('SELECT * FROM clips ORDER BY created_at, rowid')
            return self._all('SELECT * FROM clips WHERE status=? ORDER BY created_at, rowid', (status,))

    def set_review(self, clip_id, review, now=None):
        return self.change_review(clip_id, review, now)[1]

    def change_review(self, clip_id, review, now=None):
        """Move a clip to a review state; returns (the state it had, the row now), decided under one lock.
        A kept clip stays kept: the inbox has no way back, and an un-kept old clip would expire at once."""
        if review not in REVIEWS:
            raise ValueError(f'unknown review state: {review!r}')
        now = time.time() if now is None else now
        with self._lock, self._db:
            row = self._one('SELECT * FROM clips WHERE id=?', (clip_id,))
            if row is None:
                raise ValueError('unknown clip')
            was = row['review']
            if was == review:
                return was, row
            if row['status'] == 'deleted':
                raise ValueError('the clip was deleted')
            if was == 'new':
                sql = ('UPDATE clips SET review=?, superseded=0, reviewed_at=? WHERE id=?' if review == 'kept'
                       else 'UPDATE clips SET review=?, reviewed_at=?, discarded_at=? WHERE id=?')
            elif was == 'discarded' and review == 'new' and now - row['discarded_at'] < UNDO_WINDOW:
                sql = 'UPDATE clips SET review=?, reviewed_at=NULL, discarded_at=NULL WHERE id=?'
            else:
                raise ValueError(f'a {was} clip cannot become {review}')
            args = {'kept': (review, now, clip_id), 'discarded': (review, now, now, clip_id)}.get(review, (review, clip_id))
            self._db.execute(sql, args)
            return was, self._one('SELECT * FROM clips WHERE id=?', (clip_id,))

    def _read_review(self, clip_id):
        # the caller holds the lock; a separate method only so a test can pause between the read and the write
        row = self._db.execute('SELECT review FROM clips WHERE id=?', (clip_id,)).fetchone()
        return row[0] if row else None

    def mark_superseded(self, clip_id):
        with self._lock, self._db:
            if self._read_review(clip_id) != 'new':
                return False
            self._db.execute('UPDATE clips SET superseded=1 WHERE id=?', (clip_id,))
            return True

    def session_started(self, sid, folder, auto, now=None):
        with self._lock, self._db:
            self._db.execute('INSERT OR REPLACE INTO sessions(id, folder, auto, started_at) VALUES(?,?,?,?)',
                             (sid, folder, int(bool(auto)), time.time() if now is None else now))

    def session_ended(self, sid, now=None):
        with self._lock, self._db:
            self._db.execute('UPDATE sessions SET ended_at=? WHERE id=?', (time.time() if now is None else now, sid))

    def session_removed(self, sid, now=None):
        with self._lock, self._db:
            self._db.execute('UPDATE sessions SET removed_at=? WHERE id=?', (time.time() if now is None else now, sid))

    def sessions(self):
        with self._lock:
            return self._all('SELECT * FROM sessions ORDER BY started_at, rowid')

    def log_deletion(self, clip_id, path, reason, now=None):
        try:
            rel = (self.root / path).resolve().relative_to(self.root.resolve())
        except ValueError:
            raise ValueError(f'{path} is not inside the data folder') from None
        with self._lock, self._db:
            self._db.execute('INSERT INTO deletions(at, clip, path, reason) VALUES(?,?,?,?)',
                             (time.time() if now is None else now, clip_id, rel.as_posix(), reason))

    def deletions(self, limit=100):
        with self._lock:
            return self._all('SELECT * FROM deletions ORDER BY at DESC, rowid DESC LIMIT ?', (limit,))

    def get_setting(self, key, default=None):
        with self._lock:
            row = self._db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            return row[0] if row else default

    def set_setting(self, key, value):
        with self._lock, self._db:
            self._db.execute('INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)', (key, value))

    def expiry_since(self, now=None):
        """When expiry first ran, written once with `now`; an unreadable stored value is replaced the same way."""
        now = time.time() if now is None else now
        with self._lock, self._db:
            self._db.execute('INSERT OR IGNORE INTO settings(key, value) VALUES(?,?)', (EXPIRY_SINCE, repr(float(now))))
            try:
                return float(self._db.execute('SELECT value FROM settings WHERE key=?', (EXPIRY_SINCE,)).fetchone()[0])
            except ValueError:
                self._db.execute('UPDATE settings SET value=? WHERE key=?', (repr(float(now)), EXPIRY_SINCE))
                return float(now)


def expires_at(row, since):
    """When an unreviewed clip expires: its age counts from the later of its creation and the day expiry began."""
    return max(row['created_at'], since) + CLIP_DAYS * 86400


def _is_done(data, clip_id):
    """The same test the Library uses to list a clip: a finished record on disk."""
    try:
        record = json.loads((Path(data) / (clip_id + '.json')).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and isinstance(record.get('result'), dict) and record['result'].get('status') == 'done' and 'settings' in record


def _remove(store, data, clip_id, path, reason, report=None):
    """Delete one file that sits inside the data folder and log it. A file that would not go stays on disk:
    its clip row is already settled, so nothing retries it; report(message) hears about it."""
    if not path.exists() or not storage._inside(data, path):
        return
    try:
        path.unlink()
    except OSError as e:
        if report:
            report(f'could not delete {path.name} left by clip {clip_id}: {e}')
        return
    store.log_deletion(clip_id, path, reason)


def reconcile(store, data, live_ids=(), now=None, report=None):
    """After a crash: settle every clip still marked rendering and end every session nobody is running.
    A clip whose record was written is done (its leftover cut goes); any other is failed and its files go.
    report(message) hears about each file that could not be deleted."""
    data = Path(data).resolve()
    count = {'done': 0, 'failed': 0, 'ended': 0}
    for row in store.clips('rendering'):
        clip_id = row['id']
        ok = storage.HEX.match(clip_id) and _is_done(data, clip_id)
        store.finish_clip(clip_id, bool(ok))
        count['done' if ok else 'failed'] += 1
        reason, files = ('cut', []) if ok else ('unfinished', storage.clip_files(data, clip_id) if storage.HEX.match(clip_id) else [])
        cut = row['cut']
        caches = []
        if isinstance(cut, str) and storage.HEX.match(cut):
            files.append(data / (cut + '.mp4'))
            caches = sorted(data.glob(cut + '-*.words.json')) + sorted(data.glob(cut + '-*.wav'))      # words caches and the captions' temporary audio
        for f in files:
            _remove(store, data, clip_id, f, reason, report)
        for f in caches:
            _remove(store, data, clip_id, f, 'cut', report)
    for session in store.sessions():
        if session['ended_at'] is None and session['id'] not in live_ids:
            store.session_ended(session['id'], now)
            count['ended'] += 1
    return count


def _delete_clip(store, data, clip_id, reason, count, report=None, records=None):
    """Delete one clip's files through the Library's own routine; only a done clip the store knows and whose review is still the
    one the reason needs is ever allowed (read again here, so a clip decided meanwhile stays), which skips legacy records and
    kept older versions. A clip with a file that would not go stays done for the next pass. The check and the deletes run under
    the store's lock, so a keep arriving meanwhile waits and then finds the clip deleted. records is the pass's one read of the
    data folder (clip_records), reused for every clip; the clips the store knows are never edited copies, so no older versions."""
    need = 'discarded' if reason == 'discarded' else 'new'

    def eligible(i):
        row = store.clip(i)
        return bool(row) and row['status'] == 'done' and row['review'] == need

    def log(i, path, _):
        try:
            store.log_deletion(i, path, reason)
        except Exception as e:      # noqa: BLE001 - a log failure must not stop a delete half way
            if report:
                report(f'could not log the deletion of {Path(path).name}: {e}')
    with store.exclusive():
        result = storage.delete_clips(data, [clip_id], allow=eligible, log=log, records=records, with_older=False)
        if clip_id in result['pending']:
            count['pending'] += 1
        elif result['deleted']:
            store.mark_deleted(clip_id)
            count['clips'] += 1


def _close_vanished(store, data):
    """A done clip whose files the Library already deleted is closed, with one log row."""
    for row in store.clips('done'):
        if storage.HEX.match(row['id']) and not storage.clip_files(data, row['id']):
            store.log_deletion(row['id'], data / (row['id'] + '.json'), 'gone')
            store.mark_deleted(row['id'])


def _remove_sessions(store, data, now, count, report=None):
    for s in store.sessions():
        folder = s['folder']
        if not (s['auto'] and s['ended_at'] is not None and s['ended_at'] <= now - SESSION_KEEP and s['removed_at'] is None
                and isinstance(folder, str) and SESSION_FOLDER.fullmatch(folder)):
            continue
        path = data / folder
        if not storage._inside(data, path) or store.in_use(path):
            continue
        if path.exists():
            try:
                shutil.rmtree(path)
            except OSError as e:
                if report:
                    report(f'could not delete the recording folder {folder}: {e}')
                continue
            store.log_deletion('', path, 'session')
        else:
            store.log_deletion('', path, 'gone')
        store.session_removed(s['id'])
        count['sessions'] += 1


def janitor_pass(store, data, now=None, free_bytes=None, transcripts_prune=None, report=None):
    """One retention pass. Deletes only what the store recorded: discarded clips after their grace, clips replaced by a newer
    version, and watcher recordings six hours after the session ended (age and disk-pressure expiry only while CLIP_EXPIRY, counted from the first pass for clips that already existed).
    Anything without a row, and every kept clip, stays. Each deletion is logged with its reason."""
    data = Path(data).resolve()
    now = time.time() if now is None else now
    free_bytes = free_bytes or (lambda: shutil.disk_usage(data).free)
    count = {'clips': 0, 'sessions': 0, 'pending': 0}
    _close_vanished(store, data)
    read = []

    def delete(clip_id, reason):
        if not read:        # the folder is read once, and only when something is to be deleted
            read.append(storage.clip_records(data))
        _delete_clip(store, data, clip_id, reason, count, report, read[0])
    for row in store.clips('done'):
        if row['review'] == 'discarded' and row['discarded_at'] is not None and now - row['discarded_at'] >= DISCARD_GRACE:
            delete(row['id'], 'discarded')
    for row in store.clips('done'):
        if row['superseded'] == 1 and row['review'] == 'new':
            delete(row['id'], 'superseded')
    if CLIP_EXPIRY:
        since = store.expiry_since(now)
        tried = set()
        for row in store.clips('done'):
            if row['review'] == 'new' and expires_at(row, since) <= now:
                tried.add(row['id'])
                delete(row['id'], 'expired')
        while free_bytes() < DISK_FLOOR:
            # disk pressure never takes a clip the grace period still protects
            left = [r for r in store.clips('done') if r['review'] == 'new' and r['id'] not in tried
                    and (r['created_at'] >= since or now >= since + CLIP_DAYS * 86400)]
            if not left:
                break
            tried.add(left[0]['id'])
            delete(left[0]['id'], 'disk')
    _remove_sessions(store, data, now, count, report)
    if transcripts_prune:
        transcripts_prune(now)
    return count


def start_janitor(store, data, transcripts_prune=None):
    """Run janitor_pass every JANITOR_EVERY seconds on a daemon thread; a failed pass is logged and the thread carries on.
    The returned thread has a `halt` event that stops it."""
    import report
    halt = threading.Event()

    def run():
        while not halt.wait(JANITOR_EVERY):
            try:
                janitor_pass(store, data, transcripts_prune=transcripts_prune,
                             report=lambda m: report.log_error('live store', m))
            except Exception as e:      # noqa: BLE001 - the janitor must never die
                report.log_error('live store', 'janitor: ' + str(e))
    thread = threading.Thread(target=run, name='live-janitor', daemon=True)
    thread.halt = halt
    thread.start()
    return thread

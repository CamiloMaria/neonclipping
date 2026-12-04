"""The live clip store: one small SQLite file in the data folder with each live clip's state, its place in the recording,
the live sessions and a log of deletions. Standard library, storage and the error log only; every call is serialised on one lock."""
import contextlib
import json
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import storage

VERSION = 1
UNDO_WINDOW = 600   # seconds a discarded clip can still be brought back
REVIEWS = ('new', 'kept', 'discarded')
DISCARD_GRACE = 600         # seconds a discarded clip is kept before the janitor deletes it
SESSION_KEEP = 6 * 3600     # seconds a watcher session's recording is kept after the session ends
CLIP_DAYS = 3
DISK_FLOOR = 8 * 1024**3
JANITOR_EVERY = 600
CLIP_EXPIRY = False   # age and disk-pressure expiry wait for the review inbox: before it, nothing can mark a clip kept
SESSION_FOLDER = re.compile(r'live_[0-9a-f]{32}')

SCHEMA = """
CREATE TABLE IF NOT EXISTS clips(id TEXT PRIMARY KEY, session TEXT, creator TEXT, created_at REAL, status TEXT,
  review TEXT DEFAULT 'new', discarded_at REAL, category TEXT, superseded INTEGER DEFAULT 0,
  recording TEXT, rec_start REAL, rec_end REAL, cut TEXT);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, folder TEXT, auto INTEGER, started_at REAL, ended_at REAL, removed_at REAL);
CREATE TABLE IF NOT EXISTS deletions(at REAL, clip TEXT, path TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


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
        self._lock = threading.Lock()
        self._in_use = {}
        self._db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        try:
            self._db.row_factory = sqlite3.Row
            self._db.execute('PRAGMA journal_mode=WAL')
            with self._lock, self._db:
                if self._db.execute('PRAGMA user_version').fetchone()[0] == 0:
                    self._db.executescript(SCHEMA)
                    self._db.execute(f'PRAGMA user_version={VERSION}')
                elif self._db.execute('PRAGMA user_version').fetchone()[0] != VERSION:
                    raise RuntimeError('live.db was written by a different version')
        except BaseException:
            self._db.close()    # on Windows a handle left open keeps live.db from being deleted or replaced
            raise

    def close(self):
        with self._lock:
            self._db.close()

    def _one(self, sql, args=()):
        row = self._db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql, args=()):
        return [dict(r) for r in self._db.execute(sql, args)]

    def reserve_clip(self, clip_id, session, creator, recording, rec_start, rec_end, cut, now=None):
        with self._lock, self._db:
            self._db.execute('INSERT INTO clips(id, session, creator, created_at, status, recording, rec_start, rec_end, cut) '
                             "VALUES(?,?,?,?,'rendering',?,?,?,?)",
                             (clip_id, session, creator, time.time() if now is None else now, recording, rec_start, rec_end, cut))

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
        if review not in REVIEWS:
            raise ValueError(f'unknown review state: {review!r}')
        now = time.time() if now is None else now
        with self._lock, self._db:
            row = self._one('SELECT * FROM clips WHERE id=?', (clip_id,))
            if row is None:
                raise ValueError('unknown clip')
            was = row['review']
            if was == review:
                return row
            if was == 'new':
                sql = ('UPDATE clips SET review=?, superseded=0 WHERE id=?' if review == 'kept'
                       else 'UPDATE clips SET review=?, discarded_at=? WHERE id=?')
            elif was == 'kept' and review == 'new':
                sql = 'UPDATE clips SET review=? WHERE id=?'
            elif was == 'discarded' and review == 'new' and now - row['discarded_at'] < UNDO_WINDOW:
                sql = 'UPDATE clips SET review=?, discarded_at=NULL WHERE id=?'
            else:
                raise ValueError(f'a {was} clip cannot become {review}')
            args = (review, now, clip_id) if review == 'discarded' else (review, clip_id)
            self._db.execute(sql, args)
            return self._one('SELECT * FROM clips WHERE id=?', (clip_id,))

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


def _delete_clip(store, data, clip_id, reason, count, report=None):
    """Delete one clip's files through the Library's own routine; only a done, not-kept clip the store knows is ever allowed,
    so legacy records and kept older versions are skipped. A clip with a file that would not go stays done for the next pass."""
    def eligible(i):
        row = store.clip(i)
        return bool(row) and row['status'] == 'done' and row['review'] != 'kept'

    def log(i, path, _):
        try:
            store.log_deletion(i, path, reason)
        except Exception as e:      # noqa: BLE001 - a log failure must not stop a delete half way
            if report:
                report(f'could not log the deletion of {Path(path).name}: {e}')
    result = storage.delete_clips(data, [clip_id], allow=eligible, log=log)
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
    version, and watcher recordings six hours after the session ended (age and disk-pressure expiry only while CLIP_EXPIRY).
    Anything without a row, and every kept clip, stays. Each deletion is logged with its reason."""
    data = Path(data).resolve()
    now = time.time() if now is None else now
    free_bytes = free_bytes or (lambda: shutil.disk_usage(data).free)
    count = {'clips': 0, 'sessions': 0, 'pending': 0}
    _close_vanished(store, data)
    for row in store.clips('done'):
        if row['review'] == 'discarded' and row['discarded_at'] is not None and now - row['discarded_at'] >= DISCARD_GRACE:
            _delete_clip(store, data, row['id'], 'discarded', count, report)
    for row in store.clips('done'):
        if row['superseded'] == 1 and row['review'] == 'new':
            _delete_clip(store, data, row['id'], 'superseded', count, report)
    if CLIP_EXPIRY:
        for row in store.clips('done'):
            if row['review'] == 'new' and row['created_at'] <= now - CLIP_DAYS * 86400:
                _delete_clip(store, data, row['id'], 'expired', count, report)
        tried = set()
        while free_bytes() < DISK_FLOOR:
            left = [r for r in store.clips('done') if r['review'] == 'new' and r['id'] not in tried]
            if not left:
                break
            tried.add(left[0]['id'])
            _delete_clip(store, data, left[0]['id'], 'disk', count, report)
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

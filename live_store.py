"""The live clip store: one small SQLite file in the data folder with each live clip's state, its place in the recording,
the live sessions and a log of deletions. Standard library and storage only; every call is serialised on one lock."""
import json
import sqlite3
import threading
import time
from pathlib import Path

import storage

VERSION = 1
UNDO_WINDOW = 600   # seconds a discarded clip can still be brought back
REVIEWS = ('new', 'kept', 'discarded')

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


class Store:
    def __init__(self, path):
        self.root = Path(path).parent   # the data folder: deletion paths are stored relative to it
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute('PRAGMA journal_mode=WAL')
        with self._lock, self._db:
            if self._db.execute('PRAGMA user_version').fetchone()[0] == 0:
                self._db.executescript(SCHEMA)
                self._db.execute(f'PRAGMA user_version={VERSION}')
            elif self._db.execute('PRAGMA user_version').fetchone()[0] != VERSION:
                raise RuntimeError('live.db was written by a different version')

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
            caches = sorted(data.glob(cut + '-*.words.json'))
        for f in files:
            _remove(store, data, clip_id, f, reason, report)
        for f in caches:
            _remove(store, data, clip_id, f, 'cut', report)
    for session in store.sessions():
        if session['ended_at'] is None and session['id'] not in live_ids:
            store.session_ended(session['id'], now)
            count['ended'] += 1
    return count

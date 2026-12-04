"""Clip-finding rules for a live session: snapping, overlap, the hourly cap and the detectors.

Everything here is pure or holds only its own lock; the runtime that drives it lives elsewhere.
"""
import itertools
import math
import re
import statistics
import threading
import time
import unicodedata
from collections import deque

import thought
from live_store import CATEGORIES  # noqa: F401 - re-exported for callers that validate categories

MIN_LEN, MAX_LEN = 15.0, 90.0
EDGE_TAIL = 9.0
# A chunk can be up to live_transcript.MAX_CHUNK (60 s), is read MARGIN (3 s) after its end, takes about LOCK_BUDGET (15 s) to
# transcribe and may wait behind a clip caption on the Whisper gate; 90 s left about 5 s of headroom.
EDGE_WAIT = 150.0
OVERLAP = 0.35
CAP, CAP_WINDOW, CAP_WAIT, IN_FLIGHT = 40, 3600.0, 900.0, 2
PRIORITY = {'keyword': 0, 'spike': 0, 'whole': 1, 'timer': 2, 'fallback': 2}
DEFAULT_KEYWORDS = ['nominación', 'eliminación', 'gala', 'prueba', 'pelea']
DEFAULT_DETECTORS = {'keywords': True, 'chat': False, 'loud': False, 'burst': False, 'paid': False}

# Detector thresholds below are provisional and uncalibrated: they wait for a marked hour of a real stream.
SPIKE_K = 4.0
SPIKE_RATIO = 1.6
SPIKE_MIN = 8
LOUD_JUMP = 0.35
BURST_LINES = 6
BURST_SHORT = 1.5
BURST_SPAN = 20.0
PAID_BURST = 3

BOARD_KEEP = 7200.0
HISTORY = 30


def snap_clip(words, start, end, language, lo=MIN_LEN, hi=MAX_LEN):
    """Clip edges on sentence boundaries, or None when the words cannot serve the range (the caller then launches unsnapped)."""
    if not words:
        return None
    s = thought.snap_start(words, start, language=language)
    e = thought.snap_end(words, s, end, lo, hi, limit=end + EDGE_TAIL, language=language)
    if e - s < lo:
        e = s + lo
    e = min(e, s + hi + 0.3)
    if not any(w['end'] > s and w['start'] < e for w in words):
        return None
    return s, e


def edge_ready(end, covered_until):
    """True once the transcript reaches the tail snapping reads past the planned end."""
    return covered_until >= end + EDGE_TAIL


def loud_jump(levels, i):
    """True when second i is at least LOUD_JUMP louder than the median of the 30 seconds before it."""
    prior = levels[max(0, i - HISTORY):i]
    return len(prior) >= 10 and levels[i] - statistics.median(prior) >= LOUD_JUMP


def loud_marks(levels):
    """Per-second (LOUD) mark relative to the recent past; absolute levels would mark every line of normal speech."""
    return [1.0 if loud_jump(levels, i) else 0.0 for i in range(len(levels))]


def chat_heat(buckets, seconds):
    """Per-second (CHAT) heat from 10 s message-count buckets [(t, count)], relative to the 30 buckets before each one.

    t is the bucket start in session seconds; the buckets are a gap-free sequence, because the 30-bucket window counts list positions.
    """
    seconds = int(math.ceil(seconds))
    heat = [0.0] * seconds
    counts = [c for _, c in buckets]
    for n, (t, count) in enumerate(buckets):
        prior = counts[max(0, n - HISTORY):n]
        if len(prior) < 6:
            continue
        base = statistics.median(prior)
        if base <= 0:
            continue
        value = min(1.0, max(0.0, count / base - 1.0))
        for sec in range(int(t), int(t) + 10):
            if 0 <= sec < seconds:
                heat[sec] = value
    return heat


def overlap_ratio(a0, a1, b0, b1):
    """Overlap divided by the shorter length; 0 when the intervals do not touch."""
    shorter = min(a1 - a0, b1 - b0)
    common = min(a1, b1) - max(a0, b0)
    if shorter <= 0 or common <= 0:
        return 0.0
    return common / shorter


def decide(candidate, earlier):
    """('keep', victims) or ('drop', []): a manual clip always stays, a whole-pass clip replaces an unreviewed timer one."""
    if candidate['origin'] == 'manual':
        return 'keep', []
    victims = []
    for item in earlier:
        if overlap_ratio(candidate['start'], candidate['end'], item['start'], item['end']) <= OVERLAP:
            continue
        if candidate['origin'] == 'whole' and item['origin'] in ('timer', 'fallback') and item.get('review', 'new') == 'new':
            victims.append(item)
        else:
            return 'drop', []
    return 'keep', victims


class Cap:
    """The hourly clip cap and the launch queue, shared by every session of the app."""

    def __init__(self, limit=CAP, window=CAP_WINDOW, wait=CAP_WAIT, in_flight=IN_FLIGHT, clock=time.monotonic):
        self._limit, self._window, self._wait, self._in_flight, self._clock = limit, window, wait, in_flight, clock
        self._lock = threading.Lock()
        self._queue = []
        self._launched = deque()
        self._running = 0
        self._dropped = 0

    def _recent(self, now):
        while self._launched and now - self._launched[0] >= self._window:
            self._launched.popleft()
        return len(self._launched)

    def push(self, item):
        with self._lock:
            self._queue.append(dict(item, queued_at=self._clock()))

    def ready(self, session):
        """(launch, expired) for one session; the hourly and in-flight counts are app-wide, the queue touched is only this session's."""
        with self._lock:
            now = self._clock()
            mine = [i for i in self._queue if i['session'] == session]
            expired = [i for i in mine if now - i['queued_at'] > self._wait]
            for item in expired:
                self._queue.remove(item)
            self._dropped += len(expired)
            launch = []
            for item in sorted((i for i in mine if i not in expired), key=lambda i: (PRIORITY.get(i['origin'], 2), i['queued_at'])):
                if self._recent(now) >= self._limit or self._running >= self._in_flight:
                    break
                self._queue.remove(item)
                self._launched.append(now)
                self._running += 1
                launch.append(item)
            return launch, expired

    def cancel(self, token):
        with self._lock:
            for item in self._queue:
                if item['token'] == token:
                    self._queue.remove(item)
                    return True
            return False

    def done(self):
        with self._lock:
            self._running = max(0, self._running - 1)

    @property
    def queued(self):
        with self._lock:
            return len(self._queue)

    @property
    def dropped(self):
        with self._lock:
            return self._dropped

    @property
    def running(self):
        with self._lock:
            return self._running

    @property
    def last_hour(self):
        with self._lock:
            return self._recent(self._clock())


class Board:
    """Every clip the app has launched or planned, in wall-clock time, so a session that takes over sees the last one's work."""

    def __init__(self, cap=None, clock=time.time):
        self.cap = cap if cap is not None else Cap()
        self._clock = clock
        self._lock = threading.Lock()
        self._entries = []
        self._ids = itertools.count(1)

    def add(self, entry):
        with self._lock:
            now = self._clock()
            self._entries = [e for e in self._entries if now - e['end_wall'] <= BOARD_KEEP]
            stored = {'state': 'queued', 'clip_id': None, 'review': 'new', 'victims': [], **entry, 'token': f'm{next(self._ids)}'}
            self._entries.append(stored)
            return dict(stored)

    def overlapping(self, start_wall, end_wall):
        with self._lock:
            hits = [dict(e) for e in self._entries
                    if e['state'] in ('queued', 'running', 'done') and e['start_wall'] < end_wall and e['end_wall'] > start_wall]
        return sorted(hits, key=lambda e: e['start_wall'])

    def update(self, token, **fields):
        with self._lock:
            for e in self._entries:
                if e['token'] == token:
                    e.update(fields)


def _normal(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(text)) if not unicodedata.combining(c)).casefold()


def keyword_pattern(keywords):
    # Single words only; multi-word keywords are not matched yet.
    words = [w for w in (_normal(k).strip() for k in keywords) if w]
    if not words:
        return None
    return re.compile(r'\b(?:' + '|'.join(re.escape(w) for w in words) + r')\b')


def keyword_hits(words, pattern):
    """(word start, matched keyword) for every word whose normalised text matches."""
    if pattern is None:
        return []
    out = []
    for w in words:
        m = pattern.search(_normal(w['text']))
        if m:
            out.append((w['start'], m.group(0)))
    return out


def chat_spike(history, count):
    """True when this 10 s bucket stands out from the last 30 on all three measures; needs 6 non-empty buckets."""
    recent = list(history)[-HISTORY:]
    if sum(1 for c in recent if c > 0) < 6 or count < SPIKE_MIN:
        return False
    median = statistics.median(recent)
    mad = statistics.median(abs(c - median) for c in recent)
    return count >= SPIKE_RATIO * median and count >= median + SPIKE_K * 1.4826 * mad


def short_burst(lines, t):
    """True when BURST_LINES or more lines shorter than BURST_SHORT start within the BURST_SPAN seconds up to t."""
    quick = [x for x in lines if t - BURST_SPAN <= x['s'] <= t and x['e'] - x['s'] < BURST_SHORT]
    return len(quick) >= BURST_LINES


def paid_burst(paid):
    return paid >= PAID_BURST

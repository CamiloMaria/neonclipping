"""Clip finding for a live session: the rules (snapping, overlap, the hourly cap, the detectors) and the per-session finder that runs them."""
import itertools
import json
import math
import re
import statistics
import threading
import time
import unicodedata
from collections import deque

import languages
import llm
import report
import thought
import wholepass
from live_store import CATEGORIES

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

KEYWORD_COOLDOWN = 120.0
FALLBACK_EVERY = 120.0
PASS_MIN_SPAN = 60.0
PASS_MIN_WORDS = 30
PASS_REWIND = 30.0
SNAP_BACK = 12.0
RESCAN = 5.0        # the last seconds of a chunk are read again by the next one, so a word may only be recognised then
CHAT_KEEP = 3600.0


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
        """Sets fields on one entry and returns a copy of it, or None when the entry is gone."""
        with self._lock:
            for e in self._entries:
                if e['token'] == token:
                    e.update(fields)
                    return dict(e)
        return None

    def get(self, token):
        with self._lock:
            return next((dict(e) for e in self._entries if e['token'] == token), None)

    def mark_replaced(self, token, by):
        """Copy of an entry as it was, and a live or finished one that nobody replaced yet is marked as replaced by clip `by` in
        the same step: a render that ends at this very moment either sees the mark or is seen finished, and two clips that
        overlap one victim cannot both claim it (the copy shows the earlier claim in `superseded_by`)."""
        with self._lock:
            for e in self._entries:
                if e['token'] == token:
                    before = dict(e)
                    if e['state'] in ('queued', 'running', 'done') and not e.get('superseded_by'):
                        e['superseded_by'] = by
                    return before
        return None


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


class Moments:
    """The clip finder of one live session: reads the transcript every `every` seconds of session time, scans for keywords,
    falls back to timed clips when the AI cannot be used, and hands each kept clip to the shared cap before it renders.

    The session offers clips with offer() and chat buckets with note_bucket(); both only append under a lock. Everything else
    runs on this finder's own daemon thread (and one more thread for each whole-transcript pass).
    """

    def __init__(self, sess, settings, board, model=lambda: None, clock=time.monotonic, wall=time.time, every=600.0, tick=1.0):
        self.sess, self.settings, self.board, self.model = sess, settings, board, model
        self.clock, self.wall, self.every, self.tick = clock, wall, every, tick
        self._lock = threading.Lock()
        self._tick_lock = threading.Lock()
        self._pass_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._pub_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._pass_thread = None
        self._pending = []
        self._ended = deque(maxlen=1000)    # tokens whose render already reported back
        self._open = set()                  # tokens of this finder's board entries that are queued or running
        self._recs = {}                     # token -> what sess.launch needs
        self._tokens = deque(maxlen=500)    # every token this finder made, for made()
        self._chat = deque()
        self._draining = self._final = self._closed = False
        self._last_pass = 0.0
        self._looked = False
        self._prev_end = 0.0
        self._pass_covered = None
        self._statuses = []
        self._fallback, self._reason, self._streak, self._fb_next = False, '', 0, None
        self._windows = dict.fromkeys(('ok', 'empty', 'failed', 'skipped'), 0)
        self._dropped = dict.fromkeys(('cap', 'dedupe', 'proposal', 'detector_off'), 0)
        self._n = dict.fromkeys(('unsnapped', 'errors', 'superseded', 'log_failed'), 0)
        self._last_window = None
        self._logged = set()
        self._scan = 0.0
        self._kw_key, self._kw_pattern, self._kw_shown, self._kw_seen = None, None, {}, {}

    # ---- thread
    def start(self):
        self._thread = threading.Thread(target=self._run, name='live-moments-' + self.sess.id[:8], daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            self._tick()
            self._stop.wait(self.tick)

    def stop(self):
        """Ends the loop and takes this session's still-queued clips back out of the shared cap; renders already running finish."""
        self._shut()
        self._cancel_queued()
        with self._lock:
            self._pending.clear()
        self._guard(self._publish)

    def _shut(self):
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(5)

    def drain(self, timeout=900.0):
        """End of the session: no new automatic clips, one last pass over the unread stretch, then wait for everything the finder holds."""
        end = self.clock() + timeout
        self._draining = True
        self._guard(self._publish)
        try:
            tr = self.sess.transcriber
            if tr is not None:
                tr.join(max(0.0, end - self.clock()))
            self._final = True
            left = end - self.clock()
            if self.settings.get('wholepass') and self.sess.t0 and left > 0:      # a stream that never started has nothing to read
                self._pass(left)
            while self.clock() < end:
                self._tick()
                with self._lock:
                    busy = bool(self._pending or self._open)
                if not busy:
                    break
                self._wake.wait(self.tick)
                self._wake.clear()
        finally:
            with self._lock:
                self._closed = True
            self._shut()
            self._cancel_queued()
            with self._lock:
                self._pending.clear()
            self._guard(self._publish)

    # ---- inputs from the session
    def offer(self, origin, start, dur, why='', feature=None, meta=None):
        start = max(0.0, start)
        with self._lock:
            self._pending.append({'origin': origin, 'start': start, 'end': start + dur, 'why': why, 'feature': feature,
                                  'meta': meta, 'at': self.clock()})

    def note_bucket(self, t, count, authors, paid):
        with self._lock:
            prior = [c for _, c, _, _ in self._chat]
            self._chat.append((t, count, authors, paid))
            while self._chat and self._chat[0][0] < t - CHAT_KEEP:
                self._chat.popleft()
        if self._draining:
            return
        detectors = self._detectors()
        for hit, name, why in ((chat_spike(prior, count), 'chat', 'Pico de chat'), (paid_burst(paid), 'paid', 'Mensajes de pago')):
            if not hit:
                continue
            if detectors.get(name):
                self.offer('spike', t - self.sess.before, self.sess.before + self.sess.after, why)
            else:
                self._count(self._dropped, 'detector_off')

    def made(self):
        """This session's board entries in session time."""
        t0, out = self.sess.t0, []
        with self._lock:
            tokens = list(self._tokens)
        for token in tokens:
            e = self.board.get(token)
            if e:
                out.append({'start': e['start_wall'] - t0, 'end': e['end_wall'] - t0, 'origin': e['origin'], 'clip_id': e['clip_id'],
                            'review': e['review'], 'state': e['state']})
        return out

    # ---- bookkeeping
    def _count(self, table, key, n=1):
        with self._lock:
            table[key] += n

    def _error(self, e):
        name = type(e).__name__
        with self._lock:
            self._n['errors'] += 1
            first = name not in self._logged
            self._logged.add(name)
        if first:
            report.log_error('live moments', name)

    def _guard(self, step, *args):
        try:
            return step(*args)
        except Exception as e:      # noqa: BLE001 - one failing step must not stop the finder
            self._error(e)

    def _detectors(self):
        return {**DEFAULT_DETECTORS, **(self.settings.get('detectors') or {})}

    def _cancel_queued(self):
        with self._lock:
            tokens = list(self._open)
        for token in tokens:
            if self.board.cap.cancel(token):
                self.board.update(token, state='dropped', victims=[])
                with self._lock:
                    self._open.discard(token)
                    self._recs.pop(token, None)

    def _publish(self):
        with self._pub_lock:
            self._publish_state()

    def _publish_state(self):
        queued = running = 0
        with self._lock:
            tokens = list(self._open)
        gone = []
        for token in tokens:
            e = self.board.get(token)
            if e is None or e['state'] in ('done', 'failed', 'dropped'):
                gone.append(token)
            elif e['state'] == 'queued':
                queued += 1
            else:
                running += 1
        reads = self._usable() is not None      # before the lock: the transcriber answers under its own lock
        with self._lock:
            self._open.difference_update(gone)
            held = len(self._pending) + len(self._open) + (1 if self._pass_lock.locked() else 0)
            if self._draining:
                held = max(1, held)
            if self._closed:
                held = 0
            on = bool(self.settings.get('wholepass'))
            producer = 'fallback' if self._fallback else 'whole' if on else 'timer' if self.settings.get('clip_every') else 'off'
            moments = {'producer': producer, 'next_pass': (self.sess.t0 or 0.0) + self._last_pass + self.every if on and not self._draining else None,
                       'fallback': self._fallback, 'fallback_reason': self._reason, 'failed_streak': self._streak,
                       'clip_every': int(self.settings.get('clip_every') or 0),      # the timer and the keywords run beside the producer: the card says so
                       'keywords': bool(reads and self._detectors().get('keywords') and self.settings.get('keywords')),      # the scanner stops without a transcript
                       'windows': dict(self._windows), 'dropped': dict(self._dropped), 'unsnapped': self._n['unsnapped'],
                       'errors': self._n['errors'], 'queued': queued, 'running': running, 'superseded': self._n['superseded'],
                       'log_failed': self._n['log_failed'], 'last_window': dict(self._last_window) if self._last_window else None,
                       'alive_at': self.wall()}
        self.sess._set(moments=moments, held=held)

    # ---- the tick
    def _tick(self):
        with self._tick_lock:
            if self.sess.t0:
                for step in (self._process_pending, self._scan_keywords, self._maybe_pass, self._fallback_timer, self._pump):
                    self._guard(step)
            self._guard(self._publish)

    def _process_pending(self):
        with self._lock:
            items, self._pending = self._pending, []
        usable = self._usable()
        for c in items:
            try:
                waiting = not self._admit(c, usable)
            except Exception as e:      # noqa: BLE001 - a candidate that fails is dropped, never retried forever
                self._error(e)
                continue
            if waiting:
                with self._lock:
                    self._pending.append(c)

    def _usable(self):
        """The transcriber when it is reading the stream; None when there is none or it is paused."""
        tr = self.sess.transcriber
        return tr if tr is not None and not tr.status()['paused'] else None

    def _admit(self, c, tr):
        """Snaps one candidate when its edge is covered and places it; False while it still waits for the transcript."""
        start, end = c['start'], c['end']
        snapped = None
        if tr is not None:
            if edge_ready(end, tr.covered_until):
                snapped = self._snap(tr, start, end)
            elif not self._final and self.clock() - c['at'] < EDGE_WAIT:
                return False
        if snapped is None:
            self._count(self._n, 'unsnapped')
        else:
            start, end = snapped
        self._place(c, start, end)
        return True

    def _snap(self, tr, start, end):
        lo = max(start - SNAP_BACK, tr.floor)
        words = tr.words(lo, end + EDGE_TAIL)
        if words is None:
            return None
        snapped = snap_clip(words, start - lo, end - lo, self.settings.get('language'))
        return None if snapped is None else (snapped[0] + lo, snapped[1] + lo)

    def _place(self, c, start, end):
        t0 = self.sess.t0
        earlier = [dict(e, start=e['start_wall'] - t0, end=e['end_wall'] - t0) for e in self.board.overlapping(t0 + start, t0 + end)]
        verdict, victims = decide({'origin': c['origin'], 'start': start, 'end': end}, earlier)
        if verdict == 'drop':
            self._count(self._dropped, 'dedupe')
            return
        meta = c['meta'] or {}
        entry = self.board.add({'session': self.sess.id, 'origin': c['origin'], 'start_wall': t0 + start, 'end_wall': t0 + end,
                                'why': c['why'], 'category': meta.get('category'), 'victims': [v['token'] for v in victims]})
        token = entry['token']
        with self._lock:
            self._open.add(token)
            self._tokens.append(token)
            self._recs[token] = {'start': start, 'dur': end - start, 'why': c['why'], 'feature': c['feature'], 'origin': c['origin'],
                                 'category': meta.get('category')}
        if c['origin'] == 'manual':
            self._launch(token, False)
        else:
            self.board.cap.push({'session': self.sess.id, 'origin': c['origin'], 'token': token})

    def _launch(self, token, capped):
        with self._lock:
            rec = self._recs.pop(token, None)
        if rec is None:
            if capped:
                self.board.cap.done()
            return
        self.board.update(token, state='running')
        # Only the AI's own reason can serve as the clip's key line; a trigger label would hide the clip's words.
        meta = {'origin': rec['origin'], 'category': rec['category'], 'why': rec['why'] if rec['origin'] == 'whole' else ''}
        try:
            self.sess.launch(rec['start'], rec['dur'], rec['why'], rec['feature'], meta=meta,
                             done=lambda result: self._done(token, capped, result))
        except Exception:
            self.board.update(token, state='failed')
            if capped:
                self.board.cap.done()
            raise

    def _done(self, token, capped, result):
        """A render ended. Only clips that took a cap slot give it back; a manual one never held one."""
        with self._lock:
            if token in self._ended:
                return
            self._ended.append(token)
        if capped:
            self.board.cap.done()
        try:
            if result is None:
                self.board.update(token, state='failed')
                return
            clip_id = result.get('clip_id')
            entry = self.board.update(token, state='done', clip_id=clip_id, file=result.get('file'))
            if entry is None:
                return
            if entry.get('superseded_by'):
                self._supersede(entry)
            for victim in entry['victims']:
                self._replace(victim, clip_id)
        except Exception as e:      # noqa: BLE001 - runs on the render thread
            self._error(e)
        finally:
            self._wake.set()

    def _replace(self, token, by):
        """The clip `by` rendered: the earlier clip it replaces goes now, or when its own render ends, or never reaches the cap."""
        victim = self.board.mark_replaced(token, by)
        if victim is None or victim.get('superseded_by'):
            return
        if victim['state'] == 'done':
            self._supersede(victim)
        elif victim['state'] == 'queued' and self.board.cap.cancel(token):
            self.board.update(token, state='dropped', victims=[])
            self._count(self._dropped, 'dedupe')

    def _supersede(self, entry):
        fn = self.settings.get('supersede')
        if entry.get('review', 'new') != 'new' or not entry.get('clip_id') or not callable(fn):
            return
        if not fn(entry['clip_id']):
            return
        self._count(self._n, 'superseded')
        # Only this session's list is flagged; the store row is the truth for a clip another session made.
        with self.sess.lock:
            for clip in self.sess.state['clips']:
                if entry.get('file') and clip.get('file') == entry['file']:
                    clip['superseded'] = True

    def _pump(self):
        launch, expired = self.board.cap.ready(self.sess.id)
        for item in expired:
            self.board.update(item['token'], state='dropped', victims=[])
            self._count(self._dropped, 'cap')
            with self._lock:
                self._recs.pop(item['token'], None)
        for item in launch:
            try:
                self._launch(item['token'], True)
            except Exception as e:      # noqa: BLE001 - the slot is already given back; the next item still launches
                self._error(e)

    # ---- keywords
    def _scan_keywords(self):
        tr = self._usable()
        if tr is None:
            return
        covered = tr.covered_until
        if self._closed or not self._detectors().get('keywords'):
            self._scan = covered
            return
        keywords = tuple(self.settings.get('keywords') or ())
        if keywords != self._kw_key:
            self._kw_key, self._kw_pattern = keywords, keyword_pattern(keywords)
            self._kw_shown = {_normal(k).strip(): str(k).strip() for k in keywords}
        if self._kw_pattern is not None:
            for a, b in tr.spans(max(0.0, self._scan - RESCAN), covered):
                words = tr.words(a, b)
                if words is None:
                    continue
                for start, hit in keyword_hits(words, self._kw_pattern):
                    t = a + start
                    if abs(t - self._kw_seen.get(hit, -math.inf)) < KEYWORD_COOLDOWN:
                        continue
                    self._kw_seen[hit] = t
                    self.offer('keyword', t - self.sess.before, self.sess.before + self.sess.after,
                               'Palabra clave: ' + self._kw_shown.get(hit, hit))
        self._scan = covered

    # ---- whole-transcript pass
    def _maybe_pass(self):
        if self._draining or not self.settings.get('wholepass'):
            return
        now = self.sess.now()
        if now - self._last_pass < self.every or self._pass_lock.locked():
            if not self._looked:
                self._look()
            return
        self._looked = True
        self._last_pass = now
        self._pass_thread = threading.Thread(target=self._pass, name='live-wholepass-' + self.sess.id[:8], daemon=True)
        self._pass_thread.start()

    def _look(self):
        """First tick of the recording: with no provider or no transcript the first pass could only start the fallback ten
        minutes in, so it starts now."""
        self._looked = True
        if self.model() is None:
            self._fallback_on('sin proveedor')
        elif self._usable() is None:
            self._fallback_on('sin transcripción')

    def inherit(self, other):
        """Takes the fallback state of the finder this one replaces; a pass of its own ends it once the AI works."""
        if other is None:
            return
        with other._lock:
            fallback, reason, streak = other._fallback, other._reason, other._streak
        if fallback:
            self._fallback_on(reason)
        self._streak = streak

    def _pass(self, wait=0.0):
        """One pass over what the transcript gained since the last one; a second call while one runs does nothing."""
        if not self._pass_lock.acquire(timeout=wait):
            return
        try:
            self._last_pass = self.sess.now()
            self._statuses, self._pass_covered = [], None
            try:
                self._pass_body()
            except Exception as e:      # noqa: BLE001 - a pass that fails counts as failed and the finder carries on
                self._error(e)
                self._statuses.append('failed')
                self._pass_covered = None
            self._judge()
        finally:
            self._pass_lock.release()

    def _pass_body(self):
        model = self.model()
        if model is None:
            self._fallback_on('sin proveedor')
            return
        tr = self._usable()
        if tr is None:
            self._fallback_on('sin transcripción')
            return
        covered = tr.covered_until
        language = self.settings.get('language')
        prompt = wholepass.LIVE_PROMPT.replace('{language}', languages.english_name(language) if language else 'the language it is spoken in')
        for a, b in tr.spans(self._prev_end - PASS_REWIND, covered):
            self._read_span(tr, model, prompt, a, b)
        self._pass_covered = covered

    def _read_span(self, tr, model, prompt, a, b):
        a = max(a, tr.floor)      # a long pass may outlive the words kept for its later spans
        def log(status, words=0, info=None, lo=a, hi=b):
            self._window(lo, hi, words, status, info)
        if b - a < PASS_MIN_SPAN:
            return log('skipped')
        words = tr.words(a, b)
        if words is None:
            return log('skipped')
        if len(words) < PASS_MIN_WORDS:
            return log('empty', len(words))
        size = wholepass.WINDOW if str(model).startswith(llm.PREFIX) else wholepass.LOCAL_WINDOW

        def note(k, status, info):
            lo = k * (size - wholepass.OVERLAP)
            hi = min(b - a, lo + size)
            log(status, sum(1 for w in words if lo <= w['start'] < hi), info, a + lo, a + hi)
            self._count(self._dropped, 'proposal', info['dropped'])
        found = wholepass.proposals(model, words, b - a, MIN_LEN, MAX_LEN, 40, loud=loud_marks(tr.levels(a, b)),
                                    chat=chat_heat(self._buckets(a, b), b - a), prompt=prompt, categories=CATEGORIES, on_window=note)
        for p in found:
            self.offer('whole', a + p['start'], p['end'] - p['start'], p['why'], meta={'category': p['category'], 'why': p['why']})

    def _buckets(self, a, b):
        """Chat counts of the 10 s buckets from 5 minutes before a up to b, without gaps and shifted to start at a.

        The session's buckets start at its own offset (the recording does not begin on a multiple of 10 s), so each one keeps
        the time it was noted at and the gaps are filled at a 10 s step from the first."""
        with self._lock:
            rows = [(t, c) for t, c, _, _ in self._chat if a - 300 <= t < b]
        if not rows:
            return []
        first = min(t for t, _ in rows)
        counts = {round((t - first) / 10): c for t, c in rows}
        return [(first + n * 10 - a, counts.get(n, 0)) for n in range(max(counts) + 1)]

    def _window(self, a, b, words, status, info=None):
        info = info or {}
        row = {'at': round(self.wall(), 1), 'a': round(a, 1), 'b': round(b, 1), 'words': words, 'status': status,
               'proposals': info.get('proposals', 0), 'kept': info.get('kept', 0), 'dropped': info.get('dropped', 0), 'error': info.get('error', '')}
        self._count(self._windows, status)
        with self._lock:
            self._statuses.append(status)
            self._last_window = row
        try:
            with self._log_lock, open(self.sess.dir / 'moments.jsonl', 'a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        except OSError:
            self._count(self._n, 'log_failed')

    def _judge(self):
        """Two failed passes in a row start the fallback; any window that read the transcript ends it."""
        real = [s for s in self._statuses if s != 'skipped']
        if real and all(s == 'failed' for s in real):
            self._streak += 1
            if self._streak >= 2:
                self._fallback_on('fallos')
            return
        if real:
            self._streak = 0
            self._fallback_off()
        if self._pass_covered is not None:
            self._prev_end = self._pass_covered

    def _fallback_on(self, reason):
        with self._lock:
            if not self._fallback:
                self._fb_next = self.sess.now() + FALLBACK_EVERY
            self._fallback, self._reason = True, reason

    def _fallback_off(self):
        with self._lock:
            self._fallback, self._reason, self._fb_next = False, '', None

    def _fallback_timer(self):
        if self._draining or not self.settings.get('wholepass'):
            return
        now = self.sess.now()
        with self._lock:
            if not self._fallback or self._fb_next is None or now < self._fb_next:
                return
            self._fb_next = now + FALLBACK_EVERY
        self.offer('fallback', now - 34, 30, 'Modo respaldo')

"""Live clipping: record a live stream while it is on, watch chat speed, and cut a clip around every chat spike.

Pattern used by the live clippers (heistclips, Claude Clipper, stream-clipper): chat velocity in 10 s buckets against a
5-minute baseline, clip window BACKDATED from the spike because chat reacts after the moment, ready about a minute later.
Chat is read anonymously (Twitch IRC, no login; YouTube Live via pytchat). Recording uses Streamlink.
"""
import collections
import hashlib
import json
import os
import re
import report
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from chat_replay import KINDS

BUCKET = 10        # seconds per chat bucket
HISTORY = 30       # buckets in the baseline (5 minutes)
SIGMA = 2.5        # spike = mean + SIGMA * stdev ...
RATIO = 2.5        # ... and at least RATIO x the baseline mean
MIN_MSGS = 8       # ... and at least this many messages in the bucket
ARMED_AT = 6       # non-empty buckets of history before the spike detector (and the auto clips it drives) is armed
COOLDOWN = 60      # seconds between two automatic clips
INTERVALS = (0, 2, 5, 10, 15)
try:MIN_FREE_GB = float(os.environ.get('NEONCLIPPING_MIN_FREE_GB', '8'))   # an unattended (auto) session stops below this much free disk space
except ValueError:MIN_FREE_GB = 8.0
RECONNECTS = 5     # attempts to resume the recording after the connection drops, before the session counts as lost
RETRY_PAUSE = 5    # seconds x attempt number between two reconnect attempts
ROLLOVER_LEAD = 10.0    # an unattended session asks for its successor this many seconds before its length limit ...
ROLLOVER_GRACE = 90.0   # ... and keeps recording at most this long past the limit while the successor has not recorded yet
CHAT_BACKOFF = 3       # seconds before the YouTube chat reader retries; doubles on every failure ...
CHAT_BACKOFF_MAX = 120  # ... up to this
CHATLOG_DIR = 'chatlogs'   # under the data folder, and never named live_*: the recordings clean-up deletes those
CHATLOG_DAYS = 7
CHAT_KINDS = {'textMessage': 'text', 'superChat': 'superchat', 'superSticker': 'sticker', 'newSponsor': 'member'}
PAID_KINDS = frozenset(CHAT_KINDS.values()) - {'text'}
# Spanish chat reactions, counted on top of chat_replay.KINDS (which stays as the VOD flow uses it)
# a bare 'js' counts only as the whole message, so "node js" does not
LIVE_REACTIONS = {'funny': re.compile(r'\b(?:ja){2,}a*\b|^\W*js+j*\W*$|\b(?:ja)*j+s[js]+\b|💀|:skull:', re.I),
                  'hype': re.compile(r'\b(?:diablos?|wa+o+|wo+w+|qu[eé] lo qu[eé]|tremendo|se arm[oó]|pelea)\b', re.I)}


def recorder_cmd(url):
    """Streamlink writing the best quality to stdout. The longer timeouts ride out a short network hiccup instead of exiting."""
    return [sys.executable, '-m', 'streamlink', '--loglevel', 'warning', '--stream-timeout', '120', '--stream-segment-attempts', '5',
            '--stream-segment-timeout', '20', '--hls-playlist-reload-attempts', '5', '--stdout', url, 'best']


def parse_target(text):
    """-> ('twitch', channel, url) or ('youtube', video_id, url)."""
    t = text.strip()
    if 'youtu' in t:
        m = re.search(r'(?:v=|/live/|youtu\.be/)([A-Za-z0-9_-]{11})', t)
        if not m:
            raise ValueError('Paste a YouTube Live link that contains the video id.')
        return 'youtube', m.group(1), t if t.startswith('http') else 'https://' + t
    m = re.search(r'twitch\.tv/([A-Za-z0-9_]{3,25})', t)
    channel = (m.group(1) if m else t.lstrip('#@')).lower()
    if not re.fullmatch(r'[a-z0-9_]{3,25}', channel):
        raise ValueError('Paste a Twitch channel link (twitch.tv/name) or a YouTube Live link.')
    return 'twitch', channel, f'https://twitch.tv/{channel}'


def chat_ready(history):
    """Non-empty buckets in the history: the number the detector needs to reach ARMED_AT."""
    return len([h for h in history if h])


def is_spike(count, history):
    """Chat spike rule: needs ARMED_AT non-empty buckets of history, then count >= MIN_MSGS, > mean + SIGMA*stdev and >= RATIO x mean."""
    if chat_ready(history) < ARMED_AT:
        return False
    mu, sd = statistics.mean(history), statistics.pstdev(history) or 1.0
    return count >= MIN_MSGS and count > mu + SIGMA * sd and count >= RATIO * max(mu, 1.0)


def clip_interval(value):
    if type(value) is not int or value not in INTERVALS:
        raise ValueError('Choose only detected moments, or a clip every 2, 5, 10 or 15 minutes.')
    return value


def live_window(opts):
    """-> (seconds kept before the moment, seconds kept after it) from a body or saved options, clamped to 4..60 and 2..40."""
    try:
        return max(4.0, min(60.0, float(opts.get('before', 24)))), max(2.0, min(40.0, float(opts.get('after', 14))))
    except (TypeError, ValueError) as e:
        raise ValueError('Clip length before and after the moment must be numbers.') from e


def live_language(value):
    """Spanish unless chosen: None/'' is 'es', 'auto' is None (Whisper detects), else a listed code."""
    import languages
    if value in (None, ''):
        return 'es'
    if value == 'auto':
        return None
    if isinstance(value, str) and languages.valid(value):
        return value
    raise ValueError('Choose Auto or a language from the list.')


def timer_tick(elapsed, next_clip, cadence, last_clip, pending):
    """Timed clips: -> (fire, skipped, next_clip). skipped = the tick was due but a clip is pending or the cooldown has not passed."""
    if not cadence or elapsed < next_clip:
        return False, False, next_clip
    if elapsed - last_clip > COOLDOWN and not pending:
        return True, False, next_clip + cadence
    return False, True, next_clip + cadence


def broad_spike(count, history, authors):
    return is_spike(count, history) and (authors == 0 or authors >= min(4, count))


def clean_title(title):
    """Stream title as a hook: emoji and symbol pictures are dropped (the caption font cannot draw them), spaces tidied."""
    keep = []
    for ch in str(title or ''):
        o = ord(ch)
        if o >= 0x1F000 or 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF or o in (0xFE0F, 0x200D, 0x20E3) or 0xE000 <= o <= 0xF8FF:
            continue
        keep.append(ch if ch.isprintable() else ' ')
    return ' '.join(''.join(keep).split())[:120]


def hype_percent(msgs30, baseline_bucket, history_buckets=30):
    """0-100 chat 'hype' from the messages of the last ~30 s.
    With enough history it is relative to the usual rate (baseline_bucket = mean messages per 10 s): 100 at four times the usual speed.
    In the first half minute there is no usual yet, so an absolute scale is used (150 messages in 30 s = 100)."""
    if history_buckets < 3:
        return int(max(0, min(100, round(100.0 * msgs30 / 150.0))))
    usual30 = max(baseline_bucket * 3.0, 6.0)
    return int(max(0, min(100, round(100.0 * msgs30 / (4.0 * usual30)))))


def hype_label(h):
    return 'quiet' if h < 25 else 'building momentum' if h < 50 else 'hot' if h < 80 else 'peak viral hype'


def prune_chatlogs(folder, days=CHATLOG_DAYS):
    """Deletes the chat logs older than `days`; returns how many."""
    gone = 0
    for f in Path(folder).glob('*.jsonl'):
        try:
            if f.stat().st_mtime < time.time() - days * 86400:
                f.unlink()
                gone += 1
        except OSError:
            pass
    return gone


class LiveSession:
    def __init__(self, target, data, render, before=24, after=14):
        self.kind, self.ref, self.url = target
        self.id = uuid.uuid4().hex
        self.dir = Path(data) / ('live_' + self.id)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.chat_dir = Path(data) / CHATLOG_DIR
        prune_chatlogs(self.chat_dir)
        self.chat_salt = os.urandom(16)   # per session and never written: authors stay countable without being identifiable
        self.chatlog, self.chatlog_file = [], None
        self.rec = self.dir / 'recording.ts'
        self.render, self.before, self.after = render, before, after
        self.creator = None          # set when the creator watcher started this session
        self.auto = False            # unattended: capped length, disk guard
        self.on_end = None           # called once with the session when it stops for any reason
        self.max_seconds = None
        self.created = time.time()
        self.on_rollover = None      # called once with the session shortly before its length limit; the app starts the successor
        self.next_session = None     # the successor, set by the app while it starts
        self._rolled = False
        self.clip_every = 0
        self.moments = None          # the clip finder, when the app attached one
        self._moments_logged = set()
        self.chat_at = 0.0           # wall time of the last chat message
        self.counts = collections.Counter()
        self.paid = collections.Counter()
        self.authors = collections.defaultdict(set)
        self.reactions = collections.defaultdict(collections.Counter)
        self.stop_ev = threading.Event()
        self.t0 = None
        self.proc = None
        self.limit = None            # 'length' or 'disk' once an unattended session hit its limit
        self.lock = threading.Lock()
        self.state = {'id': self.id, 'status': 'starting', 'stage': 'Starting the recorder', 'platform': self.kind, 'target': self.ref,
                      'clips': [], 'chat_now': 0, 'chat_unique': 0, 'hist_n': 0, 'msgs30': 0, 'hype': 0, 'hype_label': 'quiet', 'title': '', 'baseline': 0.0, 'spikes': 0, 'elapsed': 0, 'chat': 'connecting', 'pending': 0, 'error': None,
                      'reconnecting': False, 'reconnects': 0, 'timer_skipped': 0, 'chat_errors': 0, 'chat_error': None, 'chatlog_error': None,
                      'chat_bucket': None, 'chat_last': 0, 'chat_ready': 0, 'chat_armed': False, 'started': None}

        self.state.update(next=None, previous=None)      # ids of the sessions this one hands over to and takes over from

    # ---- helpers
    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def now(self):
        return (time.time() - self.t0) if self.t0 else 0.0

    def _note_chat(self, author, text, kind='text', amount=''):
        bucket = int(time.time() // BUCKET)
        who = hashlib.sha256(self.chat_salt + author.encode('utf-8', 'surrogatepass')).hexdigest()[:16] if author else ''
        with self.lock:
            self.chatlog.append({'t': round(self.now(), 2), 'a': who, 'k': kind, 'x': text[:500], 'm': amount})
            self.chat_at = time.time()
            self.counts[bucket] += 1
            if kind in PAID_KINDS:
                self.paid[bucket] += 1
            authors = self.authors[bucket]
            if author and len(authors) < 4096:
                authors.add(author)
            for reaction in ('funny', 'hype', 'scare', 'fail'):
                live = LIVE_REACTIONS.get(reaction)
                if KINDS[reaction].search(text) or (live and live.search(text)):
                    self.reactions[bucket][reaction] += 1

    def _flush_chatlog(self):
        if not self.t0:
            return
        with self.lock:
            batch, self.chatlog = self.chatlog, []
        path = self.chatlog_file or self.chat_dir / (time.strftime('%Y%m%d-%H%M%S', time.gmtime(self.t0)) + '-' + self.id[:8] + '.jsonl')
        if not self.chatlog_file:
            batch.insert(0, {'session': self.id, 'platform': self.kind, 'target': self.ref, 't0': self.t0})
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, 'a', encoding='utf-8') as f:
                f.write(''.join(json.dumps(r) + '\n' for r in batch))
            self.chatlog_file = path
            if self.state.get('chatlog_error'):
                self._set(chatlog_error=None)
        except OSError as e:
            self._set(chatlog_error=type(e).__name__ + ': ' + (e.strerror or 'write failed'))   # no path: the phone sees this state

    # ---- chat readers
    def _twitch_chat(self):
        while not self.stop_ev.is_set():
            try:
                s = socket.create_connection(('irc.chat.twitch.tv', 6667), timeout=30)
                s.sendall(f'PASS SCHMOOPIIE\r\nNICK justinfan{int(time.time()) % 100000}\r\nJOIN #{self.ref}\r\n'.encode())
                self._set(chat='connected (read-only)')
                buf = ''
                while not self.stop_ev.is_set():
                    data = s.recv(4096).decode('utf-8', 'ignore')
                    if not data:
                        break
                    buf += data
                    *lines, buf = buf.split('\r\n')
                    for ln in lines:
                        if ln.startswith('PING'):
                            s.sendall(b'PONG :tmi.twitch.tv\r\n')
                        elif ' PRIVMSG ' in ln:
                            prefix, _, text = ln[1:].partition(' :')
                            self._note_chat(prefix.partition('!')[0], text)
            except Exception as e:
                self._set(chat='reconnecting (' + type(e).__name__ + ')')
                time.sleep(3)

    def _youtube_chat(self):
        try:
            import pytchat
        except ImportError:
            self._set(chat='pytchat is not installed (pip install pytchat)')
            return
        ended = (pytchat.exceptions.ChatDataFinished, pytchat.exceptions.NoContents)
        delay = CHAT_BACKOFF
        while not self.stop_ev.is_set():
            try:
                chat = pytchat.create(video_id=self.ref, interruptable=False)   # True needs the main thread (signal handler)
                self._set(chat='connecting')
                while chat.is_alive() and not self.stop_ev.is_set():
                    for item in chat.get().sync_items():
                        author = getattr(item, 'author', None)
                        self._note_chat(getattr(author, 'channelId', '') or getattr(author, 'name', ''),
                                        str(getattr(item, 'message', '') or ''),
                                        CHAT_KINDS.get(getattr(item, 'type', ''), 'text'), getattr(item, 'amountString', '') or '')
                    if chat.is_alive():   # pytchat swallows a failed fetch inside get() and just stops being alive
                        self._set(chat='connected (read-only)')
                        delay = CHAT_BACKOFF
                        time.sleep(0.5)
                if not self.stop_ev.is_set():
                    chat.raise_for_status()   # pytchat keeps fetch errors and only raises them here
                    self._set(chat='ended')
            except ended:
                self._set(chat='ended')
            except Exception as e:
                with self.lock:
                    self.state['chat_error'] = type(e).__name__ + ': ' + str(e)[:120]
                    self.state['chat_errors'] += 1
                    self.state['chat'] = 'reconnecting (' + type(e).__name__ + ': ' + str(e)[:80] + ')'
            self.stop_ev.wait(delay)
            delay = min(CHAT_BACKOFF_MAX, delay * 2)

    # ---- clips
    def _schedule_cut(self, start, dur, why, chat_feature, delay=0, meta=None, done=None):
        with self.lock:
            self.state['pending'] += 1
        timer = threading.Timer(delay, self._cut, args=(start, dur, why, chat_feature, meta, done))
        timer.daemon = True
        timer.start()

    def _cut(self, start, dur, why, chat_feature, meta=None, done=None):
        clip = None
        try:
            clip = self.render(self, max(0.0, start), dur, why, chat_feature, meta)
            if clip:
                with self.lock:
                    self.state['clips'].append(clip)
        except Exception as e:                     # one failed clip must not stop the session
            clip = None
            with self.lock:
                self.state['clips'].append({'error': str(e)[-200:], 'title': 'Clip failed', 'why': why})
        finally:
            if done:                               # the clip is in the list and the lock is free: the finder may take the lock to flag an earlier clip
                try:
                    done(clip)
                except Exception as e:             # a failing callback never changes how the cut ended
                    self._moments_error(e)
            with self.lock:
                self.state['pending'] = max(0, self.state['pending'] - 1)

    def _moments_error(self, e):
        """Logs an error from the clip finder's side once per type; a failure that repeats every bucket must not fill the log."""
        name = type(e).__name__
        if name not in self._moments_logged:
            self._moments_logged.add(name)
            report.log_error('live moments', name)

    def launch(self, start, dur, why, feature, meta=None, done=None):
        self._schedule_cut(start, dur, why, feature, 0, meta, done)

    def offer(self, origin, start, dur, why, feature=None):
        """A clip candidate: the clip finder decides when and whether it renders; without one it renders at once."""
        if self.moments is not None:
            self.moments.offer(origin, start, dur, why, feature)
        else:
            self._schedule_cut(start, dur, why, feature)

    def clip_now(self, seconds=30):
        if not self.t0:
            raise RuntimeError('Recording has not started yet.')
        duration = min(seconds, self.now())
        self.offer('manual', self.now() - duration, duration, 'You pressed Clip now')

    def _fetch_title(self):
        """Stream title (Twitch via Streamlink metadata, YouTube via yt-dlp) for the optional 'hook from the stream title'."""
        try:
            if self.kind == 'twitch':
                r = subprocess.run([sys.executable, '-m', 'streamlink', '--json', self.url], capture_output=True, timeout=40)
                import json as _json
                title = (_json.loads(r.stdout.decode('utf-8', 'replace') or '{}').get('metadata') or {}).get('title') or ''   # utf-8, not the Windows code page
            else:
                import ytdl
                with ytdl.YDL({'quiet': True, 'no_warnings': True, 'skip_download': True, 'noplaylist': True, 'socket_timeout': 20}) as y:
                    title = y.extract_info(self.url, download=False).get('title') or ''
            self._set(title=clean_title(title))
        except Exception:
            pass

    def _spawn(self, append=False):
        with open(self.rec, 'ab' if append else 'wb') as out, open(self.dir / 'streamlink.log', 'ab') as log:
            self.proc = subprocess.Popen(recorder_cmd(self.url), stdout=out, stderr=log)

    def _terminate(self):
        """Stop the recorder and reap it, so no zombie is left and the exit code is known."""
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        else:
            proc.wait()

    def _limit_reason(self):
        """Why an unattended session must stop now: 'length', 'disk' or None."""
        if not self.auto:
            return None
        if self.max_seconds and self.now() > self.max_seconds and not self._successor_starting():
            return 'length'
        if shutil.disk_usage(self.dir).free < MIN_FREE_GB * 1024 ** 3:
            return 'disk'
        return None

    def _successor_starting(self):
        """True while the session that takes over has not recorded its first bytes yet, for at most ROLLOVER_GRACE past the limit."""
        nxt = self.next_session
        return nxt is not None and nxt.state['status'] == 'starting' and self.now() <= self.max_seconds + ROLLOVER_GRACE

    def _note_limit(self):
        if self.stop_ev.is_set():                      # a manual stop that raced the limit keeps its own status
            return
        if self.limit == 'length':
            self._set(reconnecting=False, stage='Reached the length limit; a new session starts if the stream is still live')
        elif self.limit == 'disk':
            self._set(reconnecting=False, status='error', error='Stopped: less than %d GB free on the disk.' % MIN_FREE_GB, stage='Disk almost full')

    def _log_tail(self):
        log = self.dir / 'streamlink.log'
        return log.read_text(errors='ignore')[-300:].strip().replace('\n', ' ') if log.exists() else ''

    def _reconnect(self):
        """Streamlink gave up after a network drop while the stream may still be live: start it again, appending to the
        recording. YouTube live timestamps follow the stream clock, so clip times stay right; the missed seconds are absent."""
        for attempt in range(1, RECONNECTS + 1):
            if attempt > 1 and self.stop_ev.wait(RETRY_PAUSE * attempt):
                return False
            if self.stop_ev.is_set():
                return False
            self.limit = self._limit_reason()
            if self.limit:
                return False
            self._set(reconnecting=True, stage=f'Connection to the stream dropped. Reconnecting ({attempt}/{RECONNECTS})')
            size = self.rec.stat().st_size if self.rec.exists() else 0
            self._spawn(append=True)
            deadline = time.time() + 90
            while time.time() < deadline and not self.stop_ev.is_set() and self.proc.poll() is None:
                if self.rec.stat().st_size > size:
                    self._set(reconnecting=False, reconnects=self.state['reconnects'] + 1, stage='Recording and watching chat')
                    return True
                self.limit = self._limit_reason()
                if self.limit:
                    break
                time.sleep(0.5)
            self._terminate()
            if self.limit:
                return False
        return False

    def stop(self):
        nxt = self.next_session
        if nxt is not None and nxt.state['status'] == 'starting':      # a hand-over in progress: Stop means stop, not only this session
            nxt.stop()
        self.stop_ev.set()
        self._terminate()
        self._set(status='stopped', stage='Stopped. Clips already made stay in My clips.')

    def _bucket(self, done_bucket, last_clip):
        """The step for one finished chat bucket: refresh the baseline, tell the clip finder, and without one apply the spike rule. -> last_clip."""
        first = int(self.t0 // BUCKET)            # buckets before the session started are not 'usual chat', they are just empty
        with self.lock:
            hist = [self.counts.get(b, 0) for b in range(max(first, done_bucket - HISTORY), done_bucket)]
            c = self.counts.get(done_bucket, 0)
            people = len(self.authors.get(done_bucket, ()))
            paid = self.paid.get(done_bucket, 0)
            reactions = self.reactions.get(done_bucket, {})
            reaction = max(reactions, key=reactions.get) if reactions else ''
            for bucket in list(self.counts):
                if bucket < done_bucket - HISTORY:
                    del self.counts[bucket]
                    self.authors.pop(bucket, None)
                    self.reactions.pop(bucket, None)
                    self.paid.pop(bucket, None)
        self._set(hist_n=len(hist))
        self._set(baseline=round(statistics.mean(hist), 1) if hist else 0.0)
        ready = chat_ready(hist)                       # last COMPLETED bucket and the gate below, for the page
        self._set(chat_bucket=done_bucket, chat_last=c, chat_ready=ready, chat_armed=ready >= ARMED_AT)
        if self.moments is not None:
            try:
                self.moments.note_bucket(done_bucket * BUCKET - self.t0, c, people, paid)   # the bucket start, in session seconds
            except Exception as e:                 # the finder never ends the session
                self._moments_error(e)
        if ready < ARMED_AT:
            return last_clip                               # not enough chat history yet
        mu = statistics.mean(hist)
        at = done_bucket * BUCKET + BUCKET / 2 - self.t0
        if self.moments is None and broad_spike(c, hist, people) and at - last_clip > COOLDOWN:
            last_clip = at
            feature = min(1.0, c / (max(mu, 1.0) * 6.0))
            self._set(spikes=self.state['spikes'] + 1)
            why = f'Chat spike: {c} msgs/10s vs {mu:.0f} normal'
            if people:
                why += f' · {people} chatters'
            if reaction:
                why += f' · {reaction}'
            self._schedule_cut(at - self.before, self.before + self.after, why, feature, self.after + 4)
        return last_clip

    # ---- main loop
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            (self.dir / 'streamlink.log').write_bytes(b'')
            self._spawn()
            deadline = time.time() + 90
            while self.t0 is None:
                if self.stop_ev.is_set():
                    return
                if self.proc.poll() is not None:
                    raise RuntimeError('The stream is offline or could not be opened. ' + self._log_tail())
                if self.rec.exists() and self.rec.stat().st_size > 0:
                    self.t0 = time.time()
                elif time.time() > deadline:
                    raise RuntimeError('Timed out waiting for the stream. Is it live?')
                time.sleep(0.5)
            threading.Thread(target=self._twitch_chat if self.kind == 'twitch' else self._youtube_chat, daemon=True).start()
            threading.Thread(target=self._fetch_title, daemon=True).start()
            if not self.stop_ev.is_set():
                self._set(status='recording', stage='Recording and watching chat', started=self.t0)   # started: unix time of second 0, to place clip marks on the chat buckets
            last_clip, seen = -1e9, None
            cadence = self.clip_every * 60
            next_clip = cadence
            lost = False
            while not self.stop_ev.is_set():
                self._flush_chatlog()
                time.sleep(1)
                if self.proc.poll() is not None:
                    if self.proc.returncode == 0 or self.stop_ev.is_set():
                        break                                  # the broadcast ended (or the user stopped)
                    # spike checks stay off while reconnecting: the seconds missed during the drop are absent from the recording
                    if not self._reconnect():
                        lost = not self.stop_ev.is_set() and not self.limit
                        break
                    continue
                done_bucket = int(time.time() // BUCKET) - 1
                if self.auto and self.max_seconds and self.on_rollover and not self._rolled and self.now() >= self.max_seconds - ROLLOVER_LEAD:
                    self._rolled = True
                    threading.Thread(target=self.on_rollover, args=(self,), daemon=True).start()
                self.limit = self._limit_reason()
                if self.limit:
                    self._terminate()
                    break
                cur = int(time.time() // BUCKET)
                with self.lock:
                    buckets = (cur - 2, cur - 1, cur)
                    m30 = sum(self.counts.get(b, 0) for b in buckets)
                    unique = len(set().union(*(self.authors.get(b, ()) for b in buckets)))
                hype = hype_percent(m30, self.state['baseline'], self.state['hist_n'])
                elapsed = self.now()
                self._set(elapsed=int(elapsed), chat_now=self.counts.get(done_bucket + 1, 0), chat_unique=unique, msgs30=m30, hype=hype, hype_label=hype_label(hype))
                fire, skipped, next_clip = timer_tick(elapsed, next_clip, cadence, last_clip, self.state['pending'])
                if skipped:
                    self._set(timer_skipped=self.state['timer_skipped'] + 1)
                if fire:
                    last_clip = elapsed
                    duration = self.before + self.after
                    self.offer('timer', elapsed - duration - 4, duration, f'Automatic clip every {self.clip_every} min')
                if done_bucket == seen:
                    continue
                seen = done_bucket
                last_clip = self._bucket(done_bucket, last_clip)
            self._note_limit()
            if lost:
                self._set(status='error', reconnecting=False, stage='Connection lost',
                          error='Lost the connection to the stream and could not reconnect (it may have ended). ' + self._log_tail())
            elif not self.stop_ev.is_set() and self.state['status'] != 'error':
                self._set(status='ended', stage=self.state['stage'] if self.limit == 'length' else 'The stream ended.')
        except Exception as e:
            if not self.stop_ev.is_set():
                self._set(status='error', error=str(e)[-300:], stage='Could not start')
        finally:
            self.stop_ev.set()
            self._terminate()
            self._flush_chatlog()
            if self.moments is not None:
                try:
                    self.moments.drain()
                except Exception as e:   # the held clips are lost, but on_end below still runs
                    self._moments_error(e)
            if self.on_end:
                try:
                    self.on_end(self)
                except Exception:        # a failing hook never changes how the session ended
                    pass

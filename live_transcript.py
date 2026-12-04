"""Rolling transcript of a live recording: audio chunks, the merge of their overlap and the daily transcript files."""
import contextlib
import json
import math
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

import captions
import storage

TRANSCRIPT_DIR = 'transcripts_live'     # never live_*: the recordings clean-up deletes those
OVERLAP = 5.0           # seconds two neighbouring chunks share
MIN_CHUNK = 15.0
MAX_CHUNK = 60.0
LOCK_BUDGET = 15.0      # longest a clip may wait for the chunk being transcribed
KEEP_DAYS = 3
MAX_LAG = 300.0         # behind the recording by more than this, the rolling transcript pauses
DEFAULT_RTF = 0.5       # real-time factor assumed before one is measured
MARGIN = 3.0            # seconds the recording needs past a chunk's end before it is read (the muxer is that far behind)
KEEP_WORDS = 900.0      # seconds of words kept in memory for clips
KEEP_COUNTS = 7200.0    # seconds of per-second word tallies kept, for the density the clip finder reads
MIN_NET = 1.25          # chunks must be transcribed at least this much faster than real time, after the overlap each one re-reads


def extract_audio(recording, start, dur, out_wav):
    """16 kHz mono WAV of recording[start:start+dur]. A hole in the stream (a reconnect) stays silence, so times
    after it keep the recording's clock."""
    # dts_delta_threshold: the MPEG-TS demuxer folds a timestamp jump over 10 s (its default) away before the filter sees it
    cmd = ['ffmpeg', '-y', '-v', 'error', '-dts_delta_threshold', '86400', '-ss', f'{start:.3f}', '-t', f'{dur:.3f}',
           '-i', str(recording), '-vn', '-ac', '1', '-ar', '16000', '-af', 'aresample=async=1:first_pts=0', str(out_wav)]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f'audio extraction failed: {e}') from e
    if done.returncode:
        raise RuntimeError('audio extraction failed: ' + done.stderr.decode('utf-8', 'replace').strip()[-300:])


def chunk_length(rtf):
    """Seconds of audio one chunk covers, so transcribing it takes about LOCK_BUDGET seconds."""
    return min(MAX_CHUNK, max(MIN_CHUNK, LOCK_BUDGET / (rtf if rtf > 0 else DEFAULT_RTF)))


def qualifies(rtf):
    """Whether rolling transcription keeps up at this real-time factor, with the chunk length it would then use."""
    chunk = chunk_length(rtf)
    net = (chunk - OVERLAP) / (chunk * max(rtf, 1e-6))
    return {'chunk': chunk, 'net': net, 'ok': net >= MIN_NET}


def _render(source, seconds, out):
    """The load of a clip render: the first seconds of the recording encoded the way a live clip is."""
    import encoders
    for enc in encoders.h264(cq=21, x264_preset='veryfast', nv_preset='p4'):
        done = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', '0', '-i', str(source), '-t', f'{seconds:.2f}', *enc,
                               '-c:a', 'aac', '-b:a', '160k', str(out)], capture_output=True, text=True, timeout=600)
        if done.returncode == 0:
            return
    raise RuntimeError('render failed: ' + done.stderr[-150:])


def speed_test(source, data, model=None, language='es', seconds=120, render=None, whisper=None, store=None):
    """Transcribe the first seconds of a recording while one clip render runs beside it, and say whether rolling
    transcription would keep up. whisper(wav, language, model, data) and render() are replaceable for tests."""
    spec = model
    if whisper is None:
        spec = captions._spec(language, model)
        captions.warm(spec, data)      # both may check the network or download: neither inside the gate nor inside the timer
        whisper = captions.run_whisper
    with (store.using(source) if store else contextlib.nullcontext()), tempfile.TemporaryDirectory(prefix='speed-test-') as folder:
        wav = Path(folder) / 'audio.wav'
        extract_audio(source, 0, seconds, wav)
        render = render or (lambda: _render(source, seconds, Path(folder) / 'render.mp4'))
        failed = []

        def load():
            try:
                render()
            except Exception as e:
                failed.append(e)
        worker = threading.Thread(target=load)
        try:
            with captions.GATE.clip('speed test'):
                worker.start()
                began = time.perf_counter()
                whisper(wav, language, spec, data)
                wall = time.perf_counter() - began
        finally:
            if worker.ident is not None:
                worker.join()
    if failed:
        raise failed[0]
    rtf = wall / seconds
    q = qualifies(rtf)
    return {'model': model or 'default', 'audio_s': seconds, 'wall_s': round(wall, 2), 'rtf': round(rtf, 3),
            'chunk': round(q['chunk'], 1), 'net': round(q['net'], 2), 'ok': q['ok'], 'at': time.time()}


def merge_words(kept, new, cut_at):
    """Words on the recording clock: those of kept before cut_at, then those of new from cut_at on (by midpoint)."""
    def mid(w):
        return (w['s'] + w['e']) / 2
    return sorted([w for w in kept if mid(w) < cut_at] + [w for w in new if mid(w) >= cut_at], key=lambda w: w['s'])


def append_daily(data, session_id, wall_t0, words, now=None):
    """Append one line for these words to today's file. wall_t0 is the wall-clock time of recording second 0."""
    if not words:
        return
    now = time.time() if now is None else now
    folder = Path(data) / TRANSCRIPT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{'s': round(w['s'], 2), 'e': round(w['e'], 2), 'w': w['w']} for w in words]
    line = {'session': session_id, 'rec_start': rows[0]['s'], 'rec_end': rows[-1]['e'],
            'wall_start': round(wall_t0 + rows[0]['s'], 2), 'words': rows}
    with open(folder / (time.strftime('%Y-%m-%d', time.localtime(now)) + '.jsonl'), 'a', encoding='ascii') as f:
        f.write(json.dumps(line) + '\n')


def prune_daily(data, now=None, days=KEEP_DAYS, log=None):
    """Delete daily files older than days; log('', path, 'transcript') hears about each. Returns how many went."""
    cutoff = (time.time() if now is None else now) - days * 86400
    removed = 0
    for path in sorted((Path(data) / TRANSCRIPT_DIR).glob('*.jsonl')):
        try:
            if not storage._inside(data, path) or path.stat().st_mtime >= cutoff:
                continue
            path.unlink()
        except OSError:
            continue
        removed += 1
        if log:
            log('', path, 'transcript')
    return removed


def _mid(w):
    return (w['s'] + w['e']) / 2


def wav_levels(wav, begin, a, b):
    """Loudness 0..1 of each recording second inside [a, b) of a WAV that starts at recording second begin.
    {second: level}; the second b falls in holds only the part before it. Empty when the file cannot be read."""
    out = {}
    try:
        with wave.open(str(wav), 'rb') as f:
            rate = f.getframerate()
            if f.getsampwidth() != 2 or f.getnchannels() != 1 or rate <= 0:
                return out
            pos, stop = int(max(0.0, a - begin) * rate), min(f.getnframes(), int((b - begin) * rate))
            f.setpos(min(pos, f.getnframes()))
            while pos < stop:
                sec = math.floor(begin + pos / rate)
                step = max(1, min(stop, math.ceil((sec + 1 - begin) * rate)) - pos)
                x = np.frombuffer(f.readframes(step), '<i2').astype(np.float64)
                if not len(x):
                    break
                db = 20 * math.log10(math.sqrt(float(np.mean(x * x))) / 32768 + 1e-9)
                out[sec] = min(1.0, max(0.0, (db + 60) / 60))
                pos += step
    except (OSError, EOFError, wave.Error, ValueError):
        pass
    return out


class Transcriber:
    """Transcribes a growing recording in small chunks on its own thread. Words are kept on the recording's clock as
    {'s','e','w'}; those before the next seam go to the daily file, the rest wait in memory for the next chunk to replace."""

    def __init__(self, sess, data, language, model=None, whisper=None, extract=None, clock=time.monotonic):
        self.sess, self.data, self.language, self.model = sess, Path(data), language, model
        self.default_whisper = whisper is None
        self.whisper = whisper or (lambda wav, lang, spec, folder: captions.run_whisper(wav, lang, spec, folder))
        self.extract = extract or extract_audio
        self.clock = clock
        self.lock = threading.Lock()
        self.tag = Path(model).name[:14] if model else 'default'
        self.spec = None
        self.covered_until = 0.0
        self.cut = 0.0              # words before it are final and already in the daily file
        self.buf = []               # every word kept: the final ones of the last KEEP_WORDS seconds, then the tail
        self.floor = 0.0            # buf holds words only from here on
        self.holes = []             # stretches a failed chunk left without words
        self.loud = {}              # recording second -> loudness 0..1, the last KEEP_WORDS seconds
        self.counts = {}            # recording second -> final words that start in it, the last KEEP_COUNTS seconds
        self.speeds = []
        self.chunk = chunk_length(DEFAULT_RTF)
        self.hindi = False
        self.errors = 0
        self.skipped_s = 0.0
        self.paused = False
        self.reason = None
        self.thread = None

    @property
    def rtf(self):
        return sum(self.speeds) / len(self.speeds) if self.speeds else DEFAULT_RTF

    @property
    def tail(self):
        with self.lock:
            return [w for w in self.buf if _mid(w) >= self.cut]

    def start(self):
        self._mirror()      # the key exists before the thread adds anything: /live/<id> serializes the state without a lock
        self.thread = threading.Thread(target=self._run, name='live-transcript-' + self.sess.id[:8], daemon=True)
        self.thread.start()
        return self

    def join(self, timeout=None):
        if self.thread:
            self.thread.join(timeout)

    def status(self):
        with self.lock:
            lag = self.sess.now() - self.covered_until
            return {'covered_until': round(self.covered_until, 1), 'lag': round(max(0.0, lag), 1), 'rtf': round(self.rtf, 2),
                    'chunk': round(self.chunk, 1), 'model': self.tag, 'paused': self.paused, 'reason': self.reason,
                    'errors': self.errors, 'skipped_s': round(self.skipped_s, 1)}

    def words(self, a, b):
        """Copies of the words inside [a, b] of the recording, shifted to start at 0; None when this stretch is not all covered."""
        with self.lock:
            if self.covered_until < b or a < self.floor or (self.language is None and self.hindi):
                return None
            if any(a < hole_end and hole_start < b for hole_start, hole_end in self.holes):
                return None
            return [{'start': max(0.0, w['s'] - a), 'end': min(b - a, w['e'] - a), 'text': w['w']} for w in self.buf if a <= _mid(w) <= b]

    def levels(self, a, b):
        """Loudness 0..1 of each whole second in [int(a), int(b)) of the recording; 0.0 where nothing was read."""
        with self.lock:
            return [self.loud.get(s, 0.0) for s in range(int(a), int(b))]

    def spans(self, a, b):
        """The parts of [a, b] that hold words and cross no hole, in order."""
        with self.lock:
            lo, hi = max(a, self.floor), min(b, self.covered_until)
            out = []
            for hole_start, hole_end in sorted(self.holes) + [(hi, hi)]:
                if hole_start > lo:
                    out.append((lo, min(hole_start, hi)))
                lo = max(lo, hole_end)
            return [(x, y) for x, y in out if x < y]

    def word_count(self, a, b):
        """Final words counted per whole recording second over the half-open range [int(a), int(b)): a word counts when
        int(its start) is in it, so the second int(b) is excluded and a fractional a or b is truncated. Kept 7200 s,
        beyond what buf keeps."""
        with self.lock:
            return sum(self.counts.get(s, 0) for s in range(int(a), int(b)))

    def _tally(self, final):
        """Count final words per second; the caller holds the lock."""
        for w in final:
            self.counts[int(w['s'])] = self.counts.get(int(w['s']), 0) + 1
        old = self.covered_until - KEEP_COUNTS
        self.counts = {s: n for s, n in self.counts.items() if s >= old}

    def _mirror(self):
        self.sess.state['transcript'] = self.status()

    def _write(self, words):
        try:
            append_daily(self.data, self.sess.id, self.sess.t0, words)
        except OSError:
            self.errors += 1

    def _run(self):
        try:
            with tempfile.TemporaryDirectory(prefix='live-transcript-') as folder:
                self._loop(Path(folder) / 'chunk.wav')
        except Exception:      # noqa: BLE001 - a transcriber that dies must not take the session with it
            self.errors += 1
            self.paused, self.reason = True, 'error'
        finally:
            try:
                with self.lock:
                    tail = [w for w in self.buf if _mid(w) >= self.cut]
                    self.cut = self.covered_until
                    self._tally(tail)
                self._write(tail)
            except Exception:      # noqa: BLE001
                pass
            try:
                self._mirror()
            except Exception:      # noqa: BLE001
                pass

    def _loop(self, wav):
        sess, stop = self.sess, self.sess.stop_ev
        while not sess.t0:
            if stop.wait(1):
                return
        end, extra = None, 0
        while True:
            if end is None and stop.is_set():
                end = sess.now()
            if end is None and sess.now() - self.covered_until > MAX_LAG:
                self.paused, self.reason = True, 'behind'
                return
            self.chunk = chunk_length(self.rtf)
            if end is None:
                until = self.covered_until + self.chunk
                if sess.now() < until + MARGIN:
                    stop.wait(1)
                    continue
            else:
                if end - self.covered_until < 1.0 or extra >= 2:
                    return
                until, extra = min(self.covered_until + self.chunk, end), extra + 1
            if self.default_whisper and self.spec is None:
                try:      # outside the gate: resolving and loading the model can check the network or download it
                    spec = captions._spec(self.language, self.model)
                    captions.warm(spec, self.data)
                    self.spec = spec
                except Exception:      # noqa: BLE001
                    self.errors += 1
                    if end is not None:
                        return
                    stop.wait(30)
                    continue
            self._chunk(wav, max(0.0, self.covered_until - OVERLAP), until)
            self._mirror()

    def _chunk(self, wav, begin, until):
        got, loud = None, {}
        for _ in range(2):
            try:
                self.extract(self.sess.rec, begin, until - begin, wav)
                with captions.GATE.chunk():
                    t = self.clock()
                    result = self.whisper(wav, self.language, self.spec or self.model, self.data)
                    took = self.clock() - t
                loud = wav_levels(wav, begin, max(begin, math.floor(self.cut)), until - OVERLAP / 2)      # before the unlink below; the whole second the seam splits is read again
                got = result
                break
            except Exception:      # noqa: BLE001 - the message can carry file paths; only the count is kept
                self.errors += 1
            finally:
                wav.unlink(missing_ok=True)
        if got is None:
            self._skip(until)
            return
        words = [{'s': w['start'] + begin, 'e': w['end'] + begin, 'w': w['text']} for w in got.get('words', [])]
        with self.lock:
            merged = merge_words(self.buf, words, self.cut)
            seam = until - OVERLAP / 2
            final = [w for w in merged if self.cut <= _mid(w) < seam]
            self.floor = max(self.floor, until - KEEP_WORDS)
            self.buf = [w for w in merged if w['e'] > self.floor]
            self.cut, self.covered_until = seam, until
            self.loud.update(loud)
            self.loud = {s: v for s, v in self.loud.items() if s >= self.floor}
            self._tally(final)
            self.speeds = (self.speeds + [took / (until - begin)])[-5:]
            self.hindi = got.get('language') == 'hi'
        self._write(final)

    def _skip(self, until):
        """Give up on a stretch: its tail is final now, and the next chunk starts where this one ended."""
        with self.lock:
            tail = [w for w in self.buf if _mid(w) >= self.cut]
            self.holes.append((self.covered_until, until))
            self.skipped_s += until - self.covered_until
            self.cut = self.covered_until
            self.covered_until = until
            self._tally(tail)
        self._write(tail)

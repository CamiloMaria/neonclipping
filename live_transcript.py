"""Rolling transcript of a live recording: audio chunks, the merge of their overlap and the daily transcript files."""
import json
import subprocess
import time
from pathlib import Path

import storage

TRANSCRIPT_DIR = 'transcripts_live'     # never live_*: the recordings clean-up deletes those
OVERLAP = 5.0           # seconds two neighbouring chunks share
MIN_CHUNK = 15.0
MAX_CHUNK = 60.0
LOCK_BUDGET = 15.0      # longest a clip may wait for the chunk being transcribed
KEEP_DAYS = 3
MAX_LAG = 300.0         # behind the recording by more than this, the rolling transcript pauses
DEFAULT_RTF = 0.5       # real-time factor assumed before one is measured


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

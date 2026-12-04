import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import compat   # noqa: F401 - puts a portable FFmpeg on PATH when the system has none
import live_transcript


def tone_ts(out, freq, extra=()):
    """10 s of a sine tone over black video, as MPEG-TS."""
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'sine=frequency={freq}:duration=10',
                    '-f', 'lavfi', '-i', 'color=c=black:s=320x240:d=10:r=25', '-c:v', 'libx264', '-c:a', 'aac',
                    *extra, '-f', 'mpegts', str(out)], check=True, timeout=120)


def peak_hz(samples, rate):
    window = samples[:rate]
    if np.abs(window).max() < 500:
        return 0
    return int(np.argmax(np.abs(np.fft.rfft(window))) * rate / len(window))


def word(text, start, end):
    return {'s': start, 'e': end, 'w': text}


class ExtractTests(unittest.TestCase):
    def extract_pattern(self, offset, start, dur):
        """Tone per second of the extracted window: L = 440 Hz, H = 880 Hz, . = silence, ? = anything else."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tone_ts(tmp / 'a.ts', 440)
            tone_ts(tmp / 'b.ts', 880, ('-output_ts_offset', str(offset), '-muxdelay', '0'))
            (tmp / 'rec.ts').write_bytes((tmp / 'a.ts').read_bytes() + (tmp / 'b.ts').read_bytes())
            out = tmp / 'chunk.wav'
            live_transcript.extract_audio(tmp / 'rec.ts', start, dur, out)
            with wave.open(str(out)) as wav:
                rate = wav.getframerate()
                samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(float)
            hz = {440: 'L', 880: 'H', 0: '.'}
            pattern = ''.join(next((hz[k] for k in hz if abs(peak_hz(samples[i * rate:(i + 1) * rate], rate) - k) <= 30), '?')
                              for i in range(len(samples) // rate))
            with self.assertRaises(RuntimeError):
                live_transcript.extract_audio(tmp / 'missing.ts', 0, 5, tmp / 'x.wav')
            return len(samples) / rate, pattern

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not found')
    def test_extract_keeps_a_reconnect_gap_as_silence(self):
        length, pattern = self.extract_pattern(20, 5, 20)
        self.assertAlmostEqual(length, 20.0, delta=0.1)
        # tones from the second 5 of a (5 s left), the gap, then b from second 13; the edges of a tone may blur
        self.assertEqual(pattern[0:5], 'LLLLL', pattern)
        self.assertEqual(pattern[7:11], '....', pattern)
        self.assertEqual(pattern[14:19], 'HHHHH', pattern)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not found')
    def test_extract_keeps_a_long_reconnect_gap_as_silence(self):
        # a jump over 10 s is a discontinuity for FFmpeg's MPEG-TS demuxer unless it is told otherwise
        length, pattern = self.extract_pattern(40, 5, 40)
        self.assertAlmostEqual(length, 40.0, delta=0.1)
        self.assertEqual(pattern[0:5], 'LLLLL', pattern)
        self.assertEqual(pattern[7:30], '.' * 23, pattern)
        self.assertEqual(pattern[34:39], 'HHHHH', pattern)


class ChunkAndSeamTests(unittest.TestCase):
    def test_chunk_length_fits_the_lock_budget(self):
        self.assertEqual(live_transcript.chunk_length(1.0), 15)
        self.assertEqual(live_transcript.chunk_length(0.25), 60)
        self.assertEqual(live_transcript.chunk_length(0.5), 30)
        self.assertEqual(live_transcript.chunk_length(0), 30)

    def test_seam_word_appears_once(self):
        kept = [word('hola', 26.0, 26.6), word('mundo', 27.4, 28.2)]
        new = [word('hola', 26.05, 26.6), word('mundo', 27.45, 28.2), word('fin', 29.0, 29.5)]
        merged = live_transcript.merge_words(kept, new, (15 + 40) / 2)
        self.assertEqual([w['w'] for w in merged], ['hola', 'mundo', 'fin'])
        self.assertEqual([w['s'] for w in merged], [26.0, 27.45, 29.0])


class DailyFileTests(unittest.TestCase):
    def test_daily_file_line_and_prune(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            live_transcript.append_daily(data, 'sess1', now - 100, [word('hola', 1.234, 1.6), word('café', 2.0, 2.5)], now=now)
            files = list((data / live_transcript.TRANSCRIPT_DIR).glob('*.jsonl'))
            self.assertEqual([f.name for f in files], [time.strftime('%Y-%m-%d', time.localtime(now)) + '.jsonl'])
            lines = files[0].read_text(encoding='ascii').splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertEqual(row['session'], 'sess1')
            self.assertEqual(row['words'][0], {'s': 1.23, 'e': 1.6, 'w': 'hola'})
            self.assertEqual(row['words'][1]['w'], 'café')
            self.assertEqual((row['rec_start'], row['rec_end']), (1.23, 2.5))
            self.assertAlmostEqual(row['wall_start'], now - 100 + 1.23, places=2)
            old = files[0].with_name('2000-01-01.jsonl')
            old.write_text('{}\n')
            os.utime(old, (now - 4 * 86400, now - 4 * 86400))
            outside = data.parent / (data.name + '-outside.jsonl')
            outside.write_text('{}\n')
            os.utime(outside, (now - 4 * 86400, now - 4 * 86400))
            self.addCleanup(outside.unlink)
            try:
                (old.with_name('1999-01-01.jsonl')).symlink_to(outside)
            except OSError:     # no symlink right on this system
                pass
            calls = []
            removed = live_transcript.prune_daily(data, now=now, log=lambda *a: calls.append(a))
            self.assertEqual(removed, 1)
            self.assertFalse(old.exists())
            self.assertTrue(outside.exists())
            self.assertTrue(files[0].exists())
            self.assertEqual(calls, [('', old, 'transcript')])


if __name__ == '__main__':
    unittest.main()

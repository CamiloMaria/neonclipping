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
    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not found')
    def test_extract_keeps_a_reconnect_gap_as_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tone_ts(tmp / 'a.ts', 440)
            tone_ts(tmp / 'b.ts', 880, ('-output_ts_offset', '20', '-muxdelay', '0'))
            (tmp / 'rec.ts').write_bytes((tmp / 'a.ts').read_bytes() + (tmp / 'b.ts').read_bytes())
            out = tmp / 'chunk.wav'
            live_transcript.extract_audio(tmp / 'rec.ts', 5, 20, out)
            with wave.open(str(out)) as wav:
                rate = wav.getframerate()
                samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(float)
            self.assertAlmostEqual(len(samples) / rate, 20.0, delta=0.1)
            second = lambda i: samples[i * rate:(i + 1) * rate]
            near = lambda hz, want: abs(hz - want) <= 30
            self.assertTrue(all(near(peak_hz(second(i), rate), 440) for i in range(0, 5)))
            self.assertTrue(all(peak_hz(second(i), rate) == 0 for i in range(7, 11)))
            self.assertTrue(all(near(peak_hz(second(i), rate), 880) for i in range(14, 19)))
            with self.assertRaises(RuntimeError):
                live_transcript.extract_audio(tmp / 'missing.ts', 0, 5, tmp / 'x.wav')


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
            calls = []
            removed = live_transcript.prune_daily(data, now=now, log=lambda *a: calls.append(a))
            self.assertEqual(removed, 1)
            self.assertFalse(old.exists())
            self.assertTrue(files[0].exists())
            self.assertEqual(calls, [('', old, 'transcript')])


if __name__ == '__main__':
    unittest.main()

"""The rolling transcriber: chunks of the growing recording become a daily transcript, clips can reuse its words, and it pauses when the PC falls behind."""
import contextlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import captions
import live_session
import live_store
import live_transcript

TARGET = ('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')


def tearDownModule():
    left = [t.name for t in threading.enumerate() if t.name.startswith('live-transcript-')]
    assert not left, left


def until(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class FakeSession:
    def __init__(self, t=0.0, t0=1000.0):
        self.id = 'a1b2c3d4' + 'e' * 24
        self.rec = Path('recording.ts')
        self.t0 = t0
        self.t = t
        self.stop_ev = threading.Event()
        self.state = {}

    def now(self):
        return self.t


class Rig:
    """Fake extract and Whisper: word w<n> sits at 0.5 s * n of the recording and lasts 0.3 s; a window returns the words inside it."""
    def __init__(self, factor=0.0, fail_at=()):
        self.windows = []
        self.clock = 0.0
        self.factor = factor
        self.fail_at = list(fail_at)
        self.calls = 0

    def extract(self, rec, start, dur, out_wav):
        self.windows.append((start, dur))

    def whisper(self, wav, language, model, data):
        self.calls += 1
        start, dur = self.windows[-1]
        if start in self.fail_at:
            raise RuntimeError('boom ' + str(wav))
        self.clock += self.factor * dur
        first, last = round(start * 2), round((start + dur - 0.3) * 2)
        words = [{'start': n / 2 - start, 'end': n / 2 + 0.3 - start, 'text': f'w{n}'} for n in range(first, last + 1)]
        return {'words': words, 'language': 'es'}


class TranscriberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name).resolve()

    def build(self, rig=None, sess=None, model=None, **kw):
        rig = rig or Rig()
        sess = sess or FakeSession()
        tr = live_transcript.Transcriber(sess, self.data, 'es', model, whisper=kw.pop('whisper', rig.whisper),
                                         extract=kw.pop('extract', rig.extract), **kw)
        self.addCleanup(lambda: (sess.stop_ev.set(), tr.join(5)))
        return rig, sess, tr

    def daily_words(self):
        out = []
        for path in sorted((self.data / live_transcript.TRANSCRIPT_DIR).glob('*.jsonl')):
            for line in path.read_text(encoding='ascii').splitlines():
                out += [w['w'] for w in json.loads(line)['words']]
        return out

    def test_rolling_words_cover_the_recording_without_seam_loss(self):
        rig, sess, tr = self.build(sess=FakeSession(t=200.0))
        self.assertIs(tr.start(), tr)
        self.assertTrue(until(lambda: tr.covered_until >= 150))
        sess.stop_ev.set()
        tr.join(5)
        self.assertFalse(tr.thread.is_alive())
        seen = self.daily_words() + [w['w'] for w in tr.tail]
        self.assertEqual(seen, [f'w{n}' for n in range(400)])

    def test_words_returns_none_until_covered(self):
        rig, sess, tr = self.build(sess=FakeSession(t=100.0))
        tr.start()
        self.assertTrue(until(lambda: tr.covered_until >= 90))
        self.assertIsNone(tr.words(100, 130))
        sess.t = 200.0
        self.assertTrue(until(lambda: tr.covered_until >= 150))
        got = tr.words(100, 130)
        self.assertIsInstance(got, list)
        self.assertEqual((got[0]['text'], got[0]['start']), ('w200', 0.0))
        self.assertEqual(got[-1]['text'], 'w259')
        self.assertLessEqual(max(w['end'] for w in got), 30.0)

    def test_pauses_when_more_than_five_minutes_behind(self):
        entered, release = threading.Event(), threading.Event()
        rig = Rig()

        def blocked(wav, language, model, data):
            entered.set()
            release.wait(5)
            return rig.whisper(wav, language, model, data)
        rig, sess, tr = self.build(rig, FakeSession(t=40.0), whisper=blocked)
        tr.start()
        self.assertTrue(entered.wait(5))
        sess.t = 400.0
        release.set()
        tr.join(5)
        self.assertFalse(tr.thread.is_alive())
        status = tr.status()
        self.assertIs(status['paused'], True)
        self.assertEqual(status['reason'], 'behind')
        self.assertIs(sess.state['transcript']['paused'], True)
        self.assertEqual(rig.calls, 1)

    def test_failed_chunk_is_counted_and_skipped(self):
        rig, sess, tr = self.build(Rig(fail_at=[25]), FakeSession(t=160.0))
        tr.start()
        self.assertTrue(until(lambda: tr.covered_until >= 150))
        status = tr.status()
        self.assertEqual(status['errors'], 2)
        self.assertGreater(status['skipped_s'], 0)
        self.assertIsNone(tr.words(40, 80))          # the skipped stretch has no words, so a clip must transcribe itself
        sess.stop_ev.set()
        tr.join(5)
        words = self.daily_words() + [w['w'] for w in tr.tail]
        self.assertIn('w180', words)
        self.assertNotIn('w100', words)

    def test_chunk_length_follows_measured_speed(self):
        for factor, length in ((1.0, 15), (0.25, 60)):
            with self.subTest(rtf=factor):
                rig = Rig(factor=factor)
                rig, sess, tr = self.build(rig, FakeSession(t=100.0), clock=lambda: rig.clock)
                tr.start()
                self.assertTrue(until(lambda: tr.covered_until >= 30 + length))
                sess.stop_ev.set()
                tr.join(5)
                self.assertEqual(rig.windows[0], (0.0, 30.0))
                self.assertEqual(rig.windows[1], (25.0, length + live_transcript.OVERLAP))

    def test_default_whisper_gets_the_data_folder(self):
        spy = Mock(return_value={'words': [], 'language': 'es'})
        spec = Mock(return_value='resolved-model')
        rig = Rig()
        sess = FakeSession(t=40.0)
        tr = live_transcript.Transcriber(sess, self.data, 'es', extract=rig.extract)
        self.addCleanup(lambda: (sess.stop_ev.set(), tr.join(5)))
        with patch('captions.run_whisper', spy), patch('captions._spec', spec), patch('captions.warm', Mock()):
            tr.start()
            self.assertTrue(until(lambda: tr.covered_until >= 30))
            sess.stop_ev.set()
            tr.join(5)
        self.assertEqual(spy.call_args.args[3], self.data)
        self.assertEqual(spy.call_args.args[2], 'resolved-model')
        spec.assert_called_once_with('es', None)

    def test_model_is_loaded_before_the_first_chunk_takes_the_gate(self):
        order = []
        spy = Mock(return_value={'words': [], 'language': 'es'})
        orig = captions.GATE.chunk

        @contextlib.contextmanager
        def chunk():
            order.append('chunk')
            with orig():
                yield

        def warm(spec, data):
            order.append(('warm', spec, data, captions.GATE.holder))
        sess = FakeSession(t=40.0)
        tr = live_transcript.Transcriber(sess, self.data, 'es', extract=Rig().extract)
        self.addCleanup(lambda: (sess.stop_ev.set(), tr.join(5)))
        with patch('captions.run_whisper', spy), patch('captions._spec', Mock(return_value='resolved-model')), patch('captions.warm', warm), patch.object(captions.GATE, 'chunk', chunk):
            tr.start()
            self.assertTrue(until(lambda: tr.covered_until >= 30))
            sess.stop_ev.set()
            tr.join(5)
        self.assertEqual(order[:2], [('warm', 'resolved-model', self.data, None), 'chunk'])
        self.assertEqual([o for o in order if o != 'chunk'], [('warm', 'resolved-model', self.data, None)])      # loaded once, not per chunk

    def test_status_carries_no_path(self):
        rig, sess, tr = self.build(sess=FakeSession(t=40.0), model='/home/x/models/foo')
        tr.start()
        self.assertTrue(until(lambda: sess.state.get('transcript', {}).get('covered_until', 0) >= 30))      # the mirror comes after the words are published
        dump = json.dumps(sess.state['transcript'])
        self.assertNotIn(os.sep, dump)
        self.assertNotIn(str(self.data), dump)
        self.assertEqual(tr.status()['model'], 'foo')
        sess.stop_ev.set()
        tr.join(5)

        def failing(rec, start, dur, out):
            raise RuntimeError(f'ffmpeg failed on {self.data}/x.ts')
        rig2, sess2, tr2 = self.build(sess=FakeSession(t=40.0), extract=failing)
        tr2.start()
        self.assertTrue(until(lambda: tr2.errors >= 2))
        dump = json.dumps(tr2.status())
        self.assertNotIn(str(self.data), dump)
        self.assertEqual(tr2.status()['model'], 'default')

    def test_a_crash_is_visible_in_the_status(self):
        def broken(*args, **kw):
            raise ValueError(f'disk trouble at {self.data}/x')
        rig, sess, tr = self.build(sess=FakeSession(t=40.0))
        with patch('live_transcript.append_daily', broken):
            tr.start()
            tr.join(5)
        self.assertFalse(tr.thread.is_alive())
        status = tr.status()
        self.assertEqual((status['paused'], status['reason']), (True, 'error'))
        self.assertEqual(sess.state['transcript'], status)
        self.assertNotIn(str(self.data), json.dumps(status))

    def test_exits_when_stopped_before_recording(self):
        rig, sess, tr = self.build(sess=FakeSession(t0=None))
        tr.start()
        self.assertTrue(tr.thread.is_alive())
        sess.stop_ev.set()
        tr.join(3)
        self.assertFalse(tr.thread.is_alive())
        self.assertEqual(tr.thread.name, 'live-transcript-a1b2c3d4')
        self.assertTrue(tr.thread.daemon)

    def test_levels_follow_the_audio(self):
        rig = Rig()

        def extract(rec, start, dur, out_wav):
            rig.extract(rec, start, dur, out_wav)
            t = np.arange(10 * 16000) / 16000
            tone = (32767 * np.sin(2 * np.pi * 440 * t)).astype('<i2')
            with wave.open(str(out_wav), 'wb') as f:
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(16000)
                f.writeframes(np.zeros(10 * 16000, '<i2').tobytes() + tone.tobytes())
        rig, sess, tr = self.build(rig, extract=extract)
        tr._chunk(Path(self.tmp.name) / 'chunk.wav', 0.0, 30.0)
        self.assertEqual(tr.covered_until, 30.0)
        got = tr.levels(0, 20)
        self.assertEqual(len(got), 20)
        self.assertTrue(all(0 <= v <= 1 for v in got))
        self.assertTrue(all(v < 0.1 for v in got[1:9]), got)
        self.assertTrue(all(v > 0.9 for v in got[11:19]), got)
        self.assertEqual(tr.levels(40, 43), [0.0, 0.0, 0.0])

    def test_levels_stay_aligned_after_the_first_chunk(self):
        rig = Rig()
        signal = np.zeros(70 * 16000, '<i2')
        signal[40 * 16000:50 * 16000] = 32767 * np.sin(2 * np.pi * 440 * np.arange(10 * 16000) / 16000)

        def extract(rec, start, dur, out_wav):
            rig.extract(rec, start, dur, out_wav)
            with wave.open(str(out_wav), 'wb') as f:
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(16000)
                f.writeframes(signal[round(start * 16000):round((start + dur) * 16000)].tobytes())
        rig, sess, tr = self.build(rig, extract=extract)
        wav = Path(self.tmp.name) / 'chunk.wav'
        tr._chunk(wav, 0.0, 30.0)
        tr._chunk(wav, 25.0, 60.0)
        got = dict(enumerate(tr.levels(0, 58)))
        self.assertTrue(all(got[s] > 0.9 for s in range(41, 49)), got)
        self.assertTrue(all(got[s] < 0.1 for s in [*range(30, 39), *range(51, 55)]), got)

    def test_unreadable_audio_keeps_the_chunk(self):
        rig, sess, tr = self.build()
        tr._chunk(Path(self.tmp.name) / 'chunk.wav', 0.0, 30.0)
        self.assertEqual(tr.levels(0, 5), [0.0] * 5)
        self.assertEqual(tr.covered_until, 30.0)
        self.assertEqual(self.daily_words(), [f'w{n}' for n in range(55)])

    def test_spans_skip_holes(self):
        rig, sess, tr = self.build()
        with tr.lock:
            tr.covered_until = 30.0
        tr._skip(45.0)
        with tr.lock:
            tr.covered_until = 90.0
        self.assertEqual(tr.spans(0, 120), [(0, 30), (45, 90)])
        self.assertEqual(tr.spans(50, 60), [(50, 60)])
        self.assertEqual(tr.spans(31, 44), [])
        self.assertEqual(tr.spans(100, 120), [])

    def test_word_count_outlives_the_word_buffer(self):
        rig, sess, tr = self.build()
        wav, cover = Path(self.tmp.name) / 'chunk.wav', 0.0
        while cover < 1000:
            cover = min(1000.0, cover + 40.0)
            tr._chunk(wav, max(0.0, tr.covered_until - live_transcript.OVERLAP), cover)
        self.assertEqual(tr.floor, 1000 - live_transcript.KEEP_WORDS)
        self.assertGreater(tr.buf[0]['s'], 99)
        written = self.daily_words()
        self.assertGreater(len(written), 1900)
        self.assertEqual(tr.word_count(0, 1000), len(written))
        self.assertEqual(tr.word_count(0, 10), 20)
        self.assertEqual(tr.word_count(2000, 2010), 0)


class AppRig(unittest.TestCase):
    """The app module with its data folder and clip database swapped for temporary ones."""
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.base.cleanup()

    def setUp(self):
        A = self.A
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name).resolve()
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)
        for p in (patch.object(A, 'DATA', self.data), patch.object(A, 'STORE', self.store), patch.object(A, 'STORE_TRIED', False),
                  patch('report.log_error'), patch.object(live_session.LiveSession, 'start', lambda self: None), patch('live_moments.Moments.start')):
            p.start()
            self.addCleanup(p.stop)
        A.LIVE.clear()
        self.addCleanup(A.LIVE.clear)


class AppWiring(AppRig):
    def test_start_live_starts_a_transcriber(self):
        A = self.A
        sid = A.start_live(TARGET, {'language': 'auto'})
        sess = A.LIVE[sid]
        tr = sess.transcriber
        self.addCleanup(lambda: (sess.stop_ev.set(), tr.join(5)))
        self.assertIsInstance(tr, live_transcript.Transcriber)
        self.assertTrue(tr.thread.is_alive())
        self.assertIsNone(tr.language)
        self.assertIn('transcript', sess.state)      # in place before the thread runs: /live/<id> serializes the state while the thread starts
        A.LIVE.clear()
        self.store.set_setting('live_transcript', 'off')
        sid = A.start_live(TARGET, {})
        self.assertIsNone(A.LIVE[sid].transcriber)

    def test_the_transcript_key_exists_when_the_session_becomes_visible(self):
        A = self.A
        seen = []

        class Watching(dict):
            def __setitem__(self, key, sess):
                seen.append('transcript' in sess.state)
                super().__setitem__(key, sess)

        self.store.set_setting('live_transcript', 'off')      # the key must not depend on the transcriber starting
        with patch.object(A, 'LIVE', Watching()):
            A.start_live(TARGET, {})
        self.assertEqual(seen, [True])

    def test_janitor_prune_hook_removes_old_transcripts(self):
        from fastapi.testclient import TestClient
        A = self.A
        old = self.data / live_transcript.TRANSCRIPT_DIR / '2020-01-01.jsonl'
        fresh = self.data / live_transcript.TRANSCRIPT_DIR / '2099-01-01.jsonl'
        old.parent.mkdir()
        for path, age in ((old, 4), (fresh, 0)):
            path.write_text('{}\n')
            os.utime(path, (time.time() - age * 86400, time.time() - age * 86400))
        with patch('live_store.start_janitor') as spy:
            with TestClient(A.app):
                pass
        prune = spy.call_args.kwargs['transcripts_prune']
        self.assertEqual(prune(time.time()), 1)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        rows = self.store.deletions()
        self.assertEqual([(r['reason'], r['path']) for r in rows], [('transcript', 'transcripts_live/2020-01-01.jsonl')])


if __name__ == '__main__':
    unittest.main()

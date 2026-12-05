"""The speed test: does this PC keep up with rolling transcription while it renders, and what happens when it does not."""
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import captions
import live_store
import live_transcript

PC = 'http://127.0.0.1:8770'
WIFI = 'http://192.168.1.10:8770'
WAIT = 10.0


def result(ok, model='default'):
    return {'model': model, 'audio_s': 120, 'wall_s': 30.0, 'rtf': 0.25, 'chunk': 60.0, 'net': 3.67, 'ok': ok, 'at': 1.0}


class Qualification(unittest.TestCase):
    def test_qualification_math(self):
        q = live_transcript.qualifies(0.25)
        self.assertEqual(q['chunk'], 60)
        self.assertAlmostEqual(q['net'], 3.667, places=2)
        self.assertTrue(q['ok'])
        q = live_transcript.qualifies(0.6)
        self.assertEqual(q['chunk'], 25)
        self.assertAlmostEqual(q['net'], 1.333, places=2)
        self.assertTrue(q['ok'])
        q = live_transcript.qualifies(0.7)
        self.assertAlmostEqual(q['chunk'], 21.43, places=2)
        self.assertAlmostEqual(q['net'], 1.095, places=2)
        self.assertFalse(q['ok'])
        q = live_transcript.qualifies(0.8)
        self.assertAlmostEqual(q['chunk'], 18.75, places=2)
        self.assertAlmostEqual(q['net'], 0.917, places=2)
        self.assertFalse(q['ok'])


class SpeedRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name).resolve()
        self.source = self.data / 'live_x' / 'recording.ts'
        self.source.parent.mkdir()
        self.source.write_bytes(b'ts')
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)
        self.extract = Mock()
        patcher = patch('live_transcript.extract_audio', self.extract)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.whisper_in, self.render_in = threading.Event(), threading.Event()
        self.overlap = []

    def whisper_stub(self, *a):
        self.whisper_in.set()
        self.overlap.append(('whisper', self.render_in.wait(WAIT)))      # holds until the render started: both are running at once
        return {'words': []}

    def render_stub(self):
        self.overlap.append(('render', self.whisper_in.wait(WAIT)))
        self.render_in.set()

    def test_speed_test_runs_one_render_during_whisper(self):
        render = Mock(side_effect=self.render_stub)
        res = live_transcript.speed_test(self.source, self.data, render=render, whisper=self.whisper_stub, store=self.store)
        self.assertEqual(res['audio_s'], 120)
        self.assertEqual(res['model'], 'default')
        self.assertEqual(set(res), {'model', 'audio_s', 'wall_s', 'rtf', 'chunk', 'net', 'ok', 'at'})
        self.assertEqual(render.call_count, 1)
        self.assertEqual(sorted(self.overlap), [('render', True), ('whisper', True)])
        self.assertEqual(list(self.data.glob('*.words.json')), [])
        self.assertEqual(self.extract.call_args.args[:3], (self.source, 0, 120))
        self.assertFalse(Path(self.extract.call_args.args[3]).parent.exists())      # the scratch folder is gone

    def test_default_path_bypasses_the_cache(self):
        seen = {}

        def spec(language, model):
            seen['spec_holder'] = captions.GATE.holder
            return 'resolved-spec'

        def spy(wav, language=None, model=None, data=None, *rest, **kw):
            seen.update(holder=captions.GATE.holder, in_use=self.store.in_use(self.source), model=model)
            self.whisper_in.set()
            seen['render_ran'] = self.render_in.wait(WAIT)
            return {'words': []}

        render = Mock(side_effect=self.render_stub)
        transcribe = Mock(side_effect=AssertionError('the cache path must not be used'))
        with patch.object(captions, 'run_whisper', spy), patch.object(captions, '_spec', spec), patch.object(captions, 'warm', Mock()), patch.object(captions, 'transcribe', transcribe):
            res = live_transcript.speed_test(self.source, self.data, model='tiny', render=render, store=self.store)
        self.assertEqual(seen['holder'], 'speed test')
        self.assertTrue(seen['in_use'])
        self.assertIsNone(seen['spec_holder'])                  # the model is resolved before the gate is taken
        self.assertEqual(seen['model'], 'resolved-spec')
        self.assertTrue(seen['render_ran'])
        self.assertEqual(res['model'], 'tiny')
        transcribe.assert_not_called()
        self.assertFalse(self.store.in_use(self.source))

    def test_speed_test_loads_the_model_before_timing(self):
        seen = {}

        def warm(spec, data):
            seen.update(holder=captions.GATE.holder, args=(spec, data))
            time.sleep(0.3)      # a cold load, the way a first download would take long

        def spy(wav, language=None, model=None, data=None, *rest, **kw):
            seen['loaded_first'] = 'args' in seen
            self.whisper_in.set()
            self.render_in.wait(WAIT)
            return {'words': []}

        with patch.object(captions, 'run_whisper', spy), patch.object(captions, '_spec', Mock(return_value='resolved-spec')), patch.object(captions, 'warm', warm):
            res = live_transcript.speed_test(self.source, self.data, model='tiny', render=Mock(side_effect=self.render_stub), store=self.store)
        self.assertIsNone(seen['holder'])                       # not while holding the gate
        self.assertEqual(seen['args'], ('resolved-spec', self.data))
        self.assertTrue(seen['loaded_first'])
        self.assertLess(res['wall_s'], 0.15)                    # the load is not part of the measured time


class Warm(unittest.TestCase):
    def test_warm_loads_a_model_once(self):
        load = Mock(return_value='model')
        with patch.dict(captions.MODELS, clear=True), patch.object(captions, '_load', load), patch.dict(sys.modules, {'faster_whisper': Mock()}):
            captions.warm('tiny', Path('d'))
            captions.warm('tiny', Path('d'))
            self.assertEqual(captions.MODELS['tiny'], 'model')
        load.assert_called_once()
        self.assertEqual(load.call_args.args[1:], ('tiny', Path('d')))


    def test_a_loaded_model_does_not_wait_for_another_download(self):
        load = Mock()
        for p in (patch.dict(captions.MODELS, {'tiny': 'model'}, clear=True), patch.object(captions, '_load', load)):
            p.start()
            self.addCleanup(p.stop)
        done = threading.Event()
        worker = threading.Thread(target=lambda: (captions.warm('tiny', Path('d')), done.set()), daemon=True)
        captions.WARM_LOCK.acquire()      # another thread is downloading a different model
        self.addCleanup(worker.join, WAIT)      # cleanups run last-in first: the lock goes before the join, and the patches outlive both
        self.addCleanup(lambda: captions.WARM_LOCK.locked() and captions.WARM_LOCK.release())
        worker.start()
        self.assertTrue(done.wait(WAIT))
        load.assert_not_called()


class Wired(unittest.TestCase):
    """The app with a temporary data folder and clip database; a phone and the PC both reach it."""
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        os.environ['NEONCLIPPING_LAN'] = '1'
        import app as A
        importlib.reload(A)
        cls.A = A
        from fastapi.testclient import TestClient
        cls.lan = patch('phone.lan_ips', return_value=['192.168.1.10'])
        cls.lan.start()
        cls.pc = TestClient(A.app, client=('127.0.0.1', 40001), base_url=PC)
        cls.phone = TestClient(A.app, client=('192.168.1.50', 40000), base_url=WIFI)

    @classmethod
    def tearDownClass(cls):
        cls.lan.stop()
        os.environ.pop('NEONCLIPPING_LAN', None)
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
                  patch('report.log_error'), patch('live_store.start_janitor')):
            p.start()
            self.addCleanup(p.stop)
        A.LIVE.clear()
        self.addCleanup(A.LIVE.clear)
        A.SPEED.update(running=False, last=None, error=None)
        self.addCleanup(self.wait_idle)

    def recording(self, name, age=0):
        path = self.data / name / 'recording.ts'
        path.parent.mkdir()
        path.write_bytes(b'ts')
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def wait_idle(self):
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            state = self.pc.get('/live/speed-test').json()
            if not state.get('running'):
                return state
            time.sleep(0.01)
        self.fail('the speed test never finished')


class SpeedRoutes(Wired):
    def test_failed_test_turns_rolling_transcription_off_on_this_pc(self):
        self.recording('live_a')
        with patch.object(self.A, '_dur', return_value=130.0):
            with patch('live_transcript.speed_test', Mock(return_value=result(False))):
                self.assertEqual(self.pc.post('/live/speed-test', json={}).json(), {'started': True})
                self.wait_idle()
            self.assertEqual(self.store.get_setting('live_transcript'), 'off')
            self.assertEqual(json.loads(self.store.get_setting('speed_test:default'))['ok'], False)
            self.store.set_setting('live_transcript', 'on')
            with patch('live_transcript.speed_test', Mock(return_value=result(True))):
                self.pc.post('/live/speed-test', json={})
                self.wait_idle()
            self.assertEqual(self.store.get_setting('live_transcript'), 'on')
            self.assertEqual(json.loads(self.store.get_setting('speed_test:default'))['ok'], True)
            with patch('live_transcript.speed_test', Mock(return_value=result(False, 'tiny'))):      # not the model rolling transcription uses
                self.pc.post('/live/speed-test', json={'model': 'tiny'})
                self.wait_idle()
            self.assertEqual(self.store.get_setting('live_transcript'), 'on')
            self.store.set_setting('live_model', 'tiny')
            with patch('live_transcript.speed_test', Mock(return_value=result(False, 'tiny'))):
                self.pc.post('/live/speed-test', json={'model': 'tiny'})
                self.wait_idle()
            self.assertEqual(self.store.get_setting('live_transcript'), 'off')

    def test_passing_test_turns_rolling_transcription_back_on(self):
        self.recording('live_a')
        self.store.set_setting('live_transcript', 'off')
        with patch.object(self.A, '_dur', return_value=130.0):
            with patch('live_transcript.speed_test', Mock(return_value=result(True, 'tiny'))):      # not the model rolling transcription uses
                self.pc.post('/live/speed-test', json={'model': 'tiny'})
                self.wait_idle()
            self.assertEqual(self.store.get_setting('live_transcript'), 'off')
            with patch('live_transcript.speed_test', Mock(return_value=result(True))):
                self.pc.post('/live/speed-test', json={})
                self.wait_idle()
            self.assertEqual(self.store.get_setting('live_transcript'), 'on')
            self.store.set_setting('live_transcript', 'off')
            late = Mock(side_effect=lambda *a, **kw: self.A.state.update({'f' * 32: {'status': 'running'}}) or result(True))      # an export starts meanwhile
            self.addCleanup(self.A.state.pop, 'f' * 32, None)
            with patch('live_transcript.speed_test', late):
                self.pc.post('/live/speed-test', json={})
                done = self.wait_idle()
        self.assertTrue(done['last']['void'])
        self.assertEqual(self.store.get_setting('live_transcript'), 'off')      # a void pass proves nothing

    def test_speed_test_refused_while_live(self):
        self.recording('live_a')
        spy = Mock(return_value=result(True))
        with patch.object(self.A, '_dur', return_value=130.0), patch.object(self.A, 'live_busy', return_value=True), patch('live_transcript.speed_test', spy):
            r = self.pc.post('/live/speed-test', json={})
        self.assertEqual(r.status_code, 409)
        spy.assert_not_called()
        self.assertFalse(self.A.SPEED['running'])

    def test_speed_test_refused_while_a_video_export_runs(self):
        self.recording('live_a')
        spy = Mock(return_value=result(True))
        with patch.object(self.A, '_dur', return_value=130.0), patch.dict(self.A.state, {'e' * 32: {'status': 'running'}}), patch('live_transcript.speed_test', spy):
            r = self.pc.post('/live/speed-test', json={})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['detail'], 'Clips are being made. Try again when they finish.')
        spy.assert_not_called()
        self.assertFalse(self.A.SPEED['running'])

    def test_a_video_export_started_meanwhile_voids_the_result(self):
        self.recording('live_a')
        job = 'f' * 32

        def late(*a, **kw):
            self.A.state[job] = {'status': 'running'}      # an export starts while the test runs
            return result(False)

        self.addCleanup(self.A.state.pop, job, None)
        with patch.object(self.A, '_dur', return_value=130.0), patch('live_transcript.speed_test', Mock(side_effect=late)):
            self.pc.post('/live/speed-test', json={})
            done = self.wait_idle()
        self.assertTrue(done['last']['void'])
        self.assertIsNone(self.store.get_setting('live_transcript'))      # kept, but it does not switch rolling transcription off

    def test_speed_test_needs_a_recording(self):
        spy = Mock()
        with patch('live_transcript.speed_test', spy):
            r = self.pc.post('/live/speed-test', json={})
            self.assertEqual((r.status_code, r.json()['detail']), (400, 'Record a live session of at least 2 minutes first.'))
            self.recording('live_short')
            with patch.object(self.A, '_dur', return_value=119.0):      # a recording shorter than 2 minutes is no source
                self.assertEqual(self.pc.post('/live/speed-test', json={}).status_code, 400)
        spy.assert_not_called()

    def test_speed_test_rejects_unknown_models(self):
        self.recording('live_a')
        spy = Mock(return_value=result(True))
        with patch.object(self.A, '_dur', return_value=130.0), patch('live_transcript.speed_test', spy):
            for model in ('Systran/faster-whisper-small', str(self.data / 'model'), '/etc/passwd', 5, '', 0, False, None, []):
                r = self.pc.post('/live/speed-test', json={'model': model})
                self.assertEqual(r.status_code, 400, repr(model))
                self.assertEqual(r.json()['detail'], 'Unknown model.')
        spy.assert_not_called()

    def test_a_session_started_meanwhile_voids_the_result(self):
        self.recording('live_a')
        busy = []

        def late(*a, **kw):
            busy.append(True)      # a session starts while the test runs
            return result(False)

        with patch.object(self.A, '_dur', return_value=130.0), patch.object(self.A, 'live_busy', side_effect=lambda: bool(busy)), patch('live_transcript.speed_test', Mock(side_effect=late)):
            self.pc.post('/live/speed-test', json={})
            done = self.wait_idle()
        self.assertTrue(done['last']['void'])
        self.assertTrue(json.loads(self.store.get_setting('speed_test:default'))['void'])
        self.assertIsNone(self.store.get_setting('live_transcript'))      # kept, but it does not switch rolling transcription off

    def test_pc_reads_the_speed_test_status(self):
        r = self.pc.get('/live/speed-test')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'running': False, 'last': None, 'error': None})
        older, newer = self.recording('live_old', age=60), self.recording('live_new')
        durations = lambda p: 90.0 if 'live_new' in str(p) else 200.0      # the newest one is too short; the older one is the source
        gate, started = threading.Event(), threading.Event()

        def slow(source, data, model=None, **kw):
            started.set()
            gate.wait(WAIT)
            return result(True)

        spy = Mock(side_effect=slow)
        locked, real_source = [], self.A.speed_source
        probe = lambda *a: (locked.append(self.A.SPEED_LOCK.locked()), real_source(*a))[1]      # ffprobe must not run while the lock is held
        with patch.object(self.A, '_dur', side_effect=durations), patch.object(self.A, 'speed_source', probe), patch('live_transcript.speed_test', spy):
            self.pc.post('/live/speed-test', json={})
            self.assertTrue(started.wait(WAIT))
            self.assertTrue(self.pc.get('/live/speed-test').json()['running'])
            self.assertEqual(self.pc.post('/live/speed-test', json={}).status_code, 409)
            gate.set()
            done = self.wait_idle()
        self.assertEqual(spy.call_args.args[0], older)
        self.assertEqual(locked, [False, False])
        self.assertEqual(spy.call_args.kwargs['store'], self.store)
        self.assertEqual(done['last'], result(True))
        self.assertIsNone(done['error'])
        with patch.object(self.A, '_dur', return_value=130.0), patch('live_transcript.speed_test', Mock(side_effect=RuntimeError('ffmpeg said ' + str(newer)))):
            self.pc.post('/live/speed-test', json={})
            failed = self.wait_idle()
        self.assertEqual(set(failed), {'running', 'last', 'error'})
        self.assertIn('RuntimeError', failed['error'])
        self.assertNotIn(str(self.data), failed['error'])

    def test_phone_cannot_reach_the_speed_test(self):
        pairs = {(m, r.path) for r in self.A.app.routes if hasattr(r, 'methods') for m in r.methods}
        self.assertLessEqual({('GET', '/live/speed-test'), ('POST', '/live/speed-test')}, pairs)      # the route walk in the phone tests covers both
        pin = self.pc.get('/phone/status').json()['pin']
        self.assertEqual(self.phone.post('/m/login', json={'pin': pin}).status_code, 200)
        spy = Mock(return_value=result(True))
        with patch('live_transcript.speed_test', spy):
            self.assertEqual(self.phone.get('/live/speed-test').status_code, 403)
            self.assertEqual(self.phone.post('/live/speed-test', json={}).status_code, 403)
        spy.assert_not_called()


if __name__ == '__main__':
    unittest.main()

"""The app-wide health view: what it shows, which problems it ranks first, and when it raises or clears a phone alert."""
import importlib
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import live_health
import live_session
from live_health import Health, usage_text

GB = 1024 ** 3
T = 1_000_000.0
USAGE = dict(day='d', calls=4, attempts=5, tokens_in=100, tokens_out=20, unknown=0, limited=0)


class Clock:
    def __init__(self):
        self.t = T

    def __call__(self):
        return self.t


class Alerts:
    def __init__(self):
        self.calls, self.failure = [], None

    def raise_(self, kind, title, message):
        self.calls.append(('raise_', kind, title, message))

    def clear(self, kind):
        self.calls.append(('clear', kind))

    def setup(self):
        return {'last_failure': self.failure, 'state': 'none', 'text': 'Sin teléfono conectado'}


class Transcriber:
    def __init__(self, words=0):
        self.words, self.asked, self.fresh = words, [], None      # fresh: what status() returns

    def status(self):
        if isinstance(self.fresh, Exception):
            raise self.fresh
        return self.fresh

    def word_count(self, a, b):
        self.asked.append((a, b))
        return self.words


class Watcher:
    def __init__(self):
        self.rows, self.blocked = [], False

    def failing(self):
        return self.rows

    def disk_blocked(self):
        return self.blocked


class Session:
    def __init__(self, clock, rec_for=1000.0, chat_ago=None, words=0, transcribing=True, **state):
        self.clock, self.id = clock, 'a' * 32
        self.t0 = clock.t - rec_for
        self.chat_at = 0.0 if chat_ago is None else clock.t - chat_ago
        self.transcriber = Transcriber(words) if transcribing else None
        self.state = {'status': 'recording', 'clips': [], 'reconnecting': False,
                      'transcript': {'lag': 5.0, 'paused': False, 'model': 'small', 'reason': None} if transcribing else None,
                      'moments': {'producer': 'whole', 'next_pass': clock.t + 300, 'fallback': False, 'fallback_reason': None, 'queued': 1,
                                  'running': 0, 'dropped': {'cap': 2}, 'alive_at': clock.t}}
        self.state.update(state)
        if self.transcriber is not None:
            self.transcriber.fresh = self.state['transcript']

    def now(self):
        return self.clock.t - self.t0


class Base(unittest.TestCase):
    def setUp(self):
        self.clock, self.alerts, self.watcher = Clock(), Alerts(), Watcher()
        self.sessions, self.usage, self.cap, self.free, self.is_limited = [], dict(USAGE), None, 100 * GB, False
        self.gate = SimpleNamespace(holder=None)
        for p in (patch.object(live_session, 'MIN_FREE_GB', 8.0), patch('live_health.report.log_error')):
            p.start()
            self.addCleanup(p.stop)
        self.health = Health(Path('/data'), lambda: list(self.sessions), self.store, self.watcher, self.alerts, lambda now: self.is_limited,
                             clock=self.clock, disk=lambda path: SimpleNamespace(free=self.free), gate=self.gate)

    def store(self, method, *args):
        return self.usage if method == 'usage' else self.cap if method == 'get_setting' else None

    def row(self, name):
        return next(r for r in self.health.status()['rows'] if r['name'] == name)


class Problems(Base):
    def test_order_and_pill(self):
        self.free = 7 * GB
        self.sessions = [Session(self.clock, chat_ago=200, transcript={'lag': 400.0, 'paused': False, 'model': 'small', 'reason': None})]
        s = self.health.status()
        self.assertEqual(s['problems'][:3], ['disk', 'chat', 'transcript'])
        self.assertEqual(s['pill'], {'tone': 'bad', 'text': 'Disco casi lleno: quedan 7 GB', 'more': 2})

    def test_watcher_failure_with_no_session_is_red(self):
        self.watcher.rows = [{'name': 'x', 'since': T - 700, 'error': 'boom'}]
        self.assertEqual(self.health.status()['pill'], {'tone': 'bad', 'text': 'No se puede revisar YouTube', 'more': 0})
        self.watcher.rows = [{'name': 'x', 'since': T - 500, 'error': 'boom'}]
        self.assertEqual(self.health.status()['pill'], {'tone': 'neutral', 'text': 'Sin directo', 'more': 0})

    def test_alert_once_until_clear(self):
        s = Session(self.clock, chat_ago=200)
        self.sessions = [s]
        for _ in range(3):
            self.health.tick()
        self.assertEqual(self.alerts.calls.count(('raise_', 'chat', 'Pegao', 'Chat caído')), 3)      # the sender itself sends once
        self.assertNotIn(('clear', 'chat'), self.alerts.calls)
        s.chat_at = self.clock.t
        self.health.tick()
        self.assertIn(('clear', 'chat'), self.alerts.calls)

    def test_a_new_session_is_not_chat_dead(self):
        self.sessions = [Session(self.clock, rec_for=179)]
        self.assertNotIn('chat', self.health.status()['problems'])
        self.sessions = [Session(self.clock, rec_for=181)]
        self.assertIn('chat', self.health.status()['problems'])

    def test_no_clip_alert_needs_conversation(self):
        s = Session(self.clock, rec_for=7200, chat_ago=1, words=120)
        self.sessions = [s]
        self.assertNotIn('no_clips', self.health.status()['problems'])
        s.transcriber.words = 450
        self.assertIn('no_clips', self.health.status()['problems'])
        self.assertEqual(set(s.transcriber.asked), {(3600.0, 7200.0)})      # session seconds, never wall time
        s.state['clips'] = [{'at': 6000}]
        s.transcriber.asked.clear()
        self.assertNotIn('no_clips', self.health.status()['problems'])

    def test_store_down_still_alerts_and_shows_rows(self):
        self.store = lambda method, *a: None
        self.health.store_call = self.store
        self.sessions = [Session(self.clock, chat_ago=200)]
        s = self.health.tick()
        self.assertEqual(len(s['rows']), 7)
        self.assertIn('Uso de IA: sin datos', self.row('Repaso con IA')['value'])
        self.assertIn('store', s['problems'])
        self.assertIn(('raise_', 'chat', 'Pegao', 'Chat caído'), self.alerts.calls)

    def test_session_without_transcription(self):
        self.sessions = [Session(self.clock, rec_for=7200, chat_ago=1, words=999, transcribing=False)]
        s = self.health.status()
        self.assertEqual(self.row('Transcripción'), {'name': 'Transcripción', 'value': 'Apagada', 'tone': 'neutral'})
        del self.sessions[0].state['moments']      # no finder: that row says so, and the Clips row has no queue to show
        self.assertTrue(self.row('Repaso con IA')['value'].startswith('Apagado · '))
        self.assertFalse({'transcript', 'no_clips'} & set(s['problems']))

    def test_ai_limit_clears_after_recovery(self):
        self.is_limited = True
        self.health.tick()
        self.assertIn(('raise_', 'ai_limit', 'Pegao', 'Límite de IA alcanzado'), self.alerts.calls)
        self.is_limited = False
        self.alerts.calls.clear()
        self.health.tick()
        self.assertIn(('clear', 'ai_limit'), self.alerts.calls)
        self.alerts.calls.clear()
        self.cap, self.usage['calls'] = '2', 2
        self.health.tick()
        self.assertIn(('raise_', 'ai_limit', 'Pegao', 'Límite de IA alcanzado'), self.alerts.calls)

    def test_whisper_busy_and_fallback_are_warnings_only(self):
        self.gate.holder = 'video'
        self.sessions = [Session(self.clock, chat_ago=1)]
        self.sessions[0].state['moments'].update(producer='fallback', fallback=True, fallback_reason='sin modelo')
        s = self.health.tick()
        self.assertEqual((self.row('Transcripción')['tone'], self.row('Repaso con IA')['tone']), ('warn', 'warn'))
        self.assertEqual(self.row('Transcripción')['value'], 'Whisper ocupado con un video')
        self.assertTrue(self.row('Repaso con IA')['value'].startswith('Modo respaldo: sin modelo'))
        self.assertEqual(s['problems'], ['fallback', 'whisper'])
        self.assertEqual(s['pill']['tone'], 'warn')
        self.assertFalse([c for c in self.alerts.calls if c[0] == 'raise_'])
        self.sessions[0].state['moments']['alive_at'] = self.clock.t - 121      # a finder that stopped reporting
        self.assertEqual((self.row('Clips')['value'], self.row('Clips')['tone']), ('Buscador de clips detenido', 'warn'))

    def test_whisper_busy_is_no_problem_while_nothing_records(self):
        self.gate.holder = 'video'      # a desktop video export, with no live session
        s = self.health.status()
        self.assertEqual((s['problems'], s['pill']), ([], {'tone': 'neutral', 'text': 'Sin directo', 'more': 0}))
        self.assertEqual(self.row('Transcripción'), {'name': 'Transcripción', 'value': 'Sin directo', 'tone': 'neutral'})

    def test_a_failing_check_does_not_stop_the_others(self):
        self.watcher.failing = Mock(side_effect=RuntimeError('boom'))
        s = Session(self.clock, chat_ago=200)
        del s.state['moments']['alive_at']      # the Clips row cannot be built
        self.sessions = [s]
        for _ in range(2):
            self.health.tick()
        self.assertIn(('raise_', 'chat', 'Pegao', 'Chat caído'), self.alerts.calls)
        self.assertNotIn(('clear', 'watcher'), self.alerts.calls)      # unknown is neither a recovery nor an alert
        self.assertEqual(self.row('Clips')['value'], 'Sin datos')
        self.assertEqual(live_health.report.log_error.call_args_list, [call('live health', 'RuntimeError'), call('live health', 'KeyError')])

    def test_an_errored_session_alerts_for_an_hour(self):
        self.sessions = [Session(self.clock, status='error')]
        self.health.tick()
        self.assertIn(('raise_', 'session', 'Pegao', 'La sesión falló'), self.alerts.calls)
        self.clock.t += 3599
        self.assertIn('session', self.health.status()['problems'])
        self.clock.t += 2
        self.alerts.calls.clear()
        self.health.tick()
        self.assertIn(('clear', 'session'), self.alerts.calls)
        for later in (3631, 7300):      # the same session, still in error: no second alert
            self.clock.t = T + later
            self.alerts.calls.clear()
            self.health.tick()
            self.assertNotIn('session', [c[1] for c in self.alerts.calls if c[0] == 'raise_'])
            self.assertNotIn('session', self.health.status()['problems'])
        self.sessions = [Session(self.clock, status='error')]
        self.sessions[0].id = 'b' * 32      # a different session failing is new news
        self.health.tick()
        self.assertIn(('raise_', 'session', 'Pegao', 'La sesión falló'), self.alerts.calls)

    def test_finished_sessions_do_not_count_as_fallback_or_reconnecting(self):
        ended = Session(self.clock, status='ended')
        ended.state['moments'].update(producer='fallback', fallback=True, fallback_reason='x')
        stopped = Session(self.clock, status='stopped', reconnecting=True)
        self.sessions = [ended, stopped]
        s = self.health.status()
        self.assertEqual((s['problems'], s['pill']), ([], {'tone': 'neutral', 'text': 'Sin directo', 'more': 0}))

    def test_a_check_that_could_not_run_is_not_all_well(self):
        s = Session(self.clock, chat_ago=1)
        del s.state['moments']['alive_at']
        self.sessions = [s]
        self.assertEqual(self.health.status()['pill'], {'tone': 'neutral', 'text': 'Sin datos', 'more': 0})
        s.state['moments']['alive_at'] = self.clock.t
        self.assertEqual(self.health.status()['pill']['text'], 'Todo bien')

    def test_a_hung_chunk_still_raises_the_lag_alert(self):
        s = Session(self.clock, chat_ago=1)
        self.sessions = [s]
        s.transcriber.fresh = {'lag': 400.0, 'paused': False, 'model': 'small', 'reason': None}      # the snapshot still says 5 s
        self.assertIn('transcript', self.health.status()['problems'])
        self.assertTrue(self.row('Transcripción')['value'].startswith('Atraso 6 min'))
        s.transcriber.fresh = RuntimeError('gone')      # the snapshot is the fallback
        self.assertNotIn('transcript', self.health.status()['problems'])


class Usage(unittest.TestCase):
    def test_usage_text_never_shows_zero_for_unknown(self):
        self.assertEqual(usage_text({'calls': 3, 'attempts': 4, 'unknown': 3, 'tokens_in': 0, 'tokens_out': 0}),
                         'Hoy: 3 llamadas (4 intentos) · tokens: desconocido')
        self.assertTrue(usage_text({'calls': 3, 'attempts': 3, 'unknown': 1, 'tokens_in': 100, 'tokens_out': 20}).endswith('tokens: 120 (+1 sin dato)'))
        self.assertTrue(usage_text({'calls': 0, 'attempts': 0, 'unknown': 0, 'tokens_in': 0, 'tokens_out': 0}).endswith('tokens: 0'))
        self.assertEqual(usage_text(None), 'Uso de IA: sin datos')


class Wired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        import app as A
        importlib.reload(A)
        cls.A = A

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.base.cleanup()

    def setUp(self):
        import llm
        self.llm = llm
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.net = Mock(side_effect=AssertionError('a test must never reach ntfy.sh'))
        for p in (patch.object(self.A, 'DATA', Path(self.tmp.name)), patch.object(self.A, 'ALERTS', None), patch.object(self.A, 'STORE', None),
                  patch.object(self.A, 'STORE_TRIED', False), patch.object(self.A, 'HEALTH', None), patch('live_health._post', self.net),
                  patch.object(self.A.report, 'log_error')):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: self.net.assert_not_called())
        self.addCleanup(lambda: self.A.STORE and self.A.STORE.close())      # runs before the patches are undone

    def test_lifespan_leaves_nothing_running(self):
        from fastapi.testclient import TestClient
        with TestClient(self.A.app):
            self.assertTrue([t for t in threading.enumerate() if t.name == 'live-health'])      # control: it does start
            self.assertIsNotNone(self.A.HEALTH)
        self.assertFalse([t for t in threading.enumerate() if t.name == 'live-health'])
        self.assertIsNone(self.A.HEALTH)
        self.assertIsNone(self.llm.METER)

    def test_health_route(self):
        from fastapi.testclient import TestClient
        pc = TestClient(self.A.app, client=('127.0.0.1', 40001), base_url='http://127.0.0.1:8770')
        idle = pc.get('/live/health')
        self.assertEqual((idle.status_code, idle.json()['pill']['text']), (200, 'Sin directo'))      # no loop running yet
        clock = Clock()
        health = Health(Path(self.tmp.name), lambda: [Session(clock, chat_ago=1)], lambda m, *a: dict(USAGE) if m == 'usage' else None,
                        Watcher(), Alerts(), lambda now: False, clock=clock, disk=lambda p: SimpleNamespace(free=100 * GB),
                        gate=SimpleNamespace(holder=None))
        with patch.object(self.A, 'HEALTH', health), patch('live_health.report.log_error'):
            r = pc.get('/live/health')
        self.assertEqual(r.status_code, 200)       # not taken by /live/{lid}
        j = r.json()
        self.assertEqual(j['pill'], {'tone': 'ok', 'text': 'Todo bien', 'more': 0})
        self.assertEqual([x['name'] for x in j['rows']], ['Grabación', 'Chat', 'Transcripción', 'Repaso con IA', 'Clips', 'Disco', 'Avisos al teléfono'])
        import phone
        self.assertFalse(phone.match('GET', '/live/health', phone.PUBLIC + phone.PHONE))


if __name__ == '__main__':
    unittest.main()

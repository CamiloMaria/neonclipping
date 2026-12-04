"""Phone alerts: the ntfy topic is a secret, one alert goes out per trigger, and a failed send is tried again later."""
import http.server
import importlib
import importlib.util
import json
import os
import re
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.routing import APIRoute

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import live_health
from live_health import Alerts

PC = 'http://127.0.0.1:8770'
WIFI = 'http://192.168.1.10:8770'
ROUTES = (('GET', '/live/alerts'), ('POST', '/live/alerts/code'), ('POST', '/live/alerts/test'), ('POST', '/live/alerts/received'),
          ('GET', '/alerts'))


def app_pairs(app):
    return {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods if m != 'HEAD'}


def leaked(topic, *things):
    """True when the topic shows up in any of the values; a plain bool keeps the secret out of a failure message."""
    return any(topic in str(t) for t in things)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.sleeps = []

    def alerts(self, post, **kw):
        return Alerts(self.tmp.name, post=post, clock=self.clock, sleep=self.sleeps.append, **kw)


class Sending(Base):
    def test_topic_is_secret_and_kept_out_of_urls_and_state(self):
        post = Mock(return_value=200)
        a = self.alerts(post)
        with patch('live_health.secrets.token_urlsafe', wraps=live_health.secrets.token_urlsafe) as gen:
            topic = a.topic(create=True)
        gen.assert_called_once_with(16)
        self.assertTrue(re.fullmatch(r'[A-Za-z0-9_-]{22}', topic))
        self.assertTrue(self.alerts(post).topic() == topic)
        self.assertTrue(a.topic(create=True) == topic)
        self.assertTrue(a.raise_('chat', 'Caído https://example.com/live/abc?x=1 en /home/camilo/clips',
                                 'Ver /home/camilo/clips/a.ts y https://youtube.com/watch?v=zzz'))
        a.thread.join(5)
        url, body, timeout = post.call_args.args
        sent = json.loads(body)
        self.assertTrue(url == 'https://ntfy.sh/')
        self.assertTrue(sent['topic'] == topic)
        self.assertFalse(leaked(topic, url, json.dumps(a.setup()), a.active()))
        self.assertEqual((timeout, sent['priority'], sent['tags']), (live_health.SEND_TIMEOUT, 4, ['warning']))
        self.assertEqual(live_health.SEND_TIMEOUT, 10)
        # links and user names are redacted, in the title and in the message, before anything leaves the PC
        self.assertEqual(sent['title'], 'Caído <link:example.com> en /home/<user>/clips')
        self.assertEqual(sent['message'], 'Ver /home/<user>/clips/a.ts y <link:youtube.com>')
        self.assertFalse(any(raw in body.decode() for raw in ('https://', 'camilo', 'zzz')))
        self.two_callers_create_one_topic()

    def two_callers_create_one_topic(self):
        for i in range(100):
            a = Alerts(Path(self.tmp.name) / f'race{i}')
            gate, got, errors = threading.Barrier(2), [], []

            def create():
                gate.wait()
                try:
                    got.append(a.topic(create=True))
                except Exception as e:
                    errors.append(type(e).__name__)
            threads = [threading.Thread(target=create) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(5)
            self.assertEqual(errors, [])
            self.assertTrue(len(got) == 2 and got[0] == got[1] == a.topic())

    def test_one_alert_per_trigger_until_clear(self):
        post = Mock(return_value=200)
        a = self.alerts(post)
        a.topic(create=True)
        self.assertTrue(a.raise_('chat', 't', 'm'))
        a.thread.join(5)
        self.assertFalse(a.raise_('chat', 't', 'm'))
        self.assertEqual(post.call_count, 1)
        self.assertEqual(a.active(), {'chat'})
        a.clear('chat')
        self.assertEqual(a.active(), set())
        self.assertTrue(a.raise_('chat', 't', 'm'))
        a.thread.join(5)
        self.assertEqual(post.call_count, 2)

    def test_failed_alert_is_sent_again_later(self):
        post = Mock(return_value=500)
        a = self.alerts(post)
        a.topic(create=True)
        self.assertTrue(a.raise_('chat', 't', 'm'))
        a.thread.join(5)
        self.assertEqual(post.call_count, live_health.SEND_TRIES)
        self.assertEqual(self.sleeps, [live_health.SEND_GAP])
        self.assertEqual(live_health.SEND_GAP, 5)
        self.assertEqual(a.active(), set())
        self.clock.now += 30
        self.assertFalse(a.raise_('chat', 't', 'm'))
        self.assertEqual(post.call_count, live_health.SEND_TRIES)
        self.clock.now += 31
        post.return_value = 200
        self.assertTrue(a.raise_('chat', 't', 'm'))
        a.thread.join(5)
        self.assertEqual(a.active(), {'chat'})
        self.assertFalse(a.raise_('chat', 't', 'm'))
        self.assertEqual(post.call_count, live_health.SEND_TRIES + 1)

    def test_failed_send_is_reported_without_the_topic(self):
        from urllib.error import URLError
        post = Mock(side_effect=URLError('boom'))
        a = self.alerts(post)
        topic = a.topic(create=True)
        with patch('report.log_error') as log:
            a.raise_('chat', 't', 'm')
            a.thread.join(5)
            a.test()
            a.thread.join(5)
            state = a.setup()
        self.assertEqual(post.call_count, 2 * live_health.SEND_TRIES)
        self.assertEqual(state['last_failure'], 'URLError')
        self.assertFalse(leaked(topic, json.dumps(state), log.call_args_list))
        post.side_effect, post.return_value = None, 200      # the network is back: a delivered send ends the warning
        a.clear('chat')
        a.raise_('chat', 't', 'm')
        a.thread.join(5)
        self.assertIsNone(a.setup()['last_failure'])

    def test_test_send_and_receipt_copy(self):
        post = Mock(return_value=200)
        a = self.alerts(post)
        a.topic(create=True)
        self.assertEqual(a.setup()['text'], 'Sin teléfono conectado')
        a.test()
        a.thread.join(5)
        self.assertEqual(a.setup()['text'], 'Prueba enviada, ¿te llegó?')
        self.assertEqual(json.loads(post.call_args.args[1])['title'], 'Pegao: aviso de prueba')
        a.received()
        self.assertEqual(a.setup()['text'], 'Teléfono conectado')
        bad = self.alerts(Mock(return_value=500))
        bad.test()
        bad.thread.join(5)
        self.assertEqual(bad.setup()['text'], 'No se pudo enviar: HTTP 500')

    def test_no_topic_no_send(self):
        post = Mock(return_value=200)
        a = self.alerts(post)
        self.assertFalse(a.raise_('chat', 't', 'm'))
        a.test()
        state = a.setup()
        self.assertEqual((state['state'], state['text'], state['last_failure']), ('failed', 'No se pudo enviar: sin código', None))
        post.assert_not_called()


class Local(http.server.BaseHTTPRequestHandler):
    seen = []
    status = 200

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        type(self).seen.append({'method': self.command, 'path': self.path, 'type': self.headers.get('Content-Type'),
                                'body': json.loads(self.rfile.read(n))})
        self.send_response(type(self).status)
        self.send_header('Content-Length', '0')
        self.end_headers()

    do_GET = do_PUT = lambda self: type(self).seen.append({'method': self.command, 'path': self.path, 'body': None})

    def log_message(self, *args):
        pass


class RealPost(Base):
    def serve(self, status):
        handler = type('Handler', (Local,), {'seen': [], 'status': status})
        srv = http.server.HTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return handler, f'http://127.0.0.1:{srv.server_port}/'

    def test_real_post_reaches_the_root_url_as_json(self):
        handler, url = self.serve(200)
        a = self.alerts(None, url=url)
        topic = a.topic(create=True)
        self.assertTrue(a.raise_('chat', 'Título', 'Mensaje'))
        a.thread.join(10)
        self.assertEqual(len(handler.seen), 1)
        got = handler.seen[0]
        self.assertTrue((got['method'], got['path'], got['type']) == ('POST', '/', 'application/json'))
        self.assertEqual(sorted(got['body']), ['message', 'priority', 'tags', 'title', 'topic'])
        self.assertTrue(got['body']['topic'] == topic)
        self.assertFalse(leaked(topic, got['path']))
        bad_handler, bad_url = self.serve(500)
        bad = self.alerts(None, url=bad_url)
        bad.topic(create=True)
        bad.raise_('chat', 't', 'm')
        bad.thread.join(10)
        self.assertEqual(bad.setup()['last_failure'], 'HTTP 500')
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        closed = f'http://127.0.0.1:{s.getsockname()[1]}/'
        s.close()
        gone = self.alerts(None, url=closed)
        gone.topic(create=True)
        gone.raise_('chat', 't', 'm')
        gone.thread.join(10)
        self.assertEqual(gone.setup()['last_failure'], 'URLError')


class Wired(Base):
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
        super().setUp()
        self.net = Mock(side_effect=AssertionError('a test must never reach ntfy.sh'))
        for p in (patch.object(self.A, 'DATA', Path(self.tmp.name)), patch.object(self.A, 'ALERTS', None),
                  patch('live_health._post', self.net)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: self.net.assert_not_called())

    def test_qr_without_segno_shows_the_topic(self):
        with patch.dict(sys.modules, {'segno': None}):
            self.assertIsNone(live_health.qr_svg('ntfy://ntfy.sh/x'))
            r = self.pc.post('/live/alerts/code', json={})
            # segno is imported inside qr_svg only: a fresh copy of the module still loads and works without it
            spec = importlib.util.spec_from_file_location('live_health_probe', ROOT / 'live_health.py')
            probe = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(probe)
            self.assertTrue(probe.Alerts(Path(self.tmp.name) / 'probe').topic(create=True))
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertIsNone(j['qr'])
        self.assertTrue(j['link'] == 'ntfy://ntfy.sh/' + j['topic'])

    def test_alert_routes_are_desktop_only_and_need_a_json_body(self):
        import phone as P
        r = self.pc.post('/live/alerts/code', json={})
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertTrue(j['link'].startswith('ntfy://ntfy.sh/'))
        self.assertIn('<svg', j['qr'])
        self.assertEqual(self.pc.post('/live/alerts/code').status_code, 422)
        self.assertFalse(leaked(j['topic'], json.dumps(self.pc.get('/live/alerts').json())))
        reach = P.PUBLIC + P.PHONE
        for method, path in ROUTES:
            self.assertIn((method, path), app_pairs(self.A.app))
            self.assertFalse(P.match(method, path, reach), (method, path))
            self.assertEqual(self.phone.request(method, path, json={} if method == 'POST' else None).status_code, 403, (method, path))

    def test_alerts_page_is_served(self):
        r = self.pc.get('/alerts')
        self.assertEqual(r.status_code, 200)
        self.assertIn('text/html', r.headers['content-type'])
        for text in ('Mostrar código', 'Enviar aviso de prueba', 'Me llegó', 'Si la PC se apaga, no llegan avisos'):
            self.assertIn(text, r.text)
        calls = [m.start() for m in re.finditer(r'fetch\(', r.text)]
        self.assertTrue(calls)
        for at in calls:
            self.assertRegex(r.text[at:at + 200], r"'Content-Type': 'application/json'")


if __name__ == '__main__':
    unittest.main()

"""Phone alerts for the live stage: a problem reaches the phone through the public ntfy service.

The topic is the only secret: whoever knows it can read and send alerts. It lives in data/ntfy.json and travels only inside the
JSON body of a send; it never goes into a URL, the state, an error log or an exception text.
"""
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import report

NTFY = 'https://ntfy.sh/'
SEND_TIMEOUT, SEND_TRIES, SEND_GAP = 10, 2, 5
RETRY_AFTER = 60
KINDS = ('disk', 'session', 'watcher', 'chat', 'transcript', 'ai_limit', 'no_clips', 'test')
_TOPIC = re.compile(r'[A-Za-z0-9_-]{8,64}')
_TEXT = {'none': 'Sin teléfono conectado', 'sending': 'Enviando prueba…', 'sent': 'Prueba enviada, ¿te llegó?',
         'confirmed': 'Teléfono conectado'}


def _post(url, body, timeout):
    req = urllib.request.Request(url, data=body, headers={'Content-Type': 'application/json', 'User-Agent': 'NeonClipping'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:      # 4xx/5xx raise; the caller wants the code
        return e.code


def qr_svg(text):
    """The QR as inline SVG, or None when segno is not installed (the updater copies code before it runs pip)."""
    try:
        import segno
    except ImportError:
        return None
    return segno.make(text).svg_inline(scale=6)


class Alerts:
    def __init__(self, data, post=None, clock=time.time, sleep=time.sleep, url=NTFY):
        self.path = Path(data) / 'ntfy.json'
        self._post, self._clock, self._sleep, self._url = post or _post, clock, sleep, url
        self._lock = threading.Lock()
        self._topic_lock = threading.Lock()
        self._delivered, self._pending, self._failed = set(), {}, {}      # kind -> sent / in-flight token / time of last failure
        self._test = {'state': 'none', 'error': None, 'sent_at': None}
        self._last_failure = None
        self.thread = None      # the newest send, so a test can wait for it

    def topic(self, create=False):
        with self._topic_lock:      # two callers creating at once must agree on one topic
            try:
                t = json.loads(self.path.read_text(encoding='utf-8')).get('topic')
                if isinstance(t, str) and _TOPIC.fullmatch(t):
                    return t
            except (OSError, ValueError, AttributeError):
                pass
            if not create:
                return None
            t = secrets.token_urlsafe(16)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix='ntfy-', suffix='.tmp')      # unique and 0600
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'topic': t}, f)
            os.replace(tmp, self.path)
            return t

    def setup(self):
        with self._lock:
            s = dict(self._test)
            failure = self._last_failure
        text = 'No se pudo enviar: ' + str(s['error']) if s['state'] == 'failed' else _TEXT[s['state']]
        return {'configured': self.topic() is not None, 'state': s['state'], 'text': text, 'error': s['error'],
                'last_failure': failure, 'sent_at': s['sent_at']}

    def _send(self, title, message):
        """Both tries; returns None when delivered, else '<HTTP code or exception type>'. The topic never leaves this frame."""
        topic = self.topic()      # callers checked that one exists
        body = json.dumps({'topic': topic, 'title': report.redact(title), 'message': report.redact(message), 'priority': 4,
                           'tags': ['warning']}).encode('utf-8')
        failure = None
        for i in range(SEND_TRIES):
            if i:
                self._sleep(SEND_GAP)
            try:
                status = self._post(self._url, body, SEND_TIMEOUT)
            except Exception as e:      # the type only: the text of a network error can carry the URL
                failure = type(e).__name__
                continue
            if isinstance(status, int) and 200 <= status < 300:
                return None
            failure = f'HTTP {status}'
        return failure

    def _start(self, target):
        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()

    def test(self):
        if self.topic() is None:      # nothing was attempted, so last_failure stays as it was
            with self._lock:
                self._test = {'state': 'failed', 'error': 'sin código', 'sent_at': None}
            return
        with self._lock:
            if self._test['state'] == 'sending':
                return
            self._test = {'state': 'sending', 'error': None, 'sent_at': None}

        def run():
            failure = self._send('Pegao: aviso de prueba', 'Si ves esto, los avisos llegan a este teléfono.')
            with self._lock:
                if failure:
                    self._test = {'state': 'failed', 'error': failure, 'sent_at': None}
                    self._last_failure = failure
                else:
                    self._test = {'state': 'sent', 'error': None, 'sent_at': self._clock()}
        self._start(run)

    def received(self):
        with self._lock:
            self._test = {'state': 'confirmed', 'error': None, 'sent_at': self._test['sent_at']}

    def raise_(self, kind, title, message):
        if self.topic() is None:
            return False
        with self._lock:
            failed = self._failed.get(kind)
            if kind in self._delivered or kind in self._pending or (failed is not None and self._clock() - failed < RETRY_AFTER):
                return False
            token = self._pending[kind] = object()

        def run():
            failure = self._send(title, message)
            with self._lock:
                if self._pending.get(kind) is not token:      # cleared meanwhile: forget this result
                    return
                del self._pending[kind]
                if failure:
                    self._failed[kind] = self._clock()
                    self._last_failure = failure
                else:
                    self._failed.pop(kind, None)
                    self._delivered.add(kind)
        self._start(run)
        return True

    def clear(self, kind):
        with self._lock:
            self._delivered.discard(kind)
            self._pending.pop(kind, None)
            self._failed.pop(kind, None)

    def active(self):
        with self._lock:
            return set(self._delivered)

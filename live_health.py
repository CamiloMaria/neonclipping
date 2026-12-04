"""Phone alerts for the live stage: a problem reaches the phone through the public ntfy service.

The topic is the only secret: whoever knows it can read and send alerts. It lives in data/ntfy.json and travels only inside the
JSON body of a send; it never goes into a URL, the state, an error log or an exception text.
"""
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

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
                    self._last_failure = None
        self._start(run)

    def received(self):
        with self._lock:
            self._test = {'state': 'confirmed', 'error': None, 'sent_at': self._test['sent_at']}
            self._last_failure = None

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
                    self._last_failure = None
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


ALERTING = ('disk', 'session', 'watcher', 'chat', 'transcript', 'ai_limit', 'no_clips')
GB = 1024 ** 3
STALLED = 120      # seconds without a sign of life from the clip finder
_PAUSE = {'behind': 'atrasada', 'error': 'con error'}


def usage_text(row):
    if row is None:
        return 'Uso de IA: sin datos'
    calls, unknown = row['calls'], row['unknown']
    if calls and calls == unknown:
        tokens = 'desconocido'      # a sum of zeros would read as "free"
    else:
        tokens = str(row['tokens_in'] + row['tokens_out']) + (f' (+{unknown} sin dato)' if unknown else '')
    return f"Hoy: {calls} llamadas ({row['attempts']} intentos) · tokens: {tokens}"


def _hm(epoch):
    return time.strftime('%H:%M', time.localtime(epoch))


def _span(secs):
    n = int(secs)
    return f'{n} s' if n < 60 else f'{n // 60} min' if n < 3600 else f'{n // 3600} h {n % 3600 // 60} min'


def idle_status(now=None):
    return {'pill': {'tone': 'neutral', 'text': 'Sin directo', 'more': 0}, 'rows': [], 'problems': [], 'refreshed': now or time.time()}


class Health:
    """One view of the whole app (recording, chat, transcript, AI, clips, disk, phone alerts) and the alerts it raises and clears."""

    def __init__(self, data, sessions, store_call, watcher, alerts, limited, clock=time.time, disk=shutil.disk_usage, gate=None):
        self.data, self.sessions, self.store_call, self.watcher = data, sessions, store_call, watcher
        self.alerts, self.limited, self.clock, self.disk, self.gate = alerts, limited, clock, disk, gate
        self._lock = threading.Lock()
        self._logged = set()
        self._errored = {}      # session id -> when its error was first seen; the state carries no end time
        self.halt = threading.Event()
        self.thread = None

    # ---- guards
    def _log(self, e):
        name = type(e).__name__
        with self._lock:
            first = name not in self._logged
            self._logged.add(name)
        if first:
            report.log_error('live health', name)

    def _try(self, fn, default=None, bad=None):
        try:
            return fn()
        except Exception as e:      # one failing check must not hide the others
            self._log(e)
            if bad is not None:
                bad.append(e)
            return default

    # ---- inputs
    def _gather(self):
        now = self.clock()
        unknown = []
        sessions = self._try(lambda: list(self.sessions()), [], unknown)
        rec = [s for s in sessions if self._try(lambda: s.state.get('status') == 'recording', False, unknown)]
        today = time.strftime('%Y-%m-%d', time.localtime(now))
        usage = self._try(lambda: self.store_call('usage', today))
        cap = 0
        if usage is not None:
            try:
                cap = int(self.store_call('get_setting', 'ai_daily_cap') or 0)
            except (ValueError, TypeError):
                pass      # an unreadable cap means off
            except Exception as e:
                self._log(e)
        failed = [getattr(s, 'id', None) or id(s) for s in sessions if self._try(lambda: s.state.get('status') == 'error', False, unknown)]
        with self._lock:
            for key in failed:
                self._errored.setdefault(key, now)
            self._errored = {k: t for k, t in self._errored.items() if k in failed or now - t < 3600}      # a session still in error keeps its stamp, so it alerts once
        gate = self.gate
        if gate is None:
            import captions
            gate = captions.GATE
        return SimpleNamespace(now=now, sessions=sessions, rec=rec, main=rec[0] if rec else None, usage=usage, cap=cap, gate=gate,
                               kinds=set(), texts={}, unknown=bool(unknown))

    def _transcript(self, s):
        """(transcriber, status). The state snapshot only moves after each chunk, so a hung chunk would freeze its lag: ask the transcriber."""
        tr, ts = getattr(s, 'transcriber', None), s.state.get('transcript')
        if tr is None or ts is None:
            return None, None
        return tr, self._try(tr.status, ts)

    @staticmethod
    def _clips_hour(s, n):
        return [c for c in list(s.state.get('clips') or []) if isinstance(c, dict) and not c.get('error') and c.get('at') is not None
                and c['at'] >= n - 3600]

    def _free(self):
        return self.disk(self.data).free / GB

    # ---- problems, in the order they rank
    def _p_disk(self, c):
        import live_session
        free = self._free()
        blocked = getattr(self.watcher, 'disk_blocked', None)
        if free < live_session.MIN_FREE_GB or (blocked and blocked()):
            return f'Disco casi lleno: quedan {int(free)} GB'

    def _p_session(self, c):
        with self._lock:
            stamps = list(self._errored.values())
        if any(c.now - t < 3600 for t in stamps):
            return 'La sesión falló'

    def _p_watcher(self, c):
        failing = getattr(self.watcher, 'failing', None)
        if failing and any(c.now - f['since'] >= 600 for f in failing()):
            return 'No se puede revisar YouTube'

    def _p_reconnecting(self, c):
        if any(s.state.get('reconnecting') for s in c.rec):
            return 'Reconectando la grabación'

    def _p_chat(self, c):
        if any(c.now - max(s.chat_at, s.t0 or 0.0) >= 180 for s in c.rec):
            return 'Chat caído'

    def _p_transcript(self, c):
        for s in c.rec:
            tr, ts = self._transcript(s)
            if tr is not None and (ts['lag'] > 300 or ts['paused']):
                return f"Transcripción atrasada {max(1, round(ts['lag'] / 60))} min"

    def _p_ai_limit(self, c):
        if self.limited(c.now) or (c.cap > 0 and c.usage is not None and c.usage['calls'] >= c.cap):
            return 'Límite de IA alcanzado'

    def _p_no_clips(self, c):
        for s in c.rec:
            tr, ts = self._transcript(s)
            n = s.now()
            if tr is not None and n >= 3600 and not self._clips_hour(s, n) and tr.word_count(n - 3600, n) >= 300:
                return 'Sin clips en 60 minutos'

    def _p_fallback(self, c):
        if any((s.state.get('moments') or {}).get('fallback') for s in c.rec):
            return 'Modo respaldo'

    def _p_whisper(self, c):
        if c.rec and c.gate.holder == 'video':      # a video export with nothing recording is no problem
            return 'Whisper ocupado con un video'

    def _p_alerts(self, c):
        if self.alerts.setup()['last_failure']:
            return 'Aviso no enviado'

    def _p_store(self, c):
        if c.usage is None:
            return 'Base de clips no disponible'

    PROBLEMS = ('disk', 'session', 'watcher', 'reconnecting', 'chat', 'transcript', 'ai_limit', 'no_clips', 'fallback', 'whisper', 'alerts',
                'store')

    # ---- rows
    @staticmethod
    def _tone(c, base, *kinds):
        found = [k for k in kinds if k in c.kinds]
        return 'bad' if any(k in ALERTING for k in found) else 'warn' if found else base

    def _r_recording(self, c):
        s = c.main
        if s is not None:
            value = 'Grabando desde hace ' + _span(s.now())
            if s.state.get('reconnecting'):
                value = c.texts.get('reconnecting', 'Reconectando la grabación')
        else:
            value = 'Sin directo'
        for k in ('session', 'watcher'):
            if k in c.texts:
                value += ' · ' + c.texts[k]
        return value, self._tone(c, 'ok' if s is not None else 'neutral', 'session', 'watcher', 'reconnecting')

    def _r_chat(self, c):
        s = c.main
        if s is None:
            return 'Sin directo', 'neutral'
        last = s.chat_at or 0.0
        value = f'Último mensaje hace {_span(c.now - last)}' if last else 'Sin mensajes todavía'
        return value, self._tone(c, 'ok', 'chat')

    def _r_transcript(self, c):
        if c.rec and c.gate.holder == 'video':
            return 'Whisper ocupado con un video', 'warn'
        s = c.main
        if s is None:
            return 'Sin directo', 'neutral'
        tr, ts = self._transcript(s)
        if tr is None:
            return 'Apagada', 'neutral'
        if ts['paused']:
            value = 'Pausada' + (f" ({_PAUSE[ts['reason']]})" if ts.get('reason') in _PAUSE else '') + f" · modelo {ts['model']}"
        else:
            value = f"Atraso {_span(ts['lag'])} · modelo {ts['model']}"
        return value, self._tone(c, 'ok', 'transcript', 'whisper')

    def _r_review(self, c):
        s = c.main
        m = s.state.get('moments') if s is not None else None
        if s is None:
            head, base = 'Sin directo', 'neutral'
        elif not m:
            head, base = 'Apagado', 'neutral'
        elif m['producer'] == 'fallback':
            head, base = 'Modo respaldo: ' + str(m.get('fallback_reason') or ''), 'warn'
        elif m['producer'] == 'whole':
            head, base = 'Repaso con IA cada 10 min' + (' · próximo a las ' + _hm(m['next_pass']) if m.get('next_pass') else ''), 'ok'
        elif m['producer'] == 'timer':
            head, base = 'Clips por reloj', 'ok'
        else:
            head, base = 'Apagado', 'neutral'
        return head + ' · ' + usage_text(c.usage), self._tone(c, base, 'ai_limit', 'fallback', 'store')

    def _r_clips(self, c):
        s = c.main
        if s is None:
            return 'Sin directo', 'neutral'
        m = s.state.get('moments')
        if m and c.now - m['alive_at'] > STALLED:
            return 'Buscador de clips detenido', 'warn'
        n = s.now()
        clips = self._clips_hour(s, n)
        value = f'{len(clips)} en la última hora'
        if clips:
            value += ' · último a las ' + _hm(s.t0 + max(x['at'] for x in clips))
        if m:
            value += f" · en cola: {m['queued']} · descartados por el tope: {(m.get('dropped') or {}).get('cap', 0)}"
        return value, self._tone(c, 'ok', 'no_clips')

    def _r_disk(self, c):
        return f'{int(self._free())} GB libres', self._tone(c, 'ok', 'disk')

    def _r_alerts(self, c):
        a = self.alerts.setup()
        value = a['text'] + (' · último aviso no enviado' if a['last_failure'] else '')
        return value, self._tone(c, 'ok' if a['state'] == 'confirmed' else 'neutral', 'alerts')

    # ---- the view
    def _evaluate(self):
        c = self._gather()
        failed = set()
        present = []
        for kind in self.PROBLEMS:
            try:
                text = getattr(self, '_p_' + kind)(c)
            except Exception as e:
                self._log(e)
                failed.add(kind)
                continue
            if text:
                present.append(kind)
                c.kinds.add(kind)
                c.texts[kind] = text
        rows = []
        for name, fn in (('Grabación', self._r_recording), ('Chat', self._r_chat), ('Transcripción', self._r_transcript),
                         ('Repaso con IA', self._r_review), ('Clips', self._r_clips), ('Disco', self._r_disk),
                         ('Avisos al teléfono', self._r_alerts)):
            try:
                value, tone = fn(c)
            except Exception as e:
                self._log(e)
                value, tone = 'Sin datos', 'neutral'
                c.unknown = True
            rows.append({'name': name, 'value': value, 'tone': tone})
        if present:
            first = present[0]
            pill = {'tone': 'bad' if first in ALERTING else 'warn', 'text': c.texts[first], 'more': len(present) - 1}
        elif c.unknown or failed:      # a check that could not run is not a clean bill
            pill = {'tone': 'neutral', 'text': 'Sin datos', 'more': 0}
        else:
            pill = {'tone': 'ok', 'text': 'Todo bien', 'more': 0} if c.rec else {'tone': 'neutral', 'text': 'Sin directo', 'more': 0}
        return {'pill': pill, 'rows': rows, 'problems': present, 'refreshed': c.now}, c.texts, failed

    def status(self):
        return self._evaluate()[0]

    def tick(self):
        status, texts, failed = self._evaluate()
        for kind in ALERTING:
            if kind in failed:
                continue      # unknown is neither a new alert nor a recovery
            try:
                if kind in texts:
                    self.alerts.raise_(kind, 'Pegao', texts[kind])
                else:
                    self.alerts.clear(kind)
            except Exception as e:
                self._log(e)
        return status

    # ---- the loop
    def start(self, every=30.0):
        def run():
            while not self.halt.wait(every):      # one period first: start-up work is over before the first look
                try:
                    self.tick()
                except Exception as e:
                    self._log(e)
        self.thread = threading.Thread(target=run, name='live-health', daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.halt.set()
        if self.thread is not None:
            self.thread.join(5)

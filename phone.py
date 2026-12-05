"""Phone remote: use NeonClipping from a phone on the same Wi-Fi.

The heavy work (recording, speech, rendering) always happens on the PC. The phone is a remote control and viewer:
paste a live link, watch the chat-hype meter, press "clip the last 20 s", and play / save the clips.

Safety rules (this opens the tool to your home network, so they are strict):
  * It is OFF unless NeonClipping is started with NEONCLIPPING_LAN=1 (the "Start-NeonClipping-Phone" shortcut).
    Without it the server only listens on 127.0.0.1 and nothing here is reachable.
  * Anything that is not the PC itself needs a 6-digit PIN (shown only on the PC, stored in data/phone.json). After 5 wrong
    tries an address is locked for 10 minutes. A correct PIN gives an HttpOnly cookie.
  * Even with the PIN a phone can only use the exact (method, route) pairs in PUBLIC and PHONE: the live remote and the clips it
    makes. Everything else, including the library, uploads and every /phone route, stays PC-only. The list is checked before the PIN,
    so a stranger learns nothing more than a logged-in phone does.
"""
import hmac
import hashlib
import json
import os
import re
import secrets
import socket
import time
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

LOCAL = ('127.0.0.1', '::1', 'localhost')
LIVE_ID = r'/live/[0-9a-f]{32}'
PUBLIC = (('GET', r'/m'), ('POST', r'/m/login'), ('GET', r'/manifest\.webmanifest'), ('GET', r'/phone-icon\.svg'),
          ('GET', r'/assets/i18n(-es)?\.js'), ('GET', r'/m/bandeja'),
          ('GET', r'/assets/(bandeja-core\.js|bandeja-phone\.js|live\.css)'))     # the pages, the PIN form and their scripts carry no data
PHONE = (('POST', r'/live/start'), ('GET', r'/live-active'), ('GET', LIVE_ID), ('POST', LIVE_ID + r'/(clip-now|stop)'),
         ('GET', r'/media/[A-Za-z0-9]{1,64}'), ('GET', r'/live/inbox'), ('GET', r'/live/inbox/items'),
         ('POST', r'/live/inbox/[0-9a-f]{32}/review'))
MAX_TRIES, LOCK_SECONDS = 5, 600
COOKIE = 'nc_phone'


def is_local(host):
    return host in LOCAL or str(host).startswith('127.')


def match(method, path, table):
    method = 'GET' if method == 'HEAD' else method
    return any(m == method and re.fullmatch(rx, path) for m, rx in table)


def host_allowed(host_header, lan):
    """True when the Host header names this PC. The port is ignored: the name is what defeats DNS rebinding."""
    host = (host_header or '').strip().lower()
    if host.startswith('['):
        host, _, rest = host[1:].partition(']')
        if rest and not (rest.startswith(':') and rest[1:].isdigit()):
            return False
    elif host.count(':') == 1:
        host = host.split(':')[0]
    return host in LOCAL or (lan and host in lan_ips())


def origin_ok(method, origin, base_url):
    """Writes must come from this same site. A request with no Origin is not a browser page, so it passes."""
    return method in ('GET', 'HEAD', 'OPTIONS') or origin is None or origin == base_url.rstrip('/')


def lan_enabled():
    return os.environ.get('NEONCLIPPING_LAN') == '1'


def lan_ips():
    """Private IPv4 addresses of this PC (what a phone on the same Wi-Fi would type)."""
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('10.255.255.255', 1))                 # no packet is sent; it only picks the outgoing interface
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out = []
    for ip in found:
        parts = ip.split('.')
        private = ip.startswith(('10.', '192.168.')) or (ip.startswith('172.') and len(parts) > 1 and 16 <= int(parts[1]) <= 31)
        if private and ip not in out:
            out.append(ip)
    return out


def attach(app, data, root):
    store = Path(data) / 'phone.json'
    fails = {}          # ip -> [count, first_time]

    def load():
        try:
            j = json.loads(store.read_text(encoding='utf-8'))
            if isinstance(j, dict) and j.get('pin') and j.get('salt'):
                return j
        except (OSError, ValueError):
            pass
        return new_pin()

    def new_pin():
        j = {'pin': f'{secrets.randbelow(10**6):06d}', 'salt': secrets.token_hex(16)}
        tmp = store.with_suffix('.tmp')
        tmp.write_text(json.dumps(j), encoding='utf-8')
        tmp.replace(store)
        return j

    def token(j):
        return hmac.new(j['salt'].encode(), j['pin'].encode(), hashlib.sha256).hexdigest()

    def authed(request):
        got = request.cookies.get(COOKIE, '')
        return bool(got) and hmac.compare_digest(got, token(load()))

    def port_of(request):
        return os.environ.get('NEONCLIPPING_PORT') or str(request.url.port or 8770)

    @app.middleware('http')
    async def gate(request: Request, call_next):
        if not host_allowed(request.headers.get('host', ''), lan_enabled()):
            return JSONResponse({'detail': f'Open the app at http://127.0.0.1:{port_of(request)}.'}, status_code=403)
        if not origin_ok(request.method, request.headers.get('origin'), str(request.base_url)):
            return JSONResponse({'detail': 'Blocked a request from another website.'}, status_code=403)
        host = request.client.host if request.client else ''
        if is_local(host):
            return await call_next(request)
        if not lan_enabled():
            return JSONResponse({'detail': 'Phone access is off on this computer.'}, status_code=403)
        if match(request.method, request.url.path, PUBLIC):
            return await call_next(request)
        if not match(request.method, request.url.path, PHONE):
            return JSONResponse({'detail': 'This is only available on the PC.'}, status_code=403)
        if not authed(request):
            return JSONResponse({'detail': 'Enter the PIN shown on the PC.'}, status_code=401)
        return await call_next(request)

    @app.get('/m')
    def mobile_page():
        return HTMLResponse((Path(root) / 'mobile.html').read_text(encoding='utf-8'))

    @app.post('/m/login')
    def login(b: dict, request: Request):
        ip = request.client.host if request.client else '?'
        count, first = fails.get(ip, [0, time.time()])
        if count >= MAX_TRIES and time.time() - first < LOCK_SECONDS:
            raise HTTPException(429, 'Too many wrong PINs. Try again in a few minutes.')
        if time.time() - first >= LOCK_SECONDS:
            count, first = 0, time.time()
        j = load()
        if not hmac.compare_digest(str(b.get('pin', '')).strip(), j['pin']):
            fails[ip] = [count + 1, first]
            raise HTTPException(401, 'Wrong PIN.')
        fails.pop(ip, None)
        resp = JSONResponse({'ok': True})
        resp.set_cookie(COOKIE, token(j), httponly=True, samesite='lax', max_age=30 * 24 * 3600)
        return resp

    @app.get('/phone/status')
    def status(request: Request):
        host = request.client.host if request.client else ''
        if not is_local(host):
            raise HTTPException(403, 'This is only available on the PC.')
        port = port_of(request)
        on = lan_enabled()
        return {'enabled': on, 'port': port, 'urls': [f'http://{ip}:{port}/m' for ip in lan_ips()] if on else [], 'pin': load()['pin'] if on else None}

    @app.post('/phone/newpin')
    def newpin(request: Request):
        host = request.client.host if request.client else ''
        if not is_local(host):
            raise HTTPException(403, 'This is only available on the PC.')
        return {'pin': new_pin()['pin']}

    @app.get('/manifest.webmanifest')
    def manifest():
        return JSONResponse({'name': 'NeonClipping', 'short_name': 'NeonClip', 'start_url': '/m', 'scope': '/', 'display': 'standalone',
                             'background_color': '#0b0912', 'theme_color': '#0b0912',
                             'icons': [{'src': '/phone-icon.svg', 'sizes': 'any', 'type': 'image/svg+xml', 'purpose': 'any'}]},
                            media_type='application/manifest+json')

    @app.get('/phone-icon.svg')
    def icon():
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><rect width='64' height='64' rx='14' fill='#0b0912'/>"
               "<text x='8' y='46' font-family='Impact,Arial Black' font-size='38' fill='#ff4ba5'>N</text>"
               "<path d='M34 40 L52 22 M40 22 H52 V34' stroke='#58e8f7' stroke-width='5' fill='none' stroke-linecap='round'/></svg>")
        return Response(svg, media_type='image/svg+xml')

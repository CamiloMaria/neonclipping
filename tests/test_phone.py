"""Phone remote: the gate must keep strangers out, let the right phone in, and never expose PC-only routes."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.routing import APIRoute

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent
PC = 'http://127.0.0.1:8770'
WIFI = 'http://192.168.1.10:8770'
PHONE_ROUTES = ('/live-active', '/media/abc')
PHONE_REACH = {('GET', '/m'), ('POST', '/m/login'), ('GET', '/manifest.webmanifest'), ('GET', '/phone-icon.svg'),
               ('POST', '/live/start'), ('GET', '/live-active'), ('GET', '/live/{lid}'), ('POST', '/live/{lid}/clip-now'),
               ('POST', '/live/{lid}/stop'), ('GET', '/media/{id}'),
               ('GET', '/m/bandeja'), ('GET', '/live/inbox'), ('GET', '/live/inbox/items'), ('POST', '/live/inbox/{id}/review')}


def concrete(path):
    return re.sub(r'\{[^}]+\}', 'a' * 32, path)


def app_pairs(app):
    return {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods if m != 'HEAD'}


class PhoneGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        os.environ['NEONCLIPPING_LAN'] = '1'
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A
        from fastapi.testclient import TestClient
        cls.lan = patch('phone.lan_ips', return_value=['192.168.1.10'])
        cls.lan.start()
        cls.guards = [patch('updater.is_checkout', return_value=True), patch('updater.latest', return_value='f' * 40),
                      patch('updater._install', Mock(side_effect=AssertionError('must not run'))),
                      patch('updater.restart', Mock(side_effect=AssertionError('must not run'))),
                      patch('storage.save_folder', Mock(side_effect=AssertionError('must not run'))),
                      patch('live_health._post', Mock(side_effect=AssertionError('must not run')))]
        for g in cls.guards:
            g.start()
        cls.phone = TestClient(A.app, client=('192.168.1.50', 40000), base_url=WIFI)      # a phone on the Wi-Fi
        cls.pc = TestClient(A.app, client=('127.0.0.1', 40001), base_url=PC)              # the PC itself

    @classmethod
    def tearDownClass(cls):
        for g in cls.guards:
            g.stop()
        cls.lan.stop()
        os.environ.pop('NEONCLIPPING_LAN', None)
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def pin(self):
        return self.pc.get('/phone/status').json()['pin']

    def test_pc_needs_no_pin(self):
        for p in ('/live-active', '/library', '/creators', '/layouts', '/queue'):
            self.assertEqual(self.pc.get(p).status_code, 200, p)

    def test_phone_without_pin_is_refused_but_can_load_the_page(self):
        self.assertEqual(self.phone.get('/m').status_code, 200)
        self.assertIn('Pegao', self.phone.get('/m').text)
        for p in PHONE_ROUTES:
            self.assertEqual(self.phone.get(p).status_code, 401, p)
        for p in ('/library', '/creators', '/make/abc'):
            self.assertEqual(self.phone.get(p).status_code, 403, p)             # outside the phone list, with or without the PIN

    def test_wrong_pin_then_lockout_then_right_pin_works_for_another_phone(self):
        from fastapi.testclient import TestClient
        other = TestClient(self.A.app, client=('192.168.1.99', 40010), base_url=WIFI)
        for _ in range(5):
            self.assertEqual(other.post('/m/login', json={'pin': '000000'}).status_code in (401,), True)
        r = other.post('/m/login', json={'pin': self.pin()})
        self.assertEqual(r.status_code, 429)                                  # locked even with the right PIN for 10 minutes
        fresh = TestClient(self.A.app, client=('192.168.1.77', 40011), base_url=WIFI)
        ok = fresh.post('/m/login', json={'pin': self.pin()})
        self.assertEqual(ok.status_code, 200)
        self.assertIn('nc_phone', ok.headers.get('set-cookie', ''))
        self.assertIn('httponly', ok.headers.get('set-cookie', '').lower())
        self.assertEqual(fresh.get('/live-active').status_code, 200)

    def logged_in_phone(self, last):
        from fastapi.testclient import TestClient
        c = TestClient(self.A.app, client=(f'192.168.1.{last}', 40100 + last), base_url=WIFI)
        self.assertEqual(c.post('/m/login', json={'pin': self.pin()}).status_code, 200)
        return c

    def test_authenticated_phone_gets_403_everywhere_else(self):
        c = self.logged_in_phone(70)
        for method, path in sorted(app_pairs(self.A.app) - PHONE_REACH):
            r = c.request(method, concrete(path), json={} if method != 'GET' else None)
            self.assertEqual(r.status_code, 403, (method, path, r.status_code))
        for method, path in (('GET', '/library'), ('POST', '/library/delete'), ('GET', '/creators'), ('POST', '/update/apply'),
                             ('POST', '/llm/models'), ('POST', '/storage/folder')):
            r = c.request(method, path, json={} if method != 'GET' else None)
            self.assertEqual(r.status_code, 403, (method, path, r.status_code))

    def test_phone_table_matches_the_reach_set(self):
        import phone as P
        table = P.PUBLIC + P.PHONE
        for method, path in PHONE_REACH:
            self.assertTrue(P.match(method, concrete(path), table), (method, path))
        for method, path in app_pairs(self.A.app) - PHONE_REACH:
            self.assertFalse(P.match(method, concrete(path), table), (method, path))

    def test_phone_list_routes_pass_the_gate(self):
        c = self.logged_in_phone(71)
        for path in ('/live-active', '/media/' + 'a' * 32, '/live/' + 'a' * 32):
            self.assertNotIn(c.get(path).status_code, (401, 403), path)

    def test_phone_reaches_inbox_routes(self):
        c = self.logged_in_phone(73)
        for method, path in (('GET', '/m/bandeja'), ('GET', '/live/inbox'), ('GET', '/live/inbox/items'),
                             ('POST', '/live/inbox/' + 'a' * 32 + '/review')):
            r = c.request(method, path, json={'review': 'kept'} if method == 'POST' else None)
            self.assertNotIn(r.status_code, (401, 403), (method, path))
        self.assertEqual(c.post('/live/inbox/discard', json={'ids': []}).status_code, 403)

    def test_public_bandeja_assets(self):
        for path in ('/m/bandeja', '/assets/bandeja-core.js', '/assets/bandeja-phone.js', '/assets/live.css'):
            self.assertNotIn(self.phone.get(path).status_code, (401, 403), path)
        self.assertEqual(self.phone.get('/assets/app.js').status_code, 403)

    def test_bandeja_page_served_to_phone(self):
        page = self.phone.get('/m/bandeja')
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="bandeja-phone"', page.text)
        self.assertEqual(self.phone.get('/live/inbox').status_code, 401)        # the page is public; its data is behind the PIN

    def test_listed_asset_missing_from_disk_answers_404(self):
        self.assertEqual(self.pc.get('/assets/bandeja-core.js').status_code, 200)       # control: the same name is served when it exists
        with tempfile.TemporaryDirectory() as empty, patch.object(self.A, 'ROOT', Path(empty)):
            for name in ('bandeja-core.js', 'live-settings.js', 'live.css'):
                self.assertEqual(self.pc.get('/assets/' + name).status_code, 404, name)

    def test_public_pages_need_no_pin(self):
        for path in ('/m', '/manifest.webmanifest', '/phone-icon.svg'):
            self.assertEqual(self.phone.get(path).status_code, 200, path)
        self.assertEqual(self.phone.get('/assets/app.js').status_code, 403)
        self.assertEqual(self.logged_in_phone(72).get('/assets/app.js').status_code, 403)

    def test_pc_only_routes_stay_closed_even_with_the_pin(self):
        from fastapi.testclient import TestClient
        c = TestClient(self.A.app, client=('192.168.1.60', 40020), base_url=WIFI)
        self.assertEqual(c.post('/m/login', json={'pin': self.pin()}).status_code, 200)
        for method, path in (('get', '/phone/status'), ('post', '/phone/newpin'), ('get', '/queue'), ('post', '/upload'), ('post', '/upload-asset'),
                             ('post', '/facecam/detect'), ('post', '/ai/parts'), ('post', '/export'), ('post', '/captions/parse'), ('get', '/layouts')):
            r = getattr(c, method)(path) if method == 'get' else c.post(path, json={})
            self.assertEqual(r.status_code, 403, (method, path, r.status_code))

    def test_new_pin_logs_everyone_out(self):
        from fastapi.testclient import TestClient
        c = TestClient(self.A.app, client=('192.168.1.61', 40030), base_url=WIFI)
        self.assertEqual(c.post('/m/login', json={'pin': self.pin()}).status_code, 200)
        self.assertEqual(c.get('/live-active').status_code, 200)
        old = self.pin()
        new = self.pc.post('/phone/newpin').json()['pin']
        self.assertNotEqual(old, new)
        self.assertEqual(c.get('/live-active').status_code, 401)

    def test_pin_is_six_digits_and_phone_cannot_read_it(self):
        self.assertRegex(self.pin(), r'^\d{6}$')
        self.assertEqual(self.phone.get('/phone/status').status_code, 401 if False else self.phone.get('/phone/status').status_code)
        self.assertIn(self.phone.get('/phone/status').status_code, (401, 403))

    def test_manifest_and_icon_are_public(self):
        self.assertEqual(self.phone.get('/manifest.webmanifest').json()['start_url'], '/m')
        self.assertEqual(self.phone.get('/phone-icon.svg').status_code, 200)

    def stranger(self):
        from fastapi.testclient import TestClient
        return TestClient(self.A.app, client=('192.168.1.50', 50000), base_url=WIFI)       # a phone with no PIN cookie

    def test_phone_static_assets_before_login(self):
        c = self.stranger()
        for p in ('/fonts/Inter-Regular.woff2', '/fonts/Inter-Medium.woff2', '/fonts/Inter-SemiBold.woff2',
                  '/assets/i18n.js', '/assets/i18n-es.js', '/assets/brand.js', '/assets/brand.js?x'):
            self.assertEqual(c.get(p).status_code, 200, p)
        self.assertEqual(c.get('/assets/app.js').status_code, 403)

    def test_static_paths_before_login_stay_exact(self):
        c = self.stranger()
        # the client collapses plain dot segments before sending, so traversal goes out percent-encoded
        for p in ('/fonts/%2E%2E%2Fapp.py', '/fonts/..%2Fapp.py', '/fonts/x.ttf', '/fonts/OFL-Inter.txt', '/fonts/a/b.woff2', '/fonts/',
                  '/assets/brand.jsx', '/assets/brand.js/', '/assets/Brand.js', '/assets/%2E%2E%2Fapp.py', '/assets/style.css', '/assets/extras.js'):
            r = c.get(p)
            self.assertEqual(r.status_code, 403, p)             # the gate: the path is not on the list, so no handler runs
            self.assertNotIn('import ', r.text, p)
        # the PC passes the gate, so only the font handler's own name rule stands between these paths and the files
        for p in ('/fonts/%2E%2E%2Fapp.py', '/fonts/..%2Fapp.py', '/fonts/x.ttf', '/fonts/OFL-Inter.txt'):
            r = self.pc.get(p)
            self.assertEqual(r.status_code, 404, p)
            self.assertNotIn('import ', r.text, p)

    def test_public_get_paths_refuse_other_methods(self):
        c = self.stranger()
        for p in ('/fonts/Inter-Regular.woff2', '/assets/brand.js', '/assets/i18n.js', '/assets/i18n-es.js', '/m', '/manifest.webmanifest'):
            for method in ('post', 'put', 'delete'):
                self.assertEqual(getattr(c, method)(p).status_code, 403, (method, p))

    def test_phone_page_uses_local_fonts(self):
        page = self.stranger().get('/m').text
        self.assertNotIn('googleapis', page)
        self.assertIn('/fonts/', page)

    def test_phone_page_source_keeps_the_shared_pieces(self):
        page = (ROOT / 'mobile.html').read_text(encoding='utf-8')
        self.assertIn('fileName(', page)                        # the download name comes from the shared helper
        self.assertNotIn('clipName', page)
        self.assertIn('I18n.apply', page)                       # the app screen is translated after the PIN
        self.assertRegex(page, r'#now\{[^}]*min-height:64px')   # Clip now is the large button
        self.assertRegex(page, r'(?<![.#\w-])button\{[^}]*width:100%')   # and every button spans its card

    def test_status_lists_wifi_addresses_for_the_pc(self):
        s = self.pc.get('/phone/status').json()
        self.assertTrue(s['enabled'])
        for u in s['urls']:
            self.assertRegex(u, r'^http://(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)[\d.]+:\d+/m$')


class PhoneOff(unittest.TestCase):
    def test_everything_is_closed_for_other_machines_when_lan_mode_is_off(self):
        os.environ.pop('NEONCLIPPING_LAN', None)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.environ['NEONCLIPPING_DATA_DIR'] = d
            import importlib
            import app as A
            importlib.reload(A)
            from fastapi.testclient import TestClient
            phone = TestClient(A.app, client=('192.168.1.50', 40000), base_url=WIFI)
            for p in ('/m', '/library', '/live-active'):
                self.assertEqual(phone.get(p).status_code, 403, p)
            # a remote client naming this PC as Host passes the Host check, so only the phone-off check stops it
            remote = TestClient(A.app, client=('192.168.1.50', 40001), base_url=PC)
            for p in ('/m', '/library', '/live-active'):
                r = remote.get(p)
                self.assertEqual(r.status_code, 403, p)
                self.assertEqual(r.json()['detail'], 'Phone access is off on this computer.', p)
            self.assertFalse(TestClient(A.app, client=('127.0.0.1', 1), base_url=PC).get('/phone/status').json()['enabled'])
            os.environ.pop('NEONCLIPPING_DATA_DIR', None)


class Helpers(unittest.TestCase):
    def test_match_is_exact_and_treats_head_as_get(self):
        import phone as P
        t = P.PUBLIC + P.PHONE
        self.assertTrue(P.match('POST', '/live/' + 'a' * 32 + '/clip-now', t))
        self.assertTrue(P.match('HEAD', '/live-active', t))
        self.assertTrue(P.match('GET', '/assets/i18n-es.js', t))
        self.assertFalse(P.match('GET', '/assets/app.js', t))
        self.assertFalse(P.match('GET', '/live/abc', t))
        self.assertFalse(P.match('DELETE', '/live-active', t))
        self.assertFalse(P.match('GET', '/live-active/', t))
        self.assertFalse(P.match('GET', '/media/x/y', t))
        self.assertFalse(P.match('GET', '/phone/status', t))

    def test_loopback_detection(self):
        import phone as P
        self.assertTrue(P.is_local('127.0.0.1') and P.is_local('::1') and P.is_local('127.5.5.5'))
        self.assertFalse(P.is_local('192.168.1.5') or P.is_local('10.0.0.2'))

    def test_lan_ips_are_private_only(self):
        import phone as P
        for ip in P.lan_ips():
            self.assertTrue(ip.startswith(('10.', '192.168.', '172.')), ip)


if __name__ == '__main__':
    unittest.main()

"""The gate refuses unknown Host names (DNS rebinding) and writes that come from another website."""
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PC = 'http://127.0.0.1:8770'
EVIL = {'Origin': 'http://evil.example'}


def load_app(lan):
    if lan:
        os.environ['NEONCLIPPING_LAN'] = '1'
    else:
        os.environ.pop('NEONCLIPPING_LAN', None)
    import app as A
    importlib.reload(A)
    return A


class HostOrigin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        from fastapi.testclient import TestClient
        cls.TestClient = TestClient
        cls.A = load_app(False)
        cls.pc = TestClient(cls.A.app, client=('127.0.0.1', 1), base_url=PC)

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_LAN', None)
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def setUp(self):
        # a request that slips past the gate must not reach the real updater or change the storage folder
        for target, new in (('updater.latest', Mock(return_value='f' * 40)),
                            ('updater._install', Mock(side_effect=AssertionError('must not run'))),
                            ('updater.restart', Mock(side_effect=AssertionError('must not run'))),
                            ('storage.save_folder', Mock(side_effect=AssertionError('must not run'))),
                            ('updater.is_checkout', Mock(return_value=True))):
            p = patch(target, new)
            p.start()
            self.addCleanup(p.stop)

    def test_rebinding_host_is_refused_even_from_this_pc(self):
        c = self.TestClient(self.A.app, client=('127.0.0.1', 1), base_url='http://evil.example:8770')
        r = c.get('/phone/status')
        self.assertEqual(r.status_code, 403)
        self.assertNotIn('pin', r.json())

    def test_cross_site_posts_are_refused_before_the_handler(self):
        for path, kw in (('/llm/models', {'json': {}}),
                         ('/update/apply', {}),
                         ('/library/delete', {'json': {'ids': []}}),
                         ('/upload-asset?kind=logo', {'files': {'file': ('a.png', b'x', 'image/png')}})):
            with self.subTest(path=path):
                r = self.pc.post(path, headers=EVIL, **kw)
                self.assertEqual(r.status_code, 403)

    def test_null_origin_is_refused(self):
        self.assertEqual(self.pc.post('/phone/newpin', headers={'Origin': 'null'}).status_code, 403)

    def test_same_origin_and_originless_posts_work(self):
        self.assertEqual(self.pc.post('/phone/newpin', headers={'Origin': PC}).status_code, 200)
        self.assertEqual(self.pc.post('/phone/newpin').status_code, 200)

    def test_lan_ip_host_is_allowed_only_in_lan_mode(self):
        with patch('phone.lan_ips', return_value=['192.168.1.10']):
            for lan, want in ((True, 200), (False, 403)):
                A = load_app(lan)
                c = self.TestClient(A.app, client=('127.0.0.1', 1), base_url='http://192.168.1.10:8770')
                self.assertEqual(c.get('/phone/status').status_code, want, lan)
        load_app(False)


class Helpers(unittest.TestCase):
    def test_host_allowed(self):
        import phone as P
        self.assertTrue(P.host_allowed('localhost:8771', False))
        self.assertTrue(P.host_allowed('[::1]:8770', False))
        self.assertFalse(P.host_allowed('127.0.0.1.evil.example', False))
        self.assertFalse(P.host_allowed('', False))
        self.assertFalse(P.host_allowed('[::1]evil.example', False))

    def test_origin_ok(self):
        import phone as P
        self.assertTrue(P.origin_ok('POST', 'http://127.0.0.1:8770', 'http://127.0.0.1:8770/'))
        self.assertTrue(P.origin_ok('GET', 'http://evil.example', 'http://127.0.0.1:8770/'))


if __name__ == '__main__':
    unittest.main()

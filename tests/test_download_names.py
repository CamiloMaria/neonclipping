"""Download names: the server names subtitle files with the same rule as brand.js fileName, from the clip record's own title."""
import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CASES = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'download-names.json').read_text(encoding='utf-8'))


class DownloadName(unittest.TestCase):
    def test_shared_cases_match_the_browser_rule(self):
        from downloads import download_name
        for c in CASES:
            with self.subTest(c['name']):
                self.assertEqual(download_name(c['title'], c['id'], c['ext'], c.get('suffix')), c['expected'])

    def test_missing_title_is_left_out(self):
        from downloads import download_name
        self.assertEqual(download_name(None, 'x9', 'srt'), 'pegao-x9.srt')


class TextRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        import app as A
        importlib.reload(A)
        from fastapi.testclient import TestClient
        cls.A, cls.client, cls.data = A, TestClient(A.app, client=('127.0.0.1', 1), base_url='http://127.0.0.1:8770'), Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def clip(self, cid, title):
        (self.data / (cid + '.json')).write_text(json.dumps({'settings': {'title': title}, 'result': {'status': 'done'}}), encoding='utf-8')
        for kind in ('srt', 'vtt', 'ass'):
            (self.data / f'{cid}.{kind}').write_text('1\n00:00:00,000 --> 00:00:01,000\nhola\n', encoding='utf-8')

    def disposition(self, cid, kind):
        r = self.client.get(f'/text/{cid}/{kind}')
        self.assertEqual(r.status_code, 200)
        return r.headers['content-disposition']

    def test_every_kind_is_named_from_the_record_title(self):
        self.clip('abc123', '¿Tirarle un pacho a tu ex?')
        for kind in ('srt', 'vtt', 'ass'):
            self.assertIn(f'filename="pegao-tirarle-un-pacho-a-tu-ex-abc123.{kind}"', self.disposition('abc123', kind))

    def test_a_clip_without_a_title_keeps_the_plain_name(self):
        self.clip('def456', '')
        self.assertIn('filename="pegao-def456.srt"', self.disposition('def456', 'srt'))

    def test_a_file_without_a_record_still_downloads(self):
        (self.data / 'ghost1.srt').write_text('1\n', encoding='utf-8')
        self.assertIn('filename="pegao-ghost1.srt"', self.disposition('ghost1', 'srt'))

    def test_an_unreadable_record_does_not_break_the_download(self):
        (self.data / 'bad789.json').write_text('{not json', encoding='utf-8')
        (self.data / 'bad789.srt').write_text('1\n', encoding='utf-8')
        self.assertIn('filename="pegao-bad789.srt"', self.disposition('bad789', 'srt'))

    def test_the_cover_route_sends_no_name_so_the_link_name_applies(self):
        self.clip('cov111', 'Pleito en la casa')
        jpg = self.data / 'cover.jpg'
        jpg.write_bytes(b'\xff\xd8\xff\xd9')
        with patch('cover.make', return_value=jpg), patch('cover.hook_until', return_value=0):
            r = self.client.get('/cover/cov111')
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('content-disposition', r.headers)


if __name__ == '__main__':
    unittest.main()

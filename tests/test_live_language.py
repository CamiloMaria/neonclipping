"""Live sessions write their clips in Spanish unless the creator picks another language or Auto."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import languages
import live_session
import smart

TARGET = ('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')
TEXT = 'Ella dijo que se iba de la casa mañana temprano.'
# SHA-256 of the request body _judge sent for TEXT before it learned about languages (the VOD path must not change).
VOD_PAYLOAD_SHA = '7f29c1d7340455d276e306cf07e3e71e44b020fc269b763bcfc49323bbc3ed17'


def judge_payload(**kw):
    seen = []

    def fake(req, timeout=None):
        seen.append(req.data)
        return io.BytesIO(json.dumps({'response': json.dumps({'score': 5})}).encode())
    with patch('smart.urllib.request.urlopen', fake):
        smart._judge('fake', TEXT, **kw)
    return seen[0]


class LanguageRules(unittest.TestCase):
    def test_live_language_rules(self):
        self.assertEqual(live_session.live_language(None), 'es')
        self.assertEqual(live_session.live_language(''), 'es')
        self.assertIsNone(live_session.live_language('auto'))
        self.assertEqual(live_session.live_language('en'), 'en')
        self.assertEqual(live_session.live_language('hinglish'), 'hinglish')
        with self.assertRaises(ValueError) as cm:
            live_session.live_language('xx')
        self.assertEqual(str(cm.exception), 'Choose Auto or a language from the list.')

    def test_english_name(self):
        self.assertEqual(languages.english_name('hi'), 'Hindi')
        self.assertEqual(languages.english_name('en'), 'English')
        self.assertEqual(languages.english_name('es'), 'Spanish')
        self.assertEqual(languages.english_name('hinglish'), 'Hinglish (Hindi in Roman letters)')
        self.assertEqual(languages.english_name('zz'), 'zz')

    def test_judge_prompt_names_the_language(self):
        self.assertIn(b'in Spanish, whatever language', judge_payload(language='es'))

    def test_judge_prompt_without_language_is_unchanged(self):
        self.assertEqual(hashlib.sha256(judge_payload()).hexdigest(), VOD_PAYLOAD_SHA)


class StartLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def setUp(self):
        p = patch.object(live_session.LiveSession, 'start', lambda self: None)
        p.start()
        self.addCleanup(p.stop)
        self.A.LIVE.clear()

    def language(self, opts, creator=None):
        self.A.LIVE.clear()
        sid = self.A.start_live(TARGET, opts, creator)
        return self.A.LIVE[sid].opts['language']

    def test_start_live_defaults_to_spanish(self):
        self.assertEqual(self.language({}), 'es')
        self.assertIsNone(self.language({'language': 'auto'}))
        self.assertEqual(self.language({'language': 'en'}), 'en')
        self.A.LIVE.clear()
        with self.assertRaises(ValueError):
            self.A.start_live(TARGET, {'language': 'xx'})
        self.assertEqual(len(self.A.LIVE), 0)

    def test_creator_session_ignores_the_editor_language(self):
        self.assertEqual(self.language({'language': 'hi'}, 'creator1'), 'es')
        self.assertEqual(self.language({'live_language': 'en'}, 'creator1'), 'en')

    def test_live_title_passes_the_language(self):
        ask = Mock(return_value=(8, 'T', 'H'))
        with patch('smart._model', return_value='m'), patch('smart._ask', ask):
            self.assertEqual(self.A.live_title('uno dos tres cuatro', 'es'), ('T', 'H', 0.8))
            self.assertEqual(self.A.live_title('uno dos', 'es'), ('Live clip', '', None))
        ask.assert_called_once_with('m', 'uno dos tres cuatro', language='es')


if __name__ == '__main__':
    unittest.main()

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
import live_store
import smart

TARGET = ('youtube', 'abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')
TEXT = 'Ella dijo que se iba de la casa mañana temprano.'
# SHA-256 of the request body _judge sent for TEXT before it learned about languages (the VOD path must not change).
VOD_PAYLOAD_SHA = 'ad5db09831c81abeb38f7540915f856b528e472e77bf685eed1cdc0a6f451400'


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

    def test_judge_prompt_asks_for_show_topic_and_moment_hashtags(self):
        body = judge_payload()
        self.assertIn(b'what people would search for: the show, the topic, the moment', body)
        self.assertNotIn(b'the game, the topic', body)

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
        for p in (patch.object(live_session.LiveSession, 'start', lambda self: None), patch('live_transcript.Transcriber'), patch('live_moments.Moments.start')):
            p.start()
            self.addCleanup(p.stop)
        self.A.LIVE.clear()
        self.addCleanup(self.A.LIVE.clear)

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

    def test_live_judge_passes_the_language(self):
        judge = Mock(return_value={'title': 'T', 'hook': 'H', 'score': 8, 'category': 'morbo', 'hashtags': ['a'], 'description': 'D', 'highlight_words': ['uno']})
        with patch('smart._model', return_value='m'), patch('smart._judge', judge):
            out = self.A.live_judge('uno dos tres cuatro', 'es', 'clave')
            self.assertEqual((out['title'], out['hook'], out['llm'], out['category'], out['provisional'], out['error']), ('T', 'H', 0.8, 'morbo', False, None))
            short = self.A.live_judge('uno dos', 'es', 'clave')
            self.assertEqual((short['title'], short['provisional'], short['error']), ('clave', True, 'short'))
            capped = self.A.live_judge('uno dos tres cuatro', 'es', '', allowed=False)
            self.assertEqual((capped['title'], capped['provisional'], capped['error']), ('Clip en vivo', True, 'cap'))
        with patch('smart._model', return_value=None):
            self.assertEqual(self.A.live_judge('uno dos tres cuatro', 'es', 'clave')['error'], 'no model')
        judge.assert_called_once_with('m', 'uno dos tres cuatro', language='es', categories=live_store.CATEGORIES)

    def test_live_render_passes_the_session_language_to_the_title_and_the_export(self):
        A = self.A

        def cut(cmd, **kw):                      # the ffmpeg cut: write the output file the real call would
            Path(cmd[-1]).write_bytes(b'0' * 20000)
            return Mock(returncode=0, stderr='')
        words = [{'text': t, 'start': i, 'end': i + .5} for i, t in enumerate('uno dos tres cuatro cinco'.split())]
        judge = Mock(return_value={'title': 'T', 'hook': 'H', 'score': 8})

        def fake_export(body, job=None):
            A.state[job] = {'status': 'done'}
            self.addCleanup(A.state.pop, job, None)
            return {'job': job}
        export = Mock(side_effect=fake_export)
        sess = Mock(id='e' * 32, rec=A.DATA / 'live.mp4', opts={'language': 'es', 'cam': {}, 'game': {}, 'captions': True}, state={'title': ''}, transcriber=None)
        sess.now.return_value = 100
        with patch('subprocess.run', cut), patch('encoders.h264', return_value=[['-c:v', 'libx264']]), patch.object(A, '_dur', return_value=20.0), \
                patch.object(A, 'transcribe', return_value={'words': words, 'language': 'es'}), \
                patch('highlights._audio', side_effect=RuntimeError('no audio')), \
                patch('smart._model', return_value='m'), patch('smart._judge', judge), patch.object(A, 'start_export', export):
            out = A.live_render(sess, 0, 20, 'why', 0.5)
        self.addCleanup(lambda: (A.DATA / (out['file'] + '.mp4')).unlink(missing_ok=True))
        self.assertEqual(judge.call_args.kwargs['language'], 'es')
        self.assertEqual(export.call_args[0][0]['language'], 'es')
        self.assertEqual(export.call_args.kwargs['job'], out['file'])
        self.assertEqual(out['title'], 'T')

    def test_live_render_reuses_rolling_words(self):
        A = self.A

        def cut(cmd, **kw):
            Path(cmd[-1]).write_bytes(b'0' * 20000)
            return Mock(returncode=0, stderr='')
        words = [{'text': t, 'start': i, 'end': i + .5} for i, t in enumerate('uno dos tres cuatro cinco'.split())]

        def fake_export(body, job=None):
            A.state[job] = {'status': 'done'}
            self.addCleanup(A.state.pop, job, None)
            return {'job': job}
        export, transcribe = Mock(side_effect=fake_export), Mock()
        rolling = Mock()
        rolling.words.return_value = words
        sess = Mock(id='e' * 32, rec=A.DATA / 'live.mp4', opts={'language': 'es', 'cam': {}, 'game': {}, 'captions': True}, state={'title': ''}, transcriber=rolling)
        sess.now.return_value = 100
        with patch('subprocess.run', cut), patch('encoders.h264', return_value=[['-c:v', 'libx264']]), patch.object(A, '_dur', return_value=20.0), \
                patch.object(A, 'transcribe', transcribe), patch('highlights._audio', side_effect=RuntimeError('no audio')), \
                patch('smart._model', return_value=None), patch.object(A, 'start_export', export):
            out = A.live_render(sess, 40, 20, 'why', 0.5)
        self.addCleanup(lambda: (A.DATA / (out['file'] + '.mp4')).unlink(missing_ok=True))
        rolling.words.assert_called_once_with(40, 60.0)
        transcribe.assert_not_called()
        self.assertEqual(export.call_args[0][0]['words'], words)


    def render(self, language, real, rolling_words, transcribed):
        """live_render of a 20 s window at 40 s with a rolling transcript that has words and a cut that kept `real` seconds."""
        A = self.A

        def cut(cmd, **kw):
            Path(cmd[-1]).write_bytes(b'0' * 20000)
            return Mock(returncode=0, stderr='')

        def fake_export(body, job=None):
            A.state[job] = {'status': 'done'}
            self.addCleanup(A.state.pop, job, None)
            return {'job': job}
        export, transcribe = Mock(side_effect=fake_export), Mock(return_value={'words': transcribed, 'language': 'es'})
        rolling = Mock()
        rolling.words.return_value = rolling_words
        sess = Mock(id='e' * 32, rec=A.DATA / 'live.mp4', opts={'language': language, 'cam': {}, 'game': {}, 'captions': True}, state={'title': ''}, transcriber=rolling)
        sess.now.return_value = 100
        with patch('subprocess.run', cut), patch('encoders.h264', return_value=[['-c:v', 'libx264']]), patch.object(A, '_dur', return_value=real), \
                patch.object(A, 'transcribe', transcribe), patch('highlights._audio', side_effect=RuntimeError('no audio')), \
                patch('smart._model', return_value=None), patch.object(A, 'start_export', export):
            out = A.live_render(sess, 40, 20, 'why', 0.5)
        self.addCleanup(lambda: (A.DATA / (out['file'] + '.mp4')).unlink(missing_ok=True))
        return transcribe, export.call_args[0][0]['words']

    def test_live_clip_captions_itself_when_the_cut_lost_time(self):
        # a reconnect gap over 10 s is dropped by the cut but kept by the rolling audio, so the rolling times no longer match the clip
        own = [{'text': 'propio', 'start': 0.0, 'end': 0.5}]
        transcribe, words = self.render('es', 10.0, [{'text': 'rolling', 'start': 0.0, 'end': 0.5}], own)
        transcribe.assert_called_once()
        self.assertEqual(words, own)

    def test_hinglish_clips_caption_themselves(self):
        own = [{'text': 'accha', 'start': 0.0, 'end': 0.5}]
        transcribe, words = self.render('hinglish', 20.0, [{'text': 'rolling', 'start': 0.0, 'end': 0.5}], own)
        transcribe.assert_called_once()
        self.assertEqual(words, own)


if __name__ == '__main__':
    unittest.main()

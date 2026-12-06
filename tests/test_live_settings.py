"""The live settings routes, the PC default language reaching a session, the saved speed results, and regenerating a clip's text."""
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import glossary
import live_moments
import live_session
import live_store
from fastapi.testclient import TestClient

PC = 'http://127.0.0.1:8770'
TARGET = 'https://www.youtube.com/watch?v=abcdefghijk'
GONE = 'Este clip ya no existe.'
WAIT = 10.0


def hexid(n):
    return f'{n:032x}'


def answer(**kw):
    return json.dumps({'score': 7, 'title': 'Título nuevo', 'hook': 'uno dos tres', 'evidence': 'uno dos tres', 'category': 'morbo',
                       'hashtags': ['nuevo', 'texto'], 'description': 'Descripción nueva.', 'highlight_words': ['uno'], **kw})


class Wired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.base.name
        import app as A
        importlib.reload(A)
        cls.A = A
        cls.data = Path(cls.base.name).resolve()
        cls.client = TestClient(A.app, client=('127.0.0.1', 40001), base_url=PC)

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.base.cleanup()

    def setUp(self):
        for f in self.data.iterdir():
            if f.is_file() and not f.name.startswith('jobs'):
                f.unlink()
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)
        A = self.A
        for p in (patch.object(A, 'STORE', self.store), patch.object(A, 'STORE_TRIED', False), patch('report.log_error')):
            p.start()
            self.addCleanup(p.stop)
        A.LIVE.clear()
        self.addCleanup(A.LIVE.clear)
        A.SPEED.update(running=False, last=None, error=None)


class Settings(Wired):
    def get(self):
        r = self.client.get('/live/settings')
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def post(self, **body):
        return self.client.post('/live/settings', json=body)

    def test_defaults(self):
        j = self.get()
        self.assertEqual((j['language'], j['wholepass'], j['transcript'], j['ai_daily_cap'], j['model']), ('es', True, True, 0, 'default'))
        self.assertEqual(j['keywords'], live_moments.DEFAULT_KEYWORDS)
        self.assertEqual(j['post_style'], {'on': False, 'instruction': '', 'examples': []})
        self.assertEqual((j['speed'], j['speed_running']), ({}, False))

    def test_round_trip_and_storage_keys(self):
        r = self.post(language='auto', wholepass=False, transcript=False, keywords=['Gala', 'pelea'], ai_daily_cap=40, model='small',
                      post_style={'on': True, 'instruction': 'corto y directo', 'examples': ['Uno', 'Dos']})
        self.assertEqual(r.status_code, 200, r.text)
        j = self.get()
        self.assertEqual(r.json(), j)
        self.assertEqual((j['language'], j['wholepass'], j['transcript'], j['keywords'], j['ai_daily_cap'], j['model']),
                         ('auto', False, False, ['Gala', 'pelea'], 40, 'small'))
        self.assertEqual(j['post_style'], {'on': True, 'instruction': 'corto y directo', 'examples': ['Uno', 'Dos']})
        s = self.store.get_setting
        self.assertEqual((s('live_language_default'), s('live_wholepass'), s('live_transcript'), s('ai_daily_cap'), s('live_model')),
                         ('auto', 'off', 'off', '40', 'small'))
        self.assertEqual(json.loads(s('live_keywords')), ['Gala', 'pelea'])
        self.assertEqual(json.loads(s('post_style')), j['post_style'])
        self.assertEqual(self.post(model='default', wholepass=True, transcript=True, language='en').status_code, 200)      # keys not sent stay as they were
        self.assertEqual((s('live_model'), s('live_wholepass'), s('live_transcript'), s('live_language_default'), s('ai_daily_cap')), ('', 'on', 'on', 'en', '40'))
        self.assertEqual(self.get()['model'], 'default')
        self.assertEqual(self.post(ai_daily_cap=0).json()['ai_daily_cap'], 0)

    def test_invalid_field_writes_nothing(self):
        self.post(language='en', ai_daily_cap=7)
        keys = ('live_language_default', 'ai_daily_cap', 'post_style', 'live_wholepass', 'live_model')
        before = [self.store.get_setting(k) for k in keys]
        bad = ({'language': 'xx'}, {'wholepass': 'yes'}, {'transcript': 1}, {'keywords': 'gala'}, {'ai_daily_cap': -1}, {'ai_daily_cap': 100001},
               {'ai_daily_cap': True}, {'ai_daily_cap': 2.5}, {'model': 'huge'}, {'post_style': 5}, {'post_style': {'on': 'yes'}},
               {'post_style': {'instruction': 'x' * 501}}, {'post_style': {'examples': 'x'}}, {'post_style': {'examples': ['x' * 601]}},
               {'post_style': {'examples': ['a', 'b', 'c', 'd']}})
        for body in bad:
            with self.subTest(body=body):
                r = self.post(**{'language': 'es', 'wholepass': False, 'model': 'small', 'ai_daily_cap': 9, **body})      # valid keys beside the bad one
                self.assertEqual(r.status_code, 400, r.text)
                self.assertIsInstance(r.json()['detail'], str)
                self.assertEqual([self.store.get_setting(k) for k in keys], before)      # the valid keys sent beside it were not written either

    def test_error_messages_name_the_field(self):
        for body, word in (({'language': 'xx'}, 'idioma'), ({'keywords': ['']}, 'palabras'), ({'ai_daily_cap': 'x'}, 'tope'),
                           ({'model': 'huge'}, 'modelo'), ({'post_style': {'instruction': 'x' * 501}}, 'instrucción')):
            with self.subTest(body=body):
                self.assertIn(word, self.post(**body).json()['detail'].lower())

    def test_keywords_dedupe_and_limits(self):
        r = self.post(keywords=['  Gala ', 'gala', 'GALA', 'Pelea', 'pelea '])
        self.assertEqual(r.json()['keywords'], ['Gala', 'Pelea'])
        self.assertEqual(self.post(keywords=['b', 'a', 'B', 'c', 'A']).json()['keywords'], ['b', 'a', 'c'])
        self.assertEqual(self.post(keywords=['x' * 40]).status_code, 200)
        self.assertEqual(self.post(keywords=[f'k{i}' for i in range(50)]).status_code, 200)
        for bad in (['x' * 41], ['  '], [5], [f'k{i}' for i in range(51)], None):
            with self.subTest(bad=bad):
                self.assertEqual(self.post(keywords=bad).status_code, 400)
        self.assertEqual(len(self.get()['keywords']), 50)
        self.assertEqual(self.post(keywords=[]).json()['keywords'], [])

    def test_lone_surrogates_are_refused_before_any_write(self):
        self.post(language='en', ai_daily_cap=7, keywords=['Gala'])
        keys = ('live_language_default', 'ai_daily_cap', 'live_keywords', 'post_style', 'live_wholepass')
        before = [self.store.get_setting(k) for k in keys]
        lone = '\\ud83d'      # a JSON escape the parser turns into a lone surrogate, which cannot be stored
        bodies = ('"keywords":["a' + lone + '"]', '"post_style":{"instruction":"x' + lone + '"}', '"post_style":{"examples":["y' + lone + '"]}')
        for body in bodies:
            with self.subTest(body=body):
                r = self.client.post('/live/settings', content='{"language":"es","wholepass":false,' + body + '}', headers={'Content-Type': 'application/json'})
                self.assertEqual(r.status_code, 400, r.text)
                self.assertTrue(r.json()['detail'].startswith(('Palabras clave:', 'Instrucción del estilo:', 'Ejemplos del estilo:')), r.text)
                self.assertEqual([self.store.get_setting(k) for k in keys], before)
        self.assertEqual(self.post(keywords=['a' * 39 + '\U0001F600']).json()['keywords'], ['a' * 39 + '\U0001F600'])      # a whole emoji is fine

    def test_style_length_counts_after_strip(self):
        j = self.post(post_style={'instruction': '  ' + 'x' * 500 + '   ', 'examples': ['  ' + 'y' * 600 + '  ']}).json()
        self.assertEqual((len(j['post_style']['instruction']), len(j['post_style']['examples'][0])), (500, 600))
        self.assertEqual(self.post(post_style={'instruction': 'x' * 501}).status_code, 400)

    def test_post_style_blank_examples_are_dropped(self):
        j = self.post(post_style={'on': True, 'instruction': 'x' * 500, 'examples': ['a', '  ', '', 'b']}).json()
        self.assertEqual(j['post_style'], {'on': True, 'instruction': 'x' * 500, 'examples': ['a', 'b']})
        self.assertEqual(self.post(post_style={'on': False}).json()['post_style'], {'on': False, 'instruction': 'x' * 500, 'examples': ['a', 'b']})

    def test_speed_results_survive_restart(self):
        result = {'model': 'small', 'audio_s': 120, 'wall_s': 30.0, 'rtf': 0.25, 'chunk': 60.0, 'net': 3.67, 'ok': True, 'at': 1.0}
        self.store.set_setting('speed_test:small', json.dumps(result))
        self.store.set_setting('speed_test:tiny', 'not json')
        self.store.close()
        os.environ['NEONCLIPPING_DATA_DIR'] = str(self.data)
        importlib.reload(self.A)
        self.store = live_store.open_store(self.data)
        self.addCleanup(self.store.close)
        with patch.object(self.A, 'STORE', self.store), patch.object(self.A, 'STORE_TRIED', False):
            client = TestClient(self.A.app, client=('127.0.0.1', 40001), base_url=PC)
            self.assertEqual(client.get('/live/settings').json()['speed'], {'small': result})
            self.A.SPEED['running'] = True
            self.assertTrue(client.get('/live/settings').json()['speed_running'])

    def test_without_the_clip_database(self):
        with patch.object(self.A, 'STORE', None), patch.object(self.A, 'STORE_TRIED', True):
            self.assertEqual(self.client.get('/live/settings').status_code, 503)
            self.assertEqual(self.post(language='en').status_code, 503)


class DefaultLanguage(Wired):
    def setUp(self):
        super().setUp()
        for p in (patch.object(live_session.LiveSession, 'start', lambda self: None), patch('live_transcript.Transcriber'), patch('live_moments.Moments.start')):
            p.start()
            self.addCleanup(p.stop)

    def language(self, opts, creator=None):
        self.A.LIVE.clear()
        sid = self.A.start_live(live_session.parse_target(TARGET), opts, creator)
        return self.A.LIVE[sid].opts['language']

    def test_pc_default_language_reaches_phone_start(self):
        self.assertEqual(self.language({}), 'es')
        self.store.set_setting('live_language_default', 'en')
        self.A.LIVE.clear()
        r = self.client.post('/live/start', json={'url': TARGET})      # what the phone sends: no language
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.A.LIVE[r.json()['live']].opts['language'], 'en')
        self.assertEqual(self.language({'language': ''}), 'en')
        self.store.set_setting('live_language_default', 'auto')
        self.assertIsNone(self.language({}))
        self.store.set_setting('live_language_default', 'corrupt')
        self.assertEqual(self.language({}), 'es')

    def test_creator_language_beats_pc_default(self):
        self.store.set_setting('live_language_default', 'en')
        self.assertEqual(self.language({}, 'c1'), 'en')
        self.assertEqual(self.language({'live_language': 'hi'}, 'c1'), 'hi')
        self.assertIsNone(self.language({'live_language': 'auto'}, 'c1'))
        self.assertEqual(self.language({'live_language': ''}, 'c1'), 'en')
        self.assertEqual(self.language({'language': 'hi'}, 'c1'), 'en')      # the editor's language never reaches a watcher session

    def test_manual_language_beats_pc_default(self):
        self.store.set_setting('live_language_default', 'en')
        self.assertEqual(self.language({'language': 'hi'}), 'hi')
        self.assertIsNone(self.language({'language': 'auto'}))


class Regenerate(Wired):
    def setUp(self):
        super().setUp()
        self.complete = Mock(return_value=answer())
        for p in (patch('smart._model', return_value='cloud:x'), patch('llm.complete', self.complete)):
            p.start()
            self.addCleanup(p.stop)
        self.now = time.time()

    def clip(self, n, category=None, status='done', record=True, row=True, key_line='la línea clave', provisional=1, style=None):
        cid = hexid(n)
        if row:
            self.store.reserve_clip(cid, 's', 'c', 'r', 0, 10, None, now=self.now - 60, origin='manual')
            if status == 'done':
                self.store.finish_clip(cid, True)
            self.store.set_clip_text(cid, category=category, key_line=key_line, provisional=bool(provisional), judge_error='cap' if provisional else None)
        if record:
            words = [{'text': t, 'start': i, 'end': i + .5} for i, t in enumerate('uno dos tres cuatro cinco'.split())]
            settings = {'title': 'Viejo', 'description': 'Vieja', 'hashtags': ['viejo'], 'post_caption': 'Viejo\n\nVieja\n\n#viejo', 'language': 'es',
                        'words': words, 'features': {'words': .5}}
            (self.data / (cid + '.json')).write_text(json.dumps({'settings': settings, 'result': {'status': 'done', 'meta': {'duration': 20}}}, indent=2), encoding='utf-8')
            (self.data / (cid + '.mp4')).write_bytes(b'0' * 20000)
        return cid

    def regenerate(self, cid):
        return self.client.post(f'/live/inbox/{cid}/regenerate', json={})

    def bytes_of(self, cid):
        return (self.data / (cid + '.json')).read_bytes()

    def test_regenerate_rewrites_record_text(self):
        cid = self.clip(1)
        r = self.regenerate(cid)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual((j['title'], j['description'], j['hashtags'], j['provisional'], j['category']), ('Título nuevo', 'Descripción nueva.', ['nuevo', 'texto'], False, 'morbo'))
        self.assertEqual(j['post_text'], 'Título nuevo\n\nDescripción nueva.\n\n#nuevo #texto')
        settings = json.loads(self.bytes_of(cid))['settings']
        self.assertEqual((settings['title'], settings['description'], settings['hashtags'], settings['post_caption']),
                         ('Título nuevo', 'Descripción nueva.', ['nuevo', 'texto'], 'Título nuevo\n\nDescripción nueva.\n\n#nuevo #texto'))
        self.assertEqual(settings['words'][0]['text'], 'uno')      # everything else in the record stays
        row = self.store.clip(cid)
        self.assertEqual((row['provisional'], row['category'], row['judge_error'], row['key_line']), (0, 'morbo', '', 'la línea clave'))
        self.assertEqual([f.name for f in self.data.iterdir() if f.suffix == '.tmp'], [])
        prompt = self.complete.call_args.args[1]['prompt']
        self.assertIn('uno dos tres cuatro cinco', prompt)
        self.assertIn('in Spanish', prompt)
        self.assertNotIn('POST STYLE', prompt)

    def test_regenerate_keeps_an_existing_category_and_uses_the_saved_style(self):
        cid = self.clip(1, category='gracioso')
        self.store.set_setting('post_style', json.dumps({'on': True, 'instruction': 'corto', 'examples': ['Ejemplo A']}))
        self.assertEqual(self.regenerate(cid).json()['category'], 'gracioso')
        self.assertEqual(self.store.clip(cid)['category'], 'gracioso')
        self.assertIn('POST STYLE', self.complete.call_args.args[1]['prompt'])

    def test_regenerate_failure_keeps_old_text(self):
        cid = self.clip(1)
        before = self.bytes_of(cid)
        self.complete.side_effect = RuntimeError('boom')
        r = self.regenerate(cid)
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()['detail'], 'No se pudo regenerar: el modelo de IA no respondió bien')      # never an English class name
        self.assertEqual(self.bytes_of(cid), before)
        row = self.store.clip(cid)
        self.assertEqual((row['provisional'], row['category'], row['judge_error']), (1, None, 'cap'))

    def test_regenerate_with_no_transcript_fails_before_the_model(self):
        cid = self.clip(1)
        record = json.loads(self.bytes_of(cid))
        record['settings']['words'] = []
        (self.data / (cid + '.json')).write_text(json.dumps(record), encoding='utf-8')
        before = self.bytes_of(cid)
        r = self.regenerate(cid)
        self.assertEqual(r.status_code, 502)
        self.complete.assert_not_called()
        self.assertEqual(self.bytes_of(cid), before)

    def test_regenerate_at_cap_never_calls_the_model(self):
        cid = self.clip(1)
        self.store.set_setting('ai_daily_cap', '1')
        self.store.add_usage(time.strftime('%Y-%m-%d'), 1, 5, 5, False)
        before = self.bytes_of(cid)
        r = self.regenerate(cid)
        self.assertEqual((r.status_code, r.json()['detail']), (429, 'Llegaste al tope diario de IA; el texto anterior se queda.'))
        self.complete.assert_not_called()
        self.assertEqual(self.bytes_of(cid), before)
        self.assertEqual(self.store.clip(cid)['provisional'], 1)

    def test_regenerate_unknown_or_vod_clip_is_404(self):
        vod = self.clip(1, row=False)      # a record with no store row
        unfinished = self.clip(2, status='reserved')
        no_record = self.clip(3, record=False)
        for cid in (vod, unfinished, no_record, hexid(9), 'not-a-clip', 'a' * 31):
            with self.subTest(cid=cid):
                r = self.regenerate(cid)
                self.assertEqual((r.status_code, r.json()['detail']), (404, GONE))
        self.complete.assert_not_called()

    def test_regenerated_text_goes_through_the_glossary(self):
        old = glossary._PATH
        glossary.setup(self.data)
        self.addCleanup(lambda: (glossary.setup(old.parent.parent) if old else setattr(glossary, '_PATH', None), glossary._CACHE.update(mtime=None),
                                 (self.data / 'preferences' / 'glossary.json').unlink(missing_ok=True)))
        glossary.add('Andi', 'Andy')
        cid = self.clip(1)
        self.complete.return_value = answer(title='Andi gana', description='Andi se pelea.', hashtags=['andi', 'casa'])
        j = self.regenerate(cid).json()
        self.assertEqual((j['title'], j['description'], j['hashtags']), ('Andy gana', 'Andy se pelea.', ['Andy', 'casa']))
        self.assertEqual(j['post_text'], 'Andy gana\n\nAndy se pelea.\n\n#Andy #casa')
        settings = json.loads(self.bytes_of(cid))['settings']
        self.assertEqual((settings['title'], settings['post_caption']), ('Andy gana', 'Andy gana\n\nAndy se pelea.\n\n#Andy #casa'))

    def test_two_regenerations_never_overlap(self):
        first, second = self.clip(1), self.clip(2)
        entered, release, calls = threading.Event(), threading.Event(), []

        def slow(*a, **kw):
            calls.append(1)
            entered.set()
            release.wait(WAIT)
            return answer()
        self.complete.side_effect = slow
        replies = {}
        workers = [threading.Thread(target=lambda c=c: replies.update({c: self.regenerate(c).status_code})) for c in (first, second)]
        workers[0].start()
        self.assertTrue(entered.wait(WAIT))
        workers[1].start()
        workers[1].join(0.5)      # a second request that is not held would have called the model by now
        self.assertEqual(len(calls), 1)
        release.set()
        for w in workers:
            w.join(WAIT)
        self.assertEqual((len(calls), replies), (2, {first: 200, second: 200}))

    def test_record_is_replaced_through_a_temp_file_in_the_same_folder(self):
        cid = self.clip(1)
        with patch('live_routes.os.replace', wraps=os.replace) as replace:
            self.assertEqual(self.regenerate(cid).status_code, 200)
        (src, dst), = [c.args for c in replace.call_args_list]
        self.assertEqual((Path(dst), Path(src).parent), (self.data / (cid + '.json'), self.data))
        self.assertNotEqual(Path(src), Path(dst))
        self.assertFalse(Path(src).exists())

    def test_clip_deleted_during_the_model_call_is_not_written(self):
        cid = self.clip(1)
        before = self.bytes_of(cid)

        def delete_then_answer(*a, **kw):
            (self.data / (cid + '.mp4')).unlink()      # the janitor removes the clip while the model thinks
            return answer()
        self.complete.side_effect = delete_then_answer
        r = self.regenerate(cid)
        self.assertEqual((r.status_code, r.json()['detail']), (404, GONE))
        self.assertEqual(self.bytes_of(cid), before)
        self.assertEqual(self.store.clip(cid)['provisional'], 1)
        self.assertEqual([f.name for f in self.data.iterdir() if f.suffix == '.tmp'], [])

    def test_regenerate_without_the_clip_database_is_503(self):
        with patch.object(self.A, 'STORE', None), patch.object(self.A, 'STORE_TRIED', True):
            self.assertEqual(self.regenerate(hexid(1)).status_code, 503)


if __name__ == '__main__':
    unittest.main()

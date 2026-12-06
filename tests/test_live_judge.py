"""Every live clip gets one judge call in Spanish with a category, or a provisional title cut from its key line."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))      # the wiring module is imported by name, also when this one runs as tests.test_live_judge

import test_live_moments_runtime as runtime
import test_live_store_wiring as wiring

SESSION = 'f' * 32
WHY = 'Se pelean por la última arepa de la casa y nadie quiere ceder ni un pedacito'


def answer(**kw):
    return json.dumps({'score': 7, 'title': 'Pelea por la arepa', 'hook': 'uno dos tres', 'evidence': 'uno dos tres', 'category': 'morbo',
                       'hashtags': ['arepa', 'pelea', 'casa', 'humor', 'viral'], 'description': 'Se pelean por una arepa.',
                       'highlight_words': ['uno', 'tres'], **kw})


def sentence(prefix, n, t0):
    return [{'text': f'{prefix}{i}', 'start': t0 + i * .3, 'end': t0 + i * .3 + .2} for i in range(n)]


class Judged(wiring.Wired):
    def setUp(self):
        super().setUp()
        A = self.A
        self.sess = Mock(id=SESSION, rec=self.data / ('live_' + SESSION) / 'recording.ts', opts={'language': 'es', 'cam': {}, 'game': {}, 'captions': True},
                         state={'title': ''}, transcriber=None)
        self.sess.now.return_value = 100
        self.words = [{'text': t, 'start': i, 'end': i + .5} for i, t in enumerate('uno dos tres cuatro cinco'.split())]
        self.export = Mock(side_effect=self.fake_export)
        self.complete = Mock(return_value=answer())
        for p in (patch('subprocess.run', self.fake_cut), patch('encoders.h264', return_value=[['-c:v', 'libx264']]),
                  patch.object(A, '_dur', return_value=20.0), patch.object(A, 'transcribe', return_value={'words': self.words, 'language': 'es'}),
                  patch('highlights._audio', side_effect=RuntimeError('no audio')), patch('smart._model', return_value='cloud:x'),
                  patch('llm.complete', self.complete), patch.object(A, 'start_export', self.export)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: [A.state.pop(k, None) for k in list(A.state) if len(k) == 32])

    def fake_cut(self, cmd, **kw):
        Path(cmd[-1]).write_bytes(b'0' * 20000)
        return Mock(returncode=0, stderr='')

    def fake_export(self, body, job=None):
        (self.data / (job + '.mp4')).write_bytes(b'clip')
        self.A.state[job] = {'status': 'done'}
        return {'job': job}

    def render(self, meta=None):
        out = self.A.live_render(self.sess, 0, 21, 'why', 0.5, meta)
        return out, self.store.clip(out['clip_id'])


class LiveJudge(Judged):
    def test_judge_writes_spanish_categories_and_post_text(self):
        out, row = self.render({'origin': 'whole'})
        self.assertEqual((row['category'], row['provisional'], row['origin']), ('morbo', 0, 'whole'))
        body = self.export.call_args.args[0]
        self.assertEqual(body['description'], 'Se pelean por una arepa.')
        self.assertEqual(body['hashtags'], ['arepa', 'pelea', 'casa', 'humor', 'viral'])
        self.assertEqual(body['punch_words'], ['uno', 'tres'])
        self.assertEqual(body['post_caption'], 'Pelea por la arepa\n\nSe pelean por una arepa.\n\n#arepa #pelea #casa #humor #viral')
        prompt = self.complete.call_args.args[1]['prompt']
        self.assertIn('CATEGORY:', prompt)
        self.assertIn('Spanish', prompt)
        self.assertEqual((out['category'], out['provisional'], out['origin']), ('morbo', False, 'whole'))

    def test_whole_pass_category_wins(self):
        out, row = self.render({'category': 'gracioso'})
        self.assertEqual(row['category'], 'gracioso')
        self.assertEqual(out['category'], 'gracioso')

    def test_judge_failure_gives_a_provisional_title_from_the_key_line(self):
        self.complete.side_effect = RuntimeError('boom')
        out, row = self.render({'why': WHY, 'origin': 'spike'})
        self.assertLessEqual(len(out['title']), 60)
        self.assertTrue(WHY.startswith(out['title']))
        self.assertEqual(WHY[len(out['title'])], ' ')
        self.assertEqual((row['provisional'], row['judge_error'], row['origin'], row['key_line']), (1, 'RuntimeError', 'spike', WHY))
        self.A.report.log_error.assert_any_call('live judge', 'RuntimeError')
        self.assertTrue(out['provisional'])
        self.assertEqual(self.export.call_args.args[0]['title'], out['title'])
        self.assertEqual([r['id'] for r in self.store.clips()], [out['clip_id']])
        self.assertTrue((self.data / (out['file'] + '.mp4')).exists())

    def test_key_line_is_the_longest_sentence(self):
        words = sentence('a', 3, 0) + sentence('b', 9, 5) + sentence('c', 5, 10)
        self.assertEqual(self.A.key_line(words), ' '.join(f'b{i}' for i in range(9)))
        self.assertEqual(self.A.key_line(words, '  la razón  '), 'la razón')
        self.assertEqual(self.A.key_line([]), '')
        long_ = sentence('palabra', 20, 5)
        text = ' '.join(w['text'] for w in long_)
        line = self.A.key_line(sentence('x', 3, 0) + long_)
        self.assertGreater(len(text), 90)
        self.assertLessEqual(len(line), 90)
        self.assertTrue(text.startswith(line))
        self.assertEqual(text[len(line)], ' ')

    def test_titles_lose_links(self):
        self.complete.return_value = answer(title='mira esto https://x.y/z')
        out, _ = self.render()
        self.assertNotIn('http', out['title'])
        self.assertNotIn('http', self.export.call_args.args[0]['title'])
        self.complete.return_value = answer(title='mira https://a.b/c esto')
        self.assertEqual(self.render()[0]['title'], 'mira esto')
        self.complete.return_value = answer(title='https://a.b/c')      # nothing left of the judge's title: the key line stands in
        out, row = self.render({'why': 'una razón clara'})
        self.assertEqual((out['title'], row['provisional']), ('una razón clara', 0))
        self.complete.side_effect = RuntimeError('boom')
        self.assertEqual(self.render({'why': 'mira https://a.b/c esto'})[0]['title'], 'mira esto')


class PostStyle(Judged):
    def prompt(self):
        self.complete.reset_mock()
        self.render()
        return self.complete.call_args.args[1]['prompt']

    def style(self, **kw):
        self.store.set_setting('post_style', json.dumps({'on': True, 'instruction': 'corto', 'examples': ['Ejemplo A'], **kw}))

    def test_saved_style_reaches_the_live_prompt(self):
        plain = self.prompt()
        self.style()
        prompt = self.prompt()
        self.assertNotIn('POST STYLE', plain)
        self.assertIn('POST STYLE: write title, description and hashtags in this style. corto', prompt)
        self.assertIn('1) Ejemplo A', prompt)
        self.assertEqual(prompt.count('Ejemplo A'), 1)

    def test_style_off_keeps_the_plain_prompt(self):
        plain = self.prompt()
        self.style(on=False)
        self.assertEqual(self.prompt(), plain)
        self.store.set_setting('post_style', 'not json')
        self.assertEqual(self.prompt(), plain)

    def test_style_text_is_capped(self):
        self.style(instruction='  ' + 'z' * 5000, examples=['a  b\n' + 'y' * 5000, 'dos', 'tres', 'Ejemplo cuarto'])
        prompt = self.prompt()
        self.assertIn(' ' + 'z' * 500 + '\n', prompt)
        self.assertNotIn('z' * 501, prompt)
        self.assertIn('1) a b ' + 'y' * 596 + '\n', prompt)
        self.assertNotIn('y' * 597, prompt)
        self.assertIn('3) tres', prompt)
        self.assertNotIn('Ejemplo cuarto', prompt)


class AiMeter(Judged):
    def test_limit_clears_after_a_good_call(self):
        A = self.A
        self.addCleanup(A.AI_LIMIT.update, at=None)
        self.assertFalse(A.ai_limited(time.time()))
        A.live_meter(1, None, None, True, False)
        self.assertTrue(A.ai_limited(time.time()))
        A.live_meter(1, 10, 5, False, True)
        self.assertFalse(A.ai_limited(time.time()))
        A.live_meter(1, None, None, True, False)
        A.live_meter(1, None, None, False, False)      # a failure that is not a limit does not clear it
        self.assertTrue(A.ai_limited(time.time()))
        A.AI_LIMIT['at'] = time.time() - 901
        self.assertFalse(A.ai_limited(time.time()))
        row = self.store.usage(time.strftime('%Y-%m-%d'))
        self.assertEqual((row['calls'], row['attempts'], row['tokens_in'], row['tokens_out'], row['unknown'], row['limited']), (4, 4, 10, 5, 3, 1))

    def test_daily_cap_stops_only_the_judge(self):
        today = time.strftime('%Y-%m-%d')
        self.store.set_setting('ai_daily_cap', '2')
        self.store.add_usage(today, 1, 5, 5, False)
        self.store.add_usage(today, 1, 5, 5, False)
        self.assertFalse(self.A.ai_allowed())
        out, row = self.render({'why': WHY})
        self.complete.assert_not_called()
        self.assertEqual((row['provisional'], row['judge_error']), (1, 'cap'))
        self.assertTrue(out['provisional'])
        self.store.set_setting('ai_daily_cap', '3')      # the same day under a higher cap judges as usual
        self.assertTrue(self.A.ai_allowed())
        self.assertEqual(self.render()[1]['provisional'], 0)
        self.store.set_setting('ai_daily_cap', '2')
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        rig = runtime.Rig(folder.name, words=runtime.speech(0, 600), covered=600, wholepass=True, model=lambda: 'cloud:x', every=600.0)
        rig.clock.now = 600.0
        with patch('llm.complete', return_value=runtime.clips_answer((100.0, 140.0, 'uno', 'gracioso'))) as whole, patch('report.log_error'):
            rig.m._pass()
        whole.assert_called()


if __name__ == '__main__':
    unittest.main()

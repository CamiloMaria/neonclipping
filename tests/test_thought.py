import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import thought, smart


def timed(spec):
    """'word@start-end ...'"""
    out = []
    for tok in spec.split():
        w, t = tok.rsplit('@', 1); a, b = t.split('-')
        out.append({'text': w, 'start': float(a), 'end': float(b)})
    return out


class SentenceEnds(unittest.TestCase):
    def test_punctuation(self):
        ws = timed('He@0-.3 ran.@.4-.8 Then@.9-1.2 stopped.@1.3-1.6 ok.@1.7-2')
        self.assertEqual(thought.sentence_ends(ws), [.8, 1.6, 2.0])

    def test_pause_without_punctuation_but_not_on_connector(self):
        ws = timed('bhai@0-.3 chalo@.4-.7 aur@.8-1 phir@2-2.3 dekho@2.4-2.7')
        self.assertEqual(thought.sentence_ends(ws), [2.7])        # 'aur' before a 1 s pause is not an end

    def test_capital_after_gap(self):
        ws = timed('we@0-.2 won@.3-.5 Next@.6-.8 game@.9-1.1')
        self.assertIn(.5, thought.sentence_ends(ws))


class SnapEnd(unittest.TestCase):
    def test_extends_to_finish_sentence(self):
        ws = timed('this@0-.5 is@9-9.5 the@10-10.3 best@10.4-10.8 car.@10.9-11.3 Next@12-12.4')
        self.assertAlmostEqual(thought.snap_end(ws, 0, 10.5, 5, 30), 11.6, places=2)

    def test_pulls_back_when_end_too_far(self):
        ws = timed('one.@0-9 two@9.1-9.5 ' + ' '.join(f'w{i}@{10+i}-{10.5+i}' for i in range(15)))
        self.assertAlmostEqual(thought.snap_end(ws, 0, 10, 5, 30), 9.05, places=2)

    def test_tail_stops_before_next_word(self):
        ws = timed('done.@0-4 Next@4.1-4.5')
        self.assertAlmostEqual(thought.snap_end(ws, 0, 4, 2, 30), 4.05, places=2)


SPANISH = 'le@0-.3 dije@.4-.8 que@.9-1.1 no.@1.2-1.6 Y@1.8-2 ella@2.1-2.4 dijo@2.5-2.9 pero@3-3.4 vete@4.2-4.5 de@4.6-4.8 aquí.@4.9-5.4'


class SpanishSnap(unittest.TestCase):
    def test_spanish_clip_never_ends_on_a_connector(self):
        end = thought.snap_end(timed(SPANISH), 0, 3.4, 2, 30, language='es')
        self.assertEqual(end, 5.7)                                # aquí ends at 5.4, plus the 0.3 s tail; never the end of pero
        ws = timed('ella@0-.4 dijo@.5-.9 algo@1-1.4 pero@1.5-1.9 nunca@2-2.4 vino@2.5-2.9 aca@3-3.4')   # no sentence end: the fallback skips pero
        self.assertEqual(thought.snap_end(ws, 0, 1.9, 1, 2.5, language='es'), 1.45)

    def test_vod_snap_is_unchanged_without_a_language(self):
        # 3.7 measured once with the function as it stood at commit 37cd5c8, before it took a language
        self.assertEqual(thought.snap_end(timed(SPANISH), 0, 3.4, 2, 30), 3.7)
        self.assertEqual(thought.snap_end(timed(SPANISH), 0, 3.4, 2, 30, language=None), 3.7)

    def test_snap_start_moves_back_to_the_setup_sentence(self):
        ws = timed('one.@4-5 set@8-9 up.@9.2-10 Then@10.6-11 it@11.1-11.5 went@12-12.5 on@13-13.4 and@13.5-13.8 on.@14-16')
        self.assertEqual(thought.snap_start(ws, 13.2), 10.6)
        ws = timed('up.@9.2-10 Then@10.6-11 dijo@11.1-11.5 pero@12-12.4 vete@13.1-13.5 ya@13.6-13.9 mas.@14-16')
        self.assertEqual(thought.snap_start(ws, 13.2), 13.1)       # without a language, pero before a pause closes a sentence
        self.assertEqual(thought.snap_start(ws, 13.2, language='es'), 10.6)

    def test_snap_start_keeps_start_without_a_sentence_end_in_range(self):
        ws = timed('uno@0-1 dos@1.1-2 tres@2.1-3 cuatro@20-21 cinco@21.1-22 seis@22.1-23')
        self.assertEqual(thought.snap_start(ws, 21.5), 21.1)       # first word that ends after the start; no sentence end in the 10 s back-window

    def test_connectors_by_language(self):
        self.assertIn('pero', thought.connectors('es'))
        self.assertNotIn('pero', thought.connectors(None))
        self.assertIn('pero', thought.connectors('es-DO'))


class SmartSnap(unittest.TestCase):
    def test_finishes_sentence_with_extra_words(self):
        clip = {'start': 100.0, 'end': 110.0}
        words = timed('so@0-1 the@1.1-2 thing@5-6 is@8-9')
        ext = words + timed('awesome.@10.2-10.8 Next@11.5-12')
        smart.snap(clip, words, 5, 30, ext, 200)
        self.assertAlmostEqual(clip['end'], 111.1, places=1)
        self.assertEqual(words[-1]['text'], 'awesome.')


if __name__ == '__main__':
    unittest.main()

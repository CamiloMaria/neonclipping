import subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import highlights


class GameSounds(unittest.TestCase):
    def test_gunfire_and_boom_stand_out(self):
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / 'b.wav'
            shots = ''.join(f'[g{i}]adelay={20000 + 150 * i}[a{i}];' for i in range(6))
            graph = '[2]asplit=6' + ''.join(f'[g{i}]' for i in range(6)) + ';' + shots + '[1]volume=25,adelay=45000[b];[0]' + ''.join(f'[a{i}]' for i in range(6)) + '[b]amix=inputs=8:normalize=0'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anoisesrc=d=60:c=pink:a=0.02', '-f', 'lavfi', '-i', 'sine=f=60:d=0.4',
                            '-f', 'lavfi', '-i', 'anoisesrc=d=0.05:c=white:a=0.9', '-filter_complex', graph, '-ar', '16000', str(wav)], check=True)
            rms, hf, bursts, booms = highlights._audio(wav)
        n = len(rms)
        bang = np.maximum(highlights._z(bursts, n, 300), highlights._z(booms, n, 300))
        self.assertEqual(set(int(i) for i in np.argsort(-bang)[:2]), {20, 45})


class GameSoundsSwitch(unittest.TestCase):
    N = 120

    def rank(self, bang=True, **kw):
        bursts = np.zeros(self.N); bursts[20] = 8 if bang else 0
        audio = (np.full(self.N, .01), np.zeros(self.N), bursts, np.zeros(self.N))
        sigs = {}
        with patch('highlights._audio', return_value=audio):
            clips = highlights.rank('x.mp4', self.N, 3, 20, motion_on=False, signals=sigs, **kw)
        return clips, sigs

    def test_on_a_bang_makes_the_moment_and_says_so(self):
        clips, sigs = self.rank(game_sounds=True)
        self.assertEqual(clips[0]['score'], 100)
        self.assertLess(abs((clips[0]['start'] + clips[0]['end']) / 2 - 20), 10)
        self.assertIn('game sounds', clips[0]['reason'])
        self.assertNotEqual(clips, self.rank(bang=False, game_sounds=True)[0])
        self.assertEqual(clips[0]['features']['bang'], 1.0)
        self.assertEqual(sigs['bang'][20], 1.0)

    def test_off_a_bang_adds_nothing_and_is_not_reported(self):
        clips, sigs = self.rank(game_sounds=False)
        self.assertEqual(clips, self.rank(bang=False, game_sounds=False)[0])      # the same moments and scores as a video with no bang at all
        self.assertFalse(any('game sounds' in c['reason'] for c in clips))
        self.assertTrue(all(c['features']['bang'] is None for c in clips))   # an absent signal, as when a video has no audio
        self.assertEqual(float(sigs['bang'].max()), 0.0)

    def test_the_switch_is_on_unless_told_otherwise_so_other_callers_keep_their_result(self):
        self.assertEqual(self.rank()[0], self.rank(game_sounds=True)[0])

    def test_find_passes_the_switch_to_the_ranking(self):
        import smart
        class Stop(Exception): pass
        def fake(*args):
            raise Stop(args)
        for flag in (True, False):
            with patch('smart.rank', fake), self.assertRaises(Stop) as seen:
                smart.find('x.mp4', 60, 2, 20, lambda *a: None, game_sounds=flag)
            self.assertIs(seen.exception.args[0][-1], flag)

    def test_the_make_request_hands_the_switch_to_find_in_both_modes(self):
        source = (Path(__file__).resolve().parent.parent / 'app.py').read_text(encoding='utf-8')
        self.assertEqual(source.count("game_sounds=flags['game_sounds']"), 2)


if __name__ == '__main__':
    unittest.main()

"""Runs the node unit tests of the front-end helpers."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class FrontendJsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_node_tests_pass(self):
        r = subprocess.run(['node', '--test', '--test-reporter=tap', 'tests/js/*.test.js'], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        count = re.search(r'^# tests (\d+)', r.stdout, re.M)
        self.assertTrue(count and int(count.group(1)) > 0, r.stdout)

    def test_default_hashtags_fit_live_shows(self):
        # app.js is minified one-liners: pin the default the empty post caption gets
        source = (ROOT / 'app.js').read_text(encoding='utf-8')
        self.assertIn("'\\n\\n#Clips #EnVivo'", source)
        self.assertNotIn('#Gaming', source)


    def test_caption_style_default_is_karaoke_and_the_gaming_names_are_gone(self):
        read = lambda name: (ROOT / name).read_text(encoding='utf-8')
        # a settings object without a style, the composer summary and the phone page all start on Karaoke
        self.assertIn("s.caption_style||'karaoke'", read('app.js'))
        self.assertIn("|| 'Karaoke') + ' captions'", read('composer.js'))
        self.assertIn('<select id="style"><option value="karaoke">', read('mobile.html'))
        # ids and saved values stay; only what a person reads changes
        self.assertIn("data-style=\"gta\"", read('index.html'))
        self.assertIn("gaming: { label: 'Live neon', caption_style: 'gta'", read('editor.js'))
        for name in ('index.html', 'mobile.html', 'editor.js', 'right-bar.js', 'composer.js'):
            source = read(name)
            for old in ('🎮', 'GTA Neon', 'Gaming neon', 'Face + gameplay', 'Gameplay + face', 'Gameplay only', 'Gameplay area'):
                self.assertNotIn(old, source, name + ': ' + old)


if __name__ == '__main__':
    unittest.main()

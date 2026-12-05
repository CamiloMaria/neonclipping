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


if __name__ == '__main__':
    unittest.main()

"""Rebrand: no upstream name or promotion in what the browser receives, updater and report use the fork, no affiliate codes."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FORK = 'CamiloMaria/neonclipping'
OLD = re.compile(r'neon\s*clip|neoncut|iamajmeena|\bajay\b|rockstaraj|star-ask', re.I)
# Not shown to anyone: NEONCLIPPING_* env var names and the preset and crop keys kept in users' browsers. NeonCaption and neon-* keys never match.
ALLOWED = re.compile(r'NEONCLIPPING_|neonclipping-preset|ajay-crop')
TAGS = re.compile(r'<[^>]+>')


def old_brand(line):
    """What is left after dropping tags (so Neon<b>Clipping</b> is seen as one word) and the allowlist."""
    return OLD.search(ALLOWED.sub('', TAGS.sub('', line)))


def served_names():
    names = ('index.html', 'mobile.html', 'campaigns.json')
    src = (ROOT / 'app.py').read_text(encoding='utf-8')
    block = re.search(r"if name not in \(([^)]*)\)", src).group(1)
    return names + tuple(re.findall(r"'([^']+)'", block))


class RebrandTests(unittest.TestCase):
    def test_no_visible_old_brand(self):
        hits = []
        for name in served_names():
            for n, line in enumerate((ROOT / name).read_text(encoding='utf-8').splitlines(), 1):
                m = old_brand(line)
                if m:
                    hits.append(f'{name}:{n}: {m.group(0)}')
        self.assertEqual(hits, [])

    def test_old_brand_matcher_catches_split_and_upper_case(self):
        for text in ('<footer>NEONCLIPPING STUDIO</footer>', '<h1>Neon<b>Clipping</b></h1>', 'download="neoncut-clip.mp4"', 'Ajay'):
            self.assertTrue(old_brand(text), text)
        for text in ('NEONCLIPPING_PORT', "localStorage.getItem('neonclipping-preset')", 'window.NeonCaption', "'neon-last-make'", 'GTA Neon'):
            self.assertFalse(old_brand(text), text)

    def test_served_assets_include_brand_helper(self):
        self.assertIn('brand.js', served_names())

    def test_repos_point_to_fork(self):
        import report, updater
        self.assertEqual(report.REPO, FORK)
        self.assertEqual(updater.REPO, FORK)
        self.assertIn(FORK, updater.ZIP)
        self.assertNotIn('iamajmeena', updater.ZIP)

    def test_no_affiliate_codes(self):
        raw = (ROOT / 'campaigns.json').read_text(encoding='utf-8')
        for c in json.loads(raw)['platforms']:
            url = c.get('referral_url', '')
            self.assertNotIn('/r/', url)
            self.assertNotRegex(url, r'[?&]a=')

    def test_promotion_files_and_routes_are_gone(self):
        self.assertFalse((ROOT / 'donate.json').exists())
        self.assertFalse((ROOT / 'supporters.json').exists())
        src = (ROOT / 'app.py').read_text(encoding='utf-8')
        self.assertNotIn("'/donate'", src)
        self.assertNotIn("'/supporters'", src)


if __name__ == '__main__':
    unittest.main()

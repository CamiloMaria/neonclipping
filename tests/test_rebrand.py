"""Rebrand: no upstream name or promotion in what the browser receives, updater and report use the fork, no affiliate codes."""
import ast
import json
import re
import sys
import tempfile
import unittest
from unittest import mock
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


REPORT_KEYS = ('error', 'stage', 'message', 'detail')


def reportable_strings():
    """Every string literal that can reach a person through the problem report (its textarea, the diagnostics file and the issue body) or a
    job's error: arguments of log_error and note_job_error, exceptions that are raised, and the error/stage/message/detail entries of a result."""
    for path in sorted(ROOT.glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            roots = []
            if isinstance(node, ast.Call) and (getattr(node.func, 'attr', None) or getattr(node.func, 'id', None)) in ('log_error', 'note_job_error'):
                roots = node.args + [k.value for k in node.keywords]
            elif isinstance(node, ast.Raise) and node.exc:
                roots = [node.exc]
            elif isinstance(node, ast.Dict):
                roots = [v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and k.value in REPORT_KEYS]
            elif isinstance(node, ast.keyword) and node.arg in REPORT_KEYS:
                roots = [node.value]
            for root in roots:
                for const in ast.walk(root):
                    if isinstance(const, ast.Constant) and isinstance(const.value, str):
                        yield path.name, const.lineno, const.value


class RebrandTests(unittest.TestCase):
    def test_no_old_brand_in_what_the_problem_report_can_show(self):
        found = list(reportable_strings())
        self.assertTrue(any('using this data folder' in text for _, _, text in found), 'the scan no longer reaches the log_error calls in app.py')
        self.assertEqual([f'{name}:{line}: {text[:80]}' for name, line, text in found if old_brand(text)], [])

    def test_diagnostics_header_and_keys_carry_no_old_brand(self):
        import report
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(report, 'DATA', Path(tmp)):
            self.assertIsNone(old_brand(report.diagnostics()))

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

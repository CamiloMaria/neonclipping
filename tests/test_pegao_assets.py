"""Pegao shell: local fonts, manifest and icon, theme bootstrap and AA contrast of the light-theme text tokens."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent
CSS_FILES = ('pegao.css', 'style.css', 'composer.css', 'right-bar.css', 'editor.css', 'modes.css', 'campaigns.css', 'youtube-feed.css')
LIGHT_SURFACES = ('#FFFFFF', '#F6F3EF')
# Tokens that are only ever text on --media (dark in both themes): checked against it instead of the light surfaces.
ON_MEDIA_TOKENS = {'--text-on-media': '#0E0C0B'}


def luminance(hex_color):
    h = hex_color.lstrip('#')
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lin = lambda v: v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4
    return .2126 * lin(r) + .7152 * lin(g) + .0722 * lin(b)


def contrast(a, b):
    x, y = luminance(a), luminance(b)
    return (max(x, y) + .05) / (min(x, y) + .05)


def custom_properties(block):
    return {m.group(1): m.group(2).strip() for m in re.finditer(r'(--[\w-]+)\s*:\s*([^;]+);', block)}


def strip_comments(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def theme_tokens(css):
    """Tokens in force in the light theme: the plain :root block (shared tokens), overridden by the light block."""
    css = strip_comments(css)
    tokens = {}
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', css):
        if m.group(1).strip() == ':root':
            tokens.update(custom_properties(m.group(2)))
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', css):
        if m.group(1).strip() == '[data-theme="light"]':
            tokens.update(custom_properties(m.group(2)))
    return tokens


def resolve(name, tokens, seen=()):
    if name in seen or name not in tokens:
        raise KeyError(name)
    value = tokens[name]
    ref = re.fullmatch(r'var\((--[\w-]+)\)', value)
    return resolve(ref.group(1), tokens, seen + (name,)) if ref else value


class PegaoAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        import importlib
        import app as A
        importlib.reload(A)
        from fastapi.testclient import TestClient
        cls.pc = TestClient(A.app, client=('127.0.0.1', 40001), base_url='http://127.0.0.1:8770')      # the PC itself; other hosts are gated by phone.py

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        cls.tmp.cleanup()

    def test_fonts_route_serves_woff2_only(self):
        ok = self.pc.get('/fonts/Inter-Regular.woff2')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.headers['content-type'], 'font/woff2')
        # OFL-Inter.txt exists in fonts/: only the name guard keeps it from being served
        self.assertTrue((ROOT / 'fonts' / 'OFL-Inter.txt').is_file())
        for bad in ('x.css', 'missing.woff2', '..%2Fapp.py', 'a.b.woff2', 'OFL-Inter.txt'):
            self.assertEqual(self.pc.get('/fonts/' + bad).status_code, 404, bad)

    def test_no_google_fonts(self):
        files = [p for pattern in ('*.css', '*.js') for p in ROOT.glob(pattern)] + [ROOT / 'index.html', ROOT / 'mobile.html']
        self.assertTrue(files)
        for p in files:
            self.assertNotIn('fonts.googleapis.com', p.read_text(encoding='utf-8'), p.name)

    def test_manifest_is_pegao(self):
        m = self.pc.get('/app.webmanifest').json()
        self.assertEqual(m['name'], 'Pegao')
        self.assertEqual(m['theme_color'], '#141210')
        icon = self.pc.get('/favicon.svg')
        self.assertEqual(icon.status_code, 200)
        self.assertTrue(icon.headers['content-type'].startswith('image/svg+xml'))

    def test_index_theme_bootstrap(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<html lang="es" data-theme="dark">', html)
        self.assertLess(html.index('/assets/theme.js'), html.index('rel="stylesheet"'))

    def test_light_text_tokens_reach_aa(self):
        tokens = theme_tokens((ROOT / 'pegao.css').read_text(encoding='utf-8'))
        used = set()
        for name in CSS_FILES:
            css = strip_comments((ROOT / name).read_text(encoding='utf-8'))
            for decl in re.finditer(r'(?<![\w-])color\s*:\s*([^;}]+)', css):
                used.update(re.findall(r'var\((--[\w-]+)', decl.group(1)))
        self.assertIn('--brand-text', used)
        self.assertIn('--text-on-media', used)
        failures = []
        for token in sorted(used):
            try:
                value = resolve(token, tokens)
            except KeyError:
                failures.append(f'{token}: not defined in the light theme')
                continue
            if not re.fullmatch(r'#[0-9A-Fa-f]{6}', value):
                failures.append(f'{token}: {value} is not a plain hex colour')
                continue
            for surface in ((ON_MEDIA_TOKENS[token],) if token in ON_MEDIA_TOKENS else LIGHT_SURFACES):
                if contrast(value, surface) < 4.5:
                    failures.append(f'{token} {value} on {surface}: {contrast(value, surface):.2f}')
        self.assertEqual(failures, [])
        for token, surface in ON_MEDIA_TOKENS.items():
            self.assertEqual(resolve('--media', tokens).upper(), surface, 'light --media must stay dark')


if __name__ == '__main__':
    unittest.main()

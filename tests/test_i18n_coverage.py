"""The Spanish dictionary covers the static UI, the plain-language errors, and no Devanagari copy ships in the UI."""
import ast
import json
import re
import shutil
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import friendly

VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}
UI_ATTRS = ('placeholder', 'title', 'aria-label', 'label')


def e2e_constant(name):
    """A constant of the crawl check (its allowlist), read from source so both checks share one list."""
    tree = ast.parse((ROOT / 'tests' / 'e2e_ui.py').read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f'{name} not found in tests/e2e_ui.py')


def allow_words():
    return e2e_constant('ALLOW_WORDS')


def translatable(text, allow):
    """Does the text carry words a Spanish reader needs translated? Allowlisted words, digits, units and resolutions do not
    count, and neither does a token with no space that is a path, address or model id."""
    if re.search(e2e_constant('CODE_TOKEN'), text):
        return False
    text = re.sub(r'\b(' + '|'.join(map(re.escape, sorted(allow, key=len, reverse=True))) + r')\b', '', text)
    text = re.sub(e2e_constant('UNIT'), '', text)
    return bool(re.search(r'[A-Za-z]{2}', re.sub(r'\b\d+p?\b', '', text)))


class UiStrings(HTMLParser):
    """Visible text plus placeholder/title/aria-label. Skips script, style, #language options and [data-i18n="off"]."""

    def __init__(self):
        super().__init__()
        self.stack, self.out = [], []

    def skipping(self):
        return any(skip for _, skip in self.stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        skip = tag in ('script', 'style', 'textarea') or a.get('data-i18n') == 'off' or a.get('id') == 'language'
        if not self.skipping() and not skip:
            self.out += [a[k] for k in UI_ATTRS if a.get(k)]
        if tag not in VOID:
            self.stack.append((tag, skip))

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        if not self.skipping():
            self.out.append(data)


def static_strings(name):
    p = UiStrings()
    p.feed((ROOT / name).read_text(encoding='utf-8'))
    return sorted({re.sub(r'\s+', ' ', s).strip() for s in p.out} - {''})


def untranslated(strings):
    """What tests/js/run-translate.js prints for these strings: the ones the dictionary cannot translate."""
    out = subprocess.run(['node', str(ROOT / 'tests' / 'js' / 'run-translate.js')], input=json.dumps(strings),
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# One message per rule in friendly.RULES, in order, each written to match its own regex.
FRIENDLY_SAMPLES = [
    'OSError: [Errno 28] No space left on device',
    'ERROR: [youtube] abc: Private video. Sign in if you have been granted access',
    'ERROR: [youtube] abc: This video is members-only',
    'ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate for some users.',
    'ERROR: This video is not available in your country',
    'ERROR: [youtube] abc: Video unavailable',
    'ERROR: Unsupported URL: https://example.com/page',
    'urllib.error.URLError: <urlopen error [Errno 11001] getaddrinfo failed>',
    "FileNotFoundError: [WinError 2] The system cannot find the file specified: 'ffmpeg' not found",
    'ERROR: [youtube] abc: This live event will begin in 2 hours',
    'ERROR: [youtube] abc: Video blocked it on copyright grounds',
]


NODE = unittest.skipUnless(shutil.which('node'), 'node is not installed')


class I18nCoverage(unittest.TestCase):
    @NODE
    def test_static_ui_strings_have_spanish(self):
        allow = allow_words()
        strings = [s for name in ('index.html', 'mobile.html') for s in static_strings(name) if translatable(s, allow)]
        self.assertGreater(len(strings), 100)  # the parser really read the pages
        self.assertEqual(untranslated(strings), [])

    @NODE
    def test_friendly_errors_have_spanish(self):
        self.assertEqual(len(FRIENDLY_SAMPLES), len(friendly._COMPILED), 'one sample per rule')
        shown = []
        for sample, rule in zip(FRIENDLY_SAMPLES, friendly._COMPILED):
            self.assertTrue(rule[0].search(sample), sample)
            plain = friendly.explain(sample)[0]
            self.assertNotIn('\n', plain, 'only the English sentence is shown')
            shown.append(plain)
        self.assertEqual(untranslated(shown), [])

    def test_no_devanagari_ui_copy(self):
        dev = re.compile('[ऀ-ॿ]')
        for name in ('index.html', 'mobile.html'):
            text = re.sub(r'<select id="language".*?</select>', '', (ROOT / name).read_text(encoding='utf-8'), flags=re.S)
            self.assertIsNone(dev.search(text), name)
        app = (ROOT / 'app.py').read_text(encoding='utf-8')
        served = re.search(r"if name not in \(([^)]*)\)", app).group(1)
        for js in re.findall(r"'([\w.-]+\.js)'", served):
            # a regex literal that matches Devanagari letters is code, not copy
            text = re.sub(r'/(?:[^/\n\\]|\\.)*[ऀ-ॿ](?:[^/\n\\]|\\.)*/[gimsuy]*', '', (ROOT / js).read_text(encoding='utf-8'))
            self.assertIsNone(dev.search(text), js)
        for sample in FRIENDLY_SAMPLES:
            self.assertIsNone(dev.search(friendly.explain(sample)[0]), sample)


if __name__ == '__main__':
    unittest.main()

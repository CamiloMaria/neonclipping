"""alerts.html carries the Pegao tokens and keeps the ids and behaviour its script depends on."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / 'alerts.html').read_text(encoding='utf-8')
STYLE = re.search(r'<style>(.*?)</style>', PAGE, re.S).group(1)


class AlertsPage(unittest.TestCase):
    def test_uses_the_pegao_tokens_dark_by_default(self):
        self.assertIn('<html lang="es" data-theme="dark">', PAGE)
        self.assertRegex(PAGE, r'<link rel="stylesheet" href="/assets/pegao\.css\?v=[\w-]+">')
        for token in ('--font-sans', '--panel-bg', '--hairline', '--text-muted'):
            self.assertIn(f'var({token})', STYLE)
        self.assertNotIn('system-ui', STYLE)
        self.assertNotIn('color-scheme: light', PAGE)

    def test_one_filled_primary_and_44px_targets(self):
        self.assertEqual(len(re.findall(r'class="primary"', PAGE)), 1)
        self.assertRegex(STYLE, r'button\.secondary \{[^}]*min-height: 44px')

    def test_reading_text_is_13px_or_larger(self):
        sizes = [float(n) for n in re.findall(r'font-size:\s*([\d.]+)px', STYLE)] + [float(n) for n in re.findall(r'font:\s*\d+\s+([\d.]+)px', STYLE)]
        self.assertTrue(sizes and min(sizes) >= 13, sizes)
        self.assertNotIn('opacity', STYLE)          # muted text uses a token that reaches contrast, not a faded one

    def test_keeps_the_ids_the_script_uses(self):
        for i in ('show', 'code', 'qr', 'topic', 'test', 'got', 'state'):
            self.assertIn(f'id="{i}"', PAGE)
        self.assertIn("'/live/alerts/code'", PAGE)


if __name__ == '__main__':
    unittest.main()

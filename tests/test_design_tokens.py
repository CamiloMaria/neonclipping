"""DESIGN.md front matter and pegao.css carry the same token values, in both themes."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# front matter colour key -> CSS custom property
COLOR_TOKENS = {
    'primary': '--brand', 'primary-bright': '--brand-text', 'on-primary': '--brand-ink', 'accent': '--accent-text',
    'hue-1': '--hue-1', 'hue-2': '--hue-2', 'hue-3': '--hue-3', 'hue-4': '--hue-4', 'hue-5': '--hue-5', 'hue-6': '--hue-6',
    'shell': '--shell', 'panel': '--panel-bg', 'sunken': '--sunken', 'raised': '--raised', 'media': '--media', 'text-on-media': '--text-on-media',
    'hairline': '--hairline', 'hairline-strong': '--line-strong', 'text': '--text', 'text-secondary': '--text-2', 'text-muted': '--text-muted',
    'focus': '--focus', 'success': '--ok-fg', 'danger': '--bad-fg', 'warning': '--warn-fg', 'info': '--info-fg', 'live': '--live-fg',
    'chart-on': '--brand-text', 'chart-cut': '--hue-2',
}
ROUNDED_TOKENS = {'xs': '--r-xs', 'sm': '--r-sm', 'md': '--r-md', 'lg': '--r-lg', 'xl': '--r-xl', 'pill': '--r-pill'}


def front_matter_section(text, name):
    """The `key: "value"` lines indented under a top-level `name:` of the front matter (no YAML dependency)."""
    head = re.match(r'---\n(.*?)\n---\n', text, re.S).group(1)
    block = re.search(rf'^{name}:\n((?:[ \t]+.*\n?|\n)*)', head + '\n', re.M).group(1)
    return {m.group(1): m.group(2) for m in re.finditer(r'^  ([\w-]+):\s*"?([^"\n]+?)"?\s*$', block, re.M)}


def custom_properties(css, selector):
    """The custom properties of the rule whose selector is exactly `selector`."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    out = {}
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', css):
        if m.group(1).strip() == selector:
            out.update({k: v.strip() for k, v in re.findall(r'(--[\w-]+)\s*:\s*([^;]+);', m.group(2))})
    return out


class DesignTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        css = (ROOT / 'pegao.css').read_text(encoding='utf-8')
        shared = custom_properties(css, ':root')
        cls.dark = {**shared, **custom_properties(css, ':root,[data-theme="dark"]')}
        cls.light = {**cls.dark, **custom_properties(css, '[data-theme="light"]')}
        text = (ROOT / 'DESIGN.md').read_text(encoding='utf-8')
        cls.colors = front_matter_section(text, 'colors')
        cls.rounded = front_matter_section(text, 'rounded')
        cls.spacing = front_matter_section(text, 'spacing')

    def test_every_front_matter_colour_is_known(self):
        keys = {k[6:] if k.startswith('light-') else k for k in self.colors}
        self.assertEqual(sorted(keys - set(COLOR_TOKENS)), [], 'a front matter colour has no CSS token mapped to it')
        self.assertEqual(sorted(set(COLOR_TOKENS) - set(self.colors)), [], 'a mapped token is missing from the front matter')

    def test_dark_theme_colours_equal_the_stylesheet(self):
        for key, var in COLOR_TOKENS.items():
            with self.subTest(key=key):
                self.assertEqual(self.colors[key].upper(), self.dark[var].upper(), f'{key} vs {var} in dark')

    def test_light_theme_colours_equal_the_stylesheet(self):
        for key, var in COLOR_TOKENS.items():
            with self.subTest(key=key):
                # a colour without a `light-` key is declared the same in both themes
                self.assertEqual(self.colors.get('light-' + key, self.colors[key]).upper(), self.light[var].upper(), f'{key} vs {var} in light')

    def test_a_light_key_is_only_written_when_the_theme_differs(self):
        for key, var in COLOR_TOKENS.items():
            if 'light-' + key in self.colors:
                with self.subTest(key=key):
                    self.assertNotEqual(self.dark[var].upper(), self.light[var].upper(), f'{key} has a light- key but both themes agree')

    def test_radii_and_inset_equal_the_stylesheet(self):
        for key, var in ROUNDED_TOKENS.items():
            with self.subTest(key=key):
                self.assertEqual(self.rounded[key], self.dark[var])
        self.assertEqual(self.spacing['inset'], self.dark['--inset'])
        self.assertEqual(self.spacing['sidebar'], self.dark['--side-w'])


if __name__ == '__main__':
    unittest.main()

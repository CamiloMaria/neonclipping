"""DESIGN.md front matter and the stylesheets carry the same token, type and component values (colours in both themes)."""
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
# typography role -> (stylesheet, selector) of the rule that sets it
TYPOGRAPHY_RULES = {
    'sans': ('pegao.css', 'body'), 'title': ('pegao.css', '.create-title h2'), 'kpi': ('campaigns.css', '.campaign-money strong'),
    'label': ('pegao.css', '.nav-label'), 'field-label': ('style.css', 'label'),
}
# component -> (stylesheet, selectors merged in order) and the CSS property each front matter key is read from
COMPONENT_RULES = {
    'button-primary': ('pegao.css', ['.primary']), 'button-secondary': ('pegao.css', ['.secondary']),
    'work-panel': ('pegao.css', ['main']), 'live-card': ('style.css', ['.live-card']),
    'nav-item': ('pegao.css', ['.nav']), 'nav-item-active': ('pegao.css', ['.nav', '.nav.active']),
    'status-pill': ('pegao.css', ['.pill', '.pill[data-tone=ok]']),
}
COMPONENT_PROPS = {'backgroundColor': 'background', 'textColor': 'color', 'rounded': 'border-radius', 'height': 'min-height', 'padding': 'padding'}
ROUNDED_TOKENS = {'xs': '--r-xs', 'sm': '--r-sm', 'md': '--r-md', 'lg': '--r-lg', 'xl': '--r-xl', 'pill': '--r-pill'}


def front_matter_section(text, name):
    """The `key: "value"` lines indented under a top-level `name:` of the front matter (no YAML dependency)."""
    head = re.match(r'---\n(.*?)\n---\n', text, re.S).group(1)
    block = re.search(rf'^{name}:\n((?:[ \t]+.*\n?|\n)*)', head + '\n', re.M).group(1)
    return {m.group(1): m.group(2) for m in re.finditer(r'^  ([\w-]+):\s*"?([^"\n]+?)"?\s*$', block, re.M)}


def front_matter_nested(text, name):
    """`name:` of the front matter as {role: {property: value}} (two levels, comments skipped)."""
    head = re.match(r'---\n(.*?)\n---\n', text, re.S).group(1)
    block = re.search(rf'^{name}:\n((?:[ \t]+.*\n?|\n)*)', head + '\n', re.M).group(1)
    out, role = {}, None
    for line in block.splitlines():
        if re.match(r'^\s*#', line) or not line.strip():
            continue
        m = re.match(r'^  ([\w-]+):\s*$', line)
        if m:
            role = out.setdefault(m.group(1), {})
            continue
        m = re.match(r'^    ([\w-]+):\s*"?([^"\n]+?)"?\s*$', line)
        if m and role is not None:
            role[m.group(1)] = m.group(2)
    return out


def top_level_rules(css):
    """[(selector, {property: value})] for the rules outside any at-rule, in file order."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    out, depth, start, head = [], 0, 0, ''
    for i, ch in enumerate(css):
        if ch == '{':
            if depth == 0:
                head, start = css[start:i].strip(), i + 1
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                if not head.startswith('@'):
                    body = css[start:i]
                    decls = {k.strip(): v.strip() for k, v in re.findall(r'([\w-]+)\s*:\s*([^;]+?)\s*(?:;|$)', body)}
                    out.append((head, decls))
                start = i + 1
    return out


def declarations(css, selector):
    """The merged declarations (later wins) of every top-level rule whose selector list names exactly `selector`."""
    merged = {}
    for head, decls in top_level_rules(css):
        if selector in [part.strip() for part in head.split(',')]:
            merged.update(decls)
    return merged


def custom_properties(css, selector):
    """The custom properties of the rule whose selector is exactly `selector`."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    out = {}
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', css):
        if m.group(1).strip() == selector:
            out.update({k: v.strip() for k, v in re.findall(r'(--[\w-]+)\s*:\s*([^;]+);', m.group(2))})
    return out


def px(value):
    """`14px`, `2.25rem` or a clamp() (its last argument, the largest size) as a number of pixels."""
    value = re.sub(r'^clamp\(.*,\s*([^,)]+)\)$', r'\1', value.strip())
    m = re.fullmatch(r'(-?[\d.]+)(px|rem|em)', value)
    return float(m.group(1)) * (1 if m.group(2) == 'px' else 16)


def typography_of(decls, root):
    """The role properties a rule sets, in the front matter's vocabulary (shorthand `font` and longhands both read)."""
    out = {}
    font = decls.get('font')
    if font:
        m = re.fullmatch(r'(?:(\d{3})\s+)?(\S+?)(?:/(\S+))?\s+(.+)', font)
        out.update({'fontWeight': m.group(1) or '400', 'fontSize': m.group(2), 'lineHeight': m.group(3), 'family': m.group(4)})
    for css_key, key in (('font-family', 'family'), ('font-size', 'fontSize'), ('font-weight', 'fontWeight'),
                         ('line-height', 'lineHeight'), ('letter-spacing', 'letterSpacing'), ('font-variant-numeric', 'fontFeature')):
        if css_key in decls:
            out[key] = decls[css_key]
    var = re.fullmatch(r'var\((--[\w-]+)\)', out.get('family', ''))
    if var:
        out['family'] = root[var.group(1)]
    if 'family' in out:
        out['fontFamily'] = out.pop('family').split(',')[0].strip().strip('"\'')
    return out


def same_typography_value(key, expected, actual):
    if key == 'fontSize':
        return px(expected) == px(actual)
    if key == 'letterSpacing':
        return float(expected.removesuffix('em')) == float(actual.removesuffix('em'))
    if key == 'fontFeature':
        return {'tnum': 'tabular-nums'}.get(expected, expected) == actual
    return str(expected) == str(actual)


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
        cls.typography = front_matter_nested(text, 'typography')
        cls.components = front_matter_nested(text, 'components')
        cls.sheets = {n: (ROOT / n).read_text(encoding='utf-8') for n in ('pegao.css', 'style.css', 'campaigns.css')}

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

    def test_typography_roles_equal_the_stylesheet(self):
        self.assertEqual(sorted(self.typography), sorted(TYPOGRAPHY_RULES), 'a typography role has no rule mapped to it')
        for role, (sheet, selector) in TYPOGRAPHY_RULES.items():
            actual = typography_of(declarations(self.sheets[sheet], selector), self.dark)
            for key, expected in self.typography[role].items():
                with self.subTest(role=role, key=key):
                    self.assertIn(key, actual, f'{sheet} `{selector}` does not set {key}')
                    self.assertTrue(same_typography_value(key, expected, actual[key]), f'{role}.{key}: {expected} vs {actual[key]}')

    def test_the_panel_padding_equals_the_stylesheet(self):
        main = declarations(self.sheets['pegao.css'], 'main')
        self.assertEqual(self.spacing['panel-padding'], main['padding'])

    def test_components_equal_the_stylesheet(self):
        self.assertEqual(sorted(self.components), sorted(COMPONENT_RULES), 'a component has no rule mapped to it')
        for name, (sheet, selectors) in COMPONENT_RULES.items():
            decls = {}
            for selector in selectors:
                decls.update(declarations(self.sheets[sheet], selector))
            for key, expected in self.components[name].items():
                with self.subTest(component=name, key=key):
                    css_key = COMPONENT_PROPS[key]
                    self.assertIn(css_key, decls, f'{sheet} {selectors} does not set {css_key}')
                    ref = re.fullmatch(r'\{(colors|rounded)\.([\w-]+)\}', expected)
                    if ref:
                        table = COLOR_TOKENS if ref.group(1) == 'colors' else ROUNDED_TOKENS
                        expected = f'var({table[ref.group(2)]})'
                    self.assertEqual(expected, decls[css_key], f'{name}.{key}')


if __name__ == '__main__':
    unittest.main()

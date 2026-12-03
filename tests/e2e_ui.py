"""Browser checks for the UI (Playwright, Chromium).

    uv run -q --with playwright python tests/e2e_ui.py --base http://127.0.0.1:8790 <check> [...]

Checks: views, overflow, contrast, inventory, crawl, primaries.
Each prints a JSON report and exits 1 when it fails. To add a check, write a
function ``(args) -> (ok, report)`` and register it in CHECKS.
"""
import argparse
import glob
import json
import os
import re
import sys
import tempfile

from playwright.sync_api import sync_playwright

WIDTHS = (1440, 390)
ALL_THEMES = ("dark", "light")
# Dialogs opened from the sidebar; tabs are discovered inside whichever dialog is open.
DIALOG_OPENERS = ("#side-settings", "#side-campaigns", "#report-side")
TAB_SELECTOR = "dialog[open] .st-tabs [data-st]"
# Tabs of the Advanced section: same discovery, wherever it lives.
ADV_TAB_SELECTOR = "[data-advanced-tab]"
# Words that stay untranslated on purpose. Extend as the product grows.
ALLOW_WORDS = ("Pegao", "YouTube", "TikTok", "Twitch", "Kick", "MP4", "SRT", "FFmpeg", "GPU", "NVIDIA",
               "Instagram", "Reels", "Shorts", "Whisper", "Gemini", "OpenAI", "Claude", "Groq", "AI")

# --- in-page helpers (shared by the checks) -------------------------------------------------
JS_LIB = r"""
(() => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const rgba = c => {
    const m = /^(?:rgba?|color\(srgb)\(?\s*([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/.exec(c.trim());
    if (m) {
      const k = c.startsWith('color(') ? 255 : 1;
      const a = m[4] === undefined ? 1 : m[4].endsWith('%') ? parseFloat(m[4]) / 100 : parseFloat(m[4]);
      return [m[1] * k, m[2] * k, m[3] * k, a];
    }
    cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (f, b) => { const a = f[3]; return [0, 1, 2].map(i => f[i] * a + b[i] * (1 - a)).concat(1); };
  const lum = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const hint = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + [...e.classList].slice(0, 2).map(c => '.' + c).join('');
  const shown = e => e.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
  const collapse = s => s.replace(/\s+/g, ' ').trim();
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'OPTION', 'TEXTAREA', 'TITLE']);
  const texts = () => {
    const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) {
      const s = collapse(n.nodeValue), el = n.parentElement;
      if (!s || !el || SKIP.has(el.tagName) || !shown(el)) continue;
      const r = document.createRange(); r.selectNodeContents(n);
      const b = r.getBoundingClientRect(); if (b.width < 1 || b.height < 1) continue;
      out.push({ n, el, s });
    }
    return out;
  };
  window.__e2e = { rgba, over, ratio, hint, shown, collapse, texts };
})();
"""

JS_CONTRAST = r"""
() => {
  const { rgba, over, ratio, hint, texts } = window.__e2e;
  const canvasBg = /dark/.test(getComputedStyle(document.documentElement).colorScheme) ? [18, 18, 18, 1] : [255, 255, 255, 1];
  const fail = [], seen = new Set(); let total = 0, unresolved = 0;
  for (const { el, s } of texts()) {
    total++;
    const layers = []; let blocked = false, opacity = 1;
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      opacity *= parseFloat(cs.opacity);
      if (cs.backgroundImage !== 'none') { blocked = true; break; }
      const c = rgba(cs.backgroundColor);
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    // shortcut: a gradient or image behind the text is not sampled, only counted
    if (blocked) { unresolved++; continue; }
    let bg = layers.length && layers[layers.length - 1][3] >= 1 ? layers.pop() : canvasBg;
    while (layers.length) bg = over(layers.pop(), bg);
    const fg0 = rgba(getComputedStyle(el).color);
    const fg = over([fg0[0], fg0[1], fg0[2], fg0[3] * opacity], bg);
    const r = ratio(fg, bg);
    if (r < 4.5) {
      const key = hint(el) + '|' + s; if (seen.has(key)) continue; seen.add(key);
      fail.push({ el: hint(el), text: s.slice(0, 60), ratio: +r.toFixed(2), fg: fg.slice(0, 3).map(Math.round), bg: bg.slice(0, 3).map(Math.round) });
    }
  }
  return { total, unresolved, failures: fail };
}
"""

JS_SEED_CONTRAST = """() => { const p = document.createElement('p'); p.id = 'selftest-contrast';
  p.setAttribute('style', 'color:#777;background:#555;position:fixed;top:0;left:0;z-index:99999;margin:0;padding:8px');
  p.textContent = 'Seeded low contrast'; document.body.append(p); }"""

JS_INVENTORY = r"""
() => {
  const { collapse, shown, hint } = window.__e2e;
  const sel = 'button,a[href],input,select,textarea,summary,[role=button],[role=tab],[role=switch]';
  return [...document.querySelectorAll(sel)].filter(shown).map(e => {
    let text = collapse(e.textContent || '');
    // Fall back to the rendered text when no translator is loaded yet.
    if (window.I18n && I18n.original) { try { text = collapse(I18n.original(e) || text); } catch (_) {} }
    return { tag: e.tagName.toLowerCase(), id: e.id || null, class: e.className && e.className.baseVal === undefined ? e.className : '',
      type: e.getAttribute('type'), text, label: e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('placeholder') || null };
  });
}
"""

JS_OVERFLOW = r"""
() => {
  const d = document.documentElement, w = d.clientWidth, wide = [];
  for (const e of document.body.querySelectorAll('*')) {
    const r = e.getBoundingClientRect();
    if (r.width && r.right > w + 1 && window.__e2e.shown(e) && wide.length < 8) wide.push({ el: window.__e2e.hint(e), right: Math.round(r.right) });
  }
  return { scrollWidth: d.scrollWidth, clientWidth: w, over: d.scrollWidth > w + 1, wide };
}
"""

JS_CRAWL = r"""
(allow) => {
  const { texts, collapse, shown } = window.__e2e;
  const words = new RegExp('\\b(' + allow.join('|') + ')\\b', 'g');
  const letters = s => /[A-Za-z]/.test(s.replace(words, '').replace(/\b\d+p?\b/g, ''));
  const has = !!(window.I18n && I18n.original), found = [];
  const orig = el => { try { return collapse(I18n.original(el) || ''); } catch (_) { return ''; } };
  for (const { el, s } of texts()) {
    if (el.closest('[data-i18n="off"]') || el.closest('input,textarea,video,canvas,[contenteditable]')) continue;
    if (!letters(s)) continue;
    if (!has || orig(el).includes(s)) found.push({ kind: 'text', el: window.__e2e.hint(el), text: s.slice(0, 80) });
  }
  for (const attr of ['placeholder', 'title', 'aria-label', 'alt']) {
    for (const el of document.querySelectorAll('[' + attr + ']')) {
      const s = collapse(el.getAttribute(attr));
      if (!s || !shown(el) || el.closest('[data-i18n="off"]') || !letters(s)) continue;
      if (!has || !el.hasAttribute('data-i18n-orig-' + attr)) found.push({ kind: attr, el: window.__e2e.hint(el), text: s.slice(0, 80) });
    }
  }
  return { i18n: has, found };
}
"""

JS_PRIMARIES = r"""
() => {
  const { rgba, shown, hint } = window.__e2e;
  const root = getComputedStyle(document.documentElement);
  // Before the brand token exists the current accent is --pink.
  const token = root.getPropertyValue('--brand').trim() ? '--brand' : '--pink';
  const want = rgba(root.getPropertyValue(token).trim()).map(Math.round).join();
  const els = [...document.body.querySelectorAll('*')].filter(e => shown(e) && e.getBoundingClientRect().width > 0
    && rgba(getComputedStyle(e).backgroundColor).map(Math.round).join() === want);
  return { token, count: els.length, elements: els.slice(0, 20).map(hint) };
}
"""


# --- browser plumbing ------------------------------------------------------------------------
def chromium_path():
    if os.environ.get("CHROMIUM_BIN"):
        return os.environ["CHROMIUM_BIN"]
    found = sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome")),
                   key=lambda p: int(re.search(r"chromium-(\d+)", p).group(1)))
    if not found:
        sys.exit("no Chromium found: set CHROMIUM_BIN")
    return found[-1]


def settle(page):
    page.wait_for_load_state("load")
    page.wait_for_timeout(400)


def close_dialogs(page):
    for _ in range(3):
        if not page.locator("dialog[open]").count():
            return
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)


def click_tabs(page, selector, state):
    """Yield one state per tab found by selector. Re-queries each time: a click may rebuild the tab bar."""
    for i in range(page.locator(selector).count()):
        tab = page.locator(selector).nth(i)
        if not tab.is_visible():
            continue
        label = (tab.get_attribute("data-st") or tab.get_attribute("data-advanced-tab") or tab.inner_text()).strip()[:30]
        tab.click()
        page.wait_for_timeout(300)
        yield f"{state}/tab:{label}"


def states(page):
    """Visit every sidebar view, every sidebar dialog and every tab; yield each state's name once it is shown."""
    views = page.eval_on_selector_all("[data-view]", "els => els.map(e => e.dataset.view)")
    for view in views:
        page.click(f'[data-view="{view}"]')
        page.wait_for_timeout(400)
        yield f"view:{view}"
        yield from click_tabs(page, ADV_TAB_SELECTOR, f"view:{view}")
    if views:
        page.click(f'[data-view="{views[0]}"]')
    for opener in DIALOG_OPENERS:
        if not page.locator(opener).count() or not page.locator(opener).is_visible():
            continue
        page.click(opener)
        page.wait_for_timeout(500)
        if not page.locator("dialog[open]").count():
            continue
        name = f"dialog:{opener.lstrip('#')}"
        yield name
        yield from click_tabs(page, TAB_SELECTOR, name)
        yield from click_tabs(page, ADV_TAB_SELECTOR, name)
        close_dialogs(page)


def run(args, fn, themes, widths=WIDTHS, walk=True):
    """Call fn(page, state, theme, width) for each state; return the list of its results."""
    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in themes:
            for width in widths:
                ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
                ctx.add_init_script(f"try{{localStorage.setItem('pegao-theme','{theme}')}}catch(e){{}}")
                page = ctx.new_page()
                page.goto(f"{args.base}/?theme={theme}")
                settle(page)
                page.evaluate(JS_LIB)
                for state in (states(page) if walk else ["page"]):
                    page.evaluate(JS_LIB)  # idempotent; a reload would drop it
                    out.append(fn(page, state, theme, width))
                ctx.close()
        browser.close()
    return out


def tag(state, theme, width, **extra):
    return {"state": state, "theme": theme, "width": width, **extra}


# --- checks: each returns (ok, report) ------------------------------------------------------
def check_views(args):
    os.makedirs(args.out, exist_ok=True)

    def shot(page, state, theme, width):
        name = re.sub(r"[^a-z0-9]+", "-", f"{theme}-{width}-{state}".lower()).strip("-") + ".png"
        path = os.path.join(args.out, name)
        page.screenshot(path=path)
        return tag(state, theme, width, file=path)

    shots = run(args, shot, args.themes or ALL_THEMES)
    return bool(shots), {"count": len(shots), "out": args.out, "shots": shots}


def check_overflow(args):
    res = run(args, lambda pg, s, t, w: tag(s, t, w, **pg.evaluate(JS_OVERFLOW)), args.themes or ALL_THEMES)
    bad = [r for r in res if r["over"]]
    return not bad, {"checked": len(res), "overflowing": bad}


def check_contrast(args):
    def one(page, state, theme, width):
        if args.selftest:
            page.evaluate(JS_SEED_CONTRAST)
        return tag(state, theme, width, **page.evaluate(JS_CONTRAST))

    res = run(args, one, args.themes or ALL_THEMES, walk=not args.selftest)
    fails = [r for r in res if r["failures"]]
    if args.selftest:  # the check passes only when it flags the seeded element
        hit = any(f["el"] == "p#selftest-contrast" for r in res for f in r["failures"])
        return hit, {"selftest": True, "flagged_seed": hit, "results": res}
    return not fails, {"checked": len(res), "unresolved_gradients": sum(r["unresolved"] for r in res),
                       "failing_states": [r for r in fails]}


def check_inventory(args):
    res = run(args, lambda pg, s, t, w: tag(s, t, w, controls=pg.evaluate(JS_INVENTORY)), args.themes or ("dark",), widths=(1440,))
    if args.save:
        with open(args.save, "w") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return True, {"saved": args.save, "states": [{"state": r["state"], "controls": len(r["controls"])} for r in res],
                  "nav": [c["text"] for r in res for c in r["controls"] if "nav" in c["class"].split()][:12], "inventory": res}


def check_crawl(args):
    def one(page, state, theme, width):
        if page.evaluate("!!(window.I18n && I18n.lang && I18n.lang() !== 'es')"):
            page.evaluate("I18n.setLang('es')")
        return tag(state, theme, width, **page.evaluate(JS_CRAWL, list(ALLOW_WORDS)))

    res = run(args, one, args.themes or ("dark",), widths=(1440,))
    found = sum(len(r["found"]) for r in res)
    i18n = all(r["i18n"] for r in res)
    # Without a translator everything is "untranslated"; only --strict turns that into a failure.
    return (found == 0 or not args.strict), {"i18n": i18n, "strict": args.strict, "untranslated": found,
                                             "states": [r for r in res if r["found"]]}


def check_primaries(args):
    res = run(args, lambda pg, s, t, w: tag(s, t, w, **pg.evaluate(JS_PRIMARIES)), args.themes or ("dark",), widths=(1440,))
    worst = max(r["count"] for r in res)
    ok = args.max_primaries is None or worst <= args.max_primaries
    return ok, {"token": res[0]["token"], "max_per_state": worst, "limit": args.max_primaries,
                "total_across_states": sum(r["count"] for r in res), "states": res}


CHECKS = {"views": check_views, "overflow": check_overflow, "contrast": check_contrast,
          "inventory": check_inventory, "crawl": check_crawl, "primaries": check_primaries}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="server URL, e.g. http://127.0.0.1:8790")
    ap.add_argument("--chromium", help="Chromium binary (default: CHROMIUM_BIN or newest in the Playwright cache)")
    ap.add_argument("--themes", type=lambda s: s.split(","), help="comma list: dark,light")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "e2e-ui"), help="views: screenshot directory")
    ap.add_argument("--save", help="inventory: also write the report to this file")
    ap.add_argument("--selftest", action="store_true", help="contrast: seed a low-contrast element and require it be flagged")
    ap.add_argument("--strict", action="store_true", help="crawl: fail on any untranslated string")
    ap.add_argument("--max-primaries", type=int, help="primaries: fail above this count in any state")
    ap.add_argument("checks", nargs="+", choices=sorted(CHECKS))
    args = ap.parse_args()
    args.base = args.base.rstrip("/")
    ok_all = True
    for name in args.checks:
        ok, report = CHECKS[name](args)
        ok_all &= ok
        print(json.dumps({"check": name, "ok": ok, **report}, ensure_ascii=False, indent=1))
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()

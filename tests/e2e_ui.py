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
DIALOG_OPENERS = ("#side-settings", "#side-campaigns", "#report-side", "#side-storage")
# The clip editor is a view of its own: a sidebar button (not a [data-view]) that shows #clip-editor-view.
CLIP_EDITOR_NAV = "#nav-clip-editor"
TAB_SELECTOR = "dialog[open] .st-tabs [data-st]"
# Advanced section of the editor: a toggle that reveals the tab bar (the first tab opens with it).
ADV_TOGGLE = "#adv-toggle"
ADV_TAB_SELECTOR = "#adv .tabs [role=tab]"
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
  // An open modal hides everything behind it from the user, so checks look only inside it.
  const root = () => document.querySelector('dialog[open]') || document.body;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'OPTION', 'TEXTAREA', 'TITLE']);
  const texts = () => {
    const out = [], w = document.createTreeWalker(root(), NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) {
      const s = collapse(n.nodeValue), el = n.parentElement;
      if (!s || !el || SKIP.has(el.tagName) || !shown(el)) continue;
      const r = document.createRange(); r.selectNodeContents(n);
      const b = r.getBoundingClientRect(); if (b.width < 1 || b.height < 1) continue;
      out.push({ n, el, s });
    }
    return out;
  };
  window.__e2e = { rgba, over, ratio, hint, shown, collapse, texts, root };
})();
"""

JS_CONTRAST = r"""
() => {
  const { rgba, over, ratio, hint, texts } = window.__e2e;
  const canvasBg = /dark/.test(getComputedStyle(document.documentElement).colorScheme) ? [18, 18, 18, 1] : [255, 255, 255, 1];
  // Opaque candidate backgrounds behind e: one per gradient stop, so the worst stop decides.
  // null when an image (url) or an unparseable gradient is involved.
  const base = e => {
    if (!e) return [canvasBg];
    const cs = getComputedStyle(e), c = rgba(cs.backgroundColor);
    const below = () => { const b = base(e.parentElement); return b && (c[3] >= 1 ? [c] : c[3] > 0 ? b.map(x => over(c, x)) : b); };
    if (cs.backgroundImage === 'none') return c[3] >= 1 ? [c] : below();
    const stops = cs.backgroundImage.includes('url(') ? [] : (cs.backgroundImage.match(/rgba?\([^)]*\)/g) || []).map(rgba);
    const under = stops.length && below();
    return under && stops.flatMap(s => under.map(b => over(s, b)));
  };
  // Pictures of burned-in captions keep their own colours (they show what the subtitles look like), so they
  // are not measured. Explicit selectors only; add one with its reason, never a blanket skip.
  const DEPICTIONS = [
    '.ed-style .demo',  // editor caption-style samples: inline colours per style, on the dark --media tile
  ];
  const fail = [], skipped = [], seen = new Set(); let total = 0, depictions = 0;
  for (const { el, s } of texts()) {
    if (DEPICTIONS.some(sel => el.closest(sel))) { depictions++; continue; }
    total++;
    let opacity = 1;
    for (let e = el; e; e = e.parentElement) opacity *= parseFloat(getComputedStyle(e).opacity);
    const bgs = base(el);
    if (!bgs) { if (skipped.length < 30) skipped.push({ el: hint(el), text: s.slice(0, 60) }); continue; }
    const fg0 = rgba(getComputedStyle(el).color);
    let worst = null;
    for (const bg of bgs) {
      const fg = over([fg0[0], fg0[1], fg0[2], fg0[3] * opacity], bg), r = ratio(fg, bg);
      if (!worst || r < worst.r) worst = { r, fg, bg };
    }
    if (worst.r < 4.5) {
      const key = hint(el) + '|' + s; if (seen.has(key)) continue; seen.add(key);
      fail.push({ el: hint(el), text: s.slice(0, 60), ratio: +worst.r.toFixed(2), fg: worst.fg.slice(0, 3).map(Math.round), bg: worst.bg.slice(0, 3).map(Math.round) });
    }
  }
  return { total, depictions, unresolved: skipped.length, unresolved_elements: skipped, failures: fail };
}
"""

JS_SEED_CONTRAST = """() => { const p = document.createElement('p'); p.id = 'selftest-contrast';
  p.setAttribute('style', 'color:#777;background:#555;position:fixed;top:0;left:0;z-index:99999;margin:0;padding:8px');
  p.textContent = 'Seeded low contrast'; document.body.append(p); }"""

JS_INVENTORY = r"""
() => {
  const { collapse, shown, hint } = window.__e2e;
  const sel = 'button,a[href],input,select,textarea,summary,[role=button],[role=tab],[role=switch]';
  return [...window.__e2e.root().querySelectorAll(sel)].filter(shown).map(e => {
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
  const { texts, collapse, shown, root } = window.__e2e;
  const words = new RegExp('\\b(' + allow.join('|') + ')\\b', 'g');
  const letters = s => /[A-Za-z]/.test(s.replace(words, '').replace(/\b\d+p?\b/g, ''));
  const has = !!(window.I18n && I18n.original), found = [];
  const orig = el => { try { return collapse(I18n.original(el) || ''); } catch (_) { return ''; } };
  for (const { el, s } of texts()) {
    if (el.closest('[data-i18n="off"]') || el.closest('input,textarea,video,canvas,[contenteditable]')) continue;
    if (!letters(s)) continue;
    const o = orig(el);
    // An element the translator never touched has no original: that is untranslated too.
    if (!has || !o || o.includes(s)) found.push({ kind: 'text', el: window.__e2e.hint(el), text: s.slice(0, 80) });
  }
  for (const attr of ['placeholder', 'title', 'aria-label', 'alt']) {
    for (const el of root().querySelectorAll('[' + attr + ']')) {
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
  const { rgba, shown, hint, root } = window.__e2e;
  const rootStyle = getComputedStyle(document.documentElement);
  // Before the brand token exists the current accent is --pink.
  const token = rootStyle.getPropertyValue('--brand').trim() ? '--brand' : '--pink';
  const want = rgba(rootStyle.getPropertyValue(token).trim()).map(Math.round).join();
  const els = [...root().querySelectorAll('*')].filter(e => shown(e) && e.getBoundingClientRect().width > 0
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


def click_tabs(page, selector, state, skip_selected=False):
    """Yield one state per tab found by selector, clicking only tabs that are not already open
    (re-clicking an open Advanced tab closes it). Re-queries each time: a click may rebuild the bar."""
    for i in range(page.locator(selector).count()):
        tab = page.locator(selector).nth(i)
        if not tab.is_visible():
            continue
        selected = tab.get_attribute("aria-selected") == "true" or "on" in (tab.get_attribute("class") or "").split()
        if selected and skip_selected:
            continue
        label = (tab.get_attribute("data-st") or tab.get_attribute("data-key") or tab.inner_text()).strip()[:30]
        if not selected:
            tab.click()
            page.wait_for_timeout(300)
        yield f"{state}/tab:{label}"


def advanced_states(page, state):
    """Open the editor's Advanced section, visit each of its tabs, then collapse it again."""
    toggle = page.locator(ADV_TOGGLE)
    if not toggle.count() or not toggle.is_visible():
        return
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()  # reveals the tab bar and opens its first tab
        page.wait_for_timeout(300)
    yield from click_tabs(page, ADV_TAB_SELECTOR, f"{state}/advanced")
    toggle.click()
    page.wait_for_timeout(200)


def states(page):
    """Visit every sidebar view with its Advanced tabs, then every sidebar dialog with its tabs."""
    views = page.eval_on_selector_all("[data-view]", "els => els.map(e => e.dataset.view)")
    for view in views:
        page.click(f'[data-view="{view}"]')
        page.wait_for_timeout(400)
        yield f"view:{view}"
        yield from advanced_states(page, f"view:{view}")
    editor = page.locator(CLIP_EDITOR_NAV)
    if editor.count() and editor.is_visible():
        editor.click()
        page.wait_for_timeout(600)
        first = page.locator(".ed-clip").first
        if first.count():  # open a clip so the timeline, preview and tool panes render
            first.click()
            page.wait_for_timeout(1500)
        yield "view:clip-editor"
        yield from click_tabs(page, ".ed-tabs button", "view:clip-editor")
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
        # A modal blocks the page behind it, so only the dialog's own tabs are walked.
        yield from click_tabs(page, TAB_SELECTOR, name, skip_selected=True)
        close_dialogs(page)


THEME_MISMATCH = []  # states whose applied theme differs from the requested one


def run(args, fn, themes, widths=WIDTHS, walk=True):
    """Call fn(page, state, theme, width) for each state; return the list of its results."""
    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in themes:
            for width in widths:
                ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
                page = ctx.new_page()
                page.goto(f"{args.base}/?theme={theme}")
                settle(page)
                page.evaluate(JS_LIB)
                for state in (states(page) if walk else ["page"]):
                    page.evaluate(JS_LIB)  # idempotent; a reload would drop it
                    result = fn(page, state, theme, width)
                    applied = page.evaluate("document.documentElement.dataset.theme || null")
                    if applied != theme and not (applied is None and args.allow_unthemed):
                        THEME_MISMATCH.append({"state": state, "requested": theme, "applied": applied, "width": width})
                    result["applied_theme"] = applied
                    out.append(result)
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
    # Text over an image or an unparseable gradient cannot be measured: that fails too, unless allowed.
    unresolved = sum(r["unresolved"] for r in res)
    ok = not fails and (not unresolved or args.allow_unresolved)
    return ok, {"checked": len(res), "unresolved": unresolved, "allow_unresolved": args.allow_unresolved,
                "failing_states": fails, "unresolved_states": [r for r in res if r["unresolved"]]}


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
    # With a translator any leftover fails. Without one everything is "untranslated", so only --strict fails.
    return (found == 0 or not (i18n or args.strict)), {"i18n": i18n, "strict": args.strict, "untranslated": found,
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
    ap.add_argument("--strict", action="store_true", help="crawl: fail on untranslated strings even when no translator is loaded")
    ap.add_argument("--allow-unresolved", action="store_true", help="contrast: do not fail on text over unmeasurable backgrounds")
    ap.add_argument("--allow-unthemed", action="store_true", help="accept a page with no data-theme at all (app before the theme switch)")
    ap.add_argument("--max-primaries", type=int, help="primaries: fail above this count in any state")
    ap.add_argument("checks", nargs="+", choices=sorted(CHECKS))
    args = ap.parse_args()
    args.base = args.base.rstrip("/")
    ok_all = True
    for name in args.checks:
        THEME_MISMATCH.clear()
        ok, report = CHECKS[name](args)
        if THEME_MISMATCH:
            ok, report["theme_mismatch"] = False, THEME_MISMATCH[:10]
        ok_all &= ok
        print(json.dumps({"check": name, "ok": ok, **report}, ensure_ascii=False, indent=1))
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()

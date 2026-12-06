"""Browser checks for the UI (Playwright, Chromium).

    uv run -q --with playwright python tests/e2e_ui.py --base http://127.0.0.1:8790 <check> [...]

Checks: views, overflow, contrast, inventory, crawl, primaries, primaries-by-state, live-panel, live-card, sys-pill, i18n, appearance, errors, library, keyboard, touch-targets, labels-wrap, create-order.
Each prints a JSON report and exits 1 when it fails. To add a check, write a
function ``(args) -> (ok, report)`` and register it in CHECKS.
"""
import argparse
import ast
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

WIDTHS = (1440, 390)
ALL_THEMES = ("dark", "light")
# Dialogs opened from the sidebar; tabs are discovered inside whichever dialog is open.
DIALOG_OPENERS = ("#side-settings", "#side-campaigns", "#report-side", "#side-storage")
# The clip editor is a view of its own: a sidebar button (not a [data-view]) that shows #clip-editor-view.
CLIP_EDITOR_NAV = "#nav-clip-editor"
TAB_SELECTOR = "dialog[open] .st-tabs [data-st]"
# Input mode switch of Create clips (Live / Recorded video).
INPUT_SEG = "#input-seg"
# Advanced section of the editor: a toggle that reveals the tab bar (the first tab opens with it).
ADV_TOGGLE = "#adv-toggle"
ADV_TAB_SELECTOR = "#adv .tabs [role=tab]"
# The top bar's button that opens the sidebar drawer at 760 px or less.
MENU_BTN = "#menu-btn"
# Words that stay untranslated on purpose. Extend as the product grows.
ALLOW_WORDS = ("Pegao", "PEGAO STUDIO", "YouTube", "TikTok", "Twitch", "Kick", "MP4", "SRT", "WebVTT", "ASS", "FFmpeg", "GPU",
               "NVIDIA", "Instagram", "Reels", "Shorts", "Whisper", "Gemini", "OpenAI", "Claude", "Groq", "AI Studio", "xAI", "Grok",
               "Anthropic", "OpenRouter", "PIN", "LM Studio", "Ollama", "Gemma4", "Pexels", "GitHub", "Discord", "Zapier", "Whop",
               "Clipster", "Content Rewards", "100x Clipping", "Google", "build.nvidia.com", "Error", "Audio", "Clip", "GTA", "UGC", "Gaming", "Chrome", "Edge", "Firefox", "Brave", "Opera", "Vivaldi",
               # caption styles keep their names; Viral, Editor, Clips and Chat are written the same in Spanish
               "Hormozi", "MrBeast", "Karaoke", "Viral", "Editor", "Clips", "clips", "4K", "fps", "auto", "Chat",
               # the font-size chips and the plain style name read the same in Spanish
               "Aa", "XL", "Normal",
               # the frame-box label reads the same in Spanish
               "SET",
               # language names that Spanish writes the same, and the native names of the two languages the menu opens with
               "Urdu", "Tamil", "Telugu", "Malayalam", "Filipino", "Tagalog", "English", "Español", "Devanagari",
               # the clip-length choices keep the names the platforms use
               "reel", "viral")
# Numbers with a unit, and a token with no space that is a path, address or model id, are not words either.
UNIT = r"\d+(?:\.\d+)?\s?(?:s|ms|min|h|k|MB|GB|px|%)(?![A-Za-z])"
CODE_TOKEN = r"^(?:\S*[A-Za-z0-9][./:@_=\\][A-Za-z0-9\\]\S*|@\S+|\S*\d\S*|#[0-9A-Fa-f]{3,8})$"  # the last form is a colour value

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
  // Inactive components are exempt from the contrast rule (WCAG 1.4.3): these panels are dimmed and inert on purpose.
  // Explicit selectors only, each with its reason.
  const INACTIVE = [
    '#clip-editor-view.ed-dead [inert]',  // the clip editor's tools while the clip's source video is gone: dimmed, not focusable, the warning above them says why
  ];
  const fail = [], skipped = [], seen = new Set(); let total = 0, depictions = 0, inactive = 0;
  for (const { el, s } of texts()) {
    if (DEPICTIONS.some(sel => el.closest(sel))) { depictions++; continue; }
    if (INACTIVE.some(sel => el.closest(sel))) { inactive++; continue; }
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
  return { total, depictions, inactive, unresolved: skipped.length, unresolved_elements: skipped, failures: fail };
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
  // An open modal sits outside the page's scroll width: measure its own box and what pokes out of it.
  const dlg = document.querySelector('dialog[open]');
  let dialogOver = false; const dialogWide = [];
  if (dlg) {
    const b = dlg.getBoundingClientRect();
    dialogOver = dlg.scrollWidth > dlg.clientWidth + 1;
    for (const e of dlg.querySelectorAll('*')) {
      const r = e.getBoundingClientRect();
      if (r.width && r.right > b.right + 1 && window.__e2e.shown(e)) { dialogOver = true; if (dialogWide.length < 8) dialogWide.push({ el: window.__e2e.hint(e), right: Math.round(r.right), dialogRight: Math.round(b.right) }); }
    }
  }
  return { scrollWidth: d.scrollWidth, clientWidth: w, over: d.scrollWidth > w + 1 || dialogOver, dialogOver, dialogWide, wide };
}
"""

JS_CRAWL = r"""
([allow, unitSrc, codeSrc]) => {
  const { texts, collapse, shown, root } = window.__e2e;
  const words = new RegExp('\\b(' + allow.slice().sort((a, b) => b.length - a.length).join('|') + ')\\b', 'g'); // longest first: GTA Neon before GTA
  const unit = new RegExp(unitSrc, 'g'), code = new RegExp(codeSrc);
  const letters = s => !code.test(s) && /[A-Za-z]{2}/.test(s.replace(words, '').replace(unit, '').replace(/\b\d+p?\b/g, ''));
  const has = !!(window.I18n && I18n.original), found = [];
  const orig = el => { try { return collapse(I18n.original(el) || ''); } catch (_) { return ''; } };
  for (const { el, s } of texts()) {
    if (el.closest('[data-i18n="off"]') || el.closest('input,textarea,video,canvas,[contenteditable]')) continue;
    if (!letters(s)) continue;
    const o = orig(el);
    // An element the translator never touched has no original: that is untranslated too.
    if (!has || !o || o.includes(s)) found.push({ kind: 'text', el: window.__e2e.hint(el), text: s.slice(0, 80) });
  }
  // The options of a select that is on screen are text a person reads when it opens, though the closed list has no box to measure.
  for (const sel of root().querySelectorAll('select')) {
    if (!shown(sel) || sel.closest('[data-i18n="off"]')) continue;
    for (const opt of sel.options) {
      if (opt.closest('[data-i18n="off"]')) continue;  // the translator skips an option marked off, so the check does too
      const s = collapse(opt.textContent);
      if (!letters(s)) continue;
      const o = orig(opt);
      if (!has || !o || o.includes(s)) found.push({ kind: 'option', el: window.__e2e.hint(sel), text: s.slice(0, 80) });
    }
  }
  for (const attr of ['placeholder', 'title', 'aria-label', 'alt', 'label']) {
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
  // Only things a person can press: a progress fill, a score bar or the barcode is brand-coloured data, not a second primary.
  const els = [...root().querySelectorAll('button, a[href], [role=button], input[type=submit], input[type=button]')].filter(e => shown(e) && e.getBoundingClientRect().width > 0
    && rgba(getComputedStyle(e).backgroundColor).map(Math.round).join() === want);
  return { token, count: els.length, elements: els.slice(0, 20).map(hint), ids: els.slice(0, 20).map(e => e.id || hint(e)) };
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


TRACE = {}


def watch(page):
    """Remember what a wait that later times out needs to explain itself: the /library requests since the last load and the last console lines."""
    t = TRACE[page] = {"library": [], "console": [], "failed": []}
    page.on("framenavigated", lambda f: (t["library"].clear(), t["failed"].clear()) if f == page.main_frame else None)
    page.on("requestfailed", lambda r: t["failed"].append(f"{time.strftime('%T')} {r.method} {r.url} {r.failure}"))
    page.on("request", lambda r: t["library"].append(f"{r.method} {r.url}") if re.search(r"/library(\?|$)", r.url) else None)
    page.on("console", lambda m: t["console"].append(f"{m.type}: {m.text[:160]}"))


def located(page, wait, *args, held=None, **kw):
    """page.<wait>(...); on a timeout raise with the library markup, the held routes, the /library requests, the failed requests and the console, so a slow run names itself."""
    try:
        return getattr(page, wait)(*args, **kw)
    except PlaywrightTimeout as e:
        t = TRACE.get(page, {"library": [], "console": [], "failed": []})
        try:
            html = page.evaluate("() => (document.querySelector('#library') || {}).innerHTML || null")
        except PlaywrightError as err:
            html = f"unreadable: {err}"
        raise RuntimeError(json.dumps({"wait": [wait, *map(str, args)], "library_html": (html or "")[:600], "held_routes": None if held is None else len(held),
                                       "library_requests": t["library"], "failed_requests": t["failed"][-20:], "console": t["console"][-8:]}, ensure_ascii=False)) from e


NET_RETRIES = 2  # reloads allowed per load when the host's network changed under it


def settle(page):
    """Wait for a load to finish. When the host changed a network interface meanwhile (Docker starting or stopping a container is enough), Chromium cancels what
    was loading with ERR_NETWORK_CHANGED and the page never gets its scripts: that load is not a state of the app, so reload it, as a person would."""
    for attempt in range(NET_RETRIES + 1):
        page.wait_for_load_state("load")
        page.wait_for_timeout(400)
        if attempt == NET_RETRIES or not any("ERR_NETWORK_CHANGED" in f for f in TRACE.get(page, {}).get("failed", [])):
            return
        print(f"network changed while the page loaded: reloading ({attempt + 1}/{NET_RETRIES})", file=sys.stderr, flush=True)
        page.reload()


def drawer_open(page):
    """At 760 px or less the sidebar is a drawer behind the top bar's menu button: open it (no-op elsewhere or when open)."""
    btn = page.locator(MENU_BTN)
    if btn.count() and btn.is_visible() and btn.get_attribute("aria-expanded") != "true":
        btn.click()
        page.wait_for_function("() => { const s = document.querySelector('aside.sidebar'); return s && s.checkVisibility({ checkVisibilityCSS: true }) && getComputedStyle(s).transform === 'none'; }")


def side_click(page, selector):
    """Click a sidebar control, opening the drawer first when the page is narrow."""
    drawer_open(page)
    page.click(selector)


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


# --- empty and loading states of My clips, the YouTube feed, Creators and Campaigns, from mocked answers -------------------------
def feed_payload(**extra):
    return {"updated": int(time.time()), "refreshing": False, "channels": 12, "live_checked": 12, "failures": 0, "live": [], "latest": [], "popular": [],
            "saved_feed": {"live": [], "latest": [], "popular": []}, "saved_channels": [], "saved_ids": [], **extra}


# state -> the elements that are filled with the brand colour in it (the page's one primary per state)
EMPTY_PRIMARIES = {
    "view:library/empty": ["button.btn-primary"], "view:library/loading": [],
    "view:youtube/empty": ["button.btn-primary"], "view:youtube/empty-one-failed": ["button.btn-primary"], "view:youtube/unavailable": ["button.btn-primary"], "view:youtube/loading": [],
    "view:creators/empty": ["creator-add"], "view:creators/loading": ["creator-add"],
    "dialog:side-campaigns/empty": ["button.btn-primary"], "dialog:side-campaigns/loading": [],
}


def release(page, held):
    """Answer the requests a state held back (they fail, the page is reloaded after) and drop the page's routes."""
    for route in held:
        try:
            route.abort()
        except PlaywrightError:
            pass
    held.clear()
    page.unroute_all()


def empty_states(page):
    """Visit each view with nothing to show (and with its answer still on the way) so overflow, contrast and the crawl cover them."""
    def show(view):
        side_click(page, f'[data-view="{view}"]')
        page.wait_for_timeout(300)

    def poll_feed():
        page.evaluate("document.dispatchEvent(new Event('creator-watchlist-change'))")

    page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=[]))
    show("library")
    page.evaluate("document.getElementById('refresh-library').click()")
    page.wait_for_selector("#library .empty-state")
    yield "view:library/empty"
    page.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=feed_payload(failures=3)))
    show("youtube")
    poll_feed()
    page.wait_for_function("document.getElementById('youtube-refresh-note').textContent.includes('3 canales no respondieron')")  # a timeout fails the run
    yield "view:youtube/empty"
    page.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=feed_payload(failures=1)))
    poll_feed()
    page.wait_for_function("document.getElementById('youtube-refresh-note').textContent.includes('1 canal no respondió')")
    yield "view:youtube/empty-one-failed"
    page.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=feed_payload(updated=None)))
    poll_feed()
    page.wait_for_function("document.querySelector('#youtube-videos .empty-state button')?.textContent.trim() === 'Intentar de nuevo'")
    yield "view:youtube/unavailable"
    page.route(re.compile(r"/creators$"), lambda r: r.fulfill(json={"creators": []}))
    show("creators")
    page.wait_for_selector("#creator-list .empty-state")
    yield "view:creators/empty"
    # the answers are still on the way: reload with them held back, and look at each view's silhouettes
    page.unroute_all()
    held = []
    for pattern in (r"/library$", r"/creators$", r"/youtube-feed$"):
        page.route(re.compile(pattern), lambda r: held.append(r))
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)
    show("library")
    located(page, "wait_for_selector", "#library .clip-skeleton", held=held)
    yield "view:library/loading"
    show("youtube")
    located(page, "wait_for_selector", "#youtube-live .youtube-skeleton", held=held)
    yield "view:youtube/loading"
    show("creators")
    located(page, "wait_for_selector", "#creator-list .creator-skeleton", held=held)
    yield "view:creators/loading"
    release(page, held)
    page.route(re.compile(r"/campaigns$"), lambda r: held.append(r))
    side_click(page, "#side-campaigns")
    located(page, "wait_for_selector", "dialog[open] .campaign-skeleton", held=held)
    yield "dialog:side-campaigns/loading"
    close_dialogs(page)
    release(page, held)
    page.route(re.compile(r"/campaigns$"), lambda r: r.fulfill(json={"platforms": []}))
    side_click(page, "#side-campaigns")
    page.wait_for_selector("dialog[open] .campaign-feedback .empty-state")
    yield "dialog:side-campaigns/empty"
    close_dialogs(page)
    page.unroute_all()
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)


# --- data the walker's states are rendered from: fabricated, so no state depends on what the data dir holds -------------------------
def walker_clips():
    parts = {"hook": 20, "engagement": 18, "value": 12, "shareability": 9}
    base = {"created": time.time() - 3600, "meta": {"w": 1080, "h": 1920, "duration": 26.7}, "srt": True}
    return [
        dict(base, id="d" * 32, title="Guardaespaldas para famosos: la historia completa de una noche que nadie esperaba y que terminó en pleito",
             score=82, score_parts=parts, settings={"id": "s1", "layout": "blur", "title": "Guardaespaldas para famosos", "post_caption": "Mira esto #viral"}),
        dict(base, id="e" * 32, title="Pleito en la casa", score=40, score_parts={}, srt=False,
             settings={"id": "s2", "layout": "stack", "title": "Pleito en la casa", "post_caption": ""}),
    ]


def walker_feed():
    item = lambda n, **kw: {"id": f"vid{n:08d}", "title": f"Video de prueba número {n} con un título bastante largo para dos líneas", "channel": f"@canal{n}",
                            "channel_id": f"UC{n}", "creator": f"Canal {n}", "views": 12000 * n, "published": int(time.time()) - 86400 * n, **kw}
    return feed_payload(live=[item(1, live=True)], latest=[item(2), item(3, replay=True)], popular=[item(3, replay=True), item(2)])


def walker_creators():
    return {"creators": [{"id": "c1", "name": "Alofoke", "platform": "youtube", "status": "offline", "auto": True, "clips": 2, "waiting": False,
                          "session": None, "paused_until": None, "checked": time.time() - 90, "opts": {"clip_every": 0}}]}


def walker_clip_edit(file):
    """What GET /clips/<id>/edit answers (reedit.py): the clip's settings with its words, the source and the batch."""
    words = [{"start": 5.0 + i * 0.45, "end": 5.4 + i * 0.45, "text": w} for i, w in enumerate("esto se puso pegao de verdad mira lo que paso".split())]
    return {"file": file, "source": {"id": "f" * 32, "w": 1920, "h": 1080, "duration": 600.0}, "origin": None, "video_clips": 2,
            "batch_id": "b" * 32, "source_url": "",
            "settings": {"id": "s1", "layout": "blur", "title": "Guardaespaldas para famosos", "start": 5.0, "end": 31.7, "words": words,
                         "caption_style": "karaoke", "captions": True, "caption_y": 1450, "aspect": "vertical", "resolution": 1080, "fps": 30,
                         "hook": "esto se puso pegao", "cam": {"x": 0, "y": 0, "w": 0.3, "h": 0.3}, "game": {"x": 0, "y": 0, "w": 1, "h": 1}}}


MAKE_JOB = "j" * 32


def walker_make_done():
    """What GET /make/<job> answers once a batch is done (app.py): clips with their scores, and a skipped frozen moment."""
    def clip(i, start, end, score, **kw):
        return {"flags": [], "caption_fixes": 0, "hashtags": ["#pegao"], "description": "", "punch_words": [], "parts": {}, "viral": score,
                "axes": {"energy": 60, "action": 40, "words": 70, "ai": 50, "chat": None}, "file": f"{i:032x}.mp4", "start": start, "end": end,
                "title": f"Momento {i}: una noche de pleitos que nadie esperaba", "hook": "esto se puso pegao", "score": score, "reason": "",
                "review_reason": "", "error": None, "srt": None, "visual_review": None, **kw}
    return {"id": MAKE_JOB, "status": "done", "stage": "Clips ready", "phase": "complete", "progress": 1, "elapsed_seconds": 31.2, "engine": "local",
            "meta": {"duration": 600.0}, "source": {"url": "", "id": ""},
            "clips": [clip(1, 20, 48, 82), clip(2, 200, 231, 64, review_reason="Low energy"), clip(3, 205, 233, 75), clip(4, 520, 547, 91)],
            "dropped_frozen": [{"start": 300, "end": 330, "title": "Pantalla congelada", "frozen_share": 0.9}]}


def walker_queue():
    """GET /queue with a waiting, a running and two failed jobs (one with a long unbroken error), as the server stores them."""
    host = "https://www.este-es-un-nombre-de-dominio-extremadamente-largo-sin-espacios.example.com"
    job = lambda id, status, url, **result: {"id": id, "kind": "make", "status": status, "payload": {"url": url}, "not_before": 0, "updated": time.time(), "result": result}
    return {"paused": False, "jobs": [
        job("q1", "queued", host + "/ruta/de/prueba"),
        job("q3", "running", "https://www.youtube.com/watch?v=CCCCCCCCCCC", stage="Rendering clips"),
        job("q2", "error", "https://www.youtube.com/watch?v=BBBBBBBBBBB", stage="Rendering clips", error="ERROR: [youtube] BBBBBBBBBBB: Video unavailable"),
        job("q4", "error", host + "/otra", error=host + "/ruta/de/prueba/" + "a" * 90)]}


def walker_data(ctx):
    """Serve My clips, the YouTube feed and Creators from the fabricated records above, whatever the server holds."""
    ctx.route(re.compile(r"/library$"), lambda r: r.fulfill(json=walker_clips()))
    ctx.route(re.compile(r"/clips/[0-9a-f]{32}/edit$"), lambda r: r.fulfill(json=walker_clip_edit(r.request.url.split("/")[-2])))
    ctx.route(re.compile(r"/make$"), lambda r: r.fulfill(json={"job": MAKE_JOB}) if r.request.method == "POST" else r.fallback())
    ctx.route(re.compile(rf"/make/{MAKE_JOB}$"), lambda r: r.fulfill(json=walker_make_done()))
    ctx.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=walker_feed()))
    ctx.route(re.compile(r"/creators$"), lambda r: r.fulfill(json=walker_creators()) if r.request.method == "GET" else r.fallback())


# what each view must show once it is open: a missing element fails the run instead of shrinking the states visited
VIEW_NEEDS = {"library": "#library .clip-card .menu-trigger", "youtube": "#youtube-videos .youtube-card", "creators": "#creator-list .creator-row"}


def results_state(page):
    """A finished batch: the overview with its map of clips over the source, the cards and a skipped moment (all from fabricated answers)."""
    page.fill("#url", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
    page.click("#make")
    page.wait_for_selector("#make-overview .result-marker", timeout=8000)
    page.wait_for_timeout(300)
    yield "view:editor/video/results"
    page.evaluate("""() => { localStorage.removeItem('neon-last-make'); for (const id of ['make-results', 'make-overview']) document.getElementById(id).hidden = true;
      document.getElementById('make-grid').replaceChildren(); const u = document.getElementById('url'); u.value = ''; u.dispatchEvent(new Event('input', { bubbles: true })); }""")


def activity_state(page):
    """The Activity list with a waiting and a failed job; the routes go away and the page is reloaded after."""
    page.route(re.compile(r"/runtime$"), lambda r: r.fulfill(json={"active": []}))
    page.route(re.compile(r"/queue$"), lambda r: r.fulfill(json=walker_queue()) if r.request.method == "GET" else r.fallback())
    page.evaluate("document.getElementById('activity') && (document.getElementById('activity').hidden = true)")
    page.wait_for_selector("#activity:not([hidden]) .atext", timeout=8000)
    page.wait_for_timeout(200)
    yield "view:editor/activity"
    advanced_tab(page, "tools")  # the processing queue lists the same jobs with their status words and errors
    page.evaluate("document.getElementById('queue-panel').open = true")
    located(page, "wait_for_selector", "#queue-list .queue-item .error-box", state="visible")
    page.wait_for_timeout(200)
    yield "view:editor/queue"
    page.unroute_all()
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)


UPDATE_OFFERED = {"current": "aaaaaaa", "latest": "bbbbbbb", "available": True, "can_update": True, "checkout": False, "busy": False,
                  "stage": "", "error": None, "running": False, "done": False}


def offer_update(page):
    """Make the page see an update on offer, as a copy from a zip or the installer does (a git checkout never offers one), and load it again.
    Applying is refused, so nothing can ever update the app under test."""
    page.route(re.compile(r"/update/status$"), lambda r: r.fulfill(json=UPDATE_OFFERED))
    page.route(re.compile(r"/update/apply$"), lambda r: r.abort())
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)
    located(page, "wait_for_selector", "#update-bar:not([hidden])", state="visible")
    page.wait_for_timeout(200)


def update_states(page):
    """The update banner on screen, over the video block (no source) and over the live block."""
    offer_update(page)
    for mode in ("video", "live"):
        page.click(f'{INPUT_SEG} [data-mode="{mode}"]')
        page.wait_for_timeout(250)
        yield f"view:editor/update/{mode}"
    page.unroute_all()
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)


SOURCE_GONE = "The original video is no longer on this computer, so this clip cannot be edited."


def clip_editor_states(page):
    """The clip editor whose source video is gone (its tools inert, a warning with what to do) and with no clips at all (an empty state with an action)."""
    page.route(re.compile(r"/clips/[0-9a-f]{32}/edit$"), lambda r: r.fulfill(status=409, json={"detail": SOURCE_GONE}))
    page.locator(".ed-clip").nth(1).click()
    located(page, "wait_for_selector", "#ed-missing:not([hidden])", state="visible")
    page.wait_for_timeout(200)
    yield "view:clip-editor/source-missing"
    page.unroute_all()
    page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=[]))
    page.locator("#ed-sort").click()
    located(page, "wait_for_selector", "#ed-empty:not([hidden])", state="visible")
    page.wait_for_timeout(200)
    yield "view:clip-editor/empty"
    page.unroute_all()
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)


def states(page):
    """Visit every sidebar view with its Advanced tabs, then every sidebar dialog with its tabs."""
    views = page.eval_on_selector_all("[data-view]", "els => els.map(e => e.dataset.view)")
    if page.viewport_size["width"] <= 760:  # the sidebar is a drawer here: its button must exist, and the open drawer is a state too
        page.wait_for_selector(MENU_BTN, state="visible", timeout=8000)
        drawer_open(page)
        yield "view:drawer"
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.querySelector('#menu-btn').getAttribute('aria-expanded') === 'false'")
        page.wait_for_timeout(250)
    for view in views:
        side_click(page, f'[data-view="{view}"]')
        page.wait_for_timeout(400)
        if view in VIEW_NEEDS:
            page.wait_for_selector(VIEW_NEEDS[view], timeout=8000)
        yield f"view:{view}"
        if view == "library":  # the card's menu open: it must fit and read well too
            page.locator("#library .menu-trigger").first.click()
            page.wait_for_timeout(200)
            yield "view:library/menu"
            page.keyboard.press("Escape")
        if view == "editor" and page.locator(INPUT_SEG).count():  # the other input mode shows the video controls the default hides
            for mode in ("video", "live"):
                page.click(f'{INPUT_SEG} [data-mode="{mode}"]')
                page.wait_for_timeout(250)
                if mode == "video":
                    yield "view:editor/video"
                    located(page, "wait_for_selector", "#composer-note", state="attached")  # built by the composer script after load
                    page.evaluate(JS_ERRORS_SHOW)  # a known and an unknown error with long unbroken text, details open
                    page.wait_for_timeout(250)
                    yield "view:editor/video/errors"
                    page.evaluate(JS_ERRORS_CLEAR)
                    yield from results_state(page)
            yield from live_card_states(page)
            yield from activity_state(page)
            yield from update_states(page)
        yield from advanced_states(page, f"view:{view}")
    yield from empty_states(page)
    located(page, "wait_for_selector", CLIP_EDITOR_NAV, state="attached", timeout=8000)  # its script adds the button after load; never skip the view when it is late
    drawer_open(page)  # a drawer hides the sidebar controls; open it so they can be found and clicked
    editor = page.locator(CLIP_EDITOR_NAV)
    if not (editor.count() and editor.is_visible()):  # a view the walker cannot reach is a failure, never a smaller walk
        raise RuntimeError(f"{CLIP_EDITOR_NAV} is missing or hidden: the clip editor cannot be walked")
    editor.click()
    page.wait_for_timeout(600)
    page.locator(".ed-clip").first.click()  # open a clip so the timeline, preview and tool panes render; the fabricated edit answer must load it
    located(page, "wait_for_function", "document.querySelector('#ed-count')?.textContent.trim() === '(2)' && document.querySelectorAll('.ed-swatch').length > 0", timeout=8000)
    page.wait_for_timeout(300)
    yield "view:clip-editor"
    yield from click_tabs(page, ".ed-tabs button", "view:clip-editor")
    yield from clip_editor_states(page)
    if views:
        side_click(page, f'[data-view="{views[0]}"]')
    for opener in DIALOG_OPENERS:
        drawer_open(page)
        if not page.locator(opener).count() or not page.locator(opener).is_visible():
            raise RuntimeError(f"{opener} is missing or hidden: its dialog cannot be walked")
        side_click(page, opener)
        page.wait_for_timeout(500)
        if not page.locator("dialog[open]").count():
            raise RuntimeError(f"{opener} opened no dialog")
        name = f"dialog:{opener.lstrip('#')}"
        yield name
        # A modal blocks the page behind it, so only the dialog's own tabs are walked.
        yield from click_tabs(page, TAB_SELECTOR, name, skip_selected=True)
        close_dialogs(page)


JS_ERRORS_SHOW = r"""() => {
  const link = document.getElementById('link-status'), note = document.getElementById('composer-note');
  window.__errSaved = { link: link.innerHTML, linkClass: link.className, note: note.innerHTML, noteHidden: note.hidden };
  showError(link, new Error('Paste a full YouTube, Twitch or Kick video URL.'));
  showError(note, new Error('ERROR: unexpected failure ' + 'x'.repeat(160) + ' https://example.com/' + 'a'.repeat(120)));
  for (const d of document.querySelectorAll('.error-box details')) d.open = true;
}"""
JS_ERRORS_CLEAR = r"""() => {
  const link = document.getElementById('link-status'), note = document.getElementById('composer-note'), s = window.__errSaved;
  link.innerHTML = s.link; link.className = s.linkClass; note.innerHTML = s.note; note.hidden = s.noteHidden;
}"""

THEME_MISMATCH = []  # states whose applied theme differs from the requested one


# --- a fake live session: the page talks to it through routes, so every phase of the live card can be walked ------------------
LIVE_BASE = {"id": "lw", "status": "recording", "stage": "Recording and watching chat", "platform": "youtube", "target": "Dxi1CRQMQZo",
             "clips": [], "chat_now": 4, "chat_unique": 3, "hist_n": 8, "msgs30": 12, "hype": 35, "hype_label": "building momentum",
             "title": "La Casa de Alofoke: noche de pleitos", "baseline": 3.0, "spikes": 1, "elapsed": 75, "chat": "connected (read-only)",
             "pending": 0, "error": None, "reconnecting": False, "reconnects": 0,
             "chat_bucket": 100, "chat_last": 4, "chat_ready": 6, "chat_armed": True, "started": 1000.0,
             "moments": {"producer": "whole", "next_pass": 1240.0, "fallback": False, "fallback_reason": "", "failed_streak": 0, "alive_at": 1000.0,
                         "clip_every": 0, "keywords": True}}
LIVE_CLIP = {"file": "x.mp4", "title": "Pleito en vivo", "hook": "esto se puso pegao", "why": "Chat spike: 14 msgs/10s vs 3 normal", "viral": 71,
             "axes": {"chat": 80, "energy": 60, "words": 50, "ai": 70}, "at": 400, "start": 380, "end": 418}
LIVE_FAILED = {"error": "Could not cut the clip from the recording: Invalid data found when processing input", "title": "Clip failed", "why": "You pressed Clip now"}
# name -> (expected phase, state, polls). polls > 0: the elapsed time advances 10 s per request (a growing barcode), and the page is polled that many extra times.
LIVE_CARD_STATES = {
    "starting": ("starting", dict(LIVE_BASE, status="starting", stage="Starting the recorder", elapsed=0, chat="connecting", title=""), 0),
    "starting-stuck": ("starting", dict(LIVE_BASE, status="starting", stage="Starting the recorder", elapsed=0, chat="connecting", title=""), 0),
    "chat-connecting": ("chat-connecting", dict(LIVE_BASE, chat="connecting", elapsed=20, title=""), 0),
    "warmup": ("warmup", dict(LIVE_BASE, elapsed=0, chat_armed=False, chat_ready=0), 2),
    "cuts-without-samples": ("warmup", dict(LIVE_BASE, chat_armed=False, chat_ready=0, chat_bucket=None, clips=[dict(LIVE_CLIP, start=30, end=50)]), 0),
    "recording": ("recording", dict(LIVE_BASE, elapsed=0, clips=[dict(LIVE_CLIP, start=30, end=50)]), 8),
    "long-title": ("recording", dict(LIVE_BASE, elapsed=0, clips=[dict(LIVE_CLIP, start=30, end=50)],
                                     title="La Casa de Alofoke: noche de pleitos, invitados, guardaespaldas y el gran final de la temporada completa"), 8),
    "backup-mode": ("recording", dict(LIVE_BASE, elapsed=0, clips=[dict(LIVE_CLIP, start=30, end=50)],
                                      moments=dict(LIVE_BASE["moments"], producer="fallback", next_pass=None, fallback=True, fallback_reason="sin proveedor", keywords=False, clip_every=5)), 2),
    "chat-down-backup": ("chat-connecting", dict(LIVE_BASE, chat="pytchat is not installed (pip install pytchat)", elapsed=20,
                                                 moments=dict(LIVE_BASE["moments"], producer="fallback", next_pass=None, fallback=True, fallback_reason="fallos")), 0),
    "no-finder": ("recording", {k: v for k, v in LIVE_BASE.items() if k != "moments"}, 2),
    "reconnecting": ("reconnecting", dict(LIVE_BASE, reconnecting=True, stage="Connection to the stream dropped. Reconnecting (2/5)", elapsed=0), 7),
    "failed-clip": ("recording", dict(LIVE_BASE, elapsed=0, clips=[dict(LIVE_CLIP, start=30, end=50), LIVE_FAILED]), 8),
    "stopped": ("stopped", dict(LIVE_BASE, status="stopped", stage="Stopped. Clips already made stay in My clips.", clips=[LIVE_CLIP]), 0),
    "ended-with-pending": ("ended", dict(LIVE_BASE, status="ended", stage="The stream ended.", clips=[LIVE_CLIP], pending=2), 0),
    "error": ("error", dict(LIVE_BASE, status="error", stage="Connection lost", clips=[LIVE_CLIP],
                            error="Lost the connection to the stream and could not reconnect (it may have ended). [cli][info] Opening stream"), 0),
}


class LiveMock:
    """The server side of fake live sessions ('lw', and 'lb' as a second one). `on` False: every request goes to the real server."""
    ID = "lw"

    def __init__(self):
        self.on = False
        self.use({})
        self.on = False

    def use(self, state, series=False, active=True):
        """Session lw has `state`. series: each request is one more completed chat bucket (the barcode grows)."""
        self.on, self.series, self.extra = True, series, []
        self.sessions = {self.ID: dict(state)} if state else {}
        self.calls_by = {}
        self.current = self.ID if active else None  # what /live-active answers
        self.next_start = self.ID
        self.net = "ok"  # "down": requests fail like a lost connection, "gone": the session is unknown (404)
        self.hold_id, self.held = None, []  # a reply to hold back: (route, body)
        self.hold_start, self.start_held = False, []  # the answer of /live/start, held back
        self.start_fail = None  # a message: /live/start is refused with it
        self.down_at = []  # when each request failed, to see the pauses between retries

    @property
    def calls(self):
        return sum(self.calls_by.values())

    @property
    def state(self):
        return self.sessions[self.ID]

    def off(self):
        self.on = False

    def body(self, sid):
        n = self.calls_by[sid] = self.calls_by.get(sid, 0) + 1
        s = dict(self.sessions[sid])
        if self.series and sid == self.ID:
            s["elapsed"], s["chat_bucket"], s["chat_last"] = 10 * n, 100 + n, 2 + (n * 3) % 7  # never 0
            if not s["chat_armed"]:
                s["chat_ready"] = min(n, 5)
        s["clips"] = list(s["clips"]) + (self.extra if sid == self.ID else [])
        return s

    def clip_now(self):
        t = 10 * self.calls_by.get(self.ID, 0)
        self.extra.append(dict(LIVE_CLIP, title="Corte manual", why="You pressed Clip now", at=t, start=t - 30, end=t))

    def stop(self):
        self.state.update(status="stopped", stage="Stopped. Clips already made stay in My clips.")
        self.current = None

    def route(self, route):
        path = urlparse(route.request.url).path
        if not self.on:
            return route.fallback()
        if self.net == "down":
            if path == f"/live/{self.ID}":  # only the session's own polls show its retry pauses: /live-active is another poller on its own clock
                self.down_at.append(time.time())
            return route.abort("connectionrefused")
        if path == "/live-active":
            return route.fulfill(json={"live": self.current})
        if path == "/live/start":
            if self.start_fail:
                return route.fulfill(status=400, json={"detail": self.start_fail})
            if self.hold_start:
                self.start_held.append(route)
                return None
            self.current = self.next_start
            return route.fulfill(json={"live": self.next_start})
        sid = path.split("/")[2] if path.startswith("/live/") else None
        if self.net == "gone":
            return route.fulfill(status=404, json={"detail": "Live session not found (the app was restarted)."})
        if path == f"/live/{sid}" and sid in self.sessions:
            body = self.body(sid)
            if sid == self.hold_id:  # answered later, by whoever releases it
                self.held.append((route, body))
                return None
            return route.fulfill(json=body)
        if path.endswith("/clip-now"):
            self.clip_now()
            return route.fulfill(json={"ok": True})
        if path.endswith("/stop"):
            self.stop()
            return route.fulfill(json={"ok": True})
        return route.fallback()

    def attach(self, ctx):
        ctx.route(re.compile(r"/live(-active|/start|/l[wb](/clip-now|/stop)?)$"), self.route)


LIVE_MOCK = LiveMock()


def open_live_state(page, name):
    """Reload the page against the mocked session `name` (it re-attaches by itself) and bring the card to the phase it should show."""
    phase, state, polls = LIVE_CARD_STATES[name]
    LIVE_MOCK.use(state, series=polls > 0)
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)
    located(page, "wait_for_selector", '#live-card:not([data-phase="idle"])', state="attached")
    page.evaluate("clearInterval(liveTimer)")  # the test drives the polls from here on
    for _ in range(polls):  # each poll adds a ten-second window to the barcode
        page.evaluate("livePoll()")
    if not polls:  # the first poll can land before the panel's clip titles are mounted; the next one (two seconds later in the app) fills them
        page.evaluate("livePoll()")
    if name == "starting-stuck":
        page.evaluate("liveStartingSince = Date.now() - 95000; livePoll()")
    located(page, "wait_for_selector", f'#live-card[data-phase="{phase}"]', state="attached")
    page.wait_for_timeout(300)


def live_card_states(page):
    """Walk the live card: one state per phase, so overflow, contrast and the translation crawl cover each."""
    for name in LIVE_CARD_STATES:
        open_live_state(page, name)
        yield f"view:editor/live/{name}"
    LIVE_MOCK.off()
    page.reload()
    settle(page)
    page.evaluate(JS_LIB)


def run(args, fn, themes, widths=WIDTHS, walk=True):
    """Call fn(page, state, theme, width) for each state; return the list of its results."""
    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in themes:
            for width in widths:
                ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
                ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
                LIVE_MOCK.attach(ctx)
                walker_data(ctx)
                page = ctx.new_page()
                watch(page)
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
        return tag(state, theme, width, **page.evaluate(JS_CRAWL, [list(ALLOW_WORDS), UNIT, CODE_TOKEN]))

    res = run(args, one, args.themes or ("dark",), widths=(1440,))
    found = sum(len(r["found"]) for r in res)
    i18n = all(r["i18n"] for r in res)
    # With a translator any leftover fails. Without one everything is "untranslated", so only --strict fails.
    return (found == 0 or not (i18n or args.strict)), {"i18n": i18n, "strict": args.strict, "untranslated": found,
                                             "states": [r for r in res if r["found"]]}


def check_primaries(args):
    res = run(args, lambda pg, s, t, w: tag(s, t, w, **pg.evaluate(JS_PRIMARIES)), args.themes or ("dark",), widths=(1440,))
    worst = max(r["count"] for r in res)
    limit = 1 if args.max_primaries is None else args.max_primaries  # one primary per state unless a run asks for another bound
    ok = worst <= limit
    return ok, {"token": res[0]["token"], "max_per_state": worst, "limit": limit,
                "total_across_states": sum(r["count"] for r in res), "states": res}


# --- i18n: content zones, readers of displayed text, round trip ---------------------------------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS_SNAPSHOT = r"""
() => {
  const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const el = n.parentElement;
    if (!el || ['SCRIPT', 'STYLE'].includes(el.tagName) || !n.nodeValue.trim()) continue;
    out.push('T ' + __e2e.hint(el) + ' ' + n.nodeValue.trim());
  }
  for (const a of ['placeholder', 'title', 'aria-label', 'alt', 'label'])
    for (const el of document.body.querySelectorAll('[' + a + ']')) out.push('A ' + a + ' ' + __e2e.hint(el) + ' ' + el.getAttribute(a));
  return out;
}
"""
JS_BOT = "(t) => { const n = document.getElementById('link-status'); n.textContent = t; }"
JS_READERS = r"""
() => {
  const n = document.getElementById('link-status'), tab = document.querySelector('#adv .tab[data-key="options"]');
  return { shown: n.textContent, original: I18n.original(n), ytLogin: document.getElementById('yt-login').open,
           optionsTab: !!tab && tab.classList.contains('on') && tab.getAttribute('aria-selected') === 'true' };
}
"""
BOT_TEXTS = (  # what reaches #link-status: the yt-dlp line as it is, and the guide ytdl.py raises after retries
    "ERROR: [youtube] a1b2c3d4e5f: Sign in to confirm you’re not a bot. Use --cookies-from-browser or --cookies for the authentication.",
    None,  # filled with ytdl.GUIDE
)


def ytdl_guide():
    """ytdl.GUIDE read from its source (importing ytdl would update yt-dlp)."""
    tree = ast.parse(open(os.path.join(ROOT, "ytdl.py"), encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "GUIDE" for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit("ytdl.GUIDE not found")


def wait_until(page, expr, timeout=5000):
    """True once the page expression is truthy; False on timeout, so the caller reports it as a failure."""
    try:
        page.wait_for_function(expr, timeout=timeout)
        return True
    except PlaywrightTimeout:
        return False


def i18n_page(browser, args, lang, width=1440):
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('nc_auto_update','0'); localStorage.setItem('pegao-lang','{lang}');")
    page = ctx.new_page()
    watch(page)
    page.goto(f"{args.base}/?theme=dark")
    settle(page)
    page.evaluate(JS_LIB)
    return ctx, page


def i18n_zones(browser, args):
    """Content stays as written; UI around it is translated."""
    ctx, page = i18n_page(browser, args, "es")
    cid = "zoneclip1"
    # the library the page sees is this one record (title and creator are what the zones need); no data dir is assumed
    record = {"score": 36, "score_parts": {}, "id": cid, "title": "Edit clip", "created": 1796316816.8,
              "meta": {"w": 1080, "h": 1920, "duration": 26.7}, "settings": {"id": "s1", "layout": "blur", "creator": "c1", "title": "Edit clip"}}
    page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=[record]))
    failures = []
    job = {"status": "done", "progress": 1, "stage": "done", "elapsed_seconds": 1, "engine": "x", "phase": "done",
           "clips": [{"file": cid, "title": "Live", "start": 0, "end": 10, "score": 80, "viral": 80, "hook": "Hook line",
                      "reason": "A reason", "axes": {}, "parts": {}, "flags": []}]}
    page.route(re.compile(r"/make$"), lambda r: r.fulfill(json={"job": "j1"}) if r.request.method == "POST" else r.continue_())
    page.route(re.compile(r"/make/j1$"), lambda r: r.fulfill(json=job))
    page.evaluate("document.getElementById('url').value = 'https://example.com/watch?v=1'")
    page.evaluate("document.getElementById('make').click()")
    page.wait_for_selector("#make-grid .mk b", state="attached", timeout=8000)
    page.evaluate("refreshLibrary()")
    page.wait_for_selector("#library .clip-card h3", state="attached", timeout=8000)
    # creator mini cards are built by fillCreatorFeed from the library: the scratch record belongs to creator c1
    page.evaluate("() => { const g = document.createElement('div'); g.id = 'zone-creator'; document.body.append(g); return fillCreatorFeed('c1', g); }")
    page.wait_for_selector("#zone-creator .mk b", state="attached", timeout=8000)
    if not wait_until(page, "document.querySelector('#library .clip-card .menu button:first-child')?.textContent.trim() === 'Editar clip'"):
        failures.append({"part": "zones", "problem": "the library card control never showed its translation"})
    got = page.evaluate(r"""() => {
      const orig = el => I18n.original(el).trim(), txt = el => el.textContent.trim();
      const btn = document.querySelector('#library .clip-card .menu button:first-child');
      return {
        ui: { shown: txt(btn), original: orig(btn) },
        library: txt(document.querySelector('#library .clip-card h3')),
        result: txt(document.querySelector('#make-grid .mk b')),
        mini: txt(document.querySelector('#zone-creator .mk b')),
      };
    }""")
    if got["ui"]["shown"] == got["ui"]["original"] or got["ui"]["shown"] != "Editar clip":
        failures.append({"part": "zones", "problem": "the translated control did not change, so the zone assertions prove nothing", "got": got["ui"]})
    for key, want in (("library", "Edit clip"), ("result", "Live"), ("mini", "Edit clip")):
        if got[key] != want:
            failures.append({"part": "zones", "problem": f"{key} title was translated", "expected": want, "observed": got[key]})
    ctx.close()
    return failures


def i18n_readers(browser, args):
    """Code that tests displayed text reads the English original, so Spanish mode still opens the helper."""
    failures = []
    for label, text in zip(("yt-dlp line", "ytdl.GUIDE"), (BOT_TEXTS[0], ytdl_guide())):
        ctx, page = i18n_page(browser, args, "es")
        before = page.evaluate(JS_READERS)
        if before["ytLogin"] or before["optionsTab"]:
            failures.append({"part": "readers", "problem": "precondition: helper already open", "state": before})
        page.evaluate(JS_BOT, text)
        wait_until(page, "(() => { const n = document.getElementById('link-status'); return I18n.original(n) !== n.textContent; })()")
        after = page.evaluate(JS_READERS)
        if after["shown"].strip() == after["original"].strip():
            failures.append({"part": "readers", "case": label, "problem": "rendered text equals its original, nothing was translated"})
        if not after["ytLogin"]:
            failures.append({"part": "readers", "case": label, "problem": "#yt-login did not open"})
        if not after["optionsTab"]:
            failures.append({"part": "readers", "case": label, "problem": "the Options tab is not active"})
        ctx.close()
    return failures


JS_WRITEBACK = r"""
async ([path, source, shown, other, otherShown]) => {
  // The page reads displayed Spanish, shows something else, then writes the read value back (copyText does this).
  const until = async f => { for (let i = 0; i < 40 && !f(); i++) await new Promise(r => setTimeout(r, 50)); };
  const b = document.createElement('button'); b.textContent = source; b.title = source; document.body.append(b);
  await until(() => b.textContent === shown && b.title === shown);
  const read = b.textContent, readTitle = b.title;
  if (path === 'textContent') b.textContent = other; else b.firstChild.nodeValue = other;
  b.title = other;
  const immediate = I18n.original(b); // before the observer has delivered the write
  await until(() => b.textContent === otherShown && b.title === otherShown);
  if (path === 'textContent') b.textContent = read; else b.firstChild.nodeValue = read;
  b.title = readTitle;
  await until(() => b.textContent === shown && b.title === shown);
  const es = { original: I18n.original(b), text: b.textContent, title: b.title };
  I18n.setLang('en');
  return { immediate, es, en: { original: I18n.original(b), text: b.textContent, title: b.title } };
}
"""

# (English the code wrote, its Spanish, another English text, its Spanish): the first pair is a dictionary entry, the second
# a pattern with a number in it, whose output cannot be found by reversing the dictionary values.
WRITEBACK_CASES = (("Copy prompt", "Copiar prompt", "Copied ✓", "Copiado ✓"), ("Moment 3", "Momento 3", "Moment 4", "Momento 4"))


def i18n_writeback(browser, args):
    """Spanish the page read and wrote back is not taken for English: switching to EN restores the English."""
    failures = []
    for source, shown, other, other_shown in WRITEBACK_CASES:
        for path in ("textContent", "nodeValue"):
            ctx, page = i18n_page(browser, args, "es")
            got = page.evaluate(JS_WRITEBACK, [path, source, shown, other, other_shown])
            case = {"part": "write-back", "path": path, "text": source}
            if got["es"]["text"] != shown:
                failures.append({**case, "problem": "Spanish mode did not show the translation", "got": got["es"]})
            if got["immediate"] != other:
                failures.append({**case, "problem": "original() is stale right after a write", "observed": got["immediate"]})
            if got["en"] != {"original": source, "text": source, "title": source}:
                failures.append({**case, "problem": "EN after a write-back is not the English source", "observed": got["en"]})
            ctx.close()
    return failures


JS_ROUND = r"""
async () => {
  // Waits on conditions the page itself reaches; a stuck one throws and the check reports it.
  const until = async (what, f) => { for (let i = 0; i < 60 && !f(); i++) await new Promise(r => setTimeout(r, 100)); if (!f()) throw new Error('timed out: ' + what); };
  const $ = id => document.getElementById(id);
  // Copy button: the AI panel builds one per part from /ai/parts (mocked by the caller).
  $('ai-url').value = 'https://example.com/watch?v=1';
  $('ai-split').click();
  await until('copy button', () => $('ai-list').querySelector('button'));
  const copy = $('ai-list').querySelector('button');
  copy.click();
  await until('copied label', () => /^(Copied|Copiado)/.test(copy.textContent.trim()));
  document.querySelector('[data-preset="tl"]').click();
  const first = document.querySelector('#composer-summary b'), hs = $('hook-style');
  hs.value = 'impact'; hs.dispatchEvent(new Event('change', { bubbles: true }));
  await until('summary refresh', () => document.querySelector('#composer-summary b') !== first);
  await until('copy label restored', () => /^(Copy prompt|Copiar prompt)$/.test(copy.textContent.trim())); // restored by the page after 1.5 s
}
"""


def i18n_round(browser, args):
    """EN -> ES -> EN leaves the page as it was: text, placeholder, title, aria-label and alt."""
    ctx, page = i18n_page(browser, args, "en")
    parts = {"index": 1, "title": "t", "label": "p", "lines": 1, "chars": 1000, "prompt": "p"}
    page.route(re.compile(r"/ai/parts$"), lambda r: r.fulfill(json={"title": "T", "duration": 60, "parts": [parts]}))
    page.evaluate(JS_ROUND)
    snap = page.evaluate(JS_SNAPSHOT)
    page.evaluate("I18n.setLang('es')")
    page.evaluate(JS_ROUND)
    in_es = page.evaluate(JS_SNAPSHOT)
    page.evaluate("I18n.setLang('en')")
    back = page.evaluate(JS_SNAPSHOT)
    ctx.close()
    failures = []
    if snap == in_es:
        failures.append({"part": "round-trip", "problem": "Spanish mode changed nothing: the round trip proves nothing"})
    if snap != back:
        after = set(back); before = set(snap)
        failures.append({"part": "round-trip", "problem": "the page after ES -> EN differs from the EN snapshot",
                         "missing": sorted(before - after)[:10], "extra": sorted(after - before)[:10]})
    return failures


def i18n_fallbacks(browser, args):
    """The words the UI shows when a job has no title are translated; a real title next to them is not."""
    ctx, page = i18n_page(browser, args, "es")
    runtime = {"active": [{"id": "fb1234567", "status": "running", "stage": "Finding moments"},
                          {"id": "fb7654321", "status": "running", "stage": "Finding moments"}]}
    page.route(re.compile(r"/runtime$"), lambda r: r.fulfill(json=runtime))
    page.route(re.compile(r"/queue$"), lambda r: r.fulfill(json={"paused": False, "jobs": [{"id": "q1", "status": "queued", "payload": {}}]}))
    page.route(re.compile(r"/make/fb1234567$"), lambda r: r.fulfill(json={"progress": 0.4, "phase": "analyze", "title": ""}))
    page.route(re.compile(r"/make/fb7654321$"), lambda r: r.fulfill(json={"progress": 0.5, "phase": "analyze", "title": "Live"}))
    page.reload()
    settle(page)
    want = ("document.querySelector('#activity-list')?.innerText.includes('Trabajo de clips fb1234') && "
            "document.querySelector('#activity-list')?.innerText.includes('Clip guardado') && "
            "document.querySelector('#rb-live')?.textContent.includes('Haciendo clips')")
    failures = []
    if not wait_until(page, want, timeout=12000):
        failures.append({"part": "fallbacks", "problem": "the untitled job names were not translated",
                         "activity": page.evaluate("document.querySelector('#activity-list')?.innerText"),
                         "rail": page.evaluate("document.querySelector('#rb-live')?.textContent")})
    titles = page.evaluate("[...document.querySelectorAll('#activity-list b, #rb-live b')].map(b => b.textContent.trim())")
    if "Live" not in titles or "En vivo" in titles:
        failures.append({"part": "fallbacks", "problem": "a real job title must stay as written", "observed": titles})
    ctx.close()
    return failures


def check_i18n(args):
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for part in (i18n_zones, i18n_readers, i18n_writeback, i18n_fallbacks, i18n_round):
            failures += part(browser, args)
        browser.close()
    return not failures, {"failures": failures}


# Records what the clip editor draws on its frame canvas (the pixels of a label are not in the page's text).
JS_RECORD_FRAME = """(() => { window.__drawn = []; const P = CanvasRenderingContext2D.prototype, text = P.fillText, box = P.strokeRect;
  P.fillText = function (t, ...a) { if (this.canvas.id === 'ed-frame') window.__drawn.push(['text', t]); return text.call(this, t, ...a); };
  P.strokeRect = function (...a) { if (this.canvas.id === 'ed-frame') window.__drawn.push(['stroke', this.strokeStyle]); return box.apply(this, a); }; })();"""


def check_appearance(args):
    """Settings -> Appearance switches theme and language without a reload, keeps keyboard focus, and both survive a reload."""
    failures = []
    nav = "document.querySelector('#side-settings .nav-text')?.textContent.trim()"
    head = "document.querySelector('dialog[open] .kd-head b')?.textContent.trim()"

    def state(page):
        return page.evaluate(f"({{theme: document.documentElement.dataset.theme, lang: document.documentElement.lang, nav: {nav}, head: {head}}})")

    def expect(page, step, want):
        got = state(page)
        if got != want:
            failures.append({"step": step, "expected": want, "observed": got})

    def open_look(page):
        side_click(page, "#side-settings")
        page.click("dialog[open] [data-st=look]")

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
        ctx.add_init_script(JS_RECORD_FRAME)
        page = ctx.new_page()
        watch(page)
        # ?theme= is one load only: opening the pane must not store it
        page.goto(f"{args.base}/?theme=light")
        settle(page)
        open_look(page)
        stored = page.evaluate("localStorage.getItem('pegao-theme')")
        if stored is not None or page.evaluate("document.documentElement.dataset.theme") != "light":
            failures.append({"step": "?theme=light", "problem": "the one-load override was stored or not applied", "stored": stored})
        page.goto(f"{args.base}/")
        settle(page)
        expect(page, "defaults", {"theme": "dark", "lang": "es", "nav": "Ajustes", "head": None})
        open_look(page)
        expect(page, "pane open", {"theme": "dark", "lang": "es", "nav": "Ajustes", "head": "⚙ Ajustes"})
        tabs = page.evaluate("[...document.querySelectorAll('dialog[open] .st-tabs button.on')].map(b => b.dataset.st)")
        if tabs != ["look"]:
            failures.append({"step": "active tab", "observed": tabs})
        groups = page.evaluate("[...document.querySelectorAll('dialog[open] .seg')].map(g => [g.getAttribute('role'), g.getAttribute('aria-label')])")
        if groups != [["group", "Tema"], ["group", "Idioma"]]:
            failures.append({"step": "groups", "observed": groups})
        langs = page.evaluate("[...document.querySelectorAll('dialog[open] [data-lang-set]')].map(b => [b.lang, b.textContent])")
        if langs != [["es", "Español"], ["en", "English"]]:
            failures.append({"step": "language names", "observed": langs})
        page.evaluate("window.__noReload = 1")
        page.focus("dialog[open] [data-theme-set=light]")
        page.keyboard.press("Enter")
        focus = page.evaluate("document.activeElement.dataset.themeSet")
        if focus != "light":
            failures.append({"step": "focus after Enter", "expected": "light", "observed": focus})
        page.click("dialog[open] [data-lang-set=en]")
        expect(page, "switched", {"theme": "light", "lang": "en", "nav": "Settings", "head": "⚙ Settings"})
        if not page.evaluate("window.__noReload === 1"):
            failures.append({"step": "switched", "problem": "the page reloaded"})
        pressed = page.evaluate("[...document.querySelectorAll('dialog[open] .seg button[aria-pressed=true]')].map(b => b.dataset.themeSet || b.dataset.langSet)")
        if sorted(pressed) != ["en", "light"]:
            failures.append({"step": "pressed", "observed": pressed})
        page.reload()
        settle(page)
        expect(page, "after reload", {"theme": "light", "lang": "en", "nav": "Settings", "head": None})
        open_look(page)
        page.click("dialog[open] [data-theme-set=dark]")
        page.click("dialog[open] [data-lang-set=es]")
        expect(page, "switched back", {"theme": "dark", "lang": "es", "nav": "Ajustes", "head": "⚙ Ajustes"})
        close_dialogs(page)
        # the clip editor's frame boxes are drawn on a canvas: their labels are in the page's language and their colours are the page's tokens
        page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=walker_clips()))
        page.route(re.compile(r"/clips/[0-9a-f]{32}/edit$"), lambda r: r.fulfill(json=walker_clip_edit(r.request.url.split("/")[-2])))
        located(page, "wait_for_selector", CLIP_EDITOR_NAV, state="attached", timeout=8000)
        side_click(page, CLIP_EDITOR_NAV)
        page.locator(".ed-clip").first.click()
        located(page, "wait_for_function", "document.querySelector('#ed-count')?.textContent.trim() === '(2)' && document.querySelectorAll('.ed-swatch').length > 0", timeout=8000)
        page.locator(".ed-tabs button", has_text="Encuadre").click()
        located(page, "wait_for_selector", "#ed-frame", state="visible")
        token = "(n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim().toLowerCase()"
        for theme, lang, labels in (("dark", "es", ["SET", "CÁMARA"]), ("light", "es", ["SET", "CÁMARA"]), ("light", "en", ["SET", "CAM"])):
            page.evaluate("(t) => { window.__drawn = []; document.documentElement.dataset.theme = t[0]; I18n.setLang(t[1]); }", [theme, lang])
            if not wait_until(page, "window.__drawn.length >= 4", 3000):
                failures.append({"step": f"frame boxes in {theme}/{lang}", "problem": "the boxes were not drawn again after the change"})
                continue
            drawn = page.evaluate("window.__drawn")
            want = [page.evaluate(token, "--hue-5"), page.evaluate(token, "--hue-1")]
            texts = [d[1] for d in drawn if d[0] == "text"][:2]
            strokes = [str(d[1]).lower() for d in drawn if d[0] == "stroke"][:2]
            if texts != labels or strokes != want:
                failures.append({"step": f"frame boxes in {theme}/{lang}", "labels": [texts, labels], "colours": [strokes, want]})
        ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- Create clips: one filled primary per state, and the live panel in the open ---------------------
LIVE_RECORDING = dict(LIVE_BASE, stage="Recording", clips=[])


def editor_page(browser, args, width=1440, readiness=None, theme="dark"):
    ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
    ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
    page = ctx.new_page()
    watch(page)
    page.set_default_timeout(8000)
    if readiness is not None:
        page.route(re.compile(r"/readiness$"), lambda r: r.fulfill(json=readiness))
    page.goto(f"{args.base}/?theme={theme}")
    settle(page)
    page.evaluate(JS_LIB)
    side_click(page, '[data-view="editor"]')
    return ctx, page


def advanced_tab(page, key, panels=False):
    """Open the Advanced section on one tab (and its collapsed panels), so the buttons of that pane are on screen."""
    if page.get_attribute(ADV_TOGGLE, "aria-expanded") != "true":
        page.click(ADV_TOGGLE)
        page.wait_for_timeout(300)
    tab = f'#adv .tab[data-key="{key}"]'
    if page.get_attribute(tab, "aria-selected") != "true":
        page.click(tab)
        page.wait_for_timeout(300)
    if panels:
        page.evaluate("document.querySelectorAll('#adv details').forEach(d => { d.open = true; })")


def check_primaries_by_state(args):
    """Each state of Create clips has at most one filled primary, and it is the expected button."""
    failures, seen = [], []

    def expect(page, state, want):
        page.wait_for_timeout(150)
        got = page.evaluate(JS_PRIMARIES)
        for _ in range(8):  # a button changing role fades its background; wait for it to settle before judging
            if got["count"] <= 1 and got["ids"] == want:
                break
            page.wait_for_timeout(150)
            got = page.evaluate(JS_PRIMARIES)
        seen.append({"state": state, "ids": got["ids"]})
        if got["count"] > 1 or got["ids"] != want:
            failures.append({"state": state, "expected": want, "observed": got["ids"]})

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        ctx, page = editor_page(browser, args)
        page.route(re.compile(r"/live/start$"), lambda r: r.fulfill(json={"live": "l1"}))
        page.route(re.compile(r"/live/l1$"), lambda r: r.fulfill(json=LIVE_RECORDING))
        page.click('#input-seg [data-mode="video"]')
        expect(page, "video, no link", [])
        page.fill("#url", "https://example.com/watch?v=1")
        expect(page, "video, with a link", ["make"])
        page.fill("#url", "")
        expect(page, "video, link removed", [])
        # the actions inside Advanced (Export clip, Split, Save) are secondary: no source leaves no filled button, a source leaves only its own
        advanced_tab(page, "frame")
        expect(page, "video, no link, Frame & layout open", [])
        page.fill("#url", "https://example.com/watch?v=1")
        expect(page, "video, with a link, Frame & layout open", ["make"])
        advanced_tab(page, "tools", panels=True)
        expect(page, "video, with a link, tools open", ["make"])
        page.fill("#url", "")
        page.click(ADV_TOGGLE)
        page.click('#input-seg [data-mode="live"]')
        expect(page, "live, idle", ["live-start"])
        advanced_tab(page, "frame")
        expect(page, "live, idle, Frame & layout open", ["live-start"])
        advanced_tab(page, "tools", panels=True)
        expect(page, "live, idle, tools open", ["live-start"])
        page.click(ADV_TOGGLE)
        page.fill("#live-url", "https://twitch.tv/somebody")
        page.click("#live-start")
        page.wait_for_selector("#live-now:not([hidden])", state="visible", timeout=8000)
        expect(page, "live, recording", ["live-now"])
        # code that writes the link or the source without a keystroke must not leave the wrong button filled
        page.route(re.compile(r"/queue$"), lambda r: r.fulfill(json={}) if r.request.method == "POST" else r.continue_())
        page.click('#input-seg [data-mode="video"]')
        page.fill("#url", "https://example.com/watch?v=2")
        expect(page, "video, link typed again", ["make"])
        page.click(".queue-add-link")
        page.wait_for_function("document.getElementById('url').value === ''", timeout=5000)
        expect(page, "video, link cleared by Add to queue", [])
        page.route(re.compile(r"/upload$"), lambda r: r.fulfill(json={"id": "u1", "w": 640, "h": 360, "duration": 10}))
        page.set_input_files("#file", {"name": "a.mp4", "mimeType": "video/mp4", "buffer": b"x"})
        wait_until(page, "!!document.getElementById('link-status') && I18n.original(document.getElementById('link-status')).trim() === 'File ready'")
        expect(page, "video, file uploaded and no link", ["make"])
        for state in empty_states(page):  # one filled element in each empty and loading state of the other views
            expect(page, state, EMPTY_PRIMARIES[state])
        # editing a saved clip: its Apply button sits in the pane beside the screen's source action and is not filled
        page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=walker_clips()))
        page.route(re.compile(r"/clips/[0-9a-f]{32}/edit$"), lambda r: r.fulfill(json=walker_clip_edit(r.request.url.split("/")[-2])))
        page.click('#input-seg [data-mode="live"]')
        side_click(page, '[data-view="library"]')
        page.wait_for_selector("#library .clip-card .menu-trigger")
        page.locator("#library .clip-card .menu-trigger").first.click()
        page.locator("#library .menu [role=menuitem]", has_text="Editar clip").first.click()
        page.wait_for_selector("#saved-edit:not([hidden])", state="visible", timeout=8000)
        expect(page, "editing a saved clip, live source", ["live-start"])
        page.click('#input-seg [data-mode="video"]')
        expect(page, "editing a saved clip, video source", ["make"])
        # the clip editor: nothing to export yet, then Export changes is its one filled button
        page.click(CLIP_EDITOR_NAV)
        page.locator(".ed-clip").first.click()
        page.wait_for_function("document.querySelector('#ed-count')?.textContent.trim() === '(2)' && document.querySelectorAll('.ed-swatch').length > 0", timeout=8000)
        expect(page, "clip editor, no changes", [])
        page.locator(".ed-tabs button", has_text="Subtítulos").click()
        page.locator(".ed-style:not(.on)").first.click()
        page.wait_for_function("!document.getElementById('ed-export').disabled", timeout=5000)
        expect(page, "clip editor, a change to export", ["ed-export"])
        page.unroute_all()
        # the update banner is chrome: with an update on offer the screen keeps exactly its own primary
        side_click(page, '[data-view="editor"]')
        offer_update(page)
        page.click('#input-seg [data-mode="video"]')
        expect(page, "video, update on offer, no source", [])
        page.click('#input-seg [data-mode="live"]')
        expect(page, "live, update on offer", ["live-start"])
        got = page.evaluate("getComputedStyle(document.getElementById('update-auto').closest('label')).flexDirection")
        if got != "row":
            failures.append({"state": "update on offer", "expected": "the checkbox beside its text (flex-direction row)", "observed": got})
        page.unroute_all()
        # the report dialog keeps one filled action, and its consent box sits beside its text; the campaigns dialog has none
        page.reload()
        settle(page)
        page.evaluate(JS_LIB)
        for opener, state, want in (("#report-side", "dialog:report-side", ["a.rp-a"]), ("#side-campaigns", "dialog:side-campaigns", [])):
            side_click(page, opener)
            page.wait_for_selector("dialog[open]", state="visible")
            expect(page, state, want)
            if opener == "#report-side":
                row = page.evaluate("getComputedStyle(document.getElementById('rp-consent').closest('label')).flexDirection")
                if row != "row":
                    failures.append({"state": state, "expected": "the consent checkbox beside its text (flex-direction row)", "observed": row})
            close_dialogs(page)
        ctx.close()
        browser.close()
    return not failures, {"failures": failures, "states": seen}


def check_live_panel(args):
    """The live panel is on the page itself, not inside a hidden Advanced pane; the switch, the sidebar and the memory of the last mode agree."""
    failures = []
    probe = """() => { const p = document.getElementById('live-panel'), seg = [...document.querySelectorAll('#input-seg button')];
      return { visible: !!p && __e2e.shown(p) && p.getBoundingClientRect().height > 0, pane: !!p && !!p.closest('.pane'),
               urlVisible: __e2e.shown(document.getElementById('url')), pressed: seg.filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.mode),
               stored: localStorage.getItem('pegao-input'), speed: document.getElementById('mode').value,
               nav: [...document.querySelectorAll('.nav.active')].map(n => n.id || n.dataset.view) }; }"""

    def expect(page, step, **want):
        got = page.evaluate(probe)
        diff = {k: [want[k], got[k]] for k in want if got[k] != want[k]}
        if diff:
            failures.append({"step": step, "expected_vs_observed": diff})

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        ctx, page = editor_page(browser, args)
        expect(page, "first load", visible=True, pane=False, urlVisible=False, pressed=["live"], nav=["side-live"])  # the live source is on screen: its sidebar item is the lit one
        page.click('#input-seg [data-mode="video"]')
        expect(page, "video", visible=False, urlVisible=True, pressed=["video"], stored="video", speed="fast", nav=["editor"])  # the speed select is not the input switch
        layout = page.evaluate("""() => { const top = id => document.getElementById(id).getBoundingClientRect(), label = document.querySelector('label[for=url]').getBoundingClientRect(),
          qs = document.getElementById('quick-start'), up = top('upload-video'), queue = document.querySelector('.queue-add-link').getBoundingClientRect();
          return { bannerAbove: !qs || qs.getBoundingClientRect().bottom <= label.top + 1, labelOverInput: top('url').top - label.bottom < 16, sameLine: Math.abs(up.top - queue.top) < 1.5 }; }""")
        if not all(layout.values()):
            failures.append({"step": "video block layout", "observed": layout})
        page.focus("#upload-video")  # a real button: reachable by keyboard, and Enter opens the file chooser
        try:
            with page.expect_file_chooser(timeout=3000):
                page.keyboard.press("Enter")
        except PlaywrightTimeout:
            failures.append({"step": "Upload video", "problem": "Enter on the button did not open the file chooser"})
        page.focus('#input-seg [data-mode="live"]')
        page.keyboard.press("Enter")
        focus = page.evaluate("document.activeElement.dataset.mode")
        if focus != "live":
            failures.append({"step": "focus after Enter", "expected": "live", "observed": focus})
        expect(page, "live again", visible=True, pane=False, urlVisible=False, pressed=["live"], stored="live", nav=["side-live"])
        page.click('#input-seg [data-mode="video"]')
        side_click(page, '[data-view="library"]')
        side_click(page, '[data-view="editor"]')
        expect(page, "Create clips keeps the last mode", visible=False, urlVisible=True, pressed=["video"])
        side_click(page, "#side-live")
        expect(page, "sidebar Live", visible=True, pane=False, urlVisible=False, pressed=["live"], stored="live", nav=["side-live"])
        page.click('#input-seg [data-mode="video"]')
        side_click(page, '[data-view="editor"]')
        expect(page, "Create clips lights its own item", nav=["editor"])
        side_click(page, "#side-live")
        page.click('#input-seg [data-mode="video"]')
        expect(page, "leaving live mode moves the highlight back", nav=["editor"])
        page.reload()
        settle(page)
        page.evaluate(JS_LIB)
        expect(page, "after reload", urlVisible=True, pressed=["video"], nav=["editor"])
        # live is remembered: coming back to Create clips, and loading the page again, both show the live source with its item lit
        page.click('#input-seg [data-mode="live"]')
        side_click(page, '[data-view="library"]')
        expect(page, "another view lights its own item", nav=["library"])
        side_click(page, '[data-view="editor"]')
        expect(page, "Create clips in live mode", visible=True, pressed=["live"], nav=["side-live"])
        page.reload()
        settle(page)
        page.evaluate(JS_LIB)
        expect(page, "reload in live mode", visible=True, pressed=["live"], nav=["side-live"])
        ctx.close()
        browser.close()
    failures += touch_targets(args)
    return not failures, {"failures": failures}


JS_SMALL = """(sel) => [...document.querySelectorAll(sel)].filter(e => __e2e.shown(e)).map(e => ({ el: __e2e.hint(e), h: Math.round(e.getBoundingClientRect().height * 10) / 10 })).filter(x => x.h < 43.5)"""
READINESS_BAD = {"items": [{"key": "ffmpeg", "label": "FFmpeg", "ok": False, "detail": "not found", "fix": "Install it"},
                           {"key": "encoder", "label": "Encoder", "ok": True, "detail": "CPU", "fix": ""},
                           {"key": "youtube", "label": "YouTube", "ok": False, "detail": "no JS runtime", "fix": "Install Deno"}], "ok": False}


def touch_targets(args):
    """At 390 px every control of the Create clips header and link row is at least 44 px tall (the readiness fixes included)."""
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        ctx, page = editor_page(browser, args, width=390, readiness=READINESS_BAD)
        page.wait_for_selector(".queue-add-link", state="attached")
        page.wait_for_selector("#readiness button", state="visible")
        live = "#input-seg button, #sys-pill, #readiness button, #live-panel .url-row > *, #live-panel select"
        video = "#url-tools button, #video-input .url-row > *, #quick-start button, #adv-toggle"
        small = page.evaluate(JS_SMALL, live)
        page.click('#input-seg [data-mode="video"]')
        page.wait_for_selector("#mode-tiles .seg", state="attached")
        small += page.evaluate(JS_SMALL, video + ", #mode-tiles button")
        if small:
            failures.append({"step": "touch targets at 390", "under_44": small})
        ctx.close()
        browser.close()
    return failures


def check_sys_pill(args):
    """The system pill: tone and words for each outcome, a visible fix, and a visible retry when the check itself fails."""
    failures = []
    ok_items = [dict(i, ok=True) for i in READINESS_BAD["items"]]
    cases = (("bad", READINESS_BAD, "bad", "Requiere atención: FFmpeg"),
             ("optional only", {"items": [dict(i, ok=(i["key"] != "youtube")) for i in READINESS_BAD["items"]]}, "info", "Todo listo · 1 nota"),
             ("all good", {"items": ok_items}, "ok", "Todo listo"))
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for name, body, tone, text in cases:
            ctx, page = editor_page(browser, args, readiness=body)
            wait_until(page, "document.getElementById('sys-pill').dataset.tone !== 'muted'")
            got = page.evaluate("""() => { const pill = document.getElementById('sys-pill'), box = document.getElementById('readiness');
              return { tone: pill.dataset.tone, text: pill.textContent.trim(), open: !box.hidden, fixes: box.querySelectorAll('.rd.bad button').length }; }""")
            if (got["tone"], got["text"]) != (tone, text) or got["open"] != (tone == "bad") or (tone == "bad" and got["fixes"] != 2):
                failures.append({"case": name, "expected": [tone, text], "observed": got})
            ctx.close()
        # the check itself fails twice, then works after "Try again"
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
        page = ctx.new_page()
        watch(page)
        page.set_default_timeout(8000)
        state = {"up": False, "calls": 0}

        def readiness(route):
            state["calls"] += 1
            route.fulfill(json={"items": ok_items}) if state["up"] else route.abort()

        page.route(re.compile(r"/readiness$"), readiness)
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "System check failed" in m.text else None)
        page.goto(f"{args.base}/?theme=dark")
        settle(page)
        page.evaluate(JS_LIB)
        side_click(page, '[data-view="editor"]')
        if not wait_until(page, "document.getElementById('sys-pill').textContent.trim() === 'No se pudo revisar'", timeout=8000):
            failures.append({"case": "failure", "problem": "the pill never said the check failed"})
        page.click("#sys-pill")
        row = page.evaluate("[...document.querySelectorAll('#readiness .rd')].map(r => r.textContent.replace(/\\s+/g, ' ').trim())")
        if row != ["No se pudo revisar el sistema.Intentar de nuevo"] or not errors or state["calls"] != 2:
            failures.append({"case": "failure", "strip": row, "console_errors": len(errors), "calls": state["calls"]})
        state["up"] = True
        page.click("#readiness button")
        if not wait_until(page, "document.getElementById('sys-pill').dataset.tone === 'ok'"):
            failures.append({"case": "retry", "problem": "Try again did not recover the pill"})
        ctx.close()
        browser.close()
    return not failures, {"failures": failures}


JS_ERROR_PROBE = r"""(sel) => { const b = document.querySelector(sel); if (!b) return null;
  const t = e => (e ? e.textContent.replace(/\s+/g, ' ').trim() : null);
  return { sentence: t(b.querySelector('.error-text')), original: t(b.querySelector('details pre')), label: t(b.querySelector('summary')),
           copy: t(b.querySelector('.error-copy')), close: (b.querySelector('.error-close') || {getAttribute: () => null}).getAttribute('aria-label'),
           visible: __e2e.shown(b), role: b.getAttribute('role'), pre_off: b.querySelector('details pre') ? b.querySelector('details pre').dataset.i18n : null }; }"""


def check_errors(args):
    """Every user-visible error is a persistent box: a Spanish sentence, the English original under Details, copy and close."""
    failures = []

    def expect(step, got, **want):
        if got is None:
            failures.append({"step": step, "problem": "no error box"})
            return
        diff = {k: [want[k], got[k]] for k in want if got[k] != want[k]}
        if diff:
            failures.append({"step": step, "expected_vs_observed": diff})

    known = "Paste a full YouTube, Twitch or Kick video URL."
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
            ctx, page = editor_page(browser, args)
            page.click(f'{INPUT_SEG} [data-mode="video"]')
            page.fill("#url", "not a video link")
            page.click("#link")
            box = "#link-status .error-box"
            wait_until(page, f"!!document.querySelector('{box}')")
            expect("bad link", page.evaluate(JS_ERROR_PROBE, box), sentence="Pega la URL completa de un video de YouTube, Twitch o Kick.",
                   original=known, label="Detalles", copy="Copiar texto", close="Cerrar", visible=True, pre_off="off", role=None)  # #link-status is already a live region
            page.wait_for_timeout(30000)  # real page time: nothing hides the box
            expect("still there after 30 s", page.evaluate(JS_ERROR_PROBE, box), original=known, visible=True)
            page.click(f"{box} .error-copy")
            expect("copy feedback", page.evaluate(JS_ERROR_PROBE, box), copy="Copiado")
            page.evaluate("I18n.setLang('en')")
            expect("English", page.evaluate(JS_ERROR_PROBE, box), sentence=known, label="Details", copy="Copied", original=known)
            page.evaluate("I18n.setLang('es')")
            page.click(f"{box} .error-close")
            if page.locator(box).count():
                failures.append({"step": "close", "problem": "the box is still there after Close"})
            kept = page.evaluate("document.activeElement === document.body || !document.activeElement || !document.activeElement.isConnected")
            if kept:
                failures.append({"step": "focus after Close", "problem": "focus fell to the page"})
            # an error the dictionary does not know: the generic sentence, the original kept
            page.route(re.compile(r"/link$"), lambda r: r.fulfill(status=500, json={"detail": "zzz unexpected failure 42"}))
            page.click("#link")
            wait_until(page, f"!!document.querySelector('{box}')")
            expect("unknown error", page.evaluate(JS_ERROR_PROBE, box), sentence="Algo falló.", original="zzz unexpected failure 42", label="Detalles")
            # a failure from a button of the editor lands under the Create clips header, where it shows in both input modes
            page.evaluate("document.getElementById('analyze').click()")
            note = "#composer-note .error-box"
            wait_until(page, f"!!document.querySelector('{note}')")
            expect("note", page.evaluate(JS_ERROR_PROBE, note), sentence="Primero añade un enlace de video o sube un archivo.",
                   original="Add a video link or upload a file first.", visible=True)
            page.click(f'{INPUT_SEG} [data-mode="live"]')
            expect("note in live mode", page.evaluate(JS_ERROR_PROBE, note), visible=True)
            page.click(f'{INPUT_SEG} [data-mode="video"]')
            # a failed facecam search keeps its box in the preset note and is not copied into the status line or the header note
            probe_note = """() => { const t = id => (document.getElementById(id).textContent || '').replace(/\\s+/g, ' ').trim();
              const bad = /Copy text|Copiar texto|Details|Detalles|Falta el modelo|Face model missing/;
              return { status: t('status'), statusBad: bad.test(t('status')), noteBoxes: document.querySelectorAll('#composer-note .error-box').length,
                       noteText: t('composer-note'), presetBox: !!document.querySelector('#preset-note .error-box') }; }"""
            page.route(re.compile(r"/facecam/detect$"), lambda r: r.fulfill(status=500, json={"detail": "Face model missing: models/face.onnx"}))
            page.evaluate("document.getElementById('composer-note').hidden = true; document.getElementById('composer-note').replaceChildren()")
            page.evaluate("setSource({id: 'zzcam', w: 640, h: 360, duration: 30})")
            wait_until(page, "!!document.querySelector('#preset-note .error-box')", timeout=6000)
            page.wait_for_timeout(500)
            got = page.evaluate(probe_note)
            if not got["presetBox"] or got["statusBad"] or got["noteBoxes"] or got["noteText"]:
                failures.append({"step": "facecam failure", "observed": got})
            # a box already in the header note survives the next source load
            page.evaluate("showError(document.getElementById('composer-note'), new Error('zzz unexpected failure 42')); window.__autoCamFor = null; document.getElementById('cam-auto').checked = true")
            page.evaluate("setSource({id: 'zzcam2', w: 640, h: 360, duration: 30})")
            page.wait_for_timeout(2200)
            got = page.evaluate(probe_note)
            if got["statusBad"] or got["noteBoxes"] != 1 or "zzz unexpected failure 42" not in page.evaluate("document.querySelector('#composer-note pre').textContent"):
                failures.append({"step": "facecam failure keeps the header note", "observed": got})
            # the server's plain message and its technical cause both reach Details
            page.route(re.compile(r"/link$"), lambda r: r.fulfill(json={"job": "zzjob"}))
            page.route(re.compile(r"/status/zzjob$"), lambda r: r.fulfill(json={"status": "error", "error": known, "error_detail": "yt-dlp: technical cause 777"}))
            page.click("#link")
            wait_until(page, f"!!document.querySelector('{box}')")
            expect("technical cause", page.evaluate(JS_ERROR_PROBE, box), original=known + " yt-dlp: technical cause 777")
            # a long friendly message on a make card keeps its Spanish sentence and its full original
            long_msg = ("This video is age-restricted. Settings is not enough: sign in to YouTube in your browser, choose that browser under "
                        "\"YouTube blocked the download?\" in Advanced, then try again, or upload the MP4.")
            page.route(re.compile(r"/make$"), lambda r: r.fulfill(json={"job": "zzmake"}))
            page.route(re.compile(r"/make/zzmake$"), lambda r: r.fulfill(json={"status": "done", "stage": "Done", "progress": 1, "phase": "done",
                       "clips": [{"file": "zzclip", "error": long_msg, "title": "x"}]}))
            page.fill("#url", "https://youtu.be/zzzzzzzzzzz")
            page.click("#make")
            card = "#make-grid .mk .error-box"
            wait_until(page, f"!!document.querySelector('{card}')")
            spanish = page.evaluate("(k) => I18N_ES.exact[k] || null", long_msg)
            expect("long make card", page.evaluate(JS_ERROR_PROBE, card), sentence=spanish, original=long_msg)
            if len(long_msg) <= 120 or not spanish:
                failures.append({"step": "long make card", "problem": "the sample is not a long, translated message"})
            # the library error goes away when the next refresh works
            library = {"fail": True}
            page.route(re.compile(r"/library$"), lambda r: r.fulfill(status=500, json={"detail": "zzz library failure"}) if library["fail"] else r.continue_())
            side_click(page, '[data-view="library"]')
            if not wait_until(page, "!!document.querySelector('#library-error .error-box')"):
                failures.append({"step": "library", "problem": "no error box when the library does not load"})
            expect("library error", page.evaluate(JS_ERROR_PROBE, "#library-error .error-box"), sentence="Algo falló.", original="zzz library failure",
                   label="Detalles", visible=True)
            library["fail"] = False
            page.click("#refresh-library")
            if not wait_until(page, "!document.querySelector('#library-error .error-box')"):
                failures.append({"step": "library", "problem": "the error stays after a successful refresh"})
            # a clip that cannot be opened for editing reports where the person is: My clips, and a creator's clips
            cannot_edit = "The original video is no longer on this computer, so this clip cannot be edited."
            page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=[dict(c, settings=dict(c["settings"], creator="c1")) for c in walker_clips()]))
            page.route(re.compile(r"/creators$"), lambda r: r.fulfill(json=walker_creators()) if r.request.method == "GET" else r.fallback())
            page.route(re.compile(r"/clips/[^/]+/edit$"), lambda r: r.fulfill(status=409, json={"detail": cannot_edit}))
            page.evaluate("document.getElementById('library-error').replaceChildren()")
            side_click(page, '[data-view="library"]')
            page.wait_for_selector("#library .clip-card .menu-trigger")
            page.locator("#library .clip-card .menu-trigger").first.click()
            page.locator("#library .menu [role=menuitem]", has_text="Editar clip").first.click()
            if not wait_until(page, "!!document.querySelector('#library-error .error-box')"):
                failures.append({"step": "edit failure in My clips", "problem": "no error box where the person is"})
            expect("edit failure in My clips", page.evaluate(JS_ERROR_PROBE, "#library-error .error-box"), original=cannot_edit, visible=True)
            side_click(page, '[data-view="creators"]')
            page.click("#creator-list .creator-feed summary")
            page.wait_for_selector("#creator-list .creator-feed .mk button")
            page.evaluate("document.getElementById('creator-note').replaceChildren()")
            page.locator("#creator-list .creator-feed .mk button", has_text="Editar clip").first.click()
            if not wait_until(page, "!!document.querySelector('#creator-note .error-box')"):
                failures.append({"step": "edit failure in Creators", "problem": "no error box where the person is"})
            expect("edit failure in Creators", page.evaluate(JS_ERROR_PROBE, "#creator-note .error-box"), original=cannot_edit, visible=True)
            ctx.close()
            # "Copiar texto" of an error box inside a modal dialog puts the text on the clipboard (the page behind a modal is inert)
            ctx, page = editor_page(browser, args)
            ctx.grant_permissions(["clipboard-read", "clipboard-write"])
            page.route(re.compile(r"/campaigns$"), lambda r: r.fulfill(status=500, json={"detail": "zzz campaigns failure"}))
            side_click(page, "#side-campaigns")
            dialog_box = "dialog[open] .error-box"
            if not wait_until(page, f"!!document.querySelector('{dialog_box}')"):
                failures.append({"step": "copy inside a dialog", "problem": "no error box in the dialog"})
            else:
                page.evaluate("navigator.clipboard.writeText('SENTINEL')")
                page.click(f"{dialog_box} .error-copy")
                page.wait_for_timeout(300)
                got = page.evaluate("navigator.clipboard.readText()")
                if "Campaigns could not load." not in got:
                    failures.append({"step": "copy inside a dialog", "clipboard": got, "label": page.inner_text(f"{dialog_box} .error-copy")})
                page.wait_for_timeout(1600)
                page.evaluate(JS_PATCH_CLIPBOARD, "all-fail")
                page.click(f"{dialog_box} .error-copy")
                page.wait_for_timeout(300)
                label = page.inner_text(f"{dialog_box} .error-copy")
                if label != "No se pudo copiar":
                    failures.append({"step": "copy failure inside a dialog", "label": label})
            ctx.close()
            # touch targets of the box buttons at 390
            ctx, page = editor_page(browser, args, width=390)
            page.evaluate("showError(document.getElementById('composer-note'), new Error('zzz unexpected failure 42'))")
            small = page.evaluate(JS_SMALL, "#composer-note .error-box button, #composer-note .error-box summary")
            if small:
                failures.append({"step": "touch targets at 390", "under_44": small})
            ctx.close()
            browser.close()
    except PlaywrightTimeout as e:  # a missing box or control is a failed step, not a crash
        failures.append({"step": "timeout", "problem": str(e).splitlines()[0]})
    return not failures, {"failures": failures}


JS_LIVE_CARD = """() => { const q = id => document.getElementById(id), card = q('live-card'), o = el => window.I18n ? I18n.original(el) : el.textContent;
  return { phase: card.dataset.phase, shown: __e2e.shown(card), chip: o(q('live-phase')).trim(), chipShown: q('live-phase').textContent.trim(),
    hasSpikes: !!q('lv-spikes'), text: (() => { const c = q('live-panel').cloneNode(true); const g = c.querySelector('#live-grid'); if (g) g.remove(); c.querySelectorAll('*').forEach(e => e.append(' ')); return c.textContent; })(), hypeInfo: o(q('lv-hype-info')).trim(), line: o(q('live-stats')).trim(), lineShown: q('live-stats').textContent.trim(), bars: q('live-barcode').children.length,
    cuts: q('live-barcode').querySelectorAll('i.cut').length, nowOff: q('live-now').disabled, stopOff: q('live-stop').disabled,
    cutH: Math.max(0, ...[...q('live-barcode').querySelectorAll('i.cut')].map(b => parseFloat(b.style.height))),
    normalMax: Math.max(0, ...[...q('live-barcode').querySelectorAll('i:not(.cut)')].map(b => parseFloat(b.style.height))),
    startOff: q('live-start').disabled, primary: [...document.querySelectorAll('#live-start, #live-now')].filter(b => b.classList.contains('primary')).map(b => b.id),
    errors: q('live-error').querySelectorAll('.error-box').length, 
    clips: q('live-grid').querySelectorAll('li').length, counter: q('lv-clips').textContent.trim(),
    errorText: [...q('live-error').querySelectorAll('.error-text')].map(e => e.textContent.trim()), cutting: q('lv-cutting').hidden ? '' : o(q('lv-cutting')).trim(),
    dot: !!document.querySelector('#side-live .nav-live-dot'), boxShown: __e2e.shown(q('live-box')),
    mode: [...document.querySelectorAll('#input-seg button')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.mode) }; }"""
NOT_STARTED = dict(nowOff=True, stopOff=False, startOff=True, primary=[])
CAN_CUT = dict(nowOff=False, stopOff=False, startOff=True, primary=["live-now"])
OVER = dict(nowOff=True, stopOff=True, startOff=False, primary=["live-start"])
AI_LINE = "The AI reads the transcript to find clips. Next pass in about 4 min. Keywords also cut clips."
LIVE_CARD_WANT = {
    "starting": dict(chip="Starting", line="Starting the recorder…", bars=0, **NOT_STARTED),
    "starting-stuck": dict(chip="Starting", **NOT_STARTED),
    "chat-connecting": dict(chip="Recording", line=AI_LINE, hypeInfo="12 comments in the last 30 s (usual 3 per 10 s) · chat: connecting", **CAN_CUT),
    "cuts-without-samples": dict(chip="Recording", bars=0, cuts=0, clips=1, **CAN_CUT),
    "warmup": dict(chip="Recording", line=AI_LINE, **CAN_CUT),
    "recording": dict(chip="Recording", line=AI_LINE, cuts=1, clips=1, errors=0, **CAN_CUT),
    "backup-mode": dict(chip="Recording", line="Backup mode: no AI provider is set up, so clips are cut on a timer. A clip is also cut every 5 min.", clips=1, errors=0, **CAN_CUT),
    "chat-down-backup": dict(chip="Recording", line="Backup mode: the AI failed twice in a row, so clips are cut on a timer until it works again. Keywords also cut clips.",
                             hypeInfo="12 comments in the last 30 s (usual 3 per 10 s) · chat: pytchat is not installed (pip install pytchat)", **CAN_CUT),
    "no-finder": dict(chip="Recording", line="The clip finder has not reported yet. Clip now still works.", clips=0, errors=0, **CAN_CUT),
    "reconnecting": dict(chip="Reconnecting", line="Connection to the stream dropped. Reconnecting (2/5)", **CAN_CUT),
    "failed-clip": dict(chip="Recording", line=AI_LINE, cuts=1, clips=1, counter="1", errors=1, **CAN_CUT),
    "stopped": dict(chip="Stopped", clips=1, **OVER),
    "ended-with-pending": dict(chip="Ended", line="The stream ended.", cutting="Cutting 2…", **dict(OVER, stopOff=True)),
    "error": dict(chip="Error", line="", errors=1, clips=1, **OVER),
}


def check_live_card(args):
    """The live card shows the phase the session is in, re-attaches after a reload, and keeps polling while clips are still being cut."""
    failures = []

    def diff(step, got, want):
        bad = {k: [want[k], got[k]] for k in want if got[k] != want[k]}
        if bad:
            failures.append({"step": step, "expected_vs_observed": bad})

    def snap(page):
        page.evaluate(JS_LIB)  # idempotent
        return page.evaluate(JS_LIVE_CARD)

    def live_ctx(browser, mode=None, width=1440):
        ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
        ctx.add_init_script("localStorage.setItem('nc_auto_update','0');" + (f"localStorage.setItem('pegao-input','{mode}');" if mode else ""))
        LIVE_MOCK.attach(ctx)
        page = ctx.new_page()
        watch(page)
        page.set_default_timeout(8000)
        return ctx, page

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
            ctx, page = live_ctx(browser)
            LIVE_MOCK.off()
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            page.evaluate(JS_LIB)
            idle = snap(page)
            diff("no session: the card stays out of the way", idle, dict(phase="idle", shown=False, boxShown=False, dot=False))
            for name, want in LIVE_CARD_WANT.items():
                open_live_state(page, name)
                got = snap(page)
                diff(name, got, dict(phase=LIVE_CARD_STATES[name][0], shown=True, **want))
                if name == "starting-stuck" and not got["line"].startswith("Could not connect to the stream"):
                    failures.append({"step": name, "problem": "no 'could not connect' message after 90 s", "line": got["line"]})
                if got["hasSpikes"] or re.search(r"spike|\bpicos?\b|chat peak|explod", got["text"], re.I):
                    failures.append({"step": name, "problem": "the live panel still talks about chat spikes", "hasSpikes": got["hasSpikes"], "text": got["text"]})
                if name == "failed-clip" and got["errorText"] != ["Algo falló."]:
                    failures.append({"step": name, "problem": "a failed cut is not explained in Spanish in the live panel", "errorText": got["errorText"]})
                if name == "warmup" and not 3 <= got["bars"] <= 4:
                    failures.append({"step": name, "problem": "barcode bars", "bars": got["bars"]})
                if name == "recording" and not (got["cutH"] == 100 and 0 < got["normalMax"] <= 80):
                    failures.append({"step": name, "problem": "a cut bar must differ in height, not only in colour", "cut": got["cutH"], "normal_max": got["normalMax"]})
                if name in ("recording", "failed-clip") and got["bars"] < 9:
                    failures.append({"step": name, "problem": "barcode bars", "bars": got["bars"]})
                if name == "reconnecting" and got["lineShown"] != "Se cortó la conexión con el directo. Reconectando (2/5)":
                    failures.append({"step": name, "problem": "the server sentence is not translated", "shown": got["lineShown"]})
                if name == "recording" and got["chipShown"] != "Grabando":
                    failures.append({"step": name, "problem": "chip not in Spanish", "shown": got["chipShown"]})
                if name == "recording":  # the panel lists the session's last titles as the person's own text; the clip itself is reviewed in the Bandeja
                    titles = page.evaluate("[...document.querySelectorAll('#live-grid li')].map(li => li.textContent.trim())")
                    if titles != ["Pleito en vivo"]:
                        failures.append({"step": name, "problem": "the live panel does not list the clip title", "titles": titles})
            # a reload re-attaches to the running session, in live mode, with the sidebar dot on
            ctx.close()
            ctx, page = live_ctx(browser, mode="video")
            LIVE_MOCK.use(LIVE_CARD_STATES["recording"][1], series=True)
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            page.evaluate(JS_LIB)
            wait_until(page, "document.getElementById('live-card').dataset.phase !== 'idle'")
            diff("reload re-attaches", snap(page), dict(boxShown=True, dot=True, mode=["live"], startOff=True))
            # Clip now adds a clip and its cut mark; Stop shows the summary and clears the dot
            page.evaluate("clearInterval(liveTimer)")
            for _ in range(8):
                page.evaluate("livePoll()")
            before = snap(page)
            page.click("#live-now")
            page.evaluate("livePoll()")
            after = snap(page)
            if (after["clips"], after["cuts"]) != (before["clips"] + 1, before["cuts"] + 1):
                failures.append({"step": "Clip now", "problem": "no new clip or cut mark", "before": [before["clips"], before["cuts"]], "after": [after["clips"], after["cuts"]]})
            page.click("#live-stop")
            wait_until(page, "document.getElementById('live-card').dataset.phase === 'stopped'")
            wait_until(page, "!document.querySelector('#side-live .nav-live-dot')")
            diff("Stop", snap(page), dict(phase="stopped", dot=False, **OVER))
            # nothing running: a reload leaves the card hidden and the mode as it was
            ctx.close()
            ctx, page = live_ctx(browser, mode="video")
            LIVE_MOCK.use(LIVE_CARD_STATES["recording"][1], active=False)
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            page.wait_for_timeout(600)
            diff("no active session", snap(page), dict(phase="idle", boxShown=False, dot=False, mode=["video"]))
            ctx.close()
            # the page keeps asking while clips are still being cut, and stops when nothing is left
            for name, polling in (("ended-with-pending", True), ("stopped", False)):
                ctx, page = live_ctx(browser)
                LIVE_MOCK.use(LIVE_CARD_STATES[name][1])
                page.goto(f"{args.base}/?theme=dark")
                settle(page)
                wait_until(page, f"document.getElementById('live-card').dataset.phase === '{LIVE_CARD_STATES[name][0]}'")
                page.wait_for_timeout(300)
                calls = LIVE_MOCK.calls
                page.wait_for_timeout(4500)
                if (LIVE_MOCK.calls > calls) != polling:
                    failures.append({"step": f"polling after {name}", "expected_polling": polling, "calls_before_after": [calls, LIVE_MOCK.calls]})
                if name == "ended-with-pending" and snap(page)["cutting"] != "Cutting 2…":
                    failures.append({"step": name, "problem": "pending clips not shown while polling"})
                ctx.close()
            # an error box is shown once: a poll does not bring back one the person closed
            ctx, page = live_ctx(browser)
            LIVE_MOCK.use(dict(LIVE_CARD_STATES["recording"][1], status="recording", pending=1, clips=[]))
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            wait_until(page, "document.getElementById('live-card').dataset.phase !== 'idle'")
            LIVE_MOCK.state.update(status="error", error="Disk full", stage="Disk almost full")
            wait_until(page, "document.querySelectorAll('#live-error .error-box').length === 1")
            page.click("#live-error .error-close")
            page.wait_for_timeout(4500)
            left = snap(page)["errors"]
            if left != 0:
                failures.append({"step": "closed error", "problem": "the box came back after being closed", "boxes": left})
            ctx.close()
            # a late reply of the previous session must not touch the new one
            ctx, page = live_ctx(browser)
            LIVE_MOCK.use(LIVE_CARD_STATES["ended-with-pending"][1])
            LIVE_MOCK.sessions["lb"] = dict(LIVE_BASE, id="lb", title="Session B", clips=[], elapsed=40)
            LIVE_MOCK.next_start = "lb"
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            wait_until(page, "document.getElementById('live-card').dataset.phase === 'ended'")
            LIVE_MOCK.hold_id = "lw"  # from now on session A's replies wait
            for _ in range(40):
                if LIVE_MOCK.held:
                    break
                page.wait_for_timeout(100)
            page.fill("#live-url", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
            page.click("#live-start")
            wait_until(page, "document.getElementById('live-title').textContent === 'Session B'")
            LIVE_MOCK.hold_id = None
            released = len(LIVE_MOCK.held)
            for route, body in LIVE_MOCK.held:
                route.fulfill(json=body)
            LIVE_MOCK.held.clear()
            page.wait_for_timeout(600)
            if not released:
                failures.append({"step": "late reply", "problem": "no reply of the first session was held back; the step proved nothing"})
            diff("late reply of the previous session", snap(page), dict(phase="recording", startOff=True, clips=0, cutting=""))
            before = LIVE_MOCK.calls_by.get("lb", 0)
            page.wait_for_timeout(4500)
            if LIVE_MOCK.calls_by.get("lb", 0) <= before:
                failures.append({"step": "late reply", "problem": "the new session stopped being polled"})
            ctx.close()
            # while the start request is in flight the previous session's polls must not repaint the card or re-enable Start
            ctx, page = live_ctx(browser)
            LIVE_MOCK.use(LIVE_CARD_STATES["ended-with-pending"][1])
            LIVE_MOCK.sessions["lb"] = dict(LIVE_BASE, id="lb", title="Session B", clips=[], elapsed=40)
            LIVE_MOCK.next_start = "lb"
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            wait_until(page, "document.getElementById('live-card').dataset.phase === 'ended'")
            LIVE_MOCK.hold_start = True
            page.fill("#live-url", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
            page.click("#live-start")
            page.wait_for_timeout(2800)  # the previous session would be polled once more in this time
            diff("start in flight", snap(page), dict(phase="starting", startOff=True, clips=0))
            LIVE_MOCK.hold_start = False
            for route in LIVE_MOCK.start_held:
                LIVE_MOCK.current = "lb"
                route.fulfill(json={"live": "lb"})
            wait_until(page, "document.getElementById('live-title').textContent === 'Session B'")
            ctx.close()
            # a start that fails must not stop the page from following the next session another device or a creator starts
            ctx, page = live_ctx(browser)
            page.route(re.compile(r"/creators$"), lambda r: r.abort())  # the creators poll also attaches a running session; only the follow may do it here
            LIVE_MOCK.use(LIVE_CARD_STATES["stopped"][1])
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            wait_until(page, "document.getElementById('live-card').dataset.phase === 'stopped'")
            LIVE_MOCK.current = None
            LIVE_MOCK.start_fail = "That link is not a live stream."
            page.fill("#live-url", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
            page.click("#live-start")
            wait_until(page, "document.querySelectorAll('#live-error .error-box').length === 1")
            LIVE_MOCK.start_fail = None
            LIVE_MOCK.sessions["lb"] = dict(LIVE_BASE, id="lb", title="Session B", clips=[], elapsed=40)
            LIVE_MOCK.current = "lb"
            if not wait_until(page, "document.getElementById('live-title').textContent === 'Session B'", timeout=14000):
                failures.append({"step": "failed start", "problem": "the page did not attach the session that started after the failed start"})
            ctx.close()
            # a failed poll keeps the session and retries with growing pauses; a 404 ends it
            ctx, page = live_ctx(browser)
            LIVE_MOCK.use(LIVE_CARD_STATES["recording"][1])
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            wait_until(page, "document.getElementById('live-card').dataset.phase === 'recording'")
            LIVE_MOCK.net = "down"
            wait_until(page, "I18n.original(document.getElementById('live-stats')).trim() === 'Lost contact with the app, retrying…'")
            for _ in range(80):
                if len(LIVE_MOCK.down_at) >= 3:
                    break
                page.wait_for_timeout(100)
            gaps = [round(b - a, 1) for a, b in zip(LIVE_MOCK.down_at, LIVE_MOCK.down_at[1:])]
            if len(gaps) < 2 or not (gaps[0] >= 1.5 and gaps[1] >= gaps[0] * 1.5):
                failures.append({"step": "retry pauses", "expected": "growing (about 2 s then 4 s)", "gaps": gaps})
            diff("while the app is out of reach", snap(page), dict(phase="recording", startOff=True))
            LIVE_MOCK.net = "ok"
            if not wait_until(page, "I18n.original(document.getElementById('live-stats')).trim() === 'The AI reads the transcript to find clips. Next pass in about 4 min. Keywords also cut clips.'", timeout=12000):
                failures.append({"step": "retry", "problem": "the card did not recover when the app came back"})
            calls = LIVE_MOCK.calls
            page.wait_for_timeout(4500)
            if LIVE_MOCK.calls - calls < 2:
                failures.append({"step": "retry", "problem": "normal polling did not resume after recovery", "calls": LIVE_MOCK.calls - calls})
            LIVE_MOCK.net = "gone"
            wait_until(page, "document.querySelectorAll('#live-error .error-box').length === 1", timeout=8000)
            calls = LIVE_MOCK.calls
            page.wait_for_timeout(4500)
            diff("the app forgot the session", snap(page), dict(phase="idle", errors=1, startOff=False))
            if LIVE_MOCK.calls != calls:
                failures.append({"step": "404", "problem": "kept polling a session the app does not know"})
            ctx.close()
            # re-attach honours "show" even when already attached; the sidebar dot follows the creators poll
            ctx, page = live_ctx(browser, mode="video")
            LIVE_MOCK.use(LIVE_CARD_STATES["recording"][1])
            page.goto(f"{args.base}/?theme=dark")
            settle(page)
            wait_until(page, "document.getElementById('live-card').dataset.phase === 'recording'")
            page.click('#input-seg [data-mode="video"]')
            page.evaluate("attachLive(liveId, true)")
            diff("attach while attached", snap(page), dict(mode=["live"]))
            LIVE_MOCK.current = None
            if not wait_until(page, "!document.querySelector('#side-live .nav-live-dot')", timeout=12000):
                failures.append({"step": "sidebar dot", "problem": "the dot stayed on after /live-active said no session"})
            ctx.close()
            browser.close()
    except PlaywrightError as e:  # a missing element or a timeout is a failed step, not a crash
        failures.append({"step": "browser", "problem": str(e).splitlines()[0]})
    finally:
        LIVE_MOCK.off()
    return not failures, {"failures": failures}


# --- My clips: the card actions, the menu, the delete path and the empty state, on a throwaway data dir ------------------------
LIB_CLIPS = {  # id -> (title, caption, has subtitles, source video)
    "a" * 32: ("Guardaespaldas para famosos?", "Mira esto #viral", True, "5" * 32),
    "b" * 32: ("Pleito en la casa", "", False, "6" * 32),
    "c" * 32: ("Tercer clip de prueba", "Tercer clip de prueba\n\notro texto #viral", True, "7" * 32),  # written the way the app writes it: the title first
}


def make_library_dir(path, clips=LIB_CLIPS):
    """A data dir with finished clips (and the source video each was cut from). Placeholder bytes: the check never plays them."""
    for cid, (title, caption, srt, source) in clips.items():
        record = {"source": source, "settings": {"title": title, "post_caption": caption, "layout": "stack", "viral_score": 82 if cid[0] == "a" else 40,
                                                   "viral_parts": {"hook": 20, "engagement": 18, "value": 12, "shareability": 9}},
                  "result": {"status": "done", "file": cid + ".mp4", "meta": {"duration": 12.5}, "srt": srt and f"/text/{cid}/srt"}}
        with open(os.path.join(path, cid + ".json"), "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        for name in (cid + ".mp4", source + ".mp4") + ((cid + ".srt",) if srt else ()):
            with open(os.path.join(path, name), "wb") as fh:
                fh.write(b"\0" * 64)


def log_tail(proc, lines=30):
    """The last lines of the log of a server started by serve()."""
    proc.log.flush()
    with open(proc.log.name, encoding="utf-8", errors="replace") as fh:
        return "".join(fh.readlines()[-lines:])


def serve(data_dir):
    """Start the app on a free port over data_dir (auto-update off). Returns (process, base URL); the log is proc.log."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    python = os.path.join(ROOT, ".venv", "bin", "python")
    env = dict(os.environ, NEONCLIPPING_NO_AUTOUPDATE="1", NEONCLIPPING_PORT=str(port), NEONCLIPPING_DATA_DIR=data_dir)
    log = open(os.path.join(os.path.dirname(data_dir), os.path.basename(data_dir) + ".log"), "wb")
    proc = subprocess.Popen([python if os.path.exists(python) else sys.executable, os.path.join(ROOT, "app.py")], cwd=ROOT, env=env, stdout=log, stderr=log)
    proc.log = log
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            urllib.request.urlopen(base + "/library", timeout=2).read()
            return proc, base
        except OSError:
            if proc.poll() is not None:
                break
            time.sleep(0.5)
    proc.kill()
    raise SystemExit(f"the app did not start over {data_dir}; its log ends:\n{log_tail(proc)}")


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    proc.log.close()


JS_CARD = r"""
(title) => {
  const card = [...document.querySelectorAll('#library .clip-card')].find(c => c.querySelector('h3').textContent === title);
  if (!card) return null;
  const q = s => card.querySelector(s), menu = q('.menu'), trigger = q('.menu-trigger');
  const dl = q('[data-act=download]'), copy = q('[data-act=copy]');
  return { download: dl && dl.getAttribute('download'), href: dl && dl.getAttribute('href'), dlText: dl && dl.textContent.trim(), copyText: copy && copy.textContent.trim(),
    dlClass: dl && dl.className, copyClass: copy && copy.className, expanded: trigger && trigger.getAttribute('aria-expanded'),
    menuHidden: menu ? menu.hidden : null, items: menu ? [...menu.querySelectorAll('[role=menuitem]')].map(i => ({ text: i.textContent.trim(), href: i.getAttribute('href'), download: i.getAttribute('download') })) : [],
    focusOnTrigger: document.activeElement === trigger, pills: [...card.querySelectorAll('.pill')].map(p => p.textContent.trim()),
    parts: card.querySelectorAll('.vp').length, titleOff: q('h3').dataset.i18n, clamp: getComputedStyle(q('h3')).webkitLineClamp };
}
"""
# True once focus is outside this card's own menu wrapper (another card's menu does not count)
JS_OUT_OF_MENU = r"""
(title) => {
  const card = [...document.querySelectorAll('#library .clip-card')].find(c => c.querySelector('h3').textContent === title);
  return !!card && !card.querySelector('.card-menu').contains(document.activeElement);
}
"""
JS_PATCH_CLIPBOARD = r"""
(mode) => {
  window.__copied = null;
  if (mode === 'api-fails') { navigator.clipboard.writeText = () => Promise.reject(new Error('denied')); }
  if (mode === 'all-fail') { navigator.clipboard.writeText = () => Promise.reject(new Error('denied')); document.execCommand = () => false; }
}
"""


def check_library(args):
    """My clips over a throwaway data dir: the card's actions and download names, the copy fallbacks, the menu, the delete confirm
    (cancelled, then accepted) and what it removes, and the empty state."""
    failures = []
    work = tempfile.mkdtemp(prefix="pegao-library-")
    data, empty = os.path.join(work, "data"), os.path.join(work, "empty")
    os.makedirs(data)
    os.makedirs(empty)
    procs, tails = [], []

    def expect(step, got, **want):
        if got is None:
            failures.append({"step": step, "problem": "not on the page"})
            return
        diff = {k: [v, got.get(k)] for k, v in want.items() if got.get(k) != v}
        if diff:
            failures.append({"step": step, "expected_vs_observed": diff})

    def exists(name):
        return os.path.exists(os.path.join(data, name))

    try:
        make_library_dir(data)
        proc, base = serve(data)
        procs.append(proc)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
            ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
            page = ctx.new_page()
            watch(page)
            page.set_default_timeout(6000)
            posts, dialogs = [], []
            page.on("request", lambda r: posts.append(r.post_data_json) if r.method == "POST" and r.url.endswith("/library/delete") else None)
            page.goto(f"{base}/?theme=dark")
            settle(page)
            page.evaluate(JS_LIB)
            side_click(page, '[data-view="library"]')
            page.wait_for_selector("#library .clip-card")
            title_a, title_b = LIB_CLIPS["a" * 32][0], LIB_CLIPS["b" * 32][0]
            a = page.evaluate(JS_CARD, title_a)
            expect("download name and label", a, download=f"pegao-guardaespaldas-para-famosos-{'a' * 32}.mp4", href=f"/media/{'a' * 32}",
                   dlText="Descargar MP4", copyText="Copiar texto", titleOff="off")
            expect("both main actions are outlined buttons", a, dlClass="btn-secondary", copyClass="btn-secondary")
            for theme in ("dark", "light"):  # the download button carries the brand outline in both themes
                same = page.evaluate("""(theme) => { document.documentElement.dataset.theme = theme;
                    const dl = document.querySelector('#library .clip-card [data-act=download]'), { rgba } = window.__e2e;
                    const border = rgba(getComputedStyle(dl).borderTopColor).slice(0, 3).map(Math.round).join();
                    return border === rgba(getComputedStyle(document.documentElement).getPropertyValue('--brand').trim()).slice(0, 3).map(Math.round).join(); }""", theme)
                if not same:
                    failures.append({"step": "download outline", "problem": f"the border of Descargar MP4 is not --brand in {theme}"})
            page.evaluate("document.documentElement.dataset.theme = 'dark'")
            expect("viral pill, status pill and sub-scores", a, parts=4)
            if a and not (len(a["pills"]) == 2 and a["pills"][0].endswith("82")):
                failures.append({"step": "pills", "observed": a["pills"]})
            expect("two-line title", a, clamp="2")
            # on a phone the actions and the menu items are at least 44 px tall
            phone = browser.new_context(viewport={"width": 390, "height": 844})
            phone.add_init_script("localStorage.setItem('nc_auto_update','0');")
            small_page = phone.new_page()
            watch(small_page)
            small_page.set_default_timeout(6000)
            small_page.goto(f"{base}/?theme=dark")
            settle(small_page)
            small_page.evaluate(JS_LIB)
            side_click(small_page, '[data-view="library"]')
            small_page.wait_for_selector("#library .clip-card")
            small_page.locator("#library .menu-trigger").first.click()
            small = small_page.evaluate(JS_SMALL, "#library .card-actions > *, #library .card-actions .menu-trigger, #library .menu [role=menuitem]")
            if small:
                failures.append({"step": "touch targets at 390", "under_44": small})
            phone.close()
            # copy: the title, a blank line and the caption; the title alone without a caption
            def copy_and_read(title):
                page.evaluate("document.querySelector('#toasts') && (document.querySelector('#toasts').innerHTML = '')")
                page.locator("#library .clip-card", has_text=title).locator("[data-act=copy]").click()
                return page.evaluate("navigator.clipboard.readText()")
            got = copy_and_read(title_a)
            if got != f"{title_a}\n\nMira esto #viral":
                failures.append({"step": "copy text", "observed": got})
            if not wait_until(page, "!!document.querySelector('#toasts .toast') && document.querySelector('#toasts .toast').textContent.trim() === 'Copiado'", 3000):
                failures.append({"step": "copy toast", "problem": "no 'Copiado' toast after a successful copy"})
            got = copy_and_read(title_b)
            if got != title_b:
                failures.append({"step": "copy text without a caption", "observed": got})
            got = copy_and_read(LIB_CLIPS["c" * 32][0])
            if got != LIB_CLIPS["c" * 32][1]:
                failures.append({"step": "copy text when the caption starts with the title", "observed": got})
            # the clipboard API refuses: the textarea fallback still copies
            page.evaluate(JS_PATCH_CLIPBOARD, "api-fails")
            got = copy_and_read(title_a)
            if got != f"{title_a}\n\nMira esto #viral":
                failures.append({"step": "copy fallback", "observed": got})
            # nothing can copy: an error box, never "Copied"
            page.evaluate(JS_PATCH_CLIPBOARD, "all-fail")
            page.evaluate("document.querySelector('#toasts').innerHTML = ''")
            page.locator("#library .clip-card", has_text=title_a).locator("[data-act=copy]").click()
            if not wait_until(page, "!!document.querySelector('#library-error .error-box')", 3000):
                failures.append({"step": "copy failure", "problem": "no error box when nothing could copy"})
            page.wait_for_timeout(300)
            if page.evaluate("[...document.querySelectorAll('#toasts .toast')].some(t => /Copiado|Copied/.test(t.textContent))"):
                failures.append({"step": "copy failure", "problem": "a false 'Copiado' toast"})
            page.reload()
            settle(page)
            page.evaluate(JS_LIB)
            side_click(page, '[data-view="library"]')
            page.wait_for_selector("#library .clip-card")
            # the menu
            a = page.evaluate(JS_CARD, title_a)
            expect("menu closed at first", a, expanded="false", menuHidden=True)
            card_a = page.locator("#library .clip-card", has_text=title_a)
            card_a.locator(".menu-trigger").click()
            a = page.evaluate(JS_CARD, title_a)
            expect("menu open", a, expanded="true", menuHidden=False)
            texts = [i["text"] for i in a["items"]] if a else []
            if texts != ["Editar clip", "Portada", "Subtítulos SRT", "Enviar a campaña", "Borrar"]:
                failures.append({"step": "menu items", "observed": texts})
            by = {i["text"]: i for i in a["items"]} if a else {}
            if by.get("Portada", {}).get("download") != f"pegao-guardaespaldas-para-famosos-{'a' * 32}-portada.jpg" or by.get("Portada", {}).get("href") != f"/cover/{'a' * 32}":
                failures.append({"step": "cover link", "observed": by.get("Portada")})
            # the file the browser saves, not the attribute: a server that names the file overrides the attribute
            try:
                with page.expect_download(timeout=4000) as saved:
                    card_a.locator(".menu a", has_text="Subtítulos SRT").click()
                if saved.value.suggested_filename != f"pegao-guardaespaldas-para-famosos-{'a' * 32}.srt":
                    failures.append({"step": "subtitles link", "saved_as": saved.value.suggested_filename})
            except PlaywrightTimeout:
                failures.append({"step": "subtitles link", "problem": "clicking the link saved no file"})
            if page.evaluate(JS_CARD, title_a)["menuHidden"]:
                card_a.locator(".menu-trigger").click()
            page.keyboard.press("Escape")
            a = page.evaluate(JS_CARD, title_a)
            expect("Escape closes the menu and returns to its button", a, expanded="false", menuHidden=True, focusOnTrigger=True)
            card_a.locator(".menu-trigger").click()
            page.mouse.click(5, 5)
            expect("a click outside closes the menu", page.evaluate(JS_CARD, title_a), expanded="false", menuHidden=True)
            # Tab out of an open menu closes it and leaves focus on the page
            card_a.locator(".menu-trigger").click()
            trail = []
            # the menu closes in a timer a few ms after focus leaves it, so stop at the first Tab that lands outside it: later Tabs would race that timer
            for _ in range(8):
                page.keyboard.press("Tab")
                trail.append(page.evaluate("(() => { const e = document.activeElement; return e.tagName + (e.className ? '.' + String(e.className).split(' ')[0] : '') + ' ' + (e.textContent || '').trim().slice(0, 20); })()"))
                if page.evaluate(JS_OUT_OF_MENU, title_a):
                    break
            wait_until(page, "(() => { const c = [...document.querySelectorAll('#library .clip-card')].find(c => c.querySelector('h3').textContent === %s); return !!c && c.querySelector('.menu').hidden; })()" % json.dumps(title_a), 2000)
            expect("Tab out closes the menu", page.evaluate(JS_CARD, title_a), expanded="false", menuHidden=True)
            if failures and failures[-1]["step"] == "Tab out closes the menu":
                failures[-1]["tab_trail"] = trail
            if page.evaluate("document.activeElement === document.body"):
                failures.append({"step": "Tab out", "problem": "focus fell to the page body"})
            if not page.evaluate(JS_OUT_OF_MENU, title_a):
                failures.append({"step": "Tab out", "problem": "focus is still inside the card's menu once it is closed"})
            # Focus leaving the page from the last item has no element to move to (focusout without a related target): the menu still closes
            card_a.locator(".menu-trigger").click()
            if page.evaluate(JS_CARD, title_a)["menuHidden"]:
                failures.append({"step": "focus leaving the page from the last item", "problem": "the button did not open the menu, so there was nothing to close"})
            page.evaluate("""(title) => {
              const card = [...document.querySelectorAll('#library .clip-card')].find(c => c.querySelector('h3').textContent === title);
              card.querySelector('.menu').lastElementChild.focus();
              document.activeElement.blur();
            }""", title_a)
            page.wait_for_timeout(150)
            expect("focus leaving the page from the last item closes the menu", page.evaluate(JS_CARD, title_a), expanded="false", menuHidden=True)
            page.locator("#library .clip-card", has_text=title_b).locator(".menu-trigger").click()
            b = page.evaluate(JS_CARD, title_b)
            texts = [i["text"] for i in b["items"]] if b else []
            if "Subtítulos SRT" in texts or "Portada" not in texts:
                failures.append({"step": "menu of a clip without subtitles", "observed": texts})
            page.keyboard.press("Escape")
            # delete, cancelled: the confirm names the title and not the sources; nothing is deleted
            def delete_via_menu(title, accept):
                msg = []
                def on_dialog(d):
                    msg.append(d.message)
                    d.accept() if accept else d.dismiss()
                page.once("dialog", on_dialog)
                page.locator("#library .clip-card", has_text=title).locator(".menu-trigger").click()
                page.locator("#library .clip-card", has_text=title).get_by_role("menuitem", name="Borrar").click()
                page.wait_for_timeout(600)
                return msg
            def delete_via_keyboard(title, accept):
                msg = []
                def on_dialog(d):
                    msg.append(d.message)
                    d.accept() if accept else d.dismiss()
                page.once("dialog", on_dialog)
                page.locator("#library .clip-card", has_text=title).locator(".menu-trigger").focus()
                page.keyboard.press("Enter")
                page.keyboard.press("End")
                page.keyboard.press("Enter")
                page.wait_for_timeout(600)
                return msg
            msg = delete_via_keyboard(title_a, accept=False)
            expect("focus after cancelling the delete confirm", page.evaluate(JS_CARD, title_a), focusOnTrigger=True, expanded="false")
            # Enter on "Enviar a campaña", then Escape on its dialog: focus is back on the button
            page.route(re.compile(r"/campaigns$"), lambda r: r.fulfill(json={"platforms": []}))
            card_a.locator(".menu-trigger").click()
            card_a.locator("[data-campaign-clip]").focus()
            page.keyboard.press("Enter")
            page.wait_for_selector("dialog[open]")
            page.keyboard.press("Escape")
            wait_until(page, "!document.querySelector('dialog[open]')", 3000)
            expect("focus after closing the campaigns dialog", page.evaluate(JS_CARD, title_a), focusOnTrigger=True)
            page.unroute_all()
            if len(msg) != 1 or title_a not in msg[0] or "videos originales" in msg[0] or "Antes descarga" not in msg[0]:
                failures.append({"step": "delete confirm", "observed": msg})
            if posts or not exists("a" * 32 + ".mp4"):
                failures.append({"step": "delete cancelled", "problem": "something was deleted or requested", "posts": list(posts)})
            # Select mode with the sources box ticked, left again: the menu's Delete must not delete sources
            page.click("#lib-select")
            page.check("#lib-sources")
            page.click("#lib-done")
            if page.is_checked("#lib-sources"):
                failures.append({"step": "leave Select mode", "problem": "the sources box stayed ticked"})
            msg = delete_via_menu(title_a, accept=True)
            if len(msg) != 1 or "videos originales" in msg[0]:
                failures.append({"step": "delete after Select mode", "observed": msg})
            page.wait_for_function(f"![...document.querySelectorAll('#library h3')].some(h => h.textContent === {json.dumps(title_a)})")
            if len(posts) != 1 or posts[0].get("with_sources") is not False or posts[0].get("ids") != ["a" * 32]:
                failures.append({"step": "delete request", "observed": list(posts)})
            if exists("a" * 32 + ".mp4") or exists("a" * 32 + ".json"):
                failures.append({"step": "delete accepted", "problem": "the clip files are still there"})
            if not exists("5" * 32 + ".mp4"):
                failures.append({"step": "delete accepted", "problem": "the source video was deleted by the menu's Delete"})
            # the sources box ticked by script outside Select mode: the menu's Delete still sends with_sources false
            posts.clear()
            page.evaluate("document.getElementById('lib-sources').checked = true")
            msg = delete_via_menu(title_b, accept=True)
            page.wait_for_function(f"![...document.querySelectorAll('#library h3')].some(h => h.textContent === {json.dumps(title_b)})")
            if len(msg) != 1 or "videos originales" in msg[0] or len(posts) != 1 or posts[0].get("with_sources") is not False or posts[0].get("ids") != ["b" * 32]:
                failures.append({"step": "menu delete with the box ticked outside Select mode", "observed": msg, "posts": list(posts)})
            if not exists("6" * 32 + ".mp4"):
                failures.append({"step": "menu delete with the box ticked outside Select mode", "problem": "the source video was deleted"})
            page.evaluate("document.getElementById('lib-sources').checked = false")
            # the other path: Select mode with the box ticked does delete the sources (so the check above is not vacuous)
            posts.clear()
            page.click("#lib-select")
            page.check("#lib-sources")
            page.locator("#library .clip-card", has_text=LIB_CLIPS["c" * 32][0]).locator(".pick").check()
            msg = []
            page.once("dialog", lambda d: (msg.append(d.message), d.accept()))
            page.click("#lib-delete")
            page.wait_for_function(f"![...document.querySelectorAll('#library h3')].some(h => h.textContent === {json.dumps(LIB_CLIPS['c' * 32][0])})")
            if len(msg) != 1 or "videos originales" not in msg[0] or len(posts) != 1 or posts[0].get("with_sources") is not True or exists("7" * 32 + ".mp4"):
                failures.append({"step": "Select mode delete with sources", "observed": msg, "posts": list(posts), "source_left": exists("7" * 32 + ".mp4")})
            ctx.close()
            # the empty state
            proc2, base2 = serve(empty)
            procs.append(proc2)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
            page = ctx.new_page()
            watch(page)
            page.set_default_timeout(6000)
            page.goto(f"{base2}/?theme=dark")
            settle(page)
            page.evaluate(JS_LIB)
            side_click(page, '[data-view="library"]')
            page.wait_for_selector("#library .empty-state")
            got = page.evaluate("""() => { const e = document.querySelector('#library .empty-state'), b = e.querySelector('button');
                return { text: e.querySelector('p').textContent.trim(), button: b && b.textContent.trim(), cards: document.querySelectorAll('#library .clip-card').length }; }""")
            if got != {"text": "Aquí va tu primer clip. Exporta un momento para empezar tu biblioteca.", "button": "Crear clips", "cards": 0}:
                failures.append({"step": "empty state", "observed": got})
            filled = page.evaluate(JS_PRIMARIES)
            if filled["count"] != 1:
                failures.append({"step": "empty state primaries", "observed": filled["ids"]})
            page.click("#library .empty-state button")
            if not wait_until(page, "!document.getElementById('editor-view').hidden && document.getElementById('library-view').hidden", 3000):
                failures.append({"step": "empty state button", "problem": "Create clips did not open the editor"})
            ctx.close()
            browser.close()
    except PlaywrightError as e:  # a missing element or a timeout is a failed step, not a crash
        failures.append({"step": "browser", "problem": str(e).splitlines()[0]})
    finally:
        for proc in procs:
            if failures:  # the work dir (and the logs in it) goes away below: keep what the servers said
                tails.append(log_tail(proc))
            stop(proc)
        shutil.rmtree(work, ignore_errors=True)
    return not failures, {"failures": failures, **({"server_logs": tails} if failures else {})}


# --- keyboard: skip link, tab order, the drawer's focus handling -----------------------------------------------------------------
JS_FOCUS_NOW = """() => { const e = document.activeElement; if (!e || e === document.body) return { kind: 'body' };
  const r = e.getBoundingClientRect(), side = document.querySelector('aside.sidebar');
  return { kind: e.matches('a.skip-link') ? 'skip' : e.matches('#menu-btn') ? 'menu' : e.matches('#input-seg button') ? 'seg' : e.matches('#live-url') ? 'url' : e.matches('#live-start') ? 'start' : 'other',
    hint: window.__e2e.hint(e) + '|' + (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 24), inSide: !!side && side.contains(e), id: e.id, top: Math.round(r.top), left: Math.round(r.left) }; }"""
JS_DRAWER_STATE = """() => { const s = document.querySelector('aside.sidebar'), b = document.querySelector('#menu-btn');
  return { expanded: b && b.getAttribute('aria-expanded'), sideShown: !!s && s.checkVisibility({ checkVisibilityCSS: true }),
    btnShown: !!b && b.checkVisibility({ checkVisibilityCSS: true }), controls: b && b.getAttribute('aria-controls'), sideId: s && s.id,
    inert: [...document.querySelectorAll('[inert]')].map(e => window.__e2e.hint(e)), mainInert: !!document.querySelector('main') && document.querySelector('main').inert,
    active: document.activeElement === b ? 'menu' : s && s.contains(document.activeElement) ? 'side' : document.activeElement === document.body ? 'body' : 'other' }; }"""
JS_SIDE_FOCUSABLE = """() => [...document.querySelectorAll('aside.sidebar button, aside.sidebar a[href], aside.sidebar input, aside.sidebar select')]
  .filter(e => !e.disabled && e.checkVisibility({ checkVisibilityCSS: true })).length"""


def tab_stops(page, limit):
    stops = []
    for _ in range(limit):
        page.keyboard.press("Tab")
        stops.append(page.evaluate(JS_FOCUS_NOW))
    return stops


def check_keyboard(args):
    """At 390 px: the first Tab stops are the skip link and the menu button, then the input mode, the live link and its action; the skip link
    lands on main; the drawer opens with Enter, keeps Tab and Shift+Tab inside, leaves the page inert, closes with Esc or the backdrop
    and gives focus back to the button, and leaves nothing inert when the window grows past 760 px."""
    failures = []

    def fail(step, **info):
        failures.append({"step": step, **info})

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        ctx = browser.new_context(viewport={"width": 390, "height": 844})
        ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
        page = ctx.new_page()
        watch(page)
        page.set_default_timeout(8000)
        page.goto(f"{args.base}/?theme=dark")
        settle(page)
        page.evaluate(JS_LIB)

        stops = tab_stops(page, 14)
        kinds = [x["kind"] for x in stops]
        if kinds[:2] != ["skip", "menu"]:
            fail("the first two Tab stops are the skip link, then the menu button", got=[x.get("hint", x["kind"]) for x in stops[:4]])
        rest = kinds[2:]
        want = ["seg", "url", "start"]
        at = -1
        for kind in want:
            at = rest.index(kind, at + 1) if kind in rest[at + 1:] else -1
            if at < 0:
                fail("Tab reaches the input mode, the live link and Start live clipping in that order", missing=kind, got=kinds)
                break
        if stops and stops[0]["kind"] == "skip" and not (0 <= stops[0].get("top", -1) and 0 <= stops[0].get("left", -1)):
            fail("the skip link is on screen while it has focus", at=[stops[0].get("top"), stops[0].get("left")])

        # the skip link lands on main
        page.reload()
        settle(page)
        page.evaluate(JS_LIB)
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        landed = page.evaluate("() => ({ hash: location.hash, active: document.activeElement && document.activeElement.id, tag: document.activeElement && document.activeElement.tagName })")
        if landed != {"hash": "#main", "active": "main", "tag": "MAIN"}:
            fail("Enter on the skip link moves focus to main#main", got=landed)
        covered = page.evaluate("""() => { const h = document.querySelector('main h2'); if (!h) return 'no heading'; const r = h.getBoundingClientRect(),
          at = document.elementFromPoint(r.left + Math.min(20, r.width / 2), r.top + r.height / 2);
          return r.top >= 0 && at && h.contains(at) ? null : { top: Math.round(r.top), hit: at ? window.__e2e.hint(at) : null }; }""")
        if covered:
            fail("after the skip link the first heading is not under the top bar", got=covered)

        # landmarks: main, a nav, and exactly one preview landmark (the rail), labelled and sitting in the Create clips flow at this width
        page.wait_for_selector("#right-bar", state="attached")
        marks = page.evaluate("""() => { const name = a => a.getAttribute('aria-label') || (a.getAttribute('aria-labelledby') && (document.getElementById(a.getAttribute('aria-labelledby')) || {}).textContent) || '';
          const rails = [...document.querySelectorAll('aside')].filter(a => a.querySelector('canvas#rb-canvas'));
          return { main: document.querySelectorAll('main#main').length, nav: document.querySelectorAll('nav').length, previewAsides: rails.length,
            railName: rails[0] ? name(rails[0]).trim() : null, railInFlow: !!(rails[0] && rails[0].parentElement && rails[0].parentElement.id === 'editor-view'),
            stray: document.querySelectorAll('aside.preview-side').length }; }""")
        if marks["main"] != 1 or not marks["nav"] or marks["previewAsides"] != 1 or not marks["railName"] or marks["stray"]:
            fail("landmarks: one main#main, a nav, and one labelled aside for the preview", got=marks)
        if not marks["railInFlow"]:
            fail("at 390 px the preview rail sits inside the Create clips view", got=marks)

        # drawer: open with Enter
        if not page.locator(MENU_BTN).count():
            fail("the top bar has a menu button (#menu-btn)")
            ctx.close()
            browser.close()
            return False, {"failures": failures}
        page.focus(MENU_BTN)
        page.keyboard.press("Enter")
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if not (d["expanded"] == "true" and d["sideShown"] and d["controls"] and d["controls"] == d["sideId"] and d["active"] == "side"):
            fail("Enter on the menu button opens the drawer, moves focus into it and links aria-controls to it", got=d)
        if not d["mainInert"]:
            fail("the page behind the open drawer is inert", got=d["inert"])
        closer = page.evaluate("""() => { const b = document.querySelector('#drawer-close'); if (!b || !b.checkVisibility({ checkVisibilityCSS: true })) return null;
          const r = b.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height), label: b.getAttribute('aria-label') }; }""")
        if not closer or closer["w"] < 44 or closer["h"] < 44 or not closer["label"]:
            fail("the open drawer has a labelled close button of at least 44 px", got=closer)

        # focus trap: forward and backward, more presses than there are controls
        n = page.evaluate(JS_SIDE_FOCUSABLE)
        outside, seen = [], []
        for _ in range(n + 3):
            page.keyboard.press("Tab")
            f = page.evaluate(JS_FOCUS_NOW)
            seen.append(f.get("hint", f["kind"]))
            if not f.get("inSide"):
                outside.append(f.get("hint", f["kind"]))
        if outside or len(set(seen)) < n:
            fail("Tab cycles through every drawer control and never leaves it", outside=outside, distinct=len(set(seen)), controls=n)
        page.evaluate("() => document.querySelector('aside.sidebar').querySelector('button').focus()")
        back = []
        for _ in range(n + 3):
            page.keyboard.press("Shift+Tab")
            f = page.evaluate(JS_FOCUS_NOW)
            back.append(bool(f.get("inSide")))
        if not all(back):
            fail("Shift+Tab stays inside the drawer", got=back)

        # Esc closes and gives the focus back
        page.keyboard.press("Escape")
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if not (d["expanded"] == "false" and not d["sideShown"] and d["active"] == "menu" and not d["inert"]):
            fail("Esc closes the drawer, returns focus to the menu button and clears inert", got=d)

        # the close button inside the drawer closes it and gives the focus back to the menu button
        page.click(MENU_BTN)
        page.wait_for_timeout(350)
        page.evaluate("() => { const b = document.querySelector('#drawer-close'); if (b) b.click(); }")
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if not (d["expanded"] == "false" and not d["sideShown"] and d["active"] == "menu" and not d["inert"]):
            fail("the close button closes the drawer and returns focus to the menu button", got=d)

        def tap(selector, step):
            try:
                page.click(selector, timeout=1500)
                return True
            except PlaywrightTimeout:
                fail(step, problem=f"{selector} cannot be clicked")
                return False

        # the backdrop closes it too
        tap(MENU_BTN, "the menu button can be clicked")
        page.wait_for_timeout(350)
        page.mouse.click(375, 600)
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if not (d["expanded"] == "false" and not d["sideShown"] and d["active"] == "menu" and not d["inert"]):
            fail("a click on the backdrop closes the drawer and returns focus to the menu button", got=d)

        # choosing a view closes it
        tap(MENU_BTN, "the menu button can be clicked after the backdrop closed the drawer")
        page.wait_for_timeout(350)
        tap('aside.sidebar [data-view="library"]', "a drawer item can be clicked")
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if not (d["expanded"] == "false" and not d["sideShown"] and not d["inert"]):
            fail("choosing a view closes the drawer", got=d)

        # growing the window past 760 px with the drawer open leaves a normal sidebar and nothing inert
        tap(MENU_BTN, "the menu button can be clicked after a view was chosen")
        page.wait_for_timeout(350)
        page.set_viewport_size({"width": 1000, "height": 800})
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if not (d["sideShown"] and not d["btnShown"] and not d["inert"] and d["expanded"] == "false"):
            fail("at 1000 px the sidebar is the normal sidebar, the menu button is hidden and nothing is inert", got=d)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(350)
        d = page.evaluate(JS_DRAWER_STATE)
        if d["sideShown"] or d["expanded"] != "false":
            fail("back at 390 px the drawer starts closed", got=d)
        # focus survives a resize round trip, whether it sat on an item that stays visible or on the close button that does not
        for where in ("aside.sidebar .nav", "#drawer-close"):
            page.click(MENU_BTN)
            page.wait_for_timeout(350)
            page.evaluate("(sel) => { const e = document.querySelector(sel); if (e) e.focus(); }", where)
            for width in (1000, 390):
                page.set_viewport_size({"width": width, "height": 844 if width < 600 else 800})
                page.wait_for_timeout(350)
                d = page.evaluate(JS_DRAWER_STATE)
                if d["active"] == "body":
                    fail(f"focus from {where} is not lost to the page body after resizing to {width} px", got=d)
            if page.evaluate(JS_DRAWER_STATE)["expanded"] != "false":
                fail("the drawer is closed after the round trip", got=page.evaluate(JS_DRAWER_STATE))
        # Start live clipping by keyboard: the button disables itself, and focus must land on the live card instead of falling to the page body
        LIVE_MOCK.attach(ctx)
        LIVE_MOCK.use(LIVE_CARD_STATES["recording"][1], series=True, active=False)
        page.reload()
        settle(page)
        page.evaluate(JS_LIB)
        page.fill("#live-url", "https://www.youtube.com/watch?v=Dxi1CRQMQZo")
        page.focus("#live-start")
        page.keyboard.press("Enter")
        located(page, "wait_for_selector", '#live-card:not([data-phase="idle"])', state="attached")
        page.wait_for_timeout(300)
        active = page.evaluate("document.activeElement && document.activeElement.id")
        if active != "live-card":
            fail("after Enter on Start live clipping focus moves to the live card", active=active)
        LIVE_MOCK.off()
        # Make clips by keyboard: the button is disabled while the batch runs, and focus must land on the results instead of the page body
        page.route(re.compile(r"/make$"), lambda r: r.fulfill(json={"job": MAKE_JOB}) if r.request.method == "POST" else r.fallback())
        page.route(re.compile(rf"/make/{MAKE_JOB}$"), lambda r: r.fulfill(json=walker_make_done()))
        page.reload()
        settle(page)
        page.evaluate(JS_LIB)
        page.click(f'{INPUT_SEG} [data-mode="video"]')
        page.fill("#url", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
        page.focus("#make")
        page.keyboard.press("Enter")
        located(page, "wait_for_selector", "#make-overview .result-marker", timeout=8000)
        active = page.evaluate("document.activeElement && document.activeElement.id")
        if active != "make-results":
            fail("after Enter on Make clips focus moves to the results", active=active)
        ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- touch targets: every control of every walked state is at least 44 px at 390 px ---------------------------------------------------
JS_TOUCH = r"""() => {
  const { shown, hint, root } = window.__e2e;
  const SEL = 'button, a[href], input, select, summary, [role=button], .seg button';
  const TEXTY = new Set(['text', 'url', 'search', 'email', 'number', 'password', 'tel', '']);
  const out = [];
  for (const e of root().querySelectorAll(SEL)) {
    if (!shown(e) || e.type === 'hidden' || e.closest('.sr-only')) continue;
    // a link inside running text: the words around it in its parent are longer than a few characters
    if (e.matches('a') && getComputedStyle(e).display === 'inline') {
      const around = [...(e.parentElement || document.body).childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue).join('').replace(/\s+/g, ' ').trim();
      if (around.length >= 12) continue;
    }
    if (e.closest('.clip-card h3, .clip-title')) continue;                       // clip titles wrap and clamp
    const box = (e.type === 'checkbox' || e.type === 'radio') && e.closest('label') ? e.closest('label') : e;   // the label is the target of a tick box
    const full = box.getBoundingClientRect();
    // only the part on screen counts: a control pushed half off the edge is a small target
    // (a control inside a strip that scrolls sideways is reached by scrolling, so its whole width counts)
    let scrolls = false;
    for (let a = box.parentElement; a && a !== document.body; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if ((o === 'auto' || o === 'scroll') && a.scrollWidth > a.clientWidth) { scrolls = true; break; } }
    const left = scrolls ? full.left : Math.max(full.left, 0), right = scrolls ? full.right : Math.min(full.right, innerWidth);
    const r = { width: right - left, height: full.height };
    if (!full.width || !full.height || r.width <= 0) continue;
    const parentW = (e.parentElement || document.body).clientWidth;
    const textual = e.matches('select') || (e.matches('input') && TEXTY.has(e.type));
    const wide = r.width >= 43.5 || textual || r.width >= 0.9 * parentW;
    if (r.height < 43.5 || !wide) out.push({ el: hint(e), text: (e.getAttribute('aria-label') || e.value || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 30), w: Math.round(r.width), h: Math.round(r.height) });
  }
  return out;
}"""


def check_touch_targets(args):
    def one(page, state, theme, width):
        return tag(state, theme, width, small=page.evaluate(JS_TOUCH))

    res = run(args, one, args.themes or ALL_THEMES, widths=(390,))
    bad = [r for r in res if r["small"]]
    if args.save:
        with open(args.save, "w") as f:
            json.dump(bad, f, ensure_ascii=False, indent=1)
    summary = {}
    for r in bad:
        for x in r["small"]:
            summary[x["el"]] = summary.get(x["el"], 0) + 1
    return not bad, {"checked": len(res), "states_with_small": len(bad), "small_targets": sum(len(r["small"]) for r in bad),
                     "by_element": dict(sorted(summary.items(), key=lambda kv: -kv[1])), "under_44": bad[:12]}


# --- labels wrap at 390 px: nothing is cut with an ellipsis; a clip title alone is clamped to two lines ------------------------------------
JS_ELLIPSIS = r"""() => {
  const { shown, hint, root } = window.__e2e, out = [];
  for (const e of root().querySelectorAll('*')) {
    if (!shown(e) || !e.childNodes.length) continue;
    const cs = getComputedStyle(e), clamp = cs.webkitLineClamp !== 'none' && !e.matches('.clip-card h3, .clip-title');
    const spill = e.matches('button, summary, label, .pill, .tab') && !e.matches('.ed-clip') && e.scrollWidth > e.clientWidth + 1;   // a word wider than its control; a clip row holds a clip title
    if ((cs.textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth) || clamp || spill) out.push({ el: hint(e), text: (e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40), clamp, spill });
  }
  return out;
}"""


def check_labels_wrap(args):
    res = run(args, lambda pg, s, t, w: tag(s, t, w, cut=pg.evaluate(JS_ELLIPSIS)), args.themes or ALL_THEMES, widths=(390,))
    bad = [r for r in res if r["cut"]]
    return not bad, {"checked": len(res), "states_with_cut_labels": len(bad), "cut": bad[:12]}


# --- Create clips at 390 px reads in the order a person works: input mode, state and action, preview, settings ---------------------------------
def rail_pixel(page, color):
    """Fill the page's own preview canvas with `color`, give the rail two frames to mirror it, and read the rail canvas at (10, 10)."""
    return page.evaluate("""async (color) => { pc.canvas.getContext('2d').fillStyle = color; pc.canvas.getContext('2d').fillRect(0, 0, pc.canvas.width, pc.canvas.height);
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      return [...document.getElementById('rb-canvas').getContext('2d').getImageData(10, 10, 1, 1).data]; }""", color)


def check_create_order(args):
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            ctx, page = editor_page(browser, args, width=390, theme=theme)
            page.wait_for_selector("#right-bar .rb-stage", state="attached")
            for mode, action in (("live", "#live-panel"), ("video", "#video-input")):
                page.click(f'{INPUT_SEG} [data-mode="{mode}"]')
                page.wait_for_timeout(250)
                tops = page.evaluate("""([a]) => { const t = s => document.querySelector(s).getBoundingClientRect().top + scrollY;
                  return { mode: t('#input-seg'), action: t(a), preview: t('#right-bar .rb-stage'), settings: t('#adv') }; }""", [action])
                if not tops["mode"] < tops["action"] < tops["preview"] < tops["settings"]:
                    failures.append({"theme": theme, "step": f"{mode}: input mode, then state and action, then preview, then settings", "tops": tops})
                if mode == "video":  # the link field is one line high where the row is a column (it was 360 px tall)
                    for width in (390, 760):
                        page.set_viewport_size({"width": width, "height": 844})
                        page.wait_for_timeout(250)
                        height = page.evaluate("document.getElementById('url').getBoundingClientRect().height")
                        if not 30 < height <= 100:
                            failures.append({"theme": theme, "step": f"the link field at {width} px is one line high", "height": height})
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(250)
            rail = page.evaluate("""() => { const r = document.querySelector('#right-bar'), m = document.querySelector('main').getBoundingClientRect(), b = r.getBoundingClientRect(),
              t = document.querySelector('#rb-toggle'); return { position: getComputedStyle(r).position, wide: b.width >= m.width - 60, inside: b.left >= 0 && b.right <= innerWidth,
              toggleShown: !!t && t.checkVisibility({ checkVisibilityCSS: true }) }; }""")
            if rail["position"] != "static" or not rail["wide"] or not rail["inside"] or rail["toggleShown"]:
                failures.append({"theme": theme, "step": "the preview is a static, full-width block with no off-canvas toggle", "got": rail})
            drawn = rail_pixel(page, "#ff0000")
            if drawn != [255, 0, 0, 255]:
                failures.append({"theme": theme, "step": "the in-flow preview draws the page's preview canvas", "pixel": drawn})
            page.click(ADV_TOGGLE)
            page.wait_for_timeout(250)
            cols = []
            for tab in (0, 2):  # Options (open with the section) holds the layout picker, Captions the style picker; clicking an open tab closes it
                if tab:
                    page.locator(ADV_TAB_SELECTOR).nth(tab).click()
                    page.wait_for_timeout(300)
                cols += page.evaluate("""() => [...document.querySelectorAll('#layouts, .caption-styles')].filter(e => e.checkVisibility()).map(e => getComputedStyle(e).gridTemplateColumns.split(' ').length)""")
            if len(cols) != 2 or any(c != 1 for c in cols):
                failures.append({"theme": theme, "step": "pickers are one column", "columns": cols})
            if theme == (args.themes or ALL_THEMES)[0]:
                # wide again: the same node is back where it started, fixed to the side, and the page is not padded for the missing toggle twice
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_timeout(350)
                back = page.evaluate("""() => { const r = document.querySelector('#right-bar'); return { parent: r.parentElement.tagName, position: getComputedStyle(r).position,
                  count: document.querySelectorAll('#right-bar').length, toggle: document.querySelector('#rb-toggle').checkVisibility({ checkVisibilityCSS: true }) }; }""")
                if back != {"parent": "BODY", "position": "fixed", "count": 1, "toggle": True}:
                    failures.append({"theme": theme, "step": "at 1440 px the one preview rail is back on the body with its toggle", "got": back})
                # closed on the side rail it keeps its last picture instead of painting every frame; opened, it draws again
                kept = rail_pixel(page, "#00ff00")
                if kept != [255, 0, 0, 255]:
                    failures.append({"theme": theme, "step": "a closed side rail does not paint", "pixel": kept})
                page.click("#rb-toggle")
                shown = rail_pixel(page, "#00ff00")
                if shown != [0, 255, 0, 255]:
                    failures.append({"theme": theme, "step": "an open side rail draws the page's preview canvas", "pixel": shown})
                page.set_viewport_size({"width": 390, "height": 844})  # open at 1440, narrow again: the in-flow block draws
                page.wait_for_timeout(350)
                again = rail_pixel(page, "#0000ff")
                if again != [0, 0, 255, 255]:
                    failures.append({"theme": theme, "step": "going from an open side rail to 390 px still draws", "pixel": again})
                # a closed rail at 1000 px: narrow had painted blue, so a green page canvas must not reach it
                page.set_viewport_size({"width": 1000, "height": 900})
                page.wait_for_timeout(350)
                if page.evaluate("document.body.classList.contains('rb-open')"):
                    page.click("#rb-toggle")
                left = rail_pixel(page, "#00ff00")
                if left != [0, 0, 255, 255]:
                    failures.append({"theme": theme, "step": "going from 390 px to 1000 px with the rail closed stops painting", "pixel": left})
            ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- a job that keeps running must not move the page or close what the person opened ---------------------------------------------------------
def check_activity_stable(args):
    """Page at the bottom, an error's Details open in Activity and in the processing queue, a running job advancing: after several refreshes the
    page has not moved and both Details are still open."""
    failures, info = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            ctx, page = editor_page(browser, args, theme=theme)
            step = {"n": 0}
            job = lambda id, status, url, **extra: {"id": id, "kind": "make", "status": status, "payload": {"url": url}, "not_before": 0, "updated": time.time(),
                                                    "child": extra.pop("child", None), "result": extra}

            def queue(route):
                step["n"] += 1  # the server rewrites `updated` of a running job on every poll
                route.fulfill(json={"paused": False, "jobs": [
                    job("q2", "error", "https://www.youtube.com/watch?v=BBBBBBBBBBB", stage="Rendering clips", error="ERROR: [youtube] BBBBBBBBBBB: Video unavailable"),
                    job("q3", "running", "https://www.youtube.com/watch?v=CCCCCCCCCCC", stage="Rendering clips", child="c" * 32),
                    job("q4", "queued", "https://www.youtube.com/watch?v=DDDDDDDDDDD", stage=f"Position {step['n']}")]})  # its own text changes on every poll

            progress = {"n": 0}

            def make(route):
                progress["n"] += 1
                route.fulfill(json={"progress": min(0.05 * progress["n"], 0.95), "phase": "render", "title": ""})

            page.route(re.compile(r"/runtime$"), lambda r: r.fulfill(json={"active": []}))
            page.route(re.compile(r"/queue$"), lambda r: queue(r) if r.request.method == "GET" else r.fallback())
            page.route(re.compile(r"/make/c{32}$"), make)
            page.click(f'{INPUT_SEG} [data-mode="video"]')
            advanced_tab(page, "tools")
            page.evaluate("document.getElementById('queue-panel').open = true")
            located(page, "wait_for_selector", "#activity-list .arow.bad .error-box", state="attached")
            located(page, "wait_for_selector", "#queue-list .queue-item .error-box", state="attached")
            page.evaluate("""() => { for (const d of document.querySelectorAll('#activity-list .error-box details, #queue-list .error-box details')) d.open = true;
              scrollTo(0, document.documentElement.scrollHeight); }""")
            page.wait_for_timeout(300)
            before = page.evaluate("scrollY")
            seen = set()
            deadline = time.time() + 30
            while len(seen) < 4 and time.time() < deadline:  # four distinct percentages: three refreshes of the running row
                seen.add(page.evaluate("(document.querySelector('#activity-list .arow.run small') || {}).textContent || ''"))
                page.wait_for_timeout(400)
            after = page.evaluate("""() => ({ y: scrollY, activity: [...document.querySelectorAll('#activity-list .error-box details')].map(d => d.open),
              queue: [...document.querySelectorAll('#queue-list .error-box details')].map(d => d.open), max: document.documentElement.scrollHeight - innerHeight })""")
            info[theme] = {"scroll_before": before, "scroll_after": after["y"], "page_scrolls": after["max"] > 200, "percentages_seen": len(seen), "queue_polls": step["n"]}
            # keyboard focus survives the polls: on a row that did not change, and on one whose own text changes every poll
            def held(selector):
                page.focus(selector)
                p0, q0 = progress["n"], step["n"]
                deadline = time.time() + 15
                while (progress["n"] < p0 + 1 or step["n"] < q0 + 2) and time.time() < deadline:
                    page.wait_for_timeout(200)
                page.wait_for_timeout(400)  # let the poll's update land
                return page.evaluate("(sel) => document.activeElement.matches(sel)", selector)
            for name, selector in (("Retry in Activity", '#activity-list .arow.bad button[data-act="retry"]'), ("Details in Activity", "#activity-list .error-box summary"),
                                   ("Details in the queue", "#queue-list .queue-item .error-box summary"), ("Copy text in the queue", "#queue-list .queue-item .error-box .error-copy"),
                                   ("Cancel on a queue row whose text changes", "#queue-list .queue-item:last-child > button")):
                if not held(selector):
                    failures.append({"theme": theme, "step": "keyboard focus stays put across refreshes", "on": name})
            if after["max"] <= 200:
                failures.append({"theme": theme, "step": "the page is tall enough to scroll", "max_scroll": after["max"]})
            if len(seen) < 4:
                failures.append({"theme": theme, "step": "the running job advanced through several refreshes", "seen": sorted(seen)})
            if abs(after["y"] - before) > 1:
                failures.append({"theme": theme, "step": "the page stays where it was", "before": before, "after": after["y"]})
            if after["activity"] != [True] or after["queue"] != [True]:
                failures.append({"theme": theme, "step": "Details stays open in Activity and in the queue", "open": {"activity": after["activity"], "queue": after["queue"]}})
            ctx.close()
        browser.close()
    return not failures, {"info": info, "failures": failures}


# --- the first thing a person sees is Spanish and does not move -----------------------------------------------------------------------------
JS_LOAD_PROBE = r"""
localStorage.setItem('nc_auto_update', '0');
window.__cls = 0;
new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({ type: 'layout-shift', buffered: true });
window.__first = null;  // the first frame that paints any text, and the text in it
(function tick() { const b = document.body; if (b && !window.__first) { const t = b.innerText.trim(); if (t) window.__first = { at: Math.round(performance.now()), text: t }; } if (!window.__first) requestAnimationFrame(tick); })();
"""
# English copy of the page's static markup: none of it may be on screen in the first painted frame
STATIC_ENGLISH = ("Create clips", "Turn a stream or a video", "Recorded video", "Video link", "Skip to content", "My clips", "Report a problem", "Processing queue",
                  "Live Preview", "Make clips", "Checking…")


def check_load(args):
    """At 1440, 1024 and 768 the page loads without shifting (layout shift under 0.1) and its first painted frame holds Spanish and none of the
    page's static English; when one of its scripts never arrives, the page still opens by itself."""
    failures, info = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)

        def load(width, theme, abort=None):
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
            ctx.add_init_script(JS_LOAD_PROBE)
            ctx.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=feed_payload()))  # the real route refreshes from YouTube
            if abort:
                ctx.route(re.compile(abort), lambda r: r.abort())
            page = ctx.new_page()
            watch(page)
            t0 = time.time()
            page.goto(f"{args.base}/?theme={theme}")
            page.wait_for_function("window.__first !== null", timeout=8000)
            seen = time.time() - t0
            page.wait_for_timeout(2500)  # what moves late still counts
            out = page.evaluate("({ cls: window.__cls, first: window.__first })")
            ctx.close()
            return out, seen

        for theme in args.themes or ALL_THEMES:
            for width in (1440, 1024, 768):
                out, _ = load(width, theme)
                english = [w for w in STATIC_ENGLISH if w in out["first"]["text"]]
                info[f"{theme}-{width}"] = {"cls": round(out["cls"], 4), "first_paint_ms": out["first"]["at"], "english_at_first_paint": english}
                if out["cls"] > 0.1:
                    failures.append({"theme": theme, "width": width, "step": "layout shift stays under 0.1", "cls": round(out["cls"], 3)})
                if english:
                    failures.append({"theme": theme, "width": width, "step": "no static English in the first painted frame", "found": english})
                if "Crear clips" not in out["first"]["text"]:
                    failures.append({"theme": theme, "width": width, "step": "the first painted frame is in Spanish", "text": out["first"]["text"][:120]})
        for script in ("right-bar.js", "i18n.js"):  # a script that never arrives must not leave the page blank
            out, seen = load(1440, "dark", abort=rf"/assets/{script}")
            info[f"without-{script}"] = {"visible_after_s": round(seen, 2)}
            if seen > 4.5:
                failures.append({"step": f"the page opens by itself without {script}", "visible_after_s": round(seen, 2)})
        browser.close()
    return not failures, {"info": info, "failures": failures}


# --- the right bar: what it says about a live session, which views carry it, and the one Make clips button ---------------------------------------
def check_rail(args):
    failures = []
    visible_make = """() => [...document.querySelectorAll('button')].filter(b => __e2e.shown(b) && /^(⚡ )?Make clips$/.test(__e2e.collapse(I18n.original(b)))).map(b => b.id)"""
    rail = """() => { const r = document.getElementById('right-bar'), n = document.getElementById('rb-empty');
      return { shown: __e2e.shown(r), toggle: __e2e.shown(document.getElementById('rb-toggle')),
               note: __e2e.shown(n) ? [...n.querySelectorAll('[data-rb-mode]')].filter(__e2e.shown).map(e => __e2e.collapse(e.textContent)).join(' ') : '',
               padding: parseFloat(getComputedStyle(document.body).paddingRight), activity: __e2e.collapse(document.getElementById('rb-live').textContent) }; }"""
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            for width in (1440, 390):
                ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
                ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
                LIVE_MOCK.attach(ctx)
                ctx.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=feed_payload()))
                page = ctx.new_page()
                watch(page)
                page.set_default_timeout(8000)
                tag_ = f"{theme} {width}"
                LIVE_MOCK.off()
                page.goto(f"{args.base}/?theme={theme}")
                settle(page)
                page.evaluate(JS_LIB)
                page.click(f'{INPUT_SEG} [data-mode="live"]')
                page.wait_for_timeout(900)  # the rail follows the mode on its own clock
                got = page.evaluate(rail)
                if width == 1440 and "Vista previa" in got["note"]:
                    failures.append({"at": tag_, "step": "in live mode the rail does not point to a Get preview button", "note": got["note"]})
                if width == 1440 and not got["note"]:
                    failures.append({"at": tag_, "step": "in live mode the rail says what its preview is for", "note": got["note"]})
                if page.evaluate(visible_make):
                    failures.append({"at": tag_, "step": "no Make clips button in live mode", "found": page.evaluate(visible_make)})
                page.click(f'{INPUT_SEG} [data-mode="video"]')
                page.wait_for_timeout(900)
                got = page.evaluate(rail)
                if width == 1440 and "Vista previa" not in got["note"]:
                    failures.append({"at": tag_, "step": "in video mode the rail points to Get preview", "note": got["note"]})
                found = page.evaluate(visible_make)
                if found != ["make"]:
                    failures.append({"at": tag_, "step": "exactly one Make clips button in video mode", "found": found})
                # the rail belongs to Create clips: no other view carries it, and none keeps its padding or its edge tab
                if width == 1440:
                    for view in ("library", "youtube", "creators"):
                        side_click(page, f'[data-view="{view}"]')
                        page.wait_for_timeout(300)
                        got = page.evaluate(rail)
                        if got["shown"] or got["toggle"] or got["padding"] > 28:
                            failures.append({"at": tag_, "step": f"no right bar on {view}", "got": {k: got[k] for k in ("shown", "toggle", "padding")}})
                    side_click(page, CLIP_EDITOR_NAV)
                    page.wait_for_timeout(300)
                    if page.evaluate(rail)["shown"]:
                        failures.append({"at": tag_, "step": "no right bar in the clip editor"})
                    side_click(page, '[data-view="editor"]')
                    page.wait_for_timeout(300)
                    if not page.evaluate(rail)["shown"]:
                        failures.append({"at": tag_, "step": "the right bar is back on Create clips"})
                # a live session shows in the rail's activity, and its row opens the live card
                open_live_state(page, "recording")
                page.click(f'{INPUT_SEG} [data-mode="live"]')
                wait_until(page, "document.getElementById('rb-live').textContent.includes('Grabando')", timeout=6000)
                act = page.evaluate(rail)["activity"]
                if "Grabando" not in act or "En vivo" not in act or "no se está haciendo nada" in act:
                    failures.append({"at": tag_, "step": "a live session is listed in the rail activity", "activity": act})
                if width == 1440 and wait_until(page, "!!document.getElementById('rb-live').querySelector('.rb-session')"):
                    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                    page.focus("#rb-live .rb-session")
                    page.wait_for_timeout(4500)  # two refreshes of the rail
                    if not page.evaluate("document.activeElement.matches('#rb-live .rb-session')"):
                        failures.append({"at": tag_, "step": "the live row keeps keyboard focus across refreshes", "active": page.evaluate("document.activeElement.tagName + '.' + document.activeElement.className")})
                    page.click("#rb-live .rb-session")
                    top = page.evaluate("document.getElementById('live-card').getBoundingClientRect().top")
                    if not -1 <= top <= 900 or page.evaluate("document.activeElement.id") != "live-card":
                        failures.append({"at": tag_, "step": "the rail's live row takes the person to the live card", "card_top": top, "focus": page.evaluate("document.activeElement.id")})
                LIVE_MOCK.off()
                ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- En vivo: what the form says, what the summary says, and where the card of a running session sits ---------------------------------------------
def check_live_form(args):
    failures = []
    phone_on = {"enabled": True, "port": 8770, "urls": ["http://192.168.1.20:8770/m"], "pin": "123456"}
    top = "(s) => document.querySelector(s).getBoundingClientRect().top"
    summary = "() => __e2e.collapse(document.getElementById('composer-summary').innerText)"
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            for width in (1440, 390):
                for phone in ("off", "on"):
                    ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
                    ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
                    LIVE_MOCK.attach(ctx)
                    ctx.route(re.compile(r"/youtube-feed$"), lambda r: r.fulfill(json=feed_payload()))
                    ctx.route(re.compile(r"/phone/status$"), (lambda body: lambda r: r.fulfill(json=body))(phone_on if phone == "on" else {"enabled": False, "port": 8770, "urls": [], "pin": None}))
                    page = ctx.new_page()
                    watch(page)
                    page.set_default_timeout(8000)
                    at = f"{theme} {width} phone {phone}"
                    LIVE_MOCK.off()
                    page.goto(f"{args.base}/?theme={theme}")
                    settle(page)
                    page.evaluate(JS_LIB)
                    page.click(f'{INPUT_SEG} [data-mode="live"]')
                    page.wait_for_timeout(400)
                    # one sentence under the field; the rest sits behind "Cómo funciona"
                    note = page.evaluate(r"""() => { const n = document.querySelector('#live-panel > .import-note'), d = document.getElementById('live-how');
                      return { note: __e2e.collapse(n.textContent), sentences: (n.textContent.match(/[.!?](\s|$)/g) || []).length, open: d.open, summary: __e2e.collapse(d.querySelector('summary').textContent),
                               bodyShown: __e2e.shown(d.querySelector('p')), phone: __e2e.collapse(document.getElementById('phone-box').innerText), phoneHeight: document.getElementById('phone-box').getBoundingClientRect().height }; }""")
                    if note["sentences"] != 1 or note["open"] or note["bodyShown"] or note["summary"] != "Cómo funciona":
                        failures.append({"at": at, "step": "one sentence under the field and the rest behind Cómo funciona", "got": note})
                    want = "Acceso desde el teléfono: apagado" if phone == "off" else "Acceso desde el teléfono: encendido"
                    if want not in note["phone"] or (phone == "off" and len(note["phone"]) > 60) or (phone == "on" and not ("123456" in note["phone"] and "192.168.1.20" in note["phone"])):
                        failures.append({"at": at, "step": "phone access is a status row", "got": note["phone"]})
                    if "Windows" in note["phone"] or note["phoneHeight"] > (60 if width > 600 else 140):
                        failures.append({"at": at, "step": "the phone row is one short line, the how-to is behind Cómo funciona", "height": note["phoneHeight"]})
                    page.evaluate("document.getElementById('live-how').open = true")
                    how = page.evaluate("__e2e.collapse(document.getElementById('phone-how').innerText)")
                    if ("Windows" in how) != (phone == "off") or "PIN" in how and phone == "off":
                        failures.append({"at": at, "step": "the phone how-to is under Cómo funciona", "got": how})
                    if phone == "off":
                        if width == 1440:
                            # the summary follows the source on screen: live options in live mode, the video ones in video mode
                            got = page.evaluate(summary)
                            if not got.startswith("clips de 20 s · solo momentos detectados · subtítulos") or "4 clips" in got or "30–60" in got:
                                failures.append({"at": at, "step": "the live summary reads the live options", "got": got})
                            page.select_option("#lv-len", "10")
                            page.select_option("#lv-every", "5")
                            page.wait_for_timeout(300)
                            got = page.evaluate(summary)
                            if not got.startswith("clips de 10 s · y también cada 5 min"):
                                failures.append({"at": at, "step": "the live summary follows the live selects", "got": got})
                            page.click(f'{INPUT_SEG} [data-mode="video"]')
                            page.wait_for_timeout(300)
                            got = page.evaluate(summary)
                            if not got.startswith("4 clips · 30–60 s"):
                                failures.append({"at": at, "step": "the video summary reads the video options", "got": got})
                            side_click(page, "#side-live")  # the sidebar is another way into the live source
                            page.wait_for_timeout(300)
                            got = page.evaluate(summary)
                            if not got.startswith("clips de 10 s") or "4 clips" in got:
                                failures.append({"at": at, "step": "the live summary reads the live options after the sidebar Live item", "got": got})
                            page.click(f'{INPUT_SEG} [data-mode="live"]')
                        # a running session: the card is above the start form on a phone, and back below it when the session is over
                        for name, card_first in (("recording", width < 600), ("warmup", width < 600), ("stopped", False)):
                            open_live_state(page, name)
                            page.click(f'{INPUT_SEG} [data-mode="live"]')
                            page.evaluate("window.scrollTo(0, 0)")
                            page.wait_for_timeout(200)
                            card, url, now = page.evaluate(top, "#live-card"), page.evaluate(top, "#live-url"), page.evaluate("document.getElementById('live-now').getBoundingClientRect().bottom")
                            if card_first and not card < url:
                                failures.append({"at": at, "step": f"{name}: the live card is above the start form", "card_top": card, "form_top": url})
                            if not card_first and not url < card:
                                failures.append({"at": at, "step": f"{name}: the start form is above the live card", "card_top": card, "form_top": url})
                            if card_first and name == "recording" and now > 844:
                                failures.append({"at": at, "step": "Clip now is in the first screen while recording", "bottom": now})
                        LIVE_MOCK.off()
                    ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- the link field: its problem is said under it, only a link lights the primary, and Tab follows what is on screen -----------------------------------
def check_link_field(args):
    failures = []
    field = """() => { const u = document.getElementById('url'), m = document.getElementById('url-msg'), ub = u.getBoundingClientRect(), mb = m.getBoundingClientRect(), make = document.getElementById('make');
      return { shown: __e2e.shown(m), text: __e2e.collapse(m.textContent), gap: mb.top - ub.bottom, dx: Math.abs(mb.left - ub.left), invalid: u.getAttribute('aria-invalid'),
               describedby: u.getAttribute('aria-describedby'), primary: make.classList.contains('primary'),
               note: __e2e.collapse(document.getElementById('composer-note').textContent) }; }"""
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            for width in (1440, 390):
                ctx, page = editor_page(browser, args, width=width, theme=theme)
                at = f"{theme} {width}"
                page.click(f'{INPUT_SEG} [data-mode="video"]')
                page.wait_for_timeout(300)
                page.click("#make")
                got = page.evaluate(field)
                if not got["shown"] or got["text"] != "Primero pega un enlace de video o sube un archivo.":
                    failures.append({"at": at, "step": "an empty link says so under the field", "got": got})
                if not -2 <= got["gap"] < 24 or got["dx"] > 2:
                    failures.append({"at": at, "step": "the message sits directly under the field", "gap": got["gap"], "dx": got["dx"]})
                if got["invalid"] != "true" or got["describedby"] != "url-msg":
                    failures.append({"at": at, "step": "the field is marked invalid and described by the message", "invalid": got["invalid"], "describedby": got["describedby"]})
                if "Primero pega" in got["note"]:
                    failures.append({"at": at, "step": "the message is not repeated under the header", "note": got["note"]})
                if page.evaluate("document.activeElement.id") != "url":
                    failures.append({"at": at, "step": "focus goes to the field"})
                page.fill("#url", "hola esto no es un enlace")
                got = page.evaluate(field)
                if got["primary"]:
                    failures.append({"at": at, "step": "text that is not a link does not light the primary"})
                page.click("#make")
                got = page.evaluate(field)
                if not got["shown"] or got["text"] != "Pega la URL completa de un video de YouTube, Twitch o Kick." or got["invalid"] != "true":
                    failures.append({"at": at, "step": "text that is not a link is refused under the field", "got": got})
                page.fill("#url", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
                got = page.evaluate(field)
                if got["shown"] or got["invalid"] is not None or got["describedby"] is not None or not got["primary"]:
                    failures.append({"at": at, "step": "a link clears the message and lights the primary", "got": got})
                # Tab from the field reaches what sits next to it on screen: Make clips, then the quality, then Get preview
                page.focus("#url")
                order = []
                for _ in range(3):
                    page.keyboard.press("Tab")
                    order.append(page.evaluate("document.activeElement.id"))
                if order != ["make", "srcq", "link"]:
                    failures.append({"at": at, "step": "Tab follows the row on screen", "order": order})
                ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- the clip editor: no source, no clips, and caption samples that fit their tiles --------------------------------------------------------------------
def check_clip_editor(args):
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            for width in (1440, 390):
                at = f"{theme} {width}"
                ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844})
                ctx.add_init_script("localStorage.setItem('nc_auto_update','0');")
                walker_data(ctx)
                page = ctx.new_page()
                watch(page)
                page.set_default_timeout(8000)
                page.goto(f"{args.base}/?theme={theme}")
                settle(page)
                page.evaluate(JS_LIB)
                side_click(page, CLIP_EDITOR_NAV)
                located(page, "wait_for_selector", ".ed-clip", state="visible")
                page.locator(".ed-clip").first.click()
                located(page, "wait_for_function", "document.querySelectorAll('.ed-swatch').length > 0")
                # the caption samples fit inside their tiles (a sample is a picture of burned-in text, so it is measured against its tile, not read)
                page.locator('.ed-tabs [data-tab="captions"]').click()
                page.wait_for_timeout(300)
                over = page.evaluate("""() => [...document.querySelectorAll('.ed-style')].map(t => { const a = t.getBoundingClientRect(), d = t.querySelector('.demo').getBoundingClientRect();
                  return { style: t.dataset.style, tile: Math.round(a.width), demo: Math.round(d.width), outside: Math.round(Math.max(a.left - d.left, d.right - a.right, 0)) }; }).filter(x => x.outside > 0 || x.demo > x.tile)""")
                one = page.evaluate("document.querySelector('.ed-style[data-style=oneword] .demo').textContent.trim()")
                if over or one != "HISTORIA":
                    failures.append({"at": at, "step": "caption samples fit their tiles and one word shows one word", "overflowing": over, "oneword": one})
                # the source video is gone
                page.route(re.compile(r"/clips/[0-9a-f]{32}/edit$"), lambda r: r.fulfill(status=409, json={"detail": SOURCE_GONE}))
                warned = page.locator(".ed-clip").nth(1).get_attribute("data-clip")
                page.locator(".ed-clip").nth(1).click()
                located(page, "wait_for_selector", "#ed-missing:not([hidden])", state="visible")
                # the previous clip is still loaded behind the warning: the keys must not edit or play it, and the list shows the clip the warning is about
                desk = "() => ({ clock: document.getElementById('ed-clock').textContent, pieces: document.querySelectorAll('.ed-piece').length, play: document.getElementById('ed-play').textContent })"
                page.on("dialog", lambda d: d.accept())  # a split the keys wrongly made would ask before leaving: the failure is reported, not a hang
                page.evaluate("document.activeElement.blur()")  # on a list button, Space is that button's own click
                keys_before = page.evaluate(desk)
                for _ in range(12):
                    page.keyboard.press("ArrowRight")
                page.keyboard.press("s")
                page.keyboard.press("Space")
                if page.evaluate(desk) != keys_before:
                    failures.append({"at": at, "step": "the shortcuts do nothing while the source-gone warning is up", "before": keys_before, "after": page.evaluate(desk)})
                lit = page.evaluate("[...document.querySelectorAll('.ed-clip.on')].map(b => b.dataset.clip)")
                if lit != [warned]:
                    failures.append({"at": at, "step": "the list lights the clip the warning is about", "lit": lit, "warned": warned})
                # the list is rebuilt while the warning is up (sorting does it): the rebuilt buttons still light the warned clip, not the one loaded behind it
                for _ in range(2):  # the second click puts the order back for the steps below
                    page.evaluate("document.querySelector('.ed-clip').dataset.stale = '1'")
                    page.locator("#ed-sort").click()
                    located(page, "wait_for_function", "!document.querySelector('.ed-clip[data-stale]')")
                    lit = page.evaluate("[...document.querySelectorAll('.ed-clip.on')].map(b => b.dataset.clip)")
                    if lit != [warned]:
                        failures.append({"at": at, "step": "a rebuilt list keeps the warned clip lit", "lit": lit, "warned": warned})
                got = page.evaluate("""() => ({ text: __e2e.collapse(document.getElementById('ed-missing').innerText),
                  inert: ['#ed-split', '#ed-play', '#ed-in', '#ed-out', '[data-pa=drop]', '[data-pa=dup]', '#ed-export'].map(s => [s, !!document.querySelector(s).closest('[inert]')]).filter(x => !x[1]).map(x => x[0]),
                  go: __e2e.collapse(document.getElementById('ed-missing-go').textContent), restore: /Restaur/.test(document.getElementById('clip-editor-view').innerText) })""")
                if "ya no está en esta computadora" not in got["text"] or "Mis clips" not in got["text"] or got["restore"] or got["go"] != "Abrir Mis clips":
                    failures.append({"at": at, "step": "the note says what the person can do and offers no restore", "got": got})
                if got["inert"]:
                    failures.append({"at": at, "step": "the edit tools are inert while there is no source video", "live": got["inert"]})
                page.click("#ed-missing-go")
                if not page.evaluate("document.getElementById('library-view').checkVisibility()"):
                    failures.append({"at": at, "step": "the note's action opens My clips"})
                page.unroute_all()
                # a clip that has its source again unlocks the tools
                side_click(page, CLIP_EDITOR_NAV)
                located(page, "wait_for_selector", ".ed-clip", state="visible")
                page.locator(".ed-clip").first.click()
                located(page, "wait_for_function", "document.getElementById('ed-missing').hidden && !document.querySelector('#ed-split').closest('[inert]') && document.querySelectorAll('.ed-swatch').length > 0")
                page.wait_for_timeout(600)  # the list the open clip refreshes must be answered before the library is emptied
                # no clips at all: an empty state with Create clips, not the editor
                page.route(re.compile(r"/library$"), lambda r: r.fulfill(json=[]))
                page.locator("#ed-sort").click()
                located(page, "wait_for_selector", "#ed-empty:not([hidden])", state="visible")
                got = page.evaluate("""() => ({ shown: ['.ed-tl', '.ed-center', '.ed-side', '.ed-words', '.ed-list'].filter(s => __e2e.shown(document.querySelector(s))),
                  action: __e2e.collapse(document.querySelector('#ed-empty button').textContent), primary: document.querySelector('#ed-empty button').classList.contains('btn-primary'),
                  text: __e2e.collapse(document.getElementById('ed-empty').querySelector('p').textContent), warning: __e2e.shown(document.getElementById('ed-missing')) })""")
                if got["shown"] or got["warning"] or got["action"] != "Crear clips" or not got["primary"] or "Todavía no hay nada que editar" not in got["text"]:
                    failures.append({"at": at, "step": "no clips: an empty state with a Create clips action", "got": got})
                page.click("#ed-empty-go")
                if not page.evaluate("document.getElementById('editor-view').checkVisibility()"):
                    failures.append({"at": at, "step": "the empty state's action opens Create clips"})
                ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- Activity on a phone: rows stack, and a known cause is said in Spanish -------------------------------------------------------------------------
def check_activity_layout(args):
    failures = []
    host = "https://www.este-es-un-nombre-de-dominio-extremadamente-largo-sin-espacios.example.com"
    jobs = [{"id": "q2", "kind": "make", "status": "error", "payload": {"url": "https://www.youtube.com/watch?v=BBBBBBBBBBB"}, "not_before": 0, "updated": time.time(),
             "result": {"stage": "Rendering clips", "error": "ERROR: [youtube] BBBBBBBBBBB: Video unavailable"}},
            {"id": "q4", "kind": "make", "status": "error", "payload": {"url": host + "/otra"}, "not_before": 0, "updated": time.time(),
             "result": {"error": host + "/ruta/de/prueba/" + "a" * 90}}]
    unavailable = "Este video ya no está disponible (lo quitaron, lo borraron o el enlace está mal). Revisa el enlace abriéndolo en tu navegador."
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            for width in (1440, 390):
                ctx, page = editor_page(browser, args, width=width, theme=theme)
                page.route(re.compile(r"/runtime$"), lambda r: r.fulfill(json={"active": []}))
                page.route(re.compile(r"/queue$"), lambda r: r.fulfill(json={"paused": False, "jobs": jobs}) if r.request.method == "GET" else r.fallback())
                located(page, "wait_for_selector", "#activity-list .arow.bad .error-box", state="visible")
                at = f"{theme} {width}"
                rows = page.evaluate("""() => [...document.querySelectorAll('#activity-list .arow.bad')].map(r => { const box = r.querySelector('.error-box'), b = box.getBoundingClientRect(), a = r.getBoundingClientRect(),
                  btn = r.querySelector('.mini-btn').getBoundingClientRect(), copy = box.querySelector('.error-copy').getBoundingClientRect(), chip = r.querySelector('.achip').getBoundingClientRect();
                  return { sentence: __e2e.collapse(box.querySelector('.error-text').textContent), box: Math.round(b.width), row: Math.round(a.width), btnBelow: btn.top >= b.bottom - 1, chipAbove: chip.bottom <= b.top + 1,
                           copyHeight: Math.round(copy.height) }; })""")
                if rows[0]["sentence"] != unavailable:
                    failures.append({"at": at, "step": "a known cause is said in Spanish, not as Algo falló.", "sentence": rows[0]["sentence"]})
                if width < 600:
                    for r in rows:
                        if r["box"] < r["row"] * 0.95 or not r["btnBelow"] or not r["chipAbove"] or r["copyHeight"] > 50:
                            failures.append({"at": at, "step": "the row stacks: the error box has the full width, the action sits below it", "row": r})
                ctx.close()
        browser.close()
    return not failures, {"failures": failures}


# --- My clips: the clips first, the tools after them, and no tools while there is nothing to use them on ----------------------------------------------
def check_library_order(args):
    failures = []
    probe = """() => { const top = s => { const n = document.querySelector(s); return n && n.getClientRects().length ? n.getBoundingClientRect().top : null; };
      return { grid: top('#library'), studio: top('#timeline-studio'), publish: top('#social-panel'), select: top('#lib-select') }; }"""
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium or chromium_path(), headless=True)
        for theme in args.themes or ALL_THEMES:
            for width in (1440, 390):
                ctx, page = editor_page(browser, args, width=width, theme=theme)
                at = f"{theme} {width}"
                for clips, name in (([], "empty"), (walker_clips(), "seeded")):
                    page.route(re.compile(r"/library$"), (lambda body: lambda r: r.fulfill(json=body))(clips))
                    side_click(page, '[data-view="library"]')
                    page.evaluate("document.getElementById('refresh-library').click()")
                    located(page, "wait_for_selector", "#library .empty-state" if not clips else "#library .clip-card", state="visible")
                    got = page.evaluate(probe)
                    if not clips and (got["studio"] is not None or got["publish"] is not None or got["select"] is not None):
                        failures.append({"at": at, "step": "no tools while the library is empty", "got": got})
                    if clips and (got["studio"] is None or got["publish"] is None or got["select"] is None or not got["grid"] < got["studio"] < got["publish"]):
                        failures.append({"at": at, "step": "the clip grid comes before the tool panels, and the tools are there", "got": got})
                ctx.close()
        browser.close()
    return not failures, {"failures": failures}


CHECKS = {"views": check_views, "overflow": check_overflow, "contrast": check_contrast,
          "inventory": check_inventory, "crawl": check_crawl, "primaries": check_primaries, "primaries-by-state": check_primaries_by_state,
          "live-panel": check_live_panel, "live-card": check_live_card, "sys-pill": check_sys_pill, "i18n": check_i18n,
          "appearance": check_appearance, "errors": check_errors, "library": check_library,
          "keyboard": check_keyboard, "touch-targets": check_touch_targets, "labels-wrap": check_labels_wrap, "create-order": check_create_order,
          "activity-stable": check_activity_stable, "load": check_load, "rail": check_rail, "live-form": check_live_form, "link-field": check_link_field, "clip-editor": check_clip_editor, "activity-layout": check_activity_layout, "library-order": check_library_order}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="server URL, e.g. http://127.0.0.1:8790")
    ap.add_argument("--chromium", help="Chromium binary (default: CHROMIUM_BIN or newest in the Playwright cache)")
    ap.add_argument("--themes", type=lambda s: s.split(","), help="comma list: dark,light")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "e2e-ui"), help="views: screenshot directory")
    ap.add_argument("--save", help="inventory: also write the report to this file; touch-targets: write every small target to it")
    ap.add_argument("--selftest", action="store_true", help="contrast: seed a low-contrast element and require it be flagged")
    ap.add_argument("--strict", action="store_true", help="crawl: fail on untranslated strings even when no translator is loaded")
    ap.add_argument("--allow-unresolved", action="store_true", help="contrast: do not fail on text over unmeasurable backgrounds")
    ap.add_argument("--allow-unthemed", action="store_true", help="accept a page with no data-theme at all (app before the theme switch)")
    ap.add_argument("--max-primaries", type=int, help="primaries: fail above this count in any state (default 1)")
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

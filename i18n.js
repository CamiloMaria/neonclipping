// Runtime translator. The source keeps English copy; this file shows it in Spanish from the dictionary in
// i18n-es.js. Each text node and each of four attributes keeps its English original, so code that reads
// displayed text can ask I18n.original(el) instead of textContent. Marked content never changes:
// <el data-i18n="off"> (titles, transcripts, names written by people or by AI).
(function () {
  var collapse = function (s) { return s.replace(/\s+/g, ' ').trim(); };
  var has = function (o, k) { return Object.prototype.hasOwnProperty.call(o, k); };

  // Every text translate() produced, back to its English source, per dictionary: a pattern output cannot be reversed from the
  // dictionary alone. Bounded: dynamic text (counters, times) makes new outputs all the time, the oldest go first.
  var made = new WeakMap(), MADE_MAX = 4000;
  function remember(dict, out, source) {
    var m = made.get(dict);
    if (!m) made.set(dict, m = new Map());
    out = collapse(out);
    m.delete(out); // an older source for the same text is stale, also when this one maps to itself
    if (out === source) return;
    m.set(out, source);
    if (m.size > MADE_MAX) m.delete(m.keys().next().value);
  }

  // A pattern's replacement: $1 is the captured text as it is, $t1 is the capture translated by the dictionary when it
  // has an entry for it (a message built from a fixed part and a message that comes from the server). $$ is a dollar sign.
  function expand(rep, hit, dict) {
    return rep.replace(/\$(?:(\$)|(t?)(\d))/g, function (_, d, t, n) {
      if (d) return '$';
      var c = hit[+n] === undefined ? '' : hit[+n], r = t ? translate(c, dict) : null;
      return r === null ? c : r;
    });
  }

  // Pure lookup: translated text, or null when the dictionary has no entry for it.
  function translate(text, dict) {
    var m = /^(\s*)([\s\S]*?)(\s*)$/.exec(text);
    var core = collapse(m[2]);
    if (!core) return null;
    var out = null;
    if (has(dict.exact, core)) out = dict.exact[core];
    else for (var i = 0; i < dict.patterns.length && out === null; i++) {
      var hit = dict.patterns[i][0].exec(core);
      if (hit) out = expand(dict.patterns[i][1], hit, dict);
    }
    if (out === null) return null;
    remember(dict, out, core);
    return m[1] + out + m[3];
  }

  // Spanish this dictionary produced (a value, or a pattern's output) goes back to its English source (outer whitespace
  // kept); anything else is returned as is. Code that reads displayed Spanish and writes it back must not turn it
  // into the English original.
  var reverses = new WeakMap();
  function english(text, dict) {
    var rev = reverses.get(dict);
    if (!rev) {
      rev = {};
      for (var k in dict.exact) if (has(dict.exact, k) && !has(rev, collapse(dict.exact[k]))) rev[collapse(dict.exact[k])] = k;
      reverses.set(dict, rev);
    }
    var m = /^(\s*)([\s\S]*?)(\s*)$/.exec(text), c = collapse(m[2]), seen = made.get(dict);
    if (has(dict.exact, c)) return text;
    var src = seen && seen.get(c);
    if (src === undefined && has(rev, c)) src = rev[c];
    return src === undefined ? text : m[1] + src + m[3];
  }

  if (typeof module !== 'undefined') module.exports = { translate: translate, english: english };
  if (typeof window === 'undefined' || typeof document === 'undefined') return;

  var DICT = window.I18N_ES || { exact: {}, patterns: [] };
  var KEY = 'pegao-lang';
  var ATTRS = ['placeholder', 'title', 'aria-label', 'alt', 'label']; // label: the heading of an option group
  var SKIP_ATTR = 'script,style,video,canvas,[contenteditable],[data-i18n="off"]'; // a placeholder is UI copy, so inputs stay in
  var SKIP = 'input,textarea,' + SKIP_ATTR;
  var nodes = new WeakMap(); // text node -> { orig, shown }
  var shownAttr = new WeakMap(); // element -> { attr: last value the translator wrote }
  var lang = 'es';
  try { var saved = localStorage.getItem(KEY); if (saved === 'en' || saved === 'es') lang = saved; } catch (e) { /* private mode: Spanish */ }

  function target(orig) { var t = lang === 'es' ? translate(orig, DICT) : null; return t === null ? orig : t; }

  function textNode(n) {
    var el = n.parentElement;
    if (!el || el.closest(SKIP)) return;
    var v = n.nodeValue, st = nodes.get(n);
    if (!st) { if (!collapse(v)) return; st = { orig: english(v, DICT), shown: v }; nodes.set(n, st); }
    else if (v !== st.shown) st.orig = english(v, DICT); // code wrote new text
    var want = target(st.orig);
    if (n.nodeValue !== want) n.nodeValue = want;
    st.shown = want;
  }

  function attribute(el, a) {
    if (!el.hasAttribute(a) || el.closest(SKIP_ATTR)) return;
    var k = 'data-i18n-orig-' + a, cur = el.getAttribute(a), mine = shownAttr.get(el) || {};
    var orig = el.hasAttribute(k) && cur === mine[a] ? el.getAttribute(k) : english(cur, DICT);
    var want = target(orig);
    if (want !== orig || el.hasAttribute(k)) el.setAttribute(k, orig);
    if (cur !== want) el.setAttribute(a, want);
    mine[a] = want; shownAttr.set(el, mine);
  }

  function apply(root) {
    root = root || document.body;
    if (!root) return;
    if (root.nodeType === 3) { textNode(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 11) return;
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (var n; (n = w.nextNode());) textNode(n);
    var els = root.querySelectorAll ? [].slice.call(root.querySelectorAll('[' + ATTRS.join('],[') + ']')) : [];
    if (root.nodeType === 1) els.unshift(root);
    els.forEach(function (el) { ATTRS.forEach(function (a) { attribute(el, a); }); });
    if (observer) observer.takeRecords(); // our own writes are not news
  }

  // English text of an element (or text node) as the code wrote it, whatever is displayed.
  function original(el) {
    if (ready) handle(observer.takeRecords()); // writes the page just made, not yet delivered to the observer
    if (el.nodeType === 3) { var s = nodes.get(el); return s ? s.orig : el.nodeValue; }
    var out = '', w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (var n; (n = w.nextNode());) { var st = nodes.get(n); out += st ? st.orig : n.nodeValue; }
    return out;
  }

  function t(text) { var r = translate(text, DICT); return lang === 'es' && r !== null ? r : text; }

  // Created now, before any other script's observer: observers run in creation order, so a node the page
  // writes is translated before the page's own observers read it. That is why readers ask for the original.
  var ready = false;
  function handle(records) {
    records.forEach(function (r) {
      if (r.type === 'characterData') textNode(r.target);
      else if (r.type === 'attributes') attribute(r.target, r.attributeName);
      else r.addedNodes.forEach(function (n) { apply(n); });
    });
    observer.takeRecords();
  }
  var observer = new MutationObserver(function (records) {
    if (ready) handle(records); // else the parser is still filling text nodes; the first full pass comes at DOMContentLoaded
  });
  observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true,
    attributes: true, attributeFilter: ATTRS });
  function start() { ready = true; apply(document.body); }

  ['alert', 'confirm', 'prompt'].forEach(function (name) {
    var native = window[name];
    window[name] = function (message) { arguments[0] = t(String(message === undefined ? '' : message)); return native.apply(window, arguments); };
  });

  document.documentElement.lang = lang;
  window.I18n = {
    apply: apply, original: original, t: t,
    knows: function (text) { return translate(text, DICT) !== null; }, // false: the dictionary has nothing for this text
    lang: function () { return lang; },
    setLang: function (l) {
      if (l !== 'es' && l !== 'en') return;
      lang = l;
      try { localStorage.setItem(KEY, l); } catch (e) { /* the choice lasts until reload */ }
      document.documentElement.lang = l;
      apply(document.body);
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

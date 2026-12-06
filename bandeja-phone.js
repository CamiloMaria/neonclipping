// Phone review inbox: one clip at a time, Guardar / Descartar under it, today's kept clips and the last discards in lists.
// Talks only to the inbox routes. A 401 means the PIN is missing, so the page goes back to the phone remote.
(function () {
  'use strict';
  const C = window.BandejaCore;
  const POLL_MS = 15000, UNDO_MS = 10 * 60 * 1000, BATCH = 50;
  const CATS = ['morbo', 'gracioso', 'interesante', 'acción', 'otro'];
  const $ = id => document.getElementById(id);
  const stored = key => { try { return localStorage.getItem(key); } catch (e) { return null; } };
  const make = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const button = (cls, text, onclick) => { const n = make('button', cls, text); n.type = 'button'; n.addEventListener('click', onclick); return n; };

  let lang = C.currentLang(stored('pegao-lang'), document.documentElement.lang, false);
  const T = (key, vars) => C.t(key, lang, vars);
  const S = { tab: 'new', cat: '', queue: C.createQueue([]), items: {}, counts: null, nextPass: null, now: null, gen: 0,
    busy: false, err: null, listOpen: false, state: 'loading', undo: null, copied: false, local: 0 };
  const ui = {};

  // ---- network
  async function api(path, body) {
    let res;
    try {
      res = await fetch(path, body === undefined ? { credentials: 'same-origin' }
        : { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    } catch (e) { throw Object.assign(new Error(e.message || 'network'), { network: true }); }
    if (res.status === 401) { location.replace('/m'); throw Object.assign(new Error('401'), { status: 401 }); }
    let data = null;
    try { data = await res.json(); } catch (e) { /* an error page: the status says enough */ }
    if (!res.ok) throw Object.assign(new Error(data && typeof data.detail === 'string' ? data.detail : 'HTTP ' + res.status), { status: res.status });
    return data;
  }
  const query = () => 'tab=' + S.tab + (S.tab === 'new' ? '&category=' + encodeURIComponent(S.cat) : '') + '&expiring=0';
  async function fetchItems(ids, force) {
    const need = ids.filter(id => force || !S.items[id]);
    const chunks = [];
    for (let i = 0; i < need.length; i += BATCH) chunks.push(need.slice(i, i + BATCH));
    const answers = await Promise.all(chunks.map(chunk => api('/live/inbox/items?ids=' + chunk.join(','))));
    for (const answer of answers) for (const item of answer.items || []) S.items[item.id] = item;
    for (const id of need) if (!S.items[id]) S.items[id] = { id, exists: false };
  }

  // ---- queue
  const isGone = id => !!S.items[id] && S.items[id].exists === false;
  function pickNext(id) {
    let q = S.queue, from = id;
    for (;;) {
      const next = C.nextAfter(q, from);
      if (!next) return null;
      if (!isGone(next)) return next;
      q = C.markDecided(q, next);
      from = next;
    }
  }
  const select = id => { S.queue = Object.assign({}, S.queue, { selected: id }); S.listOpen = false; S.copied = false; render(); };
  // the clip is decided (here or elsewhere): drop it from the open ones and move on only if it was the one on screen
  function leave(id) {
    const wasSelected = S.queue.selected === id;
    S.queue = C.markDecided(S.queue, id);
    if (!wasSelected) { render(); return; }
    let next = pickNext(id);
    if (!next && S.queue.pending.length) { S.queue = C.mergeArrivals(S.queue, S.queue.pending); next = pickNext(id); }
    select(next);
  }
  function settle() {
    let q = S.queue;
    while (q.selected && (isGone(q.selected) || q.decided.includes(q.selected))) {
      const next = C.nextAfter(q, q.selected);
      q = C.markDecided(q, q.selected);
      q = Object.assign({}, q, { selected: next });
    }
    S.queue = q;
  }

  async function load() {
    const gen = ++S.gen;
    S.state = 'loading'; S.err = null; S.listOpen = false; S.busy = false;
    render();
    try {
      const data = await api('/live/inbox?' + query());
      if (gen !== S.gen) return;
      await fetchItems(data.ids);
      if (gen !== S.gen) return;
      S.counts = data.counts; S.nextPass = data.next_pass; S.now = data.now;
      S.queue = C.createQueue(data.ids);
      S.lastIds = data.ids;
      settle();
      S.state = 'ready';
    } catch (e) {
      if (gen !== S.gen) return;
      S.state = 'error'; S.err = { text: T('inbox.load_failed'), retry: load, detail: e.message };
    }
    render();
  }
  async function poll() {
    if (S.state !== 'ready' || S.busy || document.hidden) return;
    const gen = S.gen, local = S.local;
    // a decision or undo that started and finished while this request waited makes the answer stale
    const stale = () => C.staleAnswer({ gen, local }, S);
    try {
      const data = await api('/live/inbox?' + query());
      if (stale()) return;
      S.counts = data.counts; S.nextPass = data.next_pass; S.now = data.now; S.lastIds = data.ids;
      if (S.tab === 'new') {
        // decided elsewhere: leave quietly; new arrivals wait behind the notice instead of moving under the thumb
        // the clip on screen never moves under the thumb: a tap on it reconciles through the 409 path
        const live = new Set(data.ids);
        for (const id of S.queue.ids.filter(i => !live.has(i) && i !== S.queue.selected && !S.queue.decided.includes(i))) S.queue = C.markDecided(S.queue, id);
        S.queue = C.arrivals(S.queue, data.ids);
        await fetchItems(S.queue.pending);
        if (stale()) return;
      } else {
        await fetchItems(data.ids);
        if (stale()) return;
        S.queue = C.createQueue(data.ids);
      }
    } catch (e) { return; }
    render();
  }
  async function showArrivals() {
    const gen = S.gen;
    try { await fetchItems(S.queue.pending); } catch (e) { return; }
    if (gen !== S.gen) return;
    const wasEmpty = !S.queue.selected || S.queue.decided.includes(S.queue.selected);
    S.queue = C.mergeArrivals(S.queue, S.lastIds);
    if (wasEmpty) { S.queue = Object.assign({}, S.queue, { selected: S.queue.ids.find(id => !S.queue.decided.includes(id) && !isGone(id)) || null }); }
    render();
  }

  // ---- decisions: a failed one never advances; a 409 shows its reason and reconciles that clip by id
  async function decide(kind, id) {
    id = id || S.queue.selected;
    const item = id && S.items[id];
    if (!item || item.exists === false || S.busy || S.tab !== 'new') return;
    const gen = S.gen;
    S.busy = true; S.err = null; S.local++;
    render();
    try {
      S.items[id] = await api('/live/inbox/' + id + '/review', { review: kind });
      S.local++;
      if (S.counts) { S.counts.new = Math.max(0, S.counts.new - 1); if (kind === 'kept') S.counts.kept_today += 1; }
      if (kind === 'discarded') S.undo = { id, until: Date.now() + UNDO_MS };
      if (gen === S.gen) {
        S.busy = false;
        leave(id);
        announce(T(kind === 'kept' ? 'inbox.kept' : 'inbox.discarded'));
      }
    } catch (e) {
      if (gen === S.gen) await failed(id, kind, e);
    } finally {
      S.busy = false; S.local++;
      render();
    }
  }
  async function failed(id, kind, e) {
    if (e.status === 401) return;
    if (e.status !== 409 && e.status !== 404) { S.err = { text: T('inbox.save_failed'), retry: () => decide(kind, id), detail: e.message }; return; }
    S.err = { text: e.message };
    const gen = S.gen;
    try { await fetchItems([id], true); } catch (x) { return; }
    if (gen !== S.gen) return;
    const item = S.items[id];
    if (item && (item.exists === false || item.review !== 'new')) { S.busy = false; leave(id); }
  }
  async function undo(id) {
    if (S.busy) return;
    const gen = S.gen;
    S.busy = true; S.err = null; S.local++;
    render();
    try {
      S.items[id] = await api('/live/inbox/' + id + '/review', { review: 'new' });
      S.local++;
      if (S.undo && S.undo.id === id) S.undo = null;
      if (S.counts) S.counts.new += 1;
      if (gen === S.gen && S.tab === 'new' && S.queue.ids.includes(id)) { S.queue = C.markUndecided(S.queue, id); S.busy = false; select(id); }
      else { S.busy = false; if (gen === S.gen) await load(); }
    } catch (e) {
      if (gen === S.gen && e.status !== 401) S.err = { text: e.network ? T('inbox.save_failed') : e.message };
    } finally {
      S.busy = false; S.local++;
      render();
    }
  }

  // ---- copy: the clipboard API needs a secure page, which a plain-HTTP Wi-Fi address is not, so fall back to a selection copy
  function selectNode(node) {
    const range = document.createRange();
    range.selectNodeContents(node);
    const sel = window.getSelection();
    sel.removeAllRanges(); sel.addRange(range);
  }
  async function copyText(text, flash, fallbackNode) {
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
      const ta = document.createElement('textarea');
      ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
      document.body.appendChild(ta); ta.select(); ta.setSelectionRange(0, text.length);
      try { ok = document.execCommand('copy'); } catch (x) { ok = false; }
      ta.remove();
    }
    flash(ok);
    if (!ok && fallbackNode) selectNode(fallbackNode);      // after the re-render, so nothing collapses the selection
    announce(ok ? T('copy.done') : T('phone.hold_copy'));
  }
  // clear first and set a moment later, so a repeated message is read again
  function announce(text) { ui.live.textContent = ''; setTimeout(() => { ui.live.textContent = text; }, 50); }

  // ---- render
  const postNodes = text => C.postLines(text).flatMap((line, i) => [i ? document.createTextNode('\n') : '', make('span', line.tags ? 'tags' : '', line.text)]).filter(Boolean);
  // rebuild a text block only when its content changed, so a selection made by hand survives refreshes and label resets
  function fillOnce(node, key, text) {
    if (node.dataset.sig === key) return;
    node.dataset.sig = key;
    node.replaceChildren(...postNodes(text));
  }
  const itemTitle = item => item.title || T('clip.provisional_title');
  function rowMeta(item) {
    return [C.durationText(item.duration), C.clockWithDay(item.created_at, S.now, lang), C.expiryText(item, S.now, lang)].filter(Boolean).join(' · ');
  }
  // tabs and chips are built once and only their text and pressed state change, so a focused one survives the refresh
  function buildChrome() {
    ui.tabBtns = ['new', 'kept', 'discarded'].map(key => {
      const b = button('', '', () => { if (S.tab !== key) { S.tab = key; load(); } });
      b.dataset.tab = key;
      return b;
    });
    ui.tabs.replaceChildren(...ui.tabBtns);
    ui.chipBtns = [''].concat(CATS, 'none').map(value => {
      const b = button('lv-chip', '', () => { if (S.cat !== value) { S.cat = value; load(); } });
      b.dataset.value = value;
      return b;
    });
    ui.chips.replaceChildren(...ui.chipBtns);
  }
  function renderChrome() {
    ui.title.textContent = T('inbox.title');
    ui.back.textContent = '← ' + T('action.back');
    const labels = { new: T('tab.new') + (S.counts ? ' · ' + S.counts.new : ''), kept: T('tab.kept') + (S.counts ? ' · ' + S.counts.kept_today : ''), discarded: T('tab.discarded_short') };
    ui.tabs.setAttribute('aria-label', T('inbox.tabs'));
    for (const b of ui.tabBtns) {
      b.textContent = labels[b.dataset.tab];
      b.setAttribute('aria-pressed', String(S.tab === b.dataset.tab));
    }
    ui.chips.hidden = S.tab !== 'new';
    ui.chips.setAttribute('aria-label', T('inbox.categories'));
    const cats = S.counts ? S.counts.categories : {};
    for (const b of ui.chipBtns) {
      const value = b.dataset.value, n = S.counts ? (value === '' ? S.counts.new : cats[value] || 0) : null;
      b.textContent = (value === '' ? T('cat.all') : C.categoryLabel(value === 'none' ? null : value, lang)) + (n === null ? '' : ' · ' + n);
      b.setAttribute('aria-pressed', String(S.cat === value));
    }
    const pos = C.position(S.queue);
    ui.pos.hidden = S.tab !== 'new' || S.state !== 'ready' || !pos.total;
    ui.pos.textContent = T('position.of', { i: pos.index || 1, n: pos.total });
    ui.pos.setAttribute('aria-expanded', String(S.listOpen));
    ui.pos.setAttribute('aria-label', T('inbox.queue'));
  }
  function openIds() { return S.queue.ids.filter(id => !S.queue.decided.includes(id) && !isGone(id)); }
  function emptyText() {
    if (S.tab === 'kept') return T('inbox.empty_kept');
    if (S.tab === 'discarded') return T('inbox.empty_discarded');
    if (S.cat) return T('inbox.empty_filter');
    if (S.counts && S.counts.reviewed_today > 0) return T('inbox.all_done', { n: S.counts.reviewed_today, m: S.counts.kept_today });
    if (S.nextPass && S.now && S.nextPass > S.now) return T('inbox.empty_wait', { hora: C.clock(S.nextPass) });
    return T('inbox.empty_new');
  }
  function listRow(id) {
    const item = S.items[id];
    const li = make('li', 'lv-phone-row');
    if (!item || item.exists === false) { li.append(make('span', 'lv-phone-gone', T('clip.gone'))); return li; }
    const text = make('div', 'lv-phone-rowtext');
    text.append(make('div', 'lv-key', item.key_line || itemTitle(item)), make('div', 'lv-meta', [C.categoryLabel(item.category, lang), rowMeta(item)].filter(Boolean).join(' · ')));
    if (S.tab === 'new') {
      const pick = button('lv-phone-pick', '', () => select(id));
      pick.append(text);
      if (S.queue.selected === id) pick.setAttribute('aria-current', 'true');
      li.append(pick);
      return li;
    }
    li.append(text);
    const actions = make('div', 'lv-rowactions');
    if (S.tab === 'kept') {
      const post = make('div', 'lv-posttext lv-phone-rowpost');
      post.append(...postNodes(item.post_text));
      text.append(post);
      const copy = button('btn-text', T('action.copy'), () => copyText(item.post_text || itemTitle(item), ok => { copy.textContent = ok ? T('copy.done') : T('phone.hold_copy'); setTimeout(() => { copy.textContent = T('action.copy'); }, 1800); }, post));
      const dl = make('a', 'btn-text', T('action.download_short'));
      dl.href = '/media/' + id; dl.download = 'pegao-live-' + id + '.mp4';
      actions.append(copy, dl);
    } else {
      li.firstChild.append(make('div', 'lv-exp', T('discarded.deletes_at', { hora: C.clock(item.delete_at) })));
      actions.append(button('secondary', T('action.undo'), () => undo(id)));
    }
    li.append(actions);
    return li;
  }
  function renderClip(id) {
    const item = S.items[id];
    ui.clip.hidden = false;
    if (ui.video.dataset.id !== id) {
      ui.video.pause(); ui.video.dataset.id = id; ui.video.src = '/media/' + id;
      ui.play.hidden = true;
      // with reduced motion asked for, a clip waits for the play button instead of starting alone
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) ui.play.hidden = false;
      else {
        const started = ui.video.play();
        if (started && started.catch) started.catch(() => { if (ui.video.paused) ui.play.hidden = false; });
      }
    }
    ui.play.textContent = '▶'; ui.play.setAttribute('aria-label', T('action.play'));
    ui.cat.textContent = C.categoryLabel(item.category, lang);
    ui.meta.textContent = rowMeta(item);
    ui.cliptitle.textContent = itemTitle(item);
    ui.key.textContent = item.key_line || '';
    ui.key.hidden = !item.key_line;
    ui.posth.textContent = T('clip.post_text');
    ui.post.setAttribute('aria-label', T('clip.post_text'));
    ui.post.hidden = !item.post_text;
    fillOnce(ui.posttext, id + '\0' + item.post_text, item.post_text);
    ui.video.setAttribute('aria-label', T('inbox.player'));
    ui.keep.textContent = T('action.keep'); ui.discard.textContent = T('action.discard');
    ui.keep.disabled = ui.discard.disabled = S.busy;
    ui.copy.textContent = S.copied === 'fail' ? T('phone.hold_copy') : S.copied === 'ok' ? T('copy.done') : T('action.copy');
    ui.dl.textContent = T('action.download_short'); ui.dl.href = '/media/' + id; ui.dl.download = 'pegao-live-' + id + '.mp4';
    ui.next.textContent = T('action.next');
    ui.next.disabled = openIds().length < 2;
  }
  // the undo link sits on the strip while a clip is shown, and above the list or the empty state otherwise
  function renderUndo(onStrip) {
    const live = S.undo && S.undo.until > Date.now() && S.tab !== 'discarded';
    const home = onStrip ? ui.strip : ui.main;
    if (ui.undo.parentNode !== home) { if (onStrip) home.append(ui.undo); else home.insertBefore(ui.undo, ui.list); }
    ui.undo.hidden = !live;
    if (!live) { delete ui.undo.dataset.sig; if (S.undo && S.undo.until <= Date.now()) S.undo = null; return; }
    const sig = lang + '#' + S.undo.id;
    if (ui.undo.dataset.sig === sig) return;
    ui.undo.dataset.sig = sig;
    ui.undo.replaceChildren(make('span', '', T('inbox.discarded')), button('btn-text', T('action.undo'), () => undo(S.undo.id)),
      button('btn-text', T('tab.discarded_short'), () => { S.tab = 'discarded'; load(); }));
  }
  let shownErr = null;
  function render() {
    renderChrome();
    const showClip = S.state === 'ready' && S.tab === 'new' && !S.listOpen && S.queue.selected && S.items[S.queue.selected] && !isGone(S.queue.selected) && !S.queue.decided.includes(S.queue.selected);
    const showList = S.state === 'ready' && ((S.tab === 'new' && S.listOpen) || S.tab !== 'new') && S.queue.ids.length > 0 && (S.tab !== 'new' || openIds().length > 0);
    ui.foot.hidden = !showClip;
    ui.clip.hidden = !showClip;
    if (showClip) renderClip(S.queue.selected);
    else if (ui.video.dataset.id) { ui.video.pause(); ui.video.removeAttribute('src'); ui.video.load(); delete ui.video.dataset.id; ui.play.hidden = true; }
    ui.list.hidden = !showList;
    if (showList) {
      const ids = S.tab === 'new' ? openIds() : S.queue.ids;
      const sig = [lang, S.tab, S.queue.selected, ids.map(id => { const i = S.items[id] || {}; return [id, i.exists, i.review, i.title, i.key_line, i.post_text, i.delete_at].join('~'); }).join('|')].join('#');
      if (ui.list.dataset.sig !== sig) { ui.list.dataset.sig = sig; ui.list.replaceChildren(...ids.map(listRow)); }
    } else delete ui.list.dataset.sig;
    const pending = S.tab === 'new' && S.state === 'ready' ? S.queue.pending.length : 0;
    ui.notice.hidden = !pending;
    if (pending) ui.notice.textContent = T('inbox.new_clips', { n: pending });
    renderUndo(showClip);
    ui.state.hidden = true;
    let stateSig = '';
    if (S.state === 'loading') { ui.state.hidden = false; stateSig = 'loading#' + lang; }
    else if (S.state === 'ready' && !showClip && !showList) { ui.state.hidden = false; stateSig = ['empty', lang, emptyText(), S.tab === 'new' && !S.cat && !(S.counts && S.counts.reviewed_today > 0)].join('#'); }
    if (ui.state.dataset.sig !== stateSig) {
      ui.state.dataset.sig = stateSig;
      if (S.state === 'loading') ui.state.replaceChildren(make('span', 'skeleton lv-phone-skel'), make('p', '', T('inbox.loading')));
      else if (stateSig) {
        ui.state.replaceChildren(make('p', '', emptyText()));
        if (S.tab === 'new' && !S.cat && !(S.counts && S.counts.reviewed_today > 0)) { const go = make('a', 'secondary', T('inbox.go_live')); go.href = '/m'; ui.state.append(go); }
      } else ui.state.replaceChildren();
    }
    ui.error.hidden = !S.err;
    const errSig = S.err ? [lang, S.err.text, S.err.detail || '', !!S.err.retry].join('#') : '';
    // every new failure is its own event: an identical second one is announced again, while a poll that failed nothing leaves the box alone
    if (ui.error.dataset.sig !== errSig || shownErr !== S.err) {
      ui.error.dataset.sig = errSig;
      shownErr = S.err;
      ui.error.replaceChildren();
      const shown = S.err;
      if (shown) setTimeout(() => { if (shownErr === shown) fillError(shown); }, 50);
    }
  }
  function fillError(err) {
    ui.error.append(make('p', '', err.text));
    if (err.detail) { const d = make('details'); d.append(make('summary', '', T('action.details')), make('pre', '', err.detail)); ui.error.append(d); }
    if (err.retry) { const wrap = make('div', 'error-actions'); wrap.append(button('secondary', T('action.retry'), () => { S.err = null; err.retry(); })); ui.error.append(wrap); }
  }

  function mount() {
    for (const id of ['main', 'strip', 'title', 'back', 'tabs', 'chips', 'pos', 'clip', 'video', 'play', 'cat', 'meta', 'cliptitle', 'key', 'undo', 'post', 'posth', 'posttext', 'notice', 'list', 'state', 'error', 'foot', 'discard', 'keep', 'copy', 'dl', 'next', 'live'])
      ui[id] = $('p-' + id);
    buildChrome();
    ui.pos.addEventListener('click', () => { S.listOpen = !S.listOpen; render(); });
    ui.notice.addEventListener('click', showArrivals);
    ui.keep.addEventListener('click', () => decide('kept'));
    ui.discard.addEventListener('click', () => decide('discarded'));
    ui.next.addEventListener('click', () => { const n = C.nextAfter(S.queue, S.queue.selected); if (n) select(pickNext(S.queue.selected) || n); });
    ui.copy.addEventListener('click', () => {
      const item = S.items[S.queue.selected];
      if (item) copyText(item.post_text || '', ok => { S.copied = ok ? 'ok' : 'fail'; renderClip(S.queue.selected); setTimeout(() => { S.copied = false; if (!ui.clip.hidden) renderClip(S.queue.selected); }, 1800); }, ui.posttext);
    });
    ui.play.addEventListener('click', () => { ui.play.hidden = true; ui.video.play().catch(() => { ui.play.hidden = false; }); });
    ui.video.addEventListener('playing', () => { ui.play.hidden = true; });
    document.title = T('inbox.title');
    document.documentElement.lang = lang;
    new MutationObserver(() => {
      const next = C.currentLang(null, document.documentElement.lang, true);
      if (next === lang) return;
      lang = next; document.title = T('inbox.title'); render();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
    load();
    setInterval(poll, POLL_MS);
    setInterval(() => { if (S.undo && S.undo.until <= Date.now()) render(); }, 30000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();

// Review inbox (Bandeja), desktop view: a frozen queue on the left, the selected clip and its actions on the right.
// Every string from the server or the model reaches the DOM through textContent or value, never as markup.
(function () {
  'use strict';
  const C = window.BandejaCore;
  if (!C) return;
  const POLL_MS = 10000, HEALTH_MS = 15000, BATCH = 50, UNDO_MS = 8000, NARROW_PX = 900, THUMB_ROWS = 5, VIDEO_MIN = 220, VIDEO_MAX = 480, VIDEO_GAP = 26;
  const OLD_VIEWS = ['editor-view', 'library-view', 'youtube-view', 'creators-view', 'clip-editor-view'];
  const FILTERS = ['', 'morbo', 'gracioso', 'interesante', 'acción', 'otro', 'none'];
  const TABS = [['new', 'tab.new'], ['kept', 'tab.kept'], ['discarded', 'tab.discarded']];
  const $ = id => document.getElementById(id);
  const make = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const button = (cls, text, onclick) => {
    const node = make('button', cls, text);
    node.type = 'button';
    if (onclick) node.addEventListener('click', onclick);
    return node;
  };
  const stored = key => { try { return localStorage.getItem(key); } catch (e) { return null; } };
  // single-letter shortcuts are on unless the stored switch says off
  const lettersOn = () => stored('bandeja-shortcuts') !== 'off';
  const storeLetters = on => { try { if (on) localStorage.removeItem('bandeja-shortcuts'); else localStorage.setItem('bandeja-shortcuts', 'off'); } catch (e) { /* private mode: the switch lasts until reload */ } };

  let lang = C.currentLang(stored('pegao-lang'), document.documentElement.lang, false);
  const T = (key, vars) => C.t(key, lang, vars);

  const S = {
    tab: 'new', cat: '', queue: C.createQueue([]), items: {}, counts: null, nextPass: null, now: null, lastIds: [],
    state: 'loading', loadError: '', busy: false, regen: null, err: null, lastKept: null, gen: 0, health: null,
    listOpen: false, extraOpen: false, newCount: null, expiring: false, batch: null,
  };
  const ui = {};
  const labels = [];
  const rows = new Map();
  const checking = new Set();
  let listKey = '', stateKey = '', root = null, nav = null, thumbs = null, undoToast = null, helpBack = null;

  // ---- network
  async function api(path, body) {
    let res;
    try {
      res = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    } catch (e) { throw Object.assign(new Error(e.message || 'network'), { network: true }); }
    let data = null;
    try { data = await res.json(); } catch (e) { /* an error page: the status says enough */ }
    if (!res.ok) throw Object.assign(new Error(data && typeof data.detail === 'string' ? data.detail : 'HTTP ' + res.status), { status: res.status });
    return data;
  }
  const query = () => 'tab=' + S.tab + (S.tab === 'new' ? '&category=' + encodeURIComponent(S.cat) : '') + '&expiring=' + (S.tab === 'new' && S.expiring ? 1 : 0);

  async function fetchItems(ids, force) {
    const need = ids.filter(id => force || !S.items[id]);
    const chunks = [];
    for (let i = 0; i < need.length; i += BATCH) chunks.push(need.slice(i, i + BATCH));
    const answers = await Promise.all(chunks.map(chunk => api('/live/inbox/items?ids=' + chunk.join(','))));
    for (const answer of answers) for (const item of answer.items || []) S.items[item.id] = item;
    for (const id of need) if (!S.items[id]) S.items[id] = { id, exists: false };
  }

  // ---- queue helpers
  const isGone = id => !!S.items[id] && S.items[id].exists === false;
  const openIds = () => { const done = new Set(S.queue.decided); return S.queue.ids.filter(id => !done.has(id)); };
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
  const announce = text => { ui.live.textContent = ''; setTimeout(() => { ui.live.textContent = text; }, 50); };
  // a control that just disappeared or went disabled drops focus to the page: give it back to the selected row (or the empty state)
  function refocus(force) {
    const at = document.activeElement;
    if (root && !root.hidden && (force || !at || at === document.body || at === root)) focusRow(S.queue.selected);
  }

  // ---- labels that follow the language
  function bind(node, key, attr) { labels.push({ node, key, attr }); }
  function applyLabels() {
    const letters = lettersOn();
    for (const { node, key, attr } of labels) {
      if (attr) node.setAttribute(attr, T(key)); else node.textContent = T(key);
    }
    for (const kbd of root.querySelectorAll('kbd[data-letter]')) kbd.hidden = !letters;
  }
  const keycap = (btn, key, letter) => {
    const label = make('span');
    bind(label, key);
    btn.append(label);
    if (letter) { const kbd = make('kbd', null, letter.toUpperCase()); kbd.dataset.letter = letter; kbd.setAttribute('aria-hidden', 'true'); btn.append(kbd); }
    return btn;
  };
  const labelled = (node, key) => { bind(node, key); return node; };

  // ---- build
  function buildView() {
    root = make('section', 'lv-root');
    root.id = 'bandeja-view';
    root.hidden = true;
    root.tabIndex = -1;
    root.dataset.i18n = 'off';
    root.lang = lang;

    const head = make('div', 'lv-head');
    ui.counts = make('p', 'lv-counts num');
    const healthWrap = make('div', 'lv-health');
    ui.healthBtn = button('lv-pillbtn', undefined, () => {
      ui.healthBox.hidden = !ui.healthBox.hidden;
      ui.healthBtn.setAttribute('aria-expanded', String(!ui.healthBox.hidden));
    });
    ui.healthBtn.setAttribute('aria-expanded', 'false');
    ui.healthPill = make('span', 'pill');
    ui.healthTime = make('small', 'lv-refreshed num');
    ui.healthBtn.append(ui.healthPill, ui.healthTime);
    ui.healthBox = make('div', 'lv-healthbox');
    ui.healthBox.hidden = true;
    ui.healthList = make('ul');
    ui.healthBox.append(ui.healthList);
    healthWrap.append(ui.healthBtn, ui.healthBox);
    head.append(labelled(make('h2', 'lv-h2'), 'inbox.title'), ui.counts, healthWrap);

    const bar = make('div', 'lv-bar');
    ui.tabs = make('div', 'seg');
    ui.tabs.setAttribute('role', 'group');
    bind(ui.tabs, 'inbox.tabs', 'aria-label');
    ui.tabButtons = TABS.map(([tab, key]) => {
      const btn = button(null, undefined, () => { if (S.tab !== tab) { S.tab = tab; S.expiring = false; S.listOpen = false; load(); } });
      bind(btn, key);
      btn.dataset.tab = tab;
      return btn;
    });
    ui.tabs.append(...ui.tabButtons);
    ui.pos = button('secondary lv-pos num', undefined, () => { S.listOpen = !S.listOpen; renderLayout(); });
    ui.expBtn = button('lv-chip lv-expiring', undefined, () => {
      S.expiring = !(S.expiring && S.tab === 'new');
      S.tab = 'new';
      S.listOpen = false;
      load();
    });
    ui.expBtn.hidden = true;
    ui.batchBtn = button('secondary lv-batchbtn', undefined, () => { S.batch = { error: null }; renderBatch(); ui.batchNo.focus(); });
    bind(ui.batchBtn, 'batch.discard_rest');
    ui.batchBtn.hidden = true;
    ui.helpBtn = button('secondary lv-helpbtn', undefined, () => setHelp(ui.help.hidden));
    ui.helpBtn.setAttribute('aria-expanded', 'false');
    const helpLabel = make('span');
    bind(helpLabel, 'action.help');
    const helpKey = make('kbd', null, '?');
    helpKey.setAttribute('aria-hidden', 'true');
    ui.helpBtn.append(helpLabel, helpKey);
    bar.append(ui.tabs, ui.expBtn, ui.batchBtn, ui.pos, ui.helpBtn);

    ui.batch = make('div', 'lv-confirm');
    ui.batch.setAttribute('role', 'alertdialog');
    ui.batch.setAttribute('aria-labelledby', 'lv-batch-text');
    ui.batch.hidden = true;
    ui.batchText = make('p');
    ui.batchText.id = 'lv-batch-text';
    ui.batchDetail = make('details');
    ui.batchDetailText = make('pre');
    ui.batchDetail.append(make('summary'), ui.batchDetailText);
    bind(ui.batchDetail.firstChild, 'action.details');
    ui.batchYes = button('primary', undefined, discardRest);
    ui.batchNo = button('secondary', undefined, closeBatch);
    bind(ui.batchNo, 'action.cancel');
    const confirmActions = make('div', 'lv-confirmactions');
    confirmActions.append(ui.batchYes, ui.batchNo);
    ui.batch.append(ui.batchText, ui.batchDetail, confirmActions);

    ui.chips = make('div', 'lv-chips');
    ui.chips.setAttribute('role', 'group');
    bind(ui.chips, 'inbox.categories', 'aria-label');
    ui.chipButtons = FILTERS.map(filter => {
      const btn = button('lv-chip', undefined, () => { if (S.cat !== filter) { S.cat = filter; load(); } });
      btn.dataset.filter = filter;
      btn.append(make('span'), make('span', 'num'));
      return btn;
    });
    ui.chips.append(...ui.chipButtons);

    ui.notice = button('lv-notice', undefined, showArrivals);
    ui.notice.hidden = true;
    ui.last = make('div', 'lv-last');
    ui.last.hidden = true;
    ui.lastText = make('span');
    ui.lastCopy = button('btn-text', undefined, () => copyPost(S.lastKept));
    bind(ui.lastCopy, 'action.copy');
    ui.lastDl = make('a', 'btn-text');
    bind(ui.lastDl, 'action.download_short');
    ui.last.append(ui.lastText, ui.lastCopy, ui.lastDl);

    ui.help = make('div', 'lv-help');
    ui.help.hidden = true;
    ui.help.setAttribute('role', 'group');
    bind(ui.help, 'shortcuts.title', 'aria-label');
    ui.helpList = make('ul');
    ui.helpSwitch = make('input');
    ui.helpSwitch.type = 'checkbox';
    ui.helpSwitch.id = 'lv-letters';
    ui.helpSwitch.addEventListener('change', () => { storeLetters(ui.helpSwitch.checked); applyLabels(); });
    const switchRow = make('label', 'lv-switch');
    switchRow.htmlFor = 'lv-letters';
    const switchLabel = make('span');
    bind(switchLabel, 'shortcuts.single_key');
    switchRow.append(ui.helpSwitch, switchLabel);
    ui.helpClose = button('secondary', undefined, () => setHelp(false));
    bind(ui.helpClose, 'action.close');
    ui.help.append(ui.helpList, switchRow, ui.helpClose);
    for (const [letter, key] of [['G', 'action.keep'], ['D', 'action.discard'], ['C', 'action.copy'], ['J / ↓', 'action.next'], ['K / ↑', 'action.prev'], ['␣', 'action.play'], ['?', 'action.help']]) {
      const li = make('li');
      const label = make('span');
      bind(label, key);
      li.append(make('kbd', null, letter), label);
      ui.helpList.append(li);
    }

    ui.state = make('div', 'lv-state');
    ui.state.tabIndex = -1;
    ui.state.hidden = true;

    ui.body = make('div', 'lv-body');
    ui.list = make('ul', 'lv-list');
    ui.list.setAttribute('role', 'listbox');
    bind(ui.list, 'inbox.queue', 'aria-label');
    ui.body.append(ui.list, buildPlayer());

    ui.live = make('div', 'lv-sr');
    ui.live.setAttribute('aria-live', 'polite');
    ui.toasts = make('div', 'lv-toasts');
    root.append(head, bar, ui.batch, ui.chips, ui.notice, ui.last, ui.help, ui.state, ui.body, ui.live, ui.toasts);
    root.addEventListener('keydown', onKey);
    return root;
  }

  function buildPlayer() {
    ui.player = make('div', 'lv-player');
    bind(ui.player, 'inbox.player', 'aria-label');
    ui.player.setAttribute('role', 'group');

    const left = make('div', 'lv-left');
    ui.video = make('video', 'lv-video');
    ui.video.controls = true;
    ui.video.playsInline = true;
    ui.video.preload = 'metadata';
    ui.video.addEventListener('error', () => { if (ui.video.dataset.id) checkGone(ui.video.dataset.id); });
    const actions = ui.actions = make('div', 'lv-actions');
    ui.keep = keycap(button('primary lv-keep', undefined, () => decide('kept')), 'action.keep', 'g');
    ui.discard = keycap(button('secondary lv-discard', undefined, () => decide('discarded')), 'action.discard', 'd');
    ui.more = button('secondary lv-more', undefined, () => { S.extraOpen = !S.extraOpen; renderLayout(); });
    bind(ui.more, 'action.more');
    ui.more.setAttribute('aria-expanded', 'false');
    ui.extra = make('div', 'lv-extra');
    ui.copy = keycap(button('secondary', undefined, () => copyPost(S.queue.selected)), 'action.copy', 'c');
    ui.download = make('a', 'secondary');
    bind(ui.download, 'action.download');
    ui.regen = button('btn-text', undefined, () => regenerate(S.queue.selected));
    bind(ui.regen, 'action.regenerate');
    ui.next = button('secondary lv-next', undefined, () => move(1));
    bind(ui.next, 'action.next');
    ui.extra.append(ui.copy, ui.download, ui.regen, ui.next);
    actions.append(ui.keep, ui.discard, ui.more, ui.extra);
    left.append(ui.video, actions);

    const right = make('div', 'lv-right');
    ui.err = make('div', 'error-box');
    ui.err.setAttribute('role', 'alert');
    ui.err.hidden = true;
    const titleLine = make('div', 'lv-titleline');
    ui.cat = make('span', 'pill');
    ui.title = make('h3', 'lv-h3');
    ui.regenShort = button('btn-text', undefined, () => regenerate(S.queue.selected));
    bind(ui.regenShort, 'action.regenerate');
    titleLine.append(ui.cat, ui.title, ui.regenShort);
    ui.keyline = make('p', 'lv-keyline');
    ui.meta = make('p', 'lv-meta');
    ui.post = make('div', 'lv-post');
    ui.post.setAttribute('role', 'region');
    const postHead = labelled(make('h4'), 'clip.post_text');
    postHead.id = 'lv-post-head';
    ui.post.setAttribute('aria-labelledby', 'lv-post-head');
    ui.busy = make('div', 'lv-busy');
    ui.busy.hidden = true;
    bind(ui.busy, 'action.regenerating');
    ui.postText = make('div', 'lv-posttext');
    ui.post.append(postHead, ui.busy, ui.postText);
    right.append(ui.err, titleLine, ui.keyline, ui.meta, ui.post);
    ui.player.append(left, right);
    return ui.player;
  }

  // ---- rows
  function fillRow(li) {
    const id = li.dataset.id, item = S.items[id] || {};
    li.classList.toggle('gone', item.exists === false);
    if (item.exists === false) {
      li.replaceChildren(make('span', null, T('clip.gone')));
      li._parts = null;
      return;
    }
    let parts = li._parts;
    if (!parts) {
      const thumb = make('div', 'lv-thumb');
      const video = make('video');
      video.preload = 'metadata';
      video.muted = true;
      video.playsInline = true;
      video.tabIndex = -1;
      video.setAttribute('aria-hidden', 'true');
      video.dataset.src = '/media/' + id + '#t=1';
      video.addEventListener('error', () => checkGone(id));
      thumb.append(video);
      parts = { key: make('p', 'lv-key'), meta: make('p', 'lv-meta'), exp: make('p', 'lv-exp'), time: make('span', 'lv-time num') };
      const text = make('div', 'lv-rowtext');
      text.append(parts.key, parts.meta, parts.exp);
      li.replaceChildren(thumb, text, parts.time);
      if (S.tab === 'kept') {
        const extra = make('div', 'lv-rowactions');
        parts.copy = button('secondary', undefined, () => copyPost(id));
        parts.dl = make('a', 'secondary');
        parts.dl.href = '/media/' + id;
        parts.dl.download = 'pegao-live-' + id + '.mp4';
        extra.append(parts.copy, parts.dl);
        li.append(extra);
      } else if (S.tab === 'discarded') {
        parts.deletes = make('span', 'lv-meta');
        parts.undo = button('secondary', undefined, () => undoReview(id));
        const extra = make('div', 'lv-rowactions');
        extra.append(parts.deletes, parts.undo);
        li.append(extra);
      }
      li._parts = parts;
      thumbs.observe(video);
    }
    parts.key.textContent = item.key_line || (item.provisional || !item.title ? T('clip.provisional_title') : item.title);
    parts.meta.textContent = C.clipMeta(item, lang);
    const expiry = S.tab === 'new' ? C.expiryText(item, S.now, lang) : null;
    parts.exp.textContent = expiry || '';
    parts.exp.hidden = !expiry;
    parts.time.textContent = C.clockWithDay(item.created_at, S.now, lang);
    if (parts.copy) { parts.copy.textContent = T('action.copy'); parts.dl.textContent = T('action.download_short'); }
    if (parts.undo) parts.undo.textContent = T('action.undo');
    if (parts.deletes) parts.deletes.textContent = T('discarded.deletes_at', { hora: C.clock(item.delete_at) });
  }
  function rowFor(id) {
    let li = rows.get(id);
    if (!li) {
      li = make('li', 'lv-row');
      li.id = 'lv-opt-' + id;
      li.dataset.id = id;
      li.tabIndex = -1;
      li.addEventListener('click', e => { if (!e.target.closest('button,a')) rowClick(id); });
      rows.set(id, li);
      fillRow(li);
    }
    return li;
  }
  function syncList() {
    if (S.state === 'loading') {
      if (listKey !== 'loading') {
        ui.list.replaceChildren(...Array.from({ length: THUMB_ROWS }, () => {
          const li = make('li', 'lv-row skel');
          li.append(make('span', 'skeleton lv-thumb'), make('span', 'skeleton'));
          return li;
        }));
        listKey = 'loading';
      }
      ui.list.setAttribute('aria-busy', 'true');
      return;
    }
    ui.list.removeAttribute('aria-busy');
    const ids = openIds(), key = S.tab + ':' + ids.join(',');
    if (key !== listKey) { ui.list.replaceChildren(...ids.map(rowFor)); listKey = key; }
    const choosing = S.tab === 'new';
    ui.list.setAttribute('role', choosing ? 'listbox' : 'list');
    for (const li of ui.list.children) {
      li.setAttribute('role', choosing ? 'option' : 'listitem');
      if (choosing) li.setAttribute('aria-selected', String(li.dataset.id === S.queue.selected)); else li.removeAttribute('aria-selected');
      // one tab stop: the selected row (arrows move it); the other rows are reached by selecting them
      li.tabIndex = choosing && li.dataset.id === S.queue.selected ? 0 : -1;
    }
  }
  function focusRow(id) {
    const li = id && rows.get(id);
    if (li) {
      li.focus({ preventScroll: true });
      if (document.activeElement === li) { li.scrollIntoView({ block: 'nearest' }); return; }
    }
    // no focusable row (empty queue, or the narrow layout keeps the list closed): the empty state, else the player's main button
    if (!ui.state.hidden) ui.state.focus(); else if (!ui.player.hidden) ui.keep.focus({ preventScroll: true });
  }
  function rowClick(id) {
    if (isGone(id)) {
      const wasSelected = S.queue.selected === id;
      S.queue = C.markDecided(S.queue, id);
      if (wasSelected) { select(pickNext(id), true); return; }
      syncList(); renderAfterQueue();
      return;
    }
    select(id, true);
  }
  function select(id, focus) {
    S.queue = Object.assign({}, S.queue, { selected: id });
    S.err = null;
    S.listOpen = false;
    S.extraOpen = false;
    renderAfterQueue();
    if (focus) focusRow(id);
  }
  function renderAfterQueue() { syncList(); renderPlayer(); renderLayout(); renderHead(); renderState(); }

  // ---- player
  function renderPlayer() {
    const id = S.queue.selected, item = id && S.items[id];
    const show = S.tab === 'new' && item && item.exists !== false && S.state === 'ready';
    ui.player.hidden = !show;
    if (!show) { ui.video.pause(); return; }
    if (ui.video.dataset.id !== id) { ui.video.pause(); ui.video.dataset.id = id; ui.video.src = '/media/' + id; }
    const provisional = item.provisional || !item.title;
    ui.cat.textContent = C.categoryLabel(item.category, lang);
    ui.title.textContent = provisional ? T('clip.provisional_title') : item.title;
    ui.regenShort.hidden = !provisional;
    ui.keyline.textContent = item.key_line || '';
    ui.keyline.hidden = !item.key_line;
    ui.meta.textContent = [C.clipMeta(item, lang), C.expiryText(item, S.now, lang)].filter(Boolean).join(' · ');
    const lines = C.postLines(item.post_text), frag = document.createDocumentFragment();
    lines.forEach((line, i) => {
      if (i) frag.append('\n');
      const span = make('span', line.tags ? 'tags' : '', line.text);
      frag.append(span);
    });
    ui.postText.replaceChildren(frag);
    const regenerating = S.regen === id;
    ui.post.setAttribute('aria-busy', String(regenerating));
    ui.busy.hidden = !regenerating;
    ui.keep.disabled = ui.discard.disabled = S.busy;
    ui.keep.setAttribute('aria-busy', String(S.busy));
    ui.copy.disabled = !(item.post_text || '').trim();
    ui.regen.disabled = ui.regenShort.disabled = regenerating;
    ui.download.href = '/media/' + id;
    ui.download.download = 'pegao-live-' + id + '.mp4';
    renderErr();
  }
  function renderErr() {
    const err = S.err && S.err.id === S.queue.selected ? S.err : null;
    ui.err.hidden = !err;
    ui.err.replaceChildren();
    if (!err) return;
    ui.err.append(make('p', null, err.text));
    if (err.retry) {
      const actions = make('div', 'error-actions');
      actions.append(button('secondary', T('action.retry'), err.retry));
      ui.err.append(actions);
    }
    if (err.detail) {
      const details = make('details');
      details.append(make('summary', null, T('action.details')), make('pre', null, err.detail));
      ui.err.append(details);
    }
  }
  function renderLayout() {
    const pos = C.position(S.queue);
    ui.pos.textContent = T('position.of', { i: pos.index, n: pos.total });
    ui.pos.hidden = S.tab !== 'new';
    ui.body.dataset.mode = S.tab === 'new' ? 'split' : 'list';
    if (S.listOpen && S.tab === 'new') ui.body.dataset.list = 'open'; else delete ui.body.dataset.list;
    if (S.extraOpen) ui.extra.dataset.open = ''; else delete ui.extra.dataset.open;
    ui.more.setAttribute('aria-expanded', String(S.extraOpen));
    fitVideo();
  }
  // Tab order follows the picture: Descartar left of Guardar in the one-clip layout, Guardar first otherwise
  function orderActions(narrow) {
    const focused = document.activeElement;
    ui.actions.insertBefore(narrow ? ui.discard : ui.keep, ui.actions.firstChild);
    if (focused && focused !== document.activeElement && ui.actions.contains(focused)) focused.focus({ preventScroll: true });
  }
  // the video takes what is left of the window under the header and above the actions, so every button and the title stay on screen
  function fitVideo() {
    if (!root || root.hidden || ui.player.hidden) return;
    const top = ui.video.getBoundingClientRect().top + window.scrollY;
    const room = window.innerHeight - top - ui.actions.offsetHeight - VIDEO_GAP;
    root.style.setProperty('--lv-video-h', Math.round(Math.min(VIDEO_MAX, Math.max(VIDEO_MIN, room))) + 'px');
  }

  // ---- header, chips, notices, health
  function renderHead() {
    const c = S.counts;
    ui.counts.textContent = c ? T('inbox.counts', { n: c.new, m: c.reviewed_today }) : '';
    for (const btn of ui.tabButtons) btn.setAttribute('aria-pressed', String(btn.dataset.tab === S.tab));
    ui.chips.hidden = S.tab !== 'new';
    for (const btn of ui.chipButtons) {
      const filter = btn.dataset.filter;
      btn.children[0].textContent = filter === '' ? T('cat.all') : C.categoryLabel(filter === 'none' ? null : filter, lang);
      const n = c ? (filter === '' ? c.new : c.categories && c.categories[filter]) : null;
      btn.children[1].textContent = typeof n === 'number' ? String(n) : '';
      btn.setAttribute('aria-pressed', String(S.cat === filter));
    }
    const active = S.expiring && S.tab === 'new', soon = c && typeof c.expiring === 'number' ? c.expiring : 0;
    ui.expBtn.hidden = !(soon > 0 || active);
    ui.expBtn.textContent = T('filter.expiring', { n: soon });
    ui.expBtn.setAttribute('aria-pressed', String(active));
    renderBatch();
    const waiting = S.queue.pending.length;
    ui.notice.hidden = !waiting;
    if (waiting) ui.notice.textContent = T('inbox.new_clips', { n: waiting });
    renderLast();
    renderHealth();
  }
  const batchIds = () => openIds().filter(id => !isGone(id));
  function renderBatch() {
    const ids = S.tab === 'new' && S.expiring && S.state === 'ready' ? batchIds() : [];
    ui.batchBtn.hidden = !ids.length;
    ui.batchBtn.disabled = S.busy;
    if (!ids.length) S.batch = null;
    ui.batch.hidden = !S.batch;
    if (!S.batch) return;
    const failed = !!S.batch.error;
    ui.batchText.textContent = failed ? S.batch.error : T('batch.confirm', { n: ids.length });
    ui.batchYes.textContent = failed ? T('action.retry') : T('batch.confirm_yes', { n: ids.length });
    ui.batchYes.disabled = ui.batchNo.disabled = S.busy;
    ui.batchDetail.hidden = !(failed && S.batch.detail);
    ui.batchDetailText.textContent = failed && S.batch.detail || '';
  }
  function renderLast() {
    const item = S.lastKept && S.items[S.lastKept];
    ui.last.hidden = !item;
    if (!item) return;
    ui.lastText.textContent = T('inbox.last_kept', { titulo: item.title || T('clip.provisional_title') });
    ui.lastDl.href = '/media/' + S.lastKept;
    ui.lastDl.download = 'pegao-live-' + S.lastKept + '.mp4';
  }
  const toneOf = tone => ['ok', 'warn', 'bad'].includes(tone) ? tone : 'neutral';
  function renderHealth() {
    const h = S.health;
    if (!h || !h.pill) {
      ui.healthPill.dataset.tone = 'neutral';
      ui.healthPill.textContent = T('health.checking');
      ui.healthTime.textContent = '';
      ui.healthBtn.removeAttribute('aria-label');
      return;
    }
    const tone = toneOf(h.pill.tone);
    const text = String(h.pill.text || '') + (h.pill.more > 0 ? ' · ' + T('health.more', { n: h.pill.more }) : '');
    const when = typeof h.refreshed === 'number' ? T('health.refreshed', { hora: C.clock(h.refreshed) }) : '';
    ui.healthPill.dataset.tone = tone;
    ui.healthPill.textContent = text;
    ui.healthTime.textContent = when;
    // the colour is not the only carrier of the state: the accessible name says it in words
    ui.healthBtn.setAttribute('aria-label', [T('tone.' + tone), text, when].filter(Boolean).join('. '));
    ui.healthList.replaceChildren(...(h.rows || []).map(row => {
      const li = make('li');
      const rowTone = toneOf(row.tone);
      const pill = make('span', 'pill', T('tone.' + rowTone));
      pill.dataset.tone = rowTone;
      li.append(make('span', 'lv-rowname', String(row.name || '')), pill, make('span', 'lv-rowvalue', String(row.value || '')));
      return li;
    }));
  }
  function renderNavCount() { if (nav) nav.querySelector('.lv-navcount').textContent = S.newCount === null ? '' : String(S.newCount); }

  // ---- states
  function stateKind() {
    if (S.state === 'loading') return 'loading';
    if (S.state === 'error') return 'error';
    if (openIds().length) return null;
    if (S.tab === 'kept') return 'empty_kept';
    if (S.tab === 'discarded') return 'empty_discarded';
    const c = S.counts || {};
    if (c.new > 0) return S.cat || S.expiring ? 'filter' : null;
    if (c.reviewed_today > 0) return 'all_done';
    return S.nextPass ? 'wait' : 'empty_new';
  }
  function renderState() {
    const kind = stateKind(), c = S.counts || {};
    const hora = S.nextPass ? C.clock(S.nextPass) : '';
    // the one-clip layout hides the list that holds the loading rows: say it in the main area instead
    const wait = kind === 'loading' && root.hasAttribute('data-narrow') && S.tab === 'new' && !S.listOpen;
    const key = [kind, wait, lang, S.loadError, hora, c.reviewed_today, c.kept_today].join('|');
    ui.body.hidden = !!kind && kind !== 'loading';
    ui.state.hidden = !wait && (!kind || kind === 'loading');
    if (key === stateKey) return;
    stateKey = key;
    ui.state.replaceChildren();
    if (ui.state.hidden) return;
    if (wait) { ui.state.append(make('span', 'skeleton lv-skelclip'), make('p', null, T('inbox.loading'))); return; }
    if (kind === 'error') {
      const box = make('div', 'error-box');
      box.setAttribute('role', 'alert');
      const actions = make('div', 'error-actions');
      actions.append(button('secondary', T('action.retry'), () => load()));
      const details = make('details');
      details.append(make('summary', null, T('action.details')), make('pre', null, S.loadError));
      box.append(make('p', null, T('inbox.load_failed')), actions, details);
      ui.state.append(box);
      return;
    }
    const text = {
      empty_kept: T('inbox.empty_kept'), empty_discarded: T('inbox.empty_discarded'), filter: T('inbox.empty_filter'),
      all_done: T('inbox.all_done', { n: c.reviewed_today, m: c.kept_today }), wait: T('inbox.empty_wait', { hora }), empty_new: T('inbox.empty_new'),
    }[kind];
    ui.state.append(make('p', null, text));
    if (kind === 'empty_new') ui.state.append(button('secondary', T('inbox.go_live'), goLive));
  }
  function goLive() {
    const editor = document.querySelector('[data-view="editor"]');
    if (editor) editor.click();
    const panel = $('live-panel');
    if (panel) panel.scrollIntoView();
  }
  function renderAll() {
    renderHead();
    syncList();
    renderPlayer();
    renderLayout();
    renderState();
    renderNavCount();
  }

  // ---- loading and polling
  async function load(pick) {
    const gen = ++S.gen;
    S.state = 'loading';
    S.queue = C.createQueue([]);
    S.err = null;
    rows.clear();
    listKey = '';
    renderAll();
    let data;
    try {
      data = await api('/live/inbox?' + query());
      await fetchItems(data.ids, true);
    } catch (e) {
      if (gen !== S.gen) return;
      S.state = 'error';
      S.loadError = e.message;
      renderAll();
      return;
    }
    if (gen !== S.gen) return;
    S.counts = data.counts; S.nextPass = data.next_pass; S.now = data.now; S.lastIds = data.ids; S.newCount = data.counts.new;
    const first = pick && data.ids.includes(pick) ? pick : data.ids.find(id => !isGone(id)) || null;
    S.queue = Object.assign({}, C.createQueue(data.ids), { selected: first });
    S.state = 'ready';
    renderAll();
  }
  async function poll() {
    if (document.hidden) return;
    const open = !!root && !root.hidden, gen = S.gen;
    let data;
    try { data = await api('/live/inbox?' + (open ? query() : 'tab=new&category=&expiring=0')); } catch (e) { return; }
    S.newCount = data.counts.new;
    renderNavCount();
    if (!open || root.hidden || gen !== S.gen || S.state !== 'ready') return;
    S.counts = data.counts; S.nextPass = data.next_pass; S.now = data.now;
    if (S.tab === 'new') {
      S.lastIds = data.ids;
      const fresh = C.arrivals(S.queue, data.ids);
      if (fresh !== S.queue) {
        try { await fetchItems(fresh.pending); } catch (e) { return; }
        if (gen !== S.gen) return;
        // the user may have selected or decided while the details were loading: apply to the queue as it is now
        const before = S.queue.pending.length;
        S.queue = C.arrivals(S.queue, data.ids);
        if (S.queue.pending.length > before) announce(T('inbox.new_clips_announce', { n: S.queue.pending.length - before }));
      }
      if (!openIds().length && S.queue.pending.length) mergeAndSelect();
    }
    renderHead();
    renderState();
  }
  async function pollHealth() {
    try { S.health = await api('/live/health'); } catch (e) { return; }
    renderHealth();
  }
  function mergeAndSelect() {
    // the empty state may hold focus and is about to be hidden: hand the focus to the row that replaces it
    const lost = ui.state.contains(document.activeElement);
    S.queue = C.mergeArrivals(S.queue, S.lastIds);
    S.queue = Object.assign({}, S.queue, { selected: openIds().find(id => !isGone(id)) || null });
    renderAfterQueue();
    if (lost) focusRow(S.queue.selected);
  }
  function showArrivals() {
    const keepSelected = S.queue.selected;
    S.queue = C.mergeArrivals(S.queue, S.lastIds);
    if (!keepSelected) S.queue = Object.assign({}, S.queue, { selected: openIds().find(id => !isGone(id)) || null });
    renderAfterQueue();
    refocus();
  }
  async function checkGone(id) {
    if (checking.has(id) || isGone(id)) return;
    checking.add(id);
    try { await fetchItems([id], true); } catch (e) { /* the next poll reconciles */ }
    checking.delete(id);
    if (!isGone(id)) return;
    const li = rows.get(id);
    if (li) fillRow(li);
    if (S.queue.selected === id) select(pickNext(id), false); else renderAfterQueue();
  }

  // ---- decisions
  function bump(kind) {
    const c = S.counts;
    if (!c) return;
    c.new = Math.max(0, c.new - 1);
    c.reviewed_today += 1;
    if (kind === 'kept') c.kept_today += 1;
  }
  function leave(id) {
    const wasSelected = S.queue.selected === id;
    S.queue = C.markDecided(S.queue, id);
    if (!wasSelected) { renderAfterQueue(); return; }
    let next = pickNext(id);
    if (!next && S.queue.pending.length) {
      S.queue = C.mergeArrivals(S.queue, S.lastIds);
      next = pickNext(id);
    }
    select(next, true);
    return next;
  }
  async function decide(kind, id) {
    id = id || S.queue.selected;
    const item = id && S.items[id];
    if (!item || item.exists === false || S.busy || S.tab !== 'new') return;
    const gen = S.gen;
    S.busy = true;
    S.err = null;
    renderPlayer();
    try {
      S.items[id] = await api('/live/inbox/' + id + '/review', { review: kind });
      if (kind === 'kept') S.lastKept = id;
      // the tab or filter changed while the request ran: the new queue already came from the server
      if (gen !== S.gen) { if (kind === 'kept') renderLast(); else offerUndo(id); poll(); return; }
      bump(kind);
      const next = leave(id);
      if (kind === 'kept') { renderLast(); announce(next ? T('inbox.kept_next', { frase: S.items[next].key_line || S.items[next].title || '' }) : T('inbox.kept')); } else offerUndo(id);
      poll();
    } catch (e) {
      await failed(id, kind, e, gen);
    } finally {
      S.busy = false;
      renderPlayer();
      refocus();
    }
  }
  async function failed(id, kind, e, gen) {
    if (gen !== S.gen) { toast(e.status ? e.message : T('inbox.save_failed')); return; }
    if (e.status !== 409 && e.status !== 404) {
      S.err = { id, text: T('inbox.save_failed'), retry: () => decide(kind, id), detail: e.message };
      return;
    }
    toast(e.message);
    try { await fetchItems([id], true); } catch (x) { /* the next poll reconciles */ }
    if (gen !== S.gen) return;
    const item = S.items[id];
    if (item && item.exists === false) {
      const li = rows.get(id);
      if (li) fillRow(li);
      if (S.queue.selected === id) select(pickNext(id), true); else renderAfterQueue();
      return;
    }
    if (item && item.review !== 'new') leave(id); else S.err = { id, text: e.message };
  }
  function offerUndo(id) {
    if (undoToast) undoToast.close();
    undoToast = toast(T('inbox.discarded'), { label: T('action.undo'), run: () => undoReview(id) }, UNDO_MS);
  }
  async function undoReview(id) {
    const gen = S.gen;
    let item;
    try { item = await api('/live/inbox/' + id + '/review', { review: 'new' }); } catch (e) { toast(e.network ? T('inbox.save_failed') : e.message); return; }
    S.items[id] = item;
    if (gen !== S.gen) { poll(); return; }
    if (S.tab === 'discarded') { S.queue = C.markDecided(S.queue, id); renderAfterQueue(); } else if (S.queue.ids.includes(id)) { S.queue = C.markUndecided(S.queue, id); select(id, true); } else load(id);
    poll();
  }
  // Sends the ids in requests the server accepts, one after the other. It never rejects: a request that fails marks its ids and
  // every id not yet sent as refused with the reason, because the earlier requests were already applied on the server.
  async function sendDiscards(ids) {
    const parts = [], chunks = C.batchChunks(ids);
    for (let i = 0; i < chunks.length; i++) {
      try {
        parts.push(C.batchOutcome(await api('/live/inbox/discard', { ids: chunks[i] })));
      } catch (e) {
        const rest = [].concat(...chunks.slice(i));
        parts.push({ done: [], failed: rest.map(id => ({ id, reason: e.message })) });
        break;
      }
    }
    const outcome = C.mergeOutcomes(parts);
    // a refused clip was usually decided or deleted elsewhere: learn its real state
    if (outcome.failed.length) await fetchItems(outcome.failed.map(f => f.id), true).catch(() => {});
    return outcome;
  }
  // Discards every clip still open in the expiring filter. The answer is applied to the queue as it is NOW: a tab change
  // during the requests rebuilt it from the server, and a write from the old snapshot would bring discarded clips back.
  async function discardRest() {
    const ids = batchIds();
    if (!ids.length || S.busy) return;
    const gen = S.gen;
    S.busy = true;
    renderPlayer();
    renderBatch();
    let outcome;
    try { outcome = await sendDiscards(ids); } finally { S.busy = false; }
    let retry = false;
    try {
      const text = C.batchText(outcome, lang);
      if (gen !== S.gen) { toast(text, null, UNDO_MS); poll(); return; }
      const stale = outcome.failed.filter(f => isGone(f.id) || (S.items[f.id] && S.items[f.id].review !== 'new')).map(f => f.id);
      const left = new Set(outcome.done.concat(stale)), selected = S.queue.selected;
      outcome.done.forEach(() => bump('discarded'));
      for (const id of left) if (id !== selected) S.queue = C.markDecided(S.queue, id);
      // the panel stays only when nothing was discarded and some clips remain to retry; every other outcome is a toast
      retry = !outcome.done.length && batchIds().some(id => !left.has(id));
      S.batch = retry ? { error: text, detail: [...new Set(outcome.failed.map(f => f.reason).filter(Boolean))].join('\n') } : null;
      if (!retry) toast(text, outcome.done.length ? { label: T('tab.discarded_short'), run: showDiscarded } : null, UNDO_MS);
      if (left.has(selected)) leave(selected); else renderAfterQueue();
      poll();
    } finally {
      renderPlayer();
      renderBatch();
      if (retry) ui.batchYes.focus({ preventScroll: true }); else refocus(true);
    }
  }
  function closeBatch() {
    S.batch = null;
    renderBatch();
    if (!ui.batchBtn.hidden) ui.batchBtn.focus({ preventScroll: true }); else refocus(true);
  }
  function showDiscarded() {
    S.tab = 'discarded';
    S.expiring = false;
    S.listOpen = false;
    load();
  }
  async function regenerate(id) {
    const item = id && S.items[id];
    if (!item || S.regen) return;
    const gen = S.gen;
    S.regen = id;
    S.err = null;
    renderPlayer();
    try {
      S.items[id] = await api('/live/inbox/' + id + '/regenerate', {});
      if (gen !== S.gen) return;
      const li = rows.get(id);
      if (li) fillRow(li);
      S.regen = null;
      const now = S.items[id];
      if (S.cat && S.cat !== (now.category || 'none')) leave(id); else renderAfterQueue();
      poll();
    } catch (e) {
      if (gen === S.gen) S.err = { id, text: T('regen.failed', { motivo: e.message.replace(/^No se pudo regenerar:\s*/, '') }), retry: () => regenerate(id) };
    } finally {
      S.regen = null;
      renderPlayer();
    }
  }

  // ---- copy and toasts
  function legacyCopy(text) {
    const back = document.activeElement, area = make('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.cssText = 'position:fixed;opacity:0';
    document.body.append(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { /* reported as not copied */ }
    area.remove();
    if (back && back.focus) back.focus({ preventScroll: true });
    return ok;
  }
  async function copyPost(id) {
    const item = id && S.items[id];
    if (!item || !(item.post_text || '').trim()) return;
    let ok = false;
    if (navigator.clipboard && window.isSecureContext) {
      try { await navigator.clipboard.writeText(item.post_text); ok = true; } catch (e) { /* try the older way */ }
    }
    toast(ok || legacyCopy(item.post_text) ? T('copy.done') : T('copy.failed'));
  }
  function toast(text, action, ms) {
    const box = make('div', 'toast');
    box.setAttribute('role', 'status');
    box.append(make('span', null, text));
    let timer = null;
    box.close = () => { clearTimeout(timer); box.remove(); };
    if (action) box.append(button('btn-text', action.label, () => { box.close(); action.run(); }));
    ui.toasts.append(box);
    timer = setTimeout(box.close, ms || 2500);
    return box;
  }

  // ---- keyboard
  function move(step) {
    const open = openIds().filter(id => !isGone(id)), at = open.indexOf(S.queue.selected);
    const target = open[at < 0 ? 0 : at + step];
    if (target) select(target, true);
  }
  function setHelp(show) {
    if (show === !ui.help.hidden) return;
    ui.help.hidden = !show;
    ui.helpBtn.setAttribute('aria-expanded', String(show));
    if (show) {
      helpBack = document.activeElement;
      ui.helpSwitch.checked = lettersOn();
      ui.helpSwitch.focus();
    } else {
      const back = helpBack && root.contains(helpBack) && !helpBack.hidden ? helpBack : null;
      helpBack = null;
      if (back) back.focus({ preventScroll: true }); else refocus(true);
    }
  }
  // Escape closes the innermost open panel; true when it closed one
  function closeTopPanel() {
    if (S.batch) { closeBatch(); return true; }
    if (!ui.help.hidden) { setHelp(false); return true; }
    if (!ui.healthBox.hidden) { ui.healthBtn.click(); ui.healthBtn.focus(); return true; }
    return false;
  }
  function onKey(e) {
    const t = e.target;
    if (e.key === 'Escape' && closeTopPanel()) { e.preventDefault(); return; }
    if (e.key === 'Enter' && t.classList && t.classList.contains('lv-row')) { rowClick(t.dataset.id); return; }
    const closest = sel => !!(t.closest && t.closest(sel));
    const action = C.shortcut(e, {
      inText: closest('input,textarea,select,[contenteditable=""],[contenteditable=true]'),
      inDialog: closest('dialog,[role=dialog],[role=alertdialog]') || !!document.querySelector('dialog[open]'),
      inPlayer: t === ui.video,
      enabled: lettersOn(),
    });
    if (!action || (action === 'play' && closest('button,a,summary'))) return;
    if (S.tab !== 'new' && action !== 'help') return;
    e.preventDefault();
    if (action === 'keep') decide('kept');
    else if (action === 'discard') decide('discarded');
    else if (action === 'copy') copyPost(S.queue.selected);
    else if (action === 'next') move(1);
    else if (action === 'prev') move(-1);
    else if (action === 'play') { if (ui.video.dataset.id) { if (ui.video.paused) ui.video.play().catch(() => {}); else ui.video.pause(); } }
    else if (action === 'help') setHelp(ui.help.hidden);
  }

  // ---- show and hide
  function open() {
    for (const id of OLD_VIEWS) {
      const view = $(id);
      if (!view) continue;
      view.hidden = true;
      view.querySelectorAll('video').forEach(video => video.pause());
    }
    document.querySelectorAll('.nav').forEach(item => item.classList.toggle('active', item === nav));
    root.hidden = false;
    window.scrollTo(0, 0);
    root.focus({ preventScroll: true });
    load();
    pollHealth();
  }
  function hide() {
    root.hidden = true;
    ui.video.pause();
    nav.classList.remove('active');
  }

  function mount() {
    const library = document.querySelector('button.nav[data-view="library"]'), creators = $('creators-view');
    if (!library || !creators || $('bandeja-view')) return;
    nav = make('button', 'nav');
    nav.type = 'button';
    nav.id = 'side-bandeja';
    nav.dataset.view = 'bandeja';
    const name = make('span');
    bind(name, 'inbox.title');
    name.className = 'lv-navlabel';
    name.dataset.i18n = 'off';
    nav.append('▤   ', name, ' ', make('span', 'lv-navcount num'));
    library.after(nav);
    creators.after(buildView());
    thumbs = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting && !entry.target.src) { entry.target.src = entry.target.dataset.src; thumbs.unobserve(entry.target); }
    });
    nav.addEventListener('click', open);
    const side = document.querySelector('aside.sidebar');
    if (side) side.addEventListener('click', e => {
      const item = e.target.closest && e.target.closest('.nav');
      // only a nav that switches the main view hides this one: Settings and Campaigns just open a dialog
      if (item && item !== nav && (item.dataset.view || item.id === 'nav-clip-editor') && !root.hidden) hide();
    }, true);
    // the sidebar gains buttons after load (the clip editor adds one after My clips): stay right after My clips
    if (side) new MutationObserver(() => { if (library.nextElementSibling !== nav) library.after(nav); }).observe(side, { childList: true });
    // the observer callback must not change layout itself: apply the width class on the next frame, only when it flips
    let narrowFrame = 0;
    new ResizeObserver(() => {
      if (narrowFrame) return;
      narrowFrame = requestAnimationFrame(() => {
        narrowFrame = 0;
        if (!root.clientWidth) return;
        const narrow = root.clientWidth < NARROW_PX;
        if (root.hasAttribute('data-narrow') !== narrow) { root.toggleAttribute('data-narrow', narrow); orderActions(narrow); renderState(); }
        fitVideo();
      });
    }).observe(root);
    window.addEventListener('resize', fitVideo);
    new MutationObserver(() => {
      const next = C.currentLang(null, document.documentElement.lang, true);
      if (next === lang) return;
      lang = next;
      root.lang = lang;
      applyLabels();
      rows.forEach(fillRow);
      stateKey = '';
      renderAll();
      renderLast();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
    applyLabels();
    renderAll();
    poll();
    setInterval(poll, POLL_MS);
    setInterval(() => { if (!root.hidden && !document.hidden) pollHealth(); }, HEALTH_MS);
  }

  window.Bandeja = { open: () => { if (nav) open(); }, count: () => S.newCount || 0 };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();

// Live settings: the "En vivo" tab of the settings dialog, and the inbox link, health pill and last titles of the live panel.
// Every string from the server or the user reaches the DOM through textContent or value, never as markup.
(function () {
  'use strict';
  const C = window.BandejaCore;
  if (!C) return;
  const $ = id => document.getElementById(id);
  const SPEECH_MODELS = ['default', 'tiny', 'base', 'small', 'medium', 'large-v3', 'large-v3-turbo'];
  const EXAMPLES = 3, RECENT = 3, SPEED_POLL_MS = 2000, ALERTS_POLL_MS = 3000, HEALTH_MS = 15000, COUNT_MS = 4000;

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
  let lang = C.currentLang(stored('pegao-lang'), document.documentElement.lang, false);
  const T = (key, vars) => C.t(key, lang, vars);
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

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

  // ---- labels that follow the language: a node and the key it shows, kept for the pane that is on screen
  let labels = [], current = null, generation = 0;       // a newer pane retires the polling loops of the older one
  const bind = (node, key, attr) => { labels.push({ node, key, attr }); return node; };
  const labelled = (tag, cls, key, attr) => bind(make(tag, cls), key, attr);
  function applyLabels() {
    for (const { node, key, attr } of labels) {
      if (attr) node.setAttribute(attr, T(key)); else node.textContent = T(key);
    }
  }

  // ---- health pill: the markup and classes of the inbox header
  const toneOf = tone => ['ok', 'warn', 'bad'].includes(tone) ? tone : 'neutral';
  function healthBlock() {
    const wrap = make('div', 'lv-health');
    const btn = button('lv-pillbtn', undefined, () => {
      box.hidden = !box.hidden;
      btn.setAttribute('aria-expanded', String(!box.hidden));
    });
    btn.setAttribute('aria-expanded', 'false');
    const pill = make('span', 'pill'), time = make('small', 'lv-refreshed num');
    btn.append(pill, time);
    const box = make('div', 'lv-healthbox'), list = make('ul');
    box.hidden = true;
    box.append(list);
    wrap.append(btn, box);
    let last = null;
    function paint(h) {
      if (h !== undefined) last = h;
      if (!last || !last.pill) {
        pill.dataset.tone = 'neutral';
        pill.textContent = T('health.checking');
        time.textContent = '';
        btn.removeAttribute('aria-label');
        return;
      }
      const tone = toneOf(last.pill.tone);
      const text = String(last.pill.text || '') + (last.pill.more > 0 ? ' · ' + T('health.more', { n: last.pill.more }) : '');
      const when = typeof last.refreshed === 'number' ? T('health.refreshed', { hora: C.clock(last.refreshed) }) : '';
      pill.dataset.tone = tone;
      pill.textContent = text;
      time.textContent = when;
      btn.setAttribute('aria-label', [T('tone.' + tone), text, when].filter(Boolean).join('. '));
      list.replaceChildren(...(last.rows || []).map(row => {
        const li = make('li');
        const rowTone = toneOf(row.tone);
        const rowPill = make('span', 'pill', T('tone.' + rowTone));
        rowPill.dataset.tone = rowTone;
        li.append(make('span', 'lv-rowname', String(row.name || '')), rowPill, make('span', 'lv-rowvalue', String(row.value || '')));
        return li;
      }));
    }
    return { node: wrap, paint };
  }

  // ---- live panel: Bandeja button, health pill and the last titles of the session
  let panel = null;
  function mountPanel() {
    const box = $('live-box');
    if (!box || panel) return;
    const bar = make('div', 'lv-root lv-inline lv-panelbar');
    bar.dataset.i18n = 'off';
    bar.lang = lang;
    const open = button('secondary', '', () => { if (window.Bandeja) window.Bandeja.open(); });
    const health = healthBlock();
    bar.append(open, health.node);
    box.before(bar);
    const grid = $('live-grid');
    if (grid) { grid.className = 'lv-root lv-inline lv-recent'; grid.lang = lang; grid.dataset.i18n = 'off'; }
    panel = { bar, open, health, grid, titles: [], shown: null, lastHealth: 0 };
    paintPanel();
    setInterval(panelTick, COUNT_MS);
    panelTick();
  }
  function paintPanel() {
    if (!panel) return;
    const n = window.Bandeja ? window.Bandeja.count() : 0;
    const text = T('live.open_inbox', { n });
    if (panel.shown !== text) { panel.shown = text; panel.open.textContent = text; }
    panel.health.paint();
  }
  async function panelTick() {
    if (!panel) return;
    paintPanel();
    // only while the live panel is on screen and the tab is in front
    if (document.hidden || !panel.bar.offsetParent || Date.now() - panel.lastHealth < HEALTH_MS) return;
    panel.lastHealth = Date.now();
    try { panel.health.paint(await api('/live/health')); } catch (e) { /* the pill keeps its last state */ }
  }
  // the session's last titles, newest first, as plain text
  function recent(clips) {
    if (!panel || !panel.grid) return;
    const titles = (Array.isArray(clips) ? clips : []).filter(c => c && typeof c.title === 'string' && c.title).slice(-RECENT).reverse().map(c => c.title);
    if (!titles.length) { panel.grid.replaceChildren(); return; }
    const list = make('ol', 'lv-recentlist');
    for (const title of titles) list.append(make('li', undefined, title));
    panel.grid.replaceChildren(make('p', 'lv-recenthead', T('live.recent')), list);
  }

  // ---- settings tab
  function languageChoices() {
    const out = [], seen = new Set(['', 'es', 'auto']);
    const source = $('language');
    const spanish = source && [...source.options].find(o => o.value === 'es');
    out.push(['es', spanish ? spanish.textContent : 'Español'], ['auto', null]);
    if (source) for (const o of source.options) if (!seen.has(o.value)) { seen.add(o.value); out.push([o.value, o.textContent]); }
    return out;
  }
  const idCounter = (() => { let n = 0; return () => 'lv-st-' + (++n); })();

  // a labelled control with room for the refusal the server may send for it; `input` is what takes the label, the hint and the focus
  function field(labelKey, control, input, errors, key, hintKey) {
    const row = make('div', 'lv-field'), id = idCounter();
    const label = labelled('label', 'lv-label', labelKey);
    input.id = id;
    label.htmlFor = id;
    row.append(label);
    if (hintKey) {
      const hint = labelled('p', 'lv-hint', hintKey);
      hint.id = id + '-hint';
      input.setAttribute('aria-describedby', hint.id);
      row.append(hint);
    }
    row.append(control, errorSlot(input, id, errors, key));
    return row;
  }
  function errorSlot(control, id, errors, key) {
    const slot = make('p', 'lv-error');
    slot.id = id + '-error';
    slot.hidden = true;
    slot.setAttribute('role', 'alert');
    errors[key] = { slot, control };
    return slot;
  }
  function switchRow(labelKey, checked, errors, key) {
    const label = make('label', 'lv-switch'), input = make('input');
    input.type = 'checkbox';
    input.checked = !!checked;
    label.append(input, labelled('span', undefined, labelKey));
    const row = make('div', 'lv-field');
    row.append(label, errorSlot(input, idCounter(), errors, key));
    return { row, input };
  }
  function section(titleKey) {
    const node = make('section', 'lv-section');
    node.append(labelled('h3', 'lv-h3', titleKey));
    return node;
  }

  // keywords as removable tags; Enter, comma or leaving the box commits what was typed
  function tagInput(initial) {
    const box = make('div', 'lv-tags');
    const chips = make('ul', 'lv-taglist');
    const input = make('input', 'lv-input lv-taginput');
    input.type = 'text';
    input.autocomplete = 'off';
    let tags = initial.slice();      // the stored words as they are; only typed text goes through the parser
    function paint() {
      chips.replaceChildren(...tags.map(tag => {
        const li = make('li', 'lv-tag');
        const remove = button('lv-tagx', '×', () => { tags = tags.filter(t => t !== tag); paint(); input.focus(); });
        remove.setAttribute('aria-label', T('settings.keyword_remove', { palabra: tag }));
        li.append(make('span', undefined, tag), remove);
        return li;
      }));
    }
    function commit(text) {
      tags = C.parseTags(tags.concat(text).join('\n'));
      input.value = '';
      paint();
    }
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); commit(input.value); }
    });
    input.addEventListener('paste', e => {
      const text = e.clipboardData && e.clipboardData.getData('text');
      if (text && /[,\n]/.test(text)) { e.preventDefault(); commit(input.value + text); }
    });
    input.addEventListener('blur', () => commit(input.value));
    box.append(chips, input);
    paint();
    bindRelabel(paint);
    return { box, input, value: () => { commit(input.value); return tags.slice(); } };
  }
  const relabelers = [];
  const bindRelabel = fn => relabelers.push(fn);

  // alerts: the three steps, the QR behind a button, and the state the server keeps
  function alertsBlock(wrap, mine) {
    const node = section('settings.alerts_section');
    const steps = make('div', 'lv-steps');
    for (const key of ['settings.alerts_step1', 'settings.alerts_step2', 'settings.alerts_step3']) steps.append(labelled('p', undefined, key));
    const code = make('div', 'lv-code');
    code.hidden = true;
    const image = make('img', 'lv-qr');
    image.width = image.height = 180;
    bind(image, 'settings.code_image', 'alt');
    const topic = make('span', 'lv-topic');
    const topicLine = make('p');
    topicLine.append(labelled('span', undefined, 'settings.code_topic'), document.createTextNode(' '), topic);
    code.append(image, topicLine, labelled('p', 'lv-hint', 'settings.code_note'));
    const state = make('p', 'lv-status');
    state.setAttribute('role', 'status');
    state.setAttribute('aria-live', 'polite');
    const show = bind(button('secondary', undefined, onShow), 'settings.show_code');
    const send = bind(button('secondary', undefined, () => act('/live/alerts/test')), 'settings.alerts_send');
    const got = bind(button('secondary', undefined, () => act('/live/alerts/received')), 'settings.alerts_received');
    got.hidden = true;
    const actions = make('div', 'lv-btnrow');
    actions.append(show, send, got);
    node.append(steps, actions, code, state, labelled('p', 'lv-hint', 'settings.alerts_pc_off'));

    function paint(s) {
      state.textContent = s && typeof s.text === 'string' ? s.text : '';
      got.hidden = !(s && s.state === 'sent');
    }
    async function refresh() {
      try { paint(await api('/live/alerts')); } catch (e) { state.textContent = T('settings.alerts_unread'); }
    }
    async function act(path) {
      try { paint(await api(path, {})); } catch (e) { state.textContent = T('settings.alerts_failed'); }
    }
    async function onShow() {
      if (!code.hidden) { hideCode(); return; }
      try {
        const c = await api('/live/alerts/code', {});
        // an image cannot run script, so the SVG from the server is shown as one; the inline form has no namespace, which a standalone image needs
        image.hidden = !c.qr;
        if (c.qr) image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(/^<svg[^>]*\sxmlns=/.test(c.qr) ? c.qr : c.qr.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"'));
        topic.textContent = c.topic;
        code.hidden = false;
        show.dataset.shown = '1';
        show.textContent = T('settings.hide_code');
      } catch (e) { state.textContent = T('settings.code_failed'); }
    }
    function hideCode() {
      code.hidden = true;
      image.removeAttribute('src');
      topic.textContent = '';
      delete show.dataset.shown;
      show.textContent = T('settings.show_code');
    }
    bindRelabel(() => { if (show.dataset.shown) show.textContent = T('settings.hide_code'); });
    refresh();
    const timer = setInterval(() => {
      if (mine !== generation || !wrap.isConnected) clearInterval(timer);
      else if (!document.hidden) refresh();
    }, ALERTS_POLL_MS);
    return node;
  }

  // the speed test: one line per model with a stored result, plus the chosen model, and the button that measures
  function speedLine(model, result) {
    const name = model === 'default' ? T('settings.model_default') : model;
    if (!result) return name + ': ' + T('settings.not_measured');
    const verdict = result.void ? T('settings.speed_void') : result.ok ? T('settings.speed_ok') : T('settings.speed_slow');
    return T('settings.tested_model', { modelo: name }) + ': ' + verdict;
  }

  function build(wrap, view, notice) {
    const mine = ++generation, errors = {}, base = JSON.parse(JSON.stringify(view));
    base.speed = base.speed || {};
    labels = [];
    relabelers.length = 0;
    current = wrap;
    wrap.replaceChildren();

    // Clips
    const clips = section('settings.clips');
    const language = make('select', 'lv-input');
    const choices = languageChoices();
    if (!choices.some(([value]) => value === view.language)) choices.push([view.language, view.language]);
    for (const [value, text] of choices) {
      const option = make('option', undefined, text === null ? T('settings.language_auto') : text);
      option.value = value;
      if (text === null) bind(option, 'settings.language_auto');
      language.append(option);
    }
    language.value = view.language;
    const wholepass = switchRow('settings.ai_pass', view.wholepass, errors, 'wholepass');
    clips.append(field('settings.default_language', language, language, errors, 'language'), wholepass.row);

    // What to look for
    const look = section('settings.keywords_section');
    const tags = tagInput(view.keywords);
    look.append(field('settings.keywords', tags.box, tags.input, errors, 'keywords', 'settings.keywords_hint'));

    // Post text
    const post = section('settings.post_section');
    const style = view.post_style || { on: false, instruction: '', examples: [] };
    const mimic = switchRow('settings.mimic_style', style.on, errors, 'style_on');
    const instruction = make('textarea', 'lv-input');
    instruction.rows = 3;
    instruction.maxLength = 500;
    instruction.value = style.instruction || '';
    const examples = Array.from({ length: EXAMPLES }, (_, i) => {
      const area = make('textarea', 'lv-input');
      area.rows = 2;
      area.maxLength = 600;
      area.value = (style.examples || [])[i] || '';
      return area;
    });
    const exampleBox = make('div', 'lv-examples');
    exampleBox.append(...examples);
    const nameExamples = () => examples.forEach((area, i) => area.setAttribute('aria-label', T('settings.example_n', { n: i + 1 })));
    bindRelabel(nameExamples);
    post.append(mimic.row, field('settings.instruction', instruction, instruction, errors, 'instruction', 'settings.instruction_hint'),
      field('settings.examples', exampleBox, examples[0], errors, 'examples'));

    // This PC
    const pc = section('settings.pc_section');
    const model = make('select', 'lv-input');
    for (const name of SPEECH_MODELS) {
      const option = make('option', undefined, name === 'default' ? T('settings.model_default') : name);
      option.value = name;
      if (name === 'default') bind(option, 'settings.model_default');
      model.append(option);
    }
    model.value = view.model;
    const rolling = switchRow('settings.rolling', view.transcript, errors, 'transcript');
    const speed = make('div', 'lv-speed');
    const speedList = make('ul', 'lv-speedlist');
    const speedState = make('p', 'lv-status');
    speedState.setAttribute('role', 'status');
    const measure = bind(button('secondary', undefined, onMeasure), 'settings.speed_test');
    speed.append(measure, speedList, speedState);
    const cap = make('input', 'lv-input');
    cap.type = 'number';
    cap.min = '0';
    cap.max = '100000';
    cap.step = '1';
    cap.inputMode = 'numeric';
    cap.value = String(view.ai_daily_cap);
    pc.append(field('settings.speech_model', model, model, errors, 'model'), rolling.row, speed,
      field('settings.ai_cap', cap, cap, errors, 'ai_daily_cap', 'settings.ai_cap_hint'));

    function paintSpeed(results) {
      const models = SPEECH_MODELS.filter(m => results[m] || m === model.value);
      speedList.replaceChildren(...models.map(m => make('li', undefined, speedLine(m, results[m]))));
    }
    async function watchSpeed() {
      measure.disabled = true;
      speedState.textContent = T('settings.measuring');
      let failure = '';
      try {
        for (;;) {
          const s = await api('/live/speed-test');
          if (!s.running) { failure = s.error || ''; break; }
          await sleep(SPEED_POLL_MS);
          if (mine !== generation) return;
        }
        const fresh = await api('/live/settings');
        if (mine !== generation) return;
        // a passing or failing test may have flipped continuous transcription: follow it unless it was edited
        if (rolling.input.checked === base.transcript) rolling.input.checked = fresh.transcript;
        base.transcript = fresh.transcript;
        base.speed = fresh.speed;
        paintSpeed(fresh.speed);
      } catch (e) { failure = e.message; }
      measure.disabled = false;
      speedState.textContent = failure ? T('settings.measure_failed', { motivo: failure }) : '';
    }
    async function onMeasure() {
      speedState.textContent = '';
      try { await api('/live/speed-test', { model: model.value }); } catch (e) { speedState.textContent = T('settings.measure_failed', { motivo: e.message }); return; }
      watchSpeed();
    }
    model.addEventListener('change', () => paintSpeed(base.speed));
    bindRelabel(() => paintSpeed(base.speed));
    paintSpeed(base.speed);
    if (view.speed_running) watchSpeed();

    // Save
    const save = bind(button('primary', undefined, onSave), 'settings.save');
    const status = make('p', 'lv-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    if (notice) status.textContent = notice;
    const foot = make('div', 'lv-btnrow lv-savebar');
    foot.append(save, status);

    // one fieldset around the whole form: disabling it while a save is in flight freezes every control at once
    const form = make('fieldset', 'lv-fieldset');
    form.append(clips, look, post, alertsBlock(wrap, mine), pc, foot);
    wrap.append(form);
    applyLabels();
    relabelers.forEach(fn => fn());

    function changes() {
      const out = {}, was = base.post_style || { on: false, instruction: '', examples: [] };
      if (language.value !== base.language) out.language = language.value;
      if (wholepass.input.checked !== base.wholepass) out.wholepass = wholepass.input.checked;
      if (rolling.input.checked !== base.transcript) out.transcript = rolling.input.checked;
      const words = tags.value();
      if (JSON.stringify(words) !== JSON.stringify(base.keywords)) out.keywords = words;
      const capText = cap.value.trim();
      const capValue = capText === '' ? 0 : Number(capText);
      if (capValue !== base.ai_daily_cap) out.ai_daily_cap = capValue;
      if (model.value !== base.model) out.model = model.value;
      const given = {}, picked = examples.map(a => a.value.trim()).filter(Boolean);
      if (mimic.input.checked !== was.on) given.on = mimic.input.checked;
      if (instruction.value.trim() !== (was.instruction || '')) given.instruction = instruction.value;
      if (JSON.stringify(picked) !== JSON.stringify(was.examples || [])) given.examples = examples.map(a => a.value);
      if (Object.keys(given).length) out.post_style = given;
      return out;
    }
    function clearErrors() {
      for (const { slot, control } of Object.values(errors)) {
        slot.hidden = true;
        slot.textContent = '';
        control.removeAttribute('aria-invalid');
      }
    }
    function showError(named, text) {
      named.slot.textContent = text;
      named.slot.hidden = false;
      named.control.setAttribute('aria-invalid', 'true');
      named.control.setAttribute('aria-describedby', named.slot.id);
      named.control.focus();
      status.textContent = '';
    }
    async function onSave() {
      clearErrors();
      // a half-typed number reads as an empty field, which would save "off": refuse instead
      if (cap.validity.badInput) { showError(errors.ai_daily_cap, T('settings.ai_cap_invalid')); return; }
      const body = changes();
      if (!Object.keys(body).length) { status.textContent = T('settings.no_changes'); return; }
      const was = document.activeElement;
      form.disabled = true;
      status.textContent = T('settings.saving');
      try {
        const fresh = await api('/live/settings', body);
        if (mine !== generation) return;
        // the live panel starts new sessions in the language chosen here
        if ('language' in body) syncLiveLanguage(fresh.language);
        build(wrap, fresh, T('settings.saved'));
      } catch (e) {
        form.disabled = false;
        if (was && was !== document.body && form.contains(was)) was.focus();
        const named = e.status === 400 ? errors[C.settingsErrorField(e.message)] : null;
        if (named) showError(named, e.message);
        else status.textContent = T('settings.save_failed', { motivo: e.message });
      }
    }
  }

  function syncLiveLanguage(value) {
    const select = $('live-language');
    if (select && [...select.options].some(o => o.value === value)) select.value = value;
  }

  async function render(host) {
    const mine = ++generation;
    host.replaceChildren();
    const wrap = make('div', 'lv-root lv-settings');
    wrap.dataset.i18n = 'off';
    wrap.lang = lang;
    const loading = make('div', 'skeleton lv-loading');
    loading.setAttribute('role', 'status');
    labels = [];
    bind(loading, 'settings.loading', 'aria-label');
    wrap.append(loading);
    host.append(wrap);
    current = wrap;
    applyLabels();
    let view;
    try { view = await api('/live/settings'); } catch (e) {
      if (mine !== generation || !wrap.isConnected) return;
      const box = make('div', 'error-box');
      box.setAttribute('role', 'alert');
      labels = [];
      const retry = bind(button('secondary lv-errorretry', undefined, () => render(host)), 'action.retry');
      box.append(bind(make('p'), 'settings.load_failed'), retry);
      wrap.replaceChildren(box);
      applyLabels();
      return;
    }
    if (mine !== generation || !wrap.isConnected) return;
    build(wrap, view);
  }

  new MutationObserver(() => {
    lang = C.currentLang(stored('pegao-lang'), document.documentElement.lang, true);
    if (current && current.isConnected) { current.lang = lang; applyLabels(); relabelers.forEach(fn => fn()); }
    if (panel) { panel.shown = null; panel.bar.lang = lang; if (panel.grid) panel.grid.lang = lang; }
    paintPanel();
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });

  window.LiveSettings = { render, recent };
  const start = () => { mountPanel(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

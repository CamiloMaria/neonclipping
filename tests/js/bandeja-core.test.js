'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const core = require('../../bandeja-core.js');

const ctx = { inText: false, inDialog: false, inPlayer: false, enabled: true };
const ev = (key, extra) => Object.assign({ key, ctrlKey: false, metaKey: false, altKey: false, repeat: false }, extra);

test('queue advances by id after a decision', () => {
  let q = core.createQueue(['a', 'b', 'c', 'd']);
  assert.equal(q.selected, 'a');
  assert.deepEqual(q.pending, []);
  assert.deepEqual(q.decided, []);
  assert.equal(core.createQueue([]).selected, null);
  q = core.markDecided(q, 'a');
  assert.deepEqual(q.ids, ['a', 'b', 'c', 'd']);
  assert.deepEqual(q.decided, ['a']);
  assert.equal(core.nextAfter(q, 'a'), 'b');
  q = core.markDecided(q, 'c');
  assert.equal(core.nextAfter(q, 'b'), 'd');
  const last = core.markDecided(core.createQueue(['a', 'b', 'c', 'd']), 'd');
  assert.equal(core.nextAfter(last, 'd'), 'c');
});

test('undo puts a decided clip back in its place', () => {
  let q = core.markDecided(core.markDecided(core.createQueue(['a', 'b', 'c']), 'a'), 'b');
  const u = core.markUndecided(q, 'a');
  assert.deepEqual(u.decided, ['b']);
  assert.deepEqual(u.ids, ['a', 'b', 'c']);
  assert.equal(core.nextAfter(core.markUndecided(q, 'b'), 'a'), 'b');
  assert.deepEqual(core.markUndecided(q, 'zz').decided, ['a', 'b']);
  assert.deepEqual(q.decided, ['a', 'b']);
});

test('deciding the last row selects the previous undecided', () => {
  let q = core.createQueue(['a', 'b', 'c']);
  q = core.markDecided(q, 'b');
  q = core.markDecided(q, 'c');
  assert.equal(core.nextAfter(q, 'c'), 'a');
  q = core.markDecided(q, 'a');
  assert.equal(core.nextAfter(q, 'a'), null);
});

test('arrivals never move the selected row or reorder', () => {
  const q = core.createQueue(['a', 'b', 'c']);
  const r = core.arrivals(q, ['z', 'a', 'y', 'z', 'b']);
  assert.deepEqual(r.ids, ['a', 'b', 'c']);
  assert.equal(r.selected, 'a');
  assert.deepEqual(r.pending, ['z', 'y']);
  assert.deepEqual(core.arrivals(r, ['y', 'x']).pending, ['z', 'y', 'x']);
  assert.deepEqual(q.pending, []);
});

test('merge appends pending in server order', () => {
  let q = core.createQueue(['a', 'b']);
  q = core.arrivals(q, ['y', 'z']);
  const m = core.mergeArrivals(q, ['z', 'a', 'y', 'b']);
  assert.deepEqual(m.ids, ['a', 'b', 'z', 'y']);
  assert.deepEqual(m.pending, []);
  assert.equal(m.selected, 'a');
  const gone = core.mergeArrivals(q, ['y', 'a', 'b']);
  assert.deepEqual(gone.ids, ['a', 'b', 'y']);
  assert.deepEqual(gone.pending, []);
});

test('position counts undecided only', () => {
  let q = core.createQueue(['a', 'b', 'c', 'd']);
  assert.deepEqual(core.position(q), { index: 1, total: 4 });
  q = core.markDecided(q, 'a');
  q = { ...q, selected: 'c' };
  assert.deepEqual(core.position(q), { index: 2, total: 3 });
  assert.deepEqual(core.position(core.createQueue([])), { index: 0, total: 0 });
  const odd = core.markDecided({ ...core.createQueue(['a', 'b']), selected: 'b' }, 'b');
  assert.deepEqual(core.position(odd), { index: 0, total: 1 });
});

test('shortcut ignores modifiers, repeat, text fields, dialogs, player and the off switch', () => {
  const map = { g: 'keep', d: 'discard', c: 'copy', j: 'next', ArrowDown: 'next', k: 'prev', ArrowUp: 'prev', ' ': 'play', '?': 'help' };
  for (const [key, action] of Object.entries(map)) assert.equal(core.shortcut(ev(key), ctx), action, key);
  assert.equal(core.shortcut(ev('G'), ctx), 'keep');
  assert.equal(core.shortcut(ev('x'), ctx), null);
  for (const key of Object.keys(map)) {
    for (const m of ['ctrlKey', 'metaKey', 'altKey', 'repeat']) assert.equal(core.shortcut(ev(key, { [m]: true }), ctx), null, key + m);
    for (const f of ['inText', 'inDialog', 'inPlayer']) assert.equal(core.shortcut(ev(key), { ...ctx, [f]: true }), null, key + f);
  }
  // the off switch (false or missing) turns only the single letters off
  for (const off of [{ ...ctx, enabled: false }, {}, { inText: false, inDialog: false, inPlayer: false }]) {
    for (const key of ['g', 'd', 'c', 'j', 'k']) assert.equal(core.shortcut(ev(key), off), null, key);
    for (const key of ['ArrowDown', 'ArrowUp', ' ', '?']) assert.equal(core.shortcut(ev(key), off), map[key], key);
  }
  assert.equal(core.shortcut(ev('g'), {}), null);
  assert.equal(core.shortcut(ev('g'), null), null);
});

test('expiry text appears only within 12 h', () => {
  const now = 1000000, h = 3600;
  assert.equal(core.expiryText({ expires_at: now + 3 * h }, now, 'es'), 'Se borra en 3 h');
  assert.equal(core.expiryText({ expires_at: now + 12 * h }, now, 'es'), 'Se borra en 12 h');
  assert.equal(core.expiryText({ expires_at: now + 12 * h + 1 }, now, 'es'), null);
  assert.equal(core.expiryText({ expires_at: now + 90 }, now, 'es'), 'Se borra en 1 h');
  assert.equal(core.expiryText({ expires_at: null }, now, 'es'), null);
  assert.equal(core.expiryText({}, now, 'es'), null);
  const real = 1790000000;
  assert.equal(core.expiryText({ expires_at: real + 3 * h }, real, 'es'), 'Se borra en 3 h');
  assert.equal(core.expiryText({ expires_at: (real + 3 * h) * 1000 }, real * 1000, 'es'), null);
  assert.equal(core.expiryText({ expires_at: now + h }, undefined, 'es'), null);
  assert.match(core.expiryText({ expires_at: now + 3 * h }, now, 'en'), /3 h/);
});

test('null category reads Sin categoría', () => {
  assert.equal(core.categoryLabel(null, 'es'), 'Sin categoría');
  assert.equal(core.categoryLabel('gracioso', 'es'), 'Gracioso');
  assert.equal(core.categoryLabel('acción', 'es'), 'Acción');
  assert.notEqual(core.categoryLabel(null, 'en'), 'Sin categoría');
});

test('every key has es and en', () => {
  const keys = Object.keys(core.strings);
  assert.ok(keys.length > 30);
  const ph = s => (s.match(/\{\w+\}/g) || []).sort().join();
  for (const k of keys) {
    const { es, en } = core.strings[k];
    assert.equal(typeof es, 'string', k);
    assert.equal(typeof en, 'string', k);
    assert.ok(es && en, k);
    assert.equal(ph(es), ph(en), k);
  }
  assert.equal(core.t('inbox.empty_new', 'es'), 'No hay clips por revisar. Empieza un directo en En vivo.');
  assert.equal(core.t('inbox.empty_wait', 'es', { hora: '14:30' }), 'Todavía no hay clips. El próximo repaso con IA es a las 14:30.');
  assert.equal(core.t('inbox.all_done', 'es', { n: 7, m: 2 }), 'Revisaste todo. 7 clips hoy, 2 guardados.');
  assert.equal(core.t('inbox.load_failed', 'es'), 'No se pudo cargar la Bandeja.');
  assert.equal(core.t('inbox.save_failed', 'es'), 'No se guardó. Revisa la conexión.');
  assert.equal(core.t('clip.gone', 'es'), 'Este clip ya no existe');
  assert.equal(core.t('clip.provisional_title', 'es'), 'Título provisional');
  assert.equal(core.t('copy.failed', 'es'), 'No se pudo copiar');
  assert.equal(core.t('copy.done', 'es'), 'Copiado');
  assert.equal(core.t('regen.failed', 'es', { motivo: 'sin cupo' }), 'No se pudo regenerar: sin cupo');
  assert.equal(core.t('inbox.empty_kept', 'es'), 'Todavía no guardaste clips hoy.');
  assert.equal(core.t('inbox.empty_discarded', 'es'), 'No hay descartes recientes.');
  assert.equal(core.t('inbox.empty_filter', 'es'), 'Este filtro no tiene clips');
  assert.equal(core.t('inbox.new_clips', 'es', { n: 3 }), '3 clips nuevos · Mostrar');
  assert.equal(core.t('inbox.last_kept', 'es', { titulo: 'Hola' }), 'Último guardado: Hola');
  assert.equal(core.t('phone.hold_copy', 'es'), 'Mantén pulsado para copiar');
  assert.equal(core.t('inbox.kept_next', 'es', { frase: 'otro clip' }), 'Guardado. Siguiente: otro clip');
  assert.equal(core.t('cat.none', 'es'), 'Sin categoría');
  const more = [
    ['inbox.counts', 'es', { n: 3, m: 4 }, '3 nuevos · 4 revisados hoy'], ['tab.kept', 'es', {}, 'Guardados de hoy'],
    ['tab.discarded', 'es', {}, 'Descartados (10 min)'], ['action.copy', 'es', {}, 'Copiar texto'], ['action.download', 'es', {}, 'Descargar MP4'],
    ['clip.post_text', 'es', {}, 'Texto para publicar'], ['filter.expiring', 'es', { n: 5 }, '5 clips se borran hoy'],
    ['filter.expiring', 'en', { n: 5 }, '5 clips expiring today'], ['phone.card', 'es', { n: 2 }, '📥 Bandeja · 2 nuevos'],
    ['live.open_inbox', 'es', { n: 4 }, 'Abrir Bandeja (4 nuevos)'], ['creator.language_pc', 'es', {}, 'Como la PC'],
    ['creator.language_auto', 'es', {}, 'Automático'], ['creator.language', 'es', {}, 'Idioma'],
  ];
  for (const [k, lang, vars, want] of more) assert.equal(core.t(k, lang, vars), want, k + lang);
  assert.equal(core.t('no.such.key', 'es'), 'no.such.key');
  assert.equal(core.t('copy.done', 'xx'), 'Copiado');
});

test('language reads the stored choice first, html lang after a change', () => {
  assert.equal(core.currentLang('en', 'es', false), 'en');
  assert.equal(core.currentLang('es', 'en', false), 'es');
  assert.equal(core.currentLang(null, 'en', false), 'es');
  assert.equal(core.currentLang(undefined, 'en-US', false), 'es');
  assert.equal(core.currentLang('en', 'es', true), 'es');
  assert.equal(core.currentLang('es', 'en-GB', true), 'en');
  assert.equal(core.currentLang('es', '', true), 'es');
});

test('row meta joins category, length and source', () => {
  const item = { category: 'morbo', duration: 41.6, origin: 'spike' };
  assert.equal(core.clipMeta(item, 'es'), 'Morbo · 0:42 · Pico del chat');
  assert.equal(core.clipMeta({ category: null, duration: 75, origin: 'whole' }, 'es'), 'Sin categoría · 1:15 · Repaso con IA');
  assert.equal(core.clipMeta({ category: 'otro', duration: null, origin: null }, 'en'), 'Other');
  assert.equal(core.durationText(59.6), '1:00');
  assert.equal(core.durationText(-1), '');
});

test('clock reads local hours and minutes', () => {
  assert.equal(core.clock(new Date(2026, 11, 5, 9, 7).getTime() / 1000), '09:07');
  assert.equal(core.clock(null), '');
  assert.equal(core.clock(NaN), '');
});

test('post text marks hashtag-only lines', () => {
  const lines = core.postLines('Titulo #no\n\nDescripcion\n\n#uno #dos');
  assert.deepEqual(lines.map(l => l.tags), [false, false, false, false, true]);
  assert.equal(lines[4].text, '#uno #dos');
  assert.deepEqual(core.postLines(null), [{ text: '', tags: false }]);
});

test('clock with day shows the day only when the moment is not today', () => {
  const at = new Date(2026, 11, 3, 13, 57).getTime() / 1000;          // Thursday
  const sameDay = new Date(2026, 11, 3, 18, 0).getTime() / 1000;
  const twoDays = new Date(2026, 11, 5, 9, 0).getTime() / 1000;
  const longAgo = new Date(2026, 10, 20, 9, 0).getTime() / 1000;
  assert.equal(core.clockWithDay(at, sameDay, 'es'), '13:57');
  assert.match(core.clockWithDay(at, twoDays, 'es'), /^jue\.? 13:57$/);
  assert.equal(core.clockWithDay(at, twoDays, 'en'), 'Thu 13:57');
  assert.match(core.clockWithDay(at, longAgo, 'en'), /^(Dec 3|3 Dec) 13:57$/);
  assert.equal(core.clockWithDay(null, twoDays, 'es'), '');
});

test('batch discard text names the count of each side', () => {
  const out = core.batchOutcome({ done: ['a', 'b', 'x', 3], failed: [{ id: 'c', reason: 'Ya está guardado' }, { id: 'd' }, null] });
  assert.deepEqual(out.done, ['a', 'b', 'x']);
  assert.deepEqual(out.failed, [{ id: 'c', reason: 'Ya está guardado' }, { id: 'd', reason: '' }]);
  assert.equal(core.batchText(out, 'es'), '3 clips descartados, 2 no se pudieron descartar');
  assert.equal(core.batchText(out, 'en'), '3 clips discarded, 2 could not be discarded');
  assert.equal(core.batchText({ done: ['a', 'b', 'c', 'd'], failed: [] }, 'es'), '4 clips descartados');
  assert.equal(core.batchText({ done: [], failed: [{ id: 'a', reason: '' }, { id: 'b', reason: '' }] }, 'es'), 'No se pudieron descartar 2 clips');
  assert.deepEqual(core.batchOutcome(null), { done: [], failed: [] });
  assert.deepEqual(core.batchOutcome({ done: 'x', failed: {} }), { done: [], failed: [] });
});

test('batch discard goes out in chunks the server accepts and the answers merge', () => {
  const ids = Array.from({ length: 1201 }, (_, i) => 'id' + i);
  const chunks = core.batchChunks(ids);
  assert.deepEqual(chunks.map(c => c.length), [500, 500, 201]);
  assert.deepEqual([].concat(...chunks), ids);
  assert.deepEqual(core.batchChunks([]), []);
  assert.deepEqual(core.batchChunks(ids.slice(0, 500)).map(c => c.length), [500]);
  const merged = core.mergeOutcomes([
    { done: ['a', 'b'], failed: [{ id: 'c', reason: 'x' }] }, { done: ['d'], failed: [] }, { done: [], failed: [{ id: 'e', reason: 'y' }, { id: 'f', reason: 'y' }] },
  ]);
  assert.deepEqual(merged.done, ['a', 'b', 'd']);
  assert.deepEqual(merged.failed.map(f => f.id), ['c', 'e', 'f']);
  assert.equal(core.batchText(merged, 'es'), '3 clips descartados, 3 no se pudieron descartar');
  assert.deepEqual(core.mergeOutcomes([]), { done: [], failed: [] });
});

test('a count of exactly one picks the singular copy, in both languages', () => {
  const pairs = [
    ['inbox.new_clips', '1 clip nuevo · Mostrar', '1 new clip · Show'], ['inbox.new_clips_announce', '1 clip nuevo', '1 new clip'],
    ['filter.expiring', '1 clip se borra hoy', '1 clip expiring today'], ['batch.done', '1 clip descartado', '1 clip discarded'],
    ['batch.failed', 'No se pudo descartar 1 clip', 'Could not discard 1 clip'],
    ['batch.confirm', '¿Descartar 1 clip? Podrás deshacerlo durante 10 min.', 'Discard 1 clip? You can undo for 10 min.'],
  ];
  for (const [key, es, en] of pairs) {
    assert.equal(core.t(key, 'es', { n: 1 }), es, key);
    assert.equal(core.t(key, 'en', { n: 1 }), en, key);
    assert.match(core.t(key, 'es', { n: 2 }), /clips/, key);
    assert.match(core.t(key, 'es', { n: 0 }), /clips/, key);
  }
  assert.equal(core.t('inbox.counts', 'es', { n: 1, m: 1 }), '1 nuevos · 1 revisados hoy');      // no singular variant: unchanged
  for (const key of Object.keys(core.strings).filter(k => k.endsWith('_one'))) assert.ok(core.strings[key.slice(0, -4)], key + ' has a base key');
});

test('keyword tags split on comma or newline, trim, drop empties and dedupe keeping the first spelling', () => {
  assert.deepEqual(core.parseTags('  morbo , Gracioso\n\n,, en vivo  ,\n'), ['morbo', 'Gracioso', 'en vivo']);
  assert.deepEqual(core.parseTags('Morbo, morbo, MORBO, otro, OTRO'), ['Morbo', 'otro']);
  assert.deepEqual(core.parseTags(''), []);
  assert.deepEqual(core.parseTags(null), []);
  assert.deepEqual(core.parseTags(' ,\n , '), []);
});

test('a keyword is cut at 40 characters and the cut word still dedupes', () => {
  const long = 'a'.repeat(45);
  assert.deepEqual(core.parseTags(long), ['a'.repeat(40)]);
  assert.deepEqual(core.parseTags(long + ',' + 'A'.repeat(41)), ['a'.repeat(40)]);
  assert.equal(core.parseTags('b'.repeat(39) + ' ' + 'c')[0], 'b'.repeat(39));      // a cut that ends on a space leaves no trailing space
  assert.equal(core.parseTags('x'.repeat(40))[0].length, 40);
  assert.equal(core.parseTags(Array.from({ length: 60 }, (_, i) => 'w' + i).join(',')).length, 60);      // the count is the server's to refuse
});

test('the cut counts characters, so an emoji is never split', () => {
  const emoji = '\u{1F600}';
  assert.deepEqual(core.parseTags('a'.repeat(39) + emoji), ['a'.repeat(39) + emoji]);
  const cut = core.parseTags('a'.repeat(39) + emoji + emoji)[0];
  assert.equal(cut, 'a'.repeat(39) + emoji);
  assert.equal(Array.from(cut).length, 40);
  assert.doesNotMatch(cut, /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/);      // no lone surrogate
});

test('a settings refusal is matched to the field it names', () => {
  const cases = [
    ['Idioma: elige Automático o un idioma de la lista.', 'language'],
    ['Pasada completa: debe ser sí o no.', 'wholepass'],
    ['Transcripción continua: debe ser sí o no.', 'transcript'],
    ['Palabras clave: máximo 50, de 1 a 40 caracteres cada una.', 'keywords'],
    ['Tope diario de IA: un número entero de 0 a 100000 (0 lo apaga).', 'ai_daily_cap'],
    ['Modelo: elige uno de la lista.', 'model'],
    ['Estilo del post: activado debe ser sí o no.', 'style_on'],
    ['Instrucción del estilo: texto de hasta 500 caracteres.', 'instruction'],
    ['Ejemplos del estilo: hasta 3, de 600 caracteres cada uno.', 'examples'],
  ];
  for (const [message, field] of cases) assert.equal(core.settingsErrorField(message), field, message);
  assert.equal(core.settingsErrorField('HTTP 500'), null);
  assert.equal(core.settingsErrorField(undefined), null);
});

test('every new settings and panel string has both languages and the count ones a singular', () => {
  for (const key of Object.keys(core.strings).filter(k => /^(settings|live|creator)\./.test(k))) {
    assert.ok(core.strings[key].es && core.strings[key].en, key);
  }
  assert.equal(core.t('live.open_inbox', 'es', { n: 1 }), 'Abrir Bandeja (1 nuevo)');
  assert.equal(core.t('live.open_inbox', 'es', { n: 3 }), 'Abrir Bandeja (3 nuevos)');
  assert.equal(core.t('live.open_inbox', 'es', { n: 0 }), 'Abrir Bandeja (0 nuevos)');
});

test('a refresh answer is dropped when a reload or a local decision happened while it waited', () => {
  const state = { gen: 3, local: 7, busy: false };
  const saved = { gen: state.gen, local: state.local };
  assert.equal(core.staleAnswer(saved, state), false);
  assert.equal(core.staleAnswer(saved, { ...state, gen: 4 }), true, 'a reload started');
  assert.equal(core.staleAnswer(saved, { ...state, local: 8 }), true, 'a keep, discard or undo started or ended');
  assert.equal(core.staleAnswer(saved, { ...state, busy: true }), true, 'a decision is in flight');
  assert.equal(core.staleAnswer({ gen: 3, local: 8 }, { gen: 3, local: 8, busy: false }), false, 'a poll that began after the decision is fresh');
});

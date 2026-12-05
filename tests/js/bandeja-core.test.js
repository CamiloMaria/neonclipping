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
});

test('position counts undecided only', () => {
  let q = core.createQueue(['a', 'b', 'c', 'd']);
  assert.deepEqual(core.position(q), { index: 1, total: 4 });
  q = core.markDecided(q, 'a');
  q = { ...q, selected: 'c' };
  assert.deepEqual(core.position(q), { index: 2, total: 3 });
  assert.deepEqual(core.position(core.createQueue([])), { index: 0, total: 0 });
});

test('shortcut ignores modifiers, repeat, text fields, dialogs, player and the off switch', () => {
  const map = { g: 'keep', d: 'discard', c: 'copy', j: 'next', ArrowDown: 'next', k: 'prev', ArrowUp: 'prev', ' ': 'play', '?': 'help' };
  for (const [key, action] of Object.entries(map)) assert.equal(core.shortcut(ev(key), ctx), action, key);
  assert.equal(core.shortcut(ev('x'), ctx), null);
  for (const m of ['ctrlKey', 'metaKey', 'altKey', 'repeat']) assert.equal(core.shortcut(ev('g', { [m]: true }), ctx), null, m);
  for (const f of ['inText', 'inDialog', 'inPlayer']) assert.equal(core.shortcut(ev('g'), { ...ctx, [f]: true }), null, f);
  assert.equal(core.shortcut(ev('g'), { ...ctx, enabled: false }), null);
});

test('expiry text appears only within 12 h', () => {
  const now = 1000000, h = 3600;
  assert.equal(core.expiryText({ expires_at: now + 3 * h }, now, 'es'), 'Se borra en 3 h');
  assert.equal(core.expiryText({ expires_at: now + 12 * h }, now, 'es'), 'Se borra en 12 h');
  assert.equal(core.expiryText({ expires_at: now + 12 * h + 1 }, now, 'es'), null);
  assert.equal(core.expiryText({ expires_at: now + 90 }, now, 'es'), 'Se borra en 1 h');
  assert.equal(core.expiryText({ expires_at: null }, now, 'es'), null);
  assert.equal(core.expiryText({}, now, 'es'), null);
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
  assert.equal(core.t('phone.last_kept', 'es', { titulo: 'Hola' }), 'Último guardado: Hola');
  assert.equal(core.t('phone.hold_copy', 'es'), 'Mantén pulsado para copiar');
  assert.equal(core.t('phone.kept_next', 'es', { frase: 'otro clip' }), 'Guardado. Siguiente: otro clip');
  assert.equal(core.t('cat.none', 'es'), 'Sin categoría');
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

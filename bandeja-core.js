// Pure logic and copy for the review inbox (Bandeja): queue order, keyboard map, expiry text, language and the Spanish/English string table.
// No DOM access at load time: it runs under Node for tests and as window.BandejaCore in the page.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.BandejaCore = api;
})(typeof self !== 'undefined' ? self : this, function () {
  const EXPIRY_WARN_HOURS = 12;

  // ---- queue: the list is frozen while someone reviews; new arrivals wait in `pending`
  const copy = (q, patch) => Object.assign({}, q, patch);
  const createQueue = ids => {
    const list = Array.from(new Set(ids || []));
    return { ids: list, selected: list.length ? list[0] : null, pending: [], decided: [] };
  };
  const undecided = q => q.ids.filter(id => !q.decided.includes(id));
  const markDecided = (q, id) => q.decided.includes(id) ? q : copy(q, { decided: q.decided.concat(id) });
  function nextAfter(q, id) {
    const at = q.ids.indexOf(id);
    const open = i => q.ids[i] !== id && !q.decided.includes(q.ids[i]);
    for (let i = at + 1; i < q.ids.length; i++) if (open(i)) return q.ids[i];
    for (let i = Math.min(at, q.ids.length) - 1; i >= 0; i--) if (open(i)) return q.ids[i];
    return null;
  }
  function arrivals(q, polledIds) {
    const known = new Set(q.ids.concat(q.pending));
    const fresh = [];
    for (const id of polledIds || []) if (!known.has(id)) { known.add(id); fresh.push(id); }
    return fresh.length ? copy(q, { pending: q.pending.concat(fresh) }) : q;
  }
  function mergeArrivals(q, orderedIds) {
    const waiting = new Set(q.pending);
    const order = Array.isArray(orderedIds) ? orderedIds.filter(id => waiting.has(id)) : q.pending;
    return copy(q, { ids: q.ids.concat(order), pending: [] });
  }
  function position(q) {
    const open = undecided(q);
    const at = q.selected === null ? -1 : q.ids.indexOf(q.selected);
    const before = at < 0 ? 0 : q.ids.slice(0, at).filter(id => !q.decided.includes(id)).length;
    return { index: open.length && at >= 0 ? before + 1 : 0, total: open.length };
  }

  // ---- keyboard: one key, one action; anything that could be typing or a combo does nothing
  const KEYS = { g: 'keep', d: 'discard', c: 'copy', j: 'next', ArrowDown: 'next', k: 'prev', ArrowUp: 'prev', ' ': 'play', '?': 'help' };
  function shortcut(event, context) {
    if (!context || context.enabled !== true) return null; // a missing switch counts as off
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return null;
    if (context.inText || context.inDialog || context.inPlayer) return null;
    const key = event.key && event.key.length === 1 ? event.key.toLowerCase() : event.key;
    return Object.prototype.hasOwnProperty.call(KEYS, key) ? KEYS[key] : null;
  }

  // ---- language: the stored choice decides at first read; afterwards <html lang> is the source
  const currentLang = (storedValue, htmlLang, changed) =>
    changed ? (/^en/i.test(htmlLang || '') ? 'en' : 'es') : (storedValue === 'en' ? 'en' : 'es');

  // ---- copy
  const strings = {
    'inbox.title': { es: 'Bandeja', en: 'Inbox' },
    'tab.new': { es: 'Nuevos', en: 'New' },
    'tab.kept': { es: 'Guardados', en: 'Kept' },
    'tab.discarded': { es: 'Descartados', en: 'Discarded' },
    'action.keep': { es: 'Guardar', en: 'Keep' },
    'action.discard': { es: 'Descartar', en: 'Discard' },
    'action.undo': { es: 'Deshacer', en: 'Undo' },
    'action.copy': { es: 'Copiar', en: 'Copy' },
    'action.regenerate': { es: 'Regenerar texto', en: 'Regenerate text' },
    'action.next': { es: 'Siguiente', en: 'Next' },
    'action.prev': { es: 'Anterior', en: 'Previous' },
    'action.play': { es: 'Reproducir', en: 'Play' },
    'action.help': { es: 'Atajos de teclado', en: 'Keyboard shortcuts' },
    'filter.expiring': { es: 'Se borran hoy', en: 'Deleted today' },
    'position.of': { es: '{i} de {n}', en: '{i} of {n}' },
    'expiry.in_hours': { es: 'Se borra en {n} h', en: 'Deletes in {n} h' },
    'cat.none': { es: 'Sin categoría', en: 'Uncategorized' },
    'cat.gracioso': { es: 'Gracioso', en: 'Funny' },
    'cat.interesante': { es: 'Interesante', en: 'Interesting' },
    'cat.morbo': { es: 'Morbo', en: 'Gossip' },
    'cat.acción': { es: 'Acción', en: 'Action' },
    'cat.otro': { es: 'Otro', en: 'Other' },
    'inbox.empty_new': { es: 'No hay clips por revisar. Empieza un directo en En vivo.', en: 'No clips to review. Start a stream in Live.' },
    'inbox.empty_wait': { es: 'Todavía no hay clips. El próximo repaso con IA es a las {hora}.', en: 'No clips yet. The next AI pass is at {hora}.' },
    'inbox.all_done': { es: 'Revisaste todo. {n} clips hoy, {m} guardados.', en: 'You reviewed everything. {n} clips today, {m} kept.' },
    'inbox.load_failed': { es: 'No se pudo cargar la Bandeja.', en: 'The inbox could not be loaded.' },
    'inbox.save_failed': { es: 'No se guardó. Revisa la conexión.', en: 'Not saved. Check the connection.' },
    'inbox.empty_kept': { es: 'Todavía no guardaste clips hoy.', en: 'You have not kept any clips today.' },
    'inbox.empty_discarded': { es: 'No hay descartes recientes.', en: 'No recent discards.' },
    'inbox.empty_filter': { es: 'Este filtro no tiene clips', en: 'This filter has no clips' },
    'inbox.new_clips': { es: '{n} clips nuevos · Mostrar', en: '{n} new clips · Show' },
    'clip.gone': { es: 'Este clip ya no existe', en: 'This clip no longer exists' },
    'clip.provisional_title': { es: 'Título provisional', en: 'Provisional title' },
    'copy.failed': { es: 'No se pudo copiar', en: 'Could not copy' },
    'copy.done': { es: 'Copiado', en: 'Copied' },
    'regen.failed': { es: 'No se pudo regenerar: {motivo}', en: 'Could not regenerate: {motivo}' },
    'phone.last_kept': { es: 'Último guardado: {titulo}', en: 'Last kept: {titulo}' },
    'phone.hold_copy': { es: 'Mantén pulsado para copiar', en: 'Press and hold to copy' },
    'phone.kept_next': { es: 'Guardado. Siguiente: {frase}', en: 'Kept. Next: {frase}' },
  };

  function t(key, lang, vars) {
    const row = strings[key];
    if (!row) return key;
    const text = row[lang === 'en' ? 'en' : 'es'];
    return vars ? text.replace(/\{(\w+)\}/g, (m, name) => (name in vars ? String(vars[name]) : m)) : text;
  }
  const categoryLabel = (cat, lang) => !cat ? t('cat.none', lang) : (strings['cat.' + cat] ? t('cat.' + cat, lang) : String(cat));

  // `now` and `expires_at` are epoch seconds, as the server sends them.
  function expiryText(item, now, lang) {
    if (!item || typeof item.expires_at !== 'number') return null;
    const left = item.expires_at - now;
    if (left > EXPIRY_WARN_HOURS * 3600) return null;
    return t('expiry.in_hours', lang, { n: Math.max(1, Math.ceil(left / 3600)) });
  }

  return { createQueue, nextAfter, markDecided, arrivals, mergeArrivals, position, shortcut, expiryText, categoryLabel, t, currentLang, strings };
});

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
  const markUndecided = (q, id) => q.decided.includes(id) ? copy(q, { decided: q.decided.filter(d => d !== id) }) : q;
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
    const at = q.selected === null || q.decided.includes(q.selected) ? -1 : q.ids.indexOf(q.selected);
    const before = at < 0 ? 0 : q.ids.slice(0, at).filter(id => !q.decided.includes(id)).length;
    return { index: open.length && at >= 0 ? before + 1 : 0, total: open.length };
  }

  // ---- keyboard: one key, one action; anything that could be typing or a combo does nothing
  const KEYS = { g: 'keep', d: 'discard', c: 'copy', j: 'next', ArrowDown: 'next', k: 'prev', ArrowUp: 'prev', ' ': 'play', '?': 'help' };
    function shortcut(event, context) {
    if (!context) return null;
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return null;
    if (context.inText || context.inDialog || context.inPlayer) return null;
    const key = event.key && event.key.length === 1 ? event.key.toLowerCase() : event.key;
    const action = Object.prototype.hasOwnProperty.call(KEYS, key) ? KEYS[key] : null;
    // the off switch turns the single-letter keys off; a missing switch counts as off. Arrows, Space and ? stay.
    return action && /^[a-z]$/.test(key) && context.enabled !== true ? null : action;
  }

  // ---- language: the stored choice decides at first read; afterwards <html lang> is the source
  const currentLang = (storedValue, htmlLang, changed) =>
    changed ? (/^en/i.test(htmlLang || '') ? 'en' : 'es') : (storedValue === 'en' ? 'en' : 'es');

  // ---- copy
  const strings = {
    // inbox shell
    'inbox.title': { es: 'Bandeja', en: 'Inbox' },
    'inbox.counts': { es: '{n} nuevos · {m} revisados hoy', en: '{n} new · {m} reviewed today' },
    'inbox.loading': { es: 'Cargando clips…', en: 'Loading clips…' },
    'tab.new': { es: 'Nuevos', en: 'New' },
    'tab.kept': { es: 'Guardados de hoy', en: 'Kept today' },
    'tab.discarded': { es: 'Descartados (10 min)', en: 'Discarded (10 min)' },
    'tab.discarded_short': { es: 'Descartados', en: 'Discarded' },
    'cat.all': { es: 'Todos', en: 'All' },
    'cat.none': { es: 'Sin categoría', en: 'Uncategorized' },
    'cat.gracioso': { es: 'Gracioso', en: 'Funny' },
    'cat.interesante': { es: 'Interesante', en: 'Interesting' },
    'cat.morbo': { es: 'Morbo', en: 'Gossip' },
    'cat.acción': { es: 'Acción', en: 'Action' },
    'cat.otro': { es: 'Otro', en: 'Other' },
    'position.of': { es: '{i} de {n}', en: '{i} of {n}' },
    'expiry.in_hours': { es: 'Se borra en {n} h', en: 'Deletes in {n} h' },
    // actions
    'action.keep': { es: 'Guardar', en: 'Keep' },
    'action.discard': { es: 'Descartar', en: 'Discard' },
    'action.undo': { es: 'Deshacer', en: 'Undo' },
    'action.copy': { es: 'Copiar texto', en: 'Copy text' },
    'action.download': { es: 'Descargar MP4', en: 'Download MP4' },
    'action.download_short': { es: 'Descargar', en: 'Download' },
    'action.regenerate': { es: 'Regenerar texto', en: 'Regenerate text' },
    'action.regenerating': { es: 'Regenerando…', en: 'Regenerating…' },
    'action.retry': { es: 'Reintentar', en: 'Retry' },
    'action.details': { es: 'Detalles', en: 'Details' },
    'action.more': { es: 'Más', en: 'More' },
    'action.next': { es: 'Siguiente', en: 'Next' },
    'action.prev': { es: 'Anterior', en: 'Previous' },
    'action.play': { es: 'Reproducir', en: 'Play' },
    'action.help': { es: 'Atajos de teclado', en: 'Keyboard shortcuts' },
    // player
    'clip.post_text': { es: 'Texto para publicar', en: 'Text to post' },
    'clip.provisional_title': { es: 'Título provisional', en: 'Provisional title' },
    'clip.gone': { es: 'Este clip ya no existe', en: 'This clip no longer exists' },
    'copy.done': { es: 'Copiado', en: 'Copied' },
    'copy.failed': { es: 'No se pudo copiar', en: 'Could not copy' },
    'regen.failed': { es: 'No se pudo regenerar: {motivo}', en: 'Could not regenerate: {motivo}' },
    'inbox.last_kept': { es: 'Último guardado: {titulo}', en: 'Last kept: {titulo}' },
    'inbox.kept_next': { es: 'Guardado. Siguiente: {frase}', en: 'Kept. Next: {frase}' },
    'inbox.discarded': { es: 'Descartado', en: 'Discarded' },
    'discarded.deletes_at': { es: 'Se borra a las {hora}', en: 'Deleted at {hora}' },
    // states
    'inbox.empty_new': { es: 'No hay clips por revisar. Empieza un directo en En vivo.', en: 'No clips to review. Start a stream in Live.' },
    'inbox.empty_wait': { es: 'Todavía no hay clips. El próximo repaso con IA es a las {hora}.', en: 'No clips yet. The next AI pass is at {hora}.' },
    'inbox.all_done': { es: 'Revisaste todo. {n} clips hoy, {m} guardados.', en: 'You reviewed everything. {n} clips today, {m} kept.' },
    'inbox.load_failed': { es: 'No se pudo cargar la Bandeja.', en: 'The inbox could not be loaded.' },
    'inbox.save_failed': { es: 'No se guardó. Revisa la conexión.', en: 'Not saved. Check the connection.' },
    'inbox.empty_kept': { es: 'Todavía no guardaste clips hoy.', en: 'You have not kept any clips today.' },
    'inbox.empty_discarded': { es: 'No hay descartes recientes.', en: 'No recent discards.' },
    'inbox.empty_filter': { es: 'Este filtro no tiene clips', en: 'This filter has no clips' },
    // arrivals, expiry filter, batch discard
    'inbox.new_clips': { es: '{n} clips nuevos · Mostrar', en: '{n} new clips · Show' },
    'inbox.new_clips_announce': { es: '{n} clips nuevos', en: '{n} new clips' },
    // a `_one` variant is picked when the count is exactly 1
    'inbox.new_clips_one': { es: '{n} clip nuevo · Mostrar', en: '{n} new clip · Show' },
    'inbox.new_clips_announce_one': { es: '{n} clip nuevo', en: '{n} new clip' },
    'filter.expiring': { es: '{n} clips se borran hoy', en: '{n} clips expiring today' },
    'filter.expiring_one': { es: '{n} clip se borra hoy', en: '{n} clip expiring today' },
    'batch.discard_rest': { es: 'Descartar los que quedan de este filtro', en: 'Discard the rest of this filter' },
    'batch.confirm': { es: '¿Descartar {n} clips? Podrás deshacerlo durante 10 min.', en: 'Discard {n} clips? You can undo for 10 min.' },
    'batch.confirm_one': { es: '¿Descartar {n} clip? Podrás deshacerlo durante 10 min.', en: 'Discard {n} clip? You can undo for 10 min.' },
    'batch.done': { es: '{n} clips descartados', en: '{n} clips discarded' },
    'batch.done_one': { es: '{n} clip descartado', en: '{n} clip discarded' },
    'batch.partial': { es: '{ok} clips descartados, {fail} no se pudieron descartar', en: '{ok} clips discarded, {fail} could not be discarded' },
    'batch.failed': { es: 'No se pudieron descartar {n} clips', en: 'Could not discard {n} clips' },
    'batch.failed_one': { es: 'No se pudo descartar {n} clip', en: 'Could not discard {n} clip' },
    'batch.confirm_yes': { es: 'Descartar {n}', en: 'Discard {n}' },
    'action.cancel': { es: 'Cancelar', en: 'Cancel' },
    'action.close': { es: 'Cerrar', en: 'Close' },
    'inbox.kept': { es: 'Guardado', en: 'Kept' },
    'tone.ok': { es: 'Bien', en: 'OK' },
    'tone.warn': { es: 'Atención', en: 'Warning' },
    'tone.bad': { es: 'Problema', en: 'Problem' },
    'tone.neutral': { es: 'Sin estado', en: 'No status' },
    // keyboard and health
    'shortcuts.title': { es: 'Atajos de teclado', en: 'Keyboard shortcuts' },
    'shortcuts.single_key': { es: 'Atajos de una tecla', en: 'Single-key shortcuts' },
    'health.more': { es: '+{n} más', en: '+{n} more' },
    'health.refreshed': { es: 'Actualizado a las {hora}', en: 'Updated at {hora}' },
    'inbox.go_live': { es: 'Ir a En vivo', en: 'Go to Live' },
    'inbox.queue': { es: 'Clips por revisar', en: 'Clips to review' },
    'inbox.categories': { es: 'Categorías', en: 'Categories' },
    'inbox.tabs': { es: 'Vista de la Bandeja', en: 'Inbox view' },
    'inbox.player': { es: 'Clip seleccionado', en: 'Selected clip' },
    'origin.manual': { es: 'Manual', en: 'Manual' },
    'origin.timer': { es: 'Repaso por tiempo', en: 'Timed review' },
    'origin.spike': { es: 'Pico del chat', en: 'Chat spike' },
    'origin.keyword': { es: 'Palabra clave', en: 'Keyword' },
    'origin.whole': { es: 'Repaso con IA', en: 'AI review' },
    'origin.fallback': { es: 'Repaso de respaldo', en: 'Backup review' },
    'health.checking': { es: 'Revisando…', en: 'Checking…' },
    // phone
    'phone.card': { es: '📥 Bandeja · {n} nuevos', en: '📥 Inbox · {n} new' },
    'action.back': { es: 'Volver', en: 'Back' },
    'phone.hold_copy': { es: 'Mantén pulsado para copiar', en: 'Press and hold to copy' },
    // live panel and creators
    'live.open_inbox': { es: 'Abrir Bandeja ({n} nuevos)', en: 'Open Inbox ({n} new)' },
    'live.open_inbox_one': { es: 'Abrir Bandeja ({n} nuevo)', en: 'Open Inbox ({n} new)' },
    'live.recent': { es: 'Últimos clips de esta sesión', en: 'Latest clips of this session' },
    'creator.language': { es: 'Idioma', en: 'Language' },
    'creator.language_pc': { es: 'Como la PC', en: 'Same as this PC' },
    'creator.language_auto': { es: 'Automático', en: 'Automatic' },
    // settings tab
    'settings.tab': { es: '📡 En vivo', en: '📡 Live' },
    'settings.loading': { es: 'Cargando ajustes', en: 'Loading settings' },
    'settings.load_failed': { es: 'No se pudieron cargar los ajustes.', en: 'The settings could not be loaded.' },
    'settings.clips': { es: 'Clips', en: 'Clips' },
    'settings.default_language': { es: 'Idioma por defecto', en: 'Default language' },
    'settings.language_auto': { es: 'Automático', en: 'Automatic' },
    'settings.ai_pass': { es: 'Repaso con IA', en: 'AI review' },
    'settings.keywords_section': { es: 'Qué buscar', en: 'What to look for' },
    'settings.keywords': { es: 'Palabras que disparan un clip', en: 'Words that trigger a clip' },
    'settings.keywords_hint': { es: 'Escribe una palabra y pulsa Enter o coma.', en: 'Type a word and press Enter or comma.' },
    'settings.keyword_remove': { es: 'Quitar {palabra}', en: 'Remove {palabra}' },
    'settings.post_section': { es: 'Texto de las publicaciones', en: 'Post text' },
    'settings.mimic_style': { es: 'Imitar mi estilo', en: 'Imitate my style' },
    'settings.instruction': { es: 'Instrucción', en: 'Instruction' },
    'settings.instruction_hint': { es: 'Cómo quieres que suenen tus textos.', en: 'How you want your texts to sound.' },
    'settings.examples': { es: 'Ejemplos (hasta 3)', en: 'Examples (up to 3)' },
    'settings.example_n': { es: 'Ejemplo {n}', en: 'Example {n}' },
    'settings.alerts_section': { es: 'Avisos', en: 'Alerts' },
    'settings.alerts_step1': { es: '1. Instala ntfy', en: '1. Install ntfy' },
    'settings.alerts_step2': { es: '2. Escanea este código', en: '2. Scan this code' },
    'settings.alerts_step3': { es: '3. Enviar aviso de prueba', en: '3. Send a test alert' },
    'settings.alerts_send': { es: 'Enviar aviso de prueba', en: 'Send a test alert' },
    'settings.show_code': { es: 'Mostrar código', en: 'Show code' },
    'settings.hide_code': { es: 'Ocultar código', en: 'Hide code' },
    'settings.code_image': { es: 'Código QR para ntfy', en: 'QR code for ntfy' },
    'settings.code_topic': { es: 'Si no puedes escanear, en ntfy suscríbete al tema:', en: 'If you cannot scan, subscribe to this topic in ntfy:' },
    'settings.code_note': { es: 'En iPhone escribe el tema a mano; en Android el código abre la aplicación.', en: 'On iPhone type the topic by hand; on Android the code opens the app.' },
    'settings.code_failed': { es: 'No se pudo mostrar el código', en: 'Could not show the code' },
    'settings.alerts_received': { es: 'Me llegó', en: 'It arrived' },
    'settings.alerts_failed': { es: 'No se pudo completar la acción', en: 'The action could not be completed' },
    'settings.alerts_unread': { es: 'No se pudo leer el estado', en: 'Could not read the state' },
    'settings.alerts_pc_off': { es: 'Si la PC se apaga, no llegan avisos', en: 'If the PC turns off, no alerts arrive' },
    'settings.pc_section': { es: 'Esta PC', en: 'This PC' },
    'settings.speech_model': { es: 'Modelo de voz', en: 'Speech model' },
    'settings.model_default': { es: 'Predeterminado', en: 'Default' },
    'settings.rolling': { es: 'Transcripción continua', en: 'Continuous transcription' },
    'settings.speed_test': { es: 'Medir velocidad', en: 'Measure speed' },
    'settings.measuring': { es: 'Midiendo… puede tardar un par de minutos.', en: 'Measuring… this can take a couple of minutes.' },
    'settings.measure_failed': { es: 'No se pudo medir: {motivo}', en: 'Could not measure: {motivo}' },
    'settings.speed_ok': { es: 'aguanta la transcripción continua', en: 'keeps up with continuous transcription' },
    'settings.speed_slow': { es: 'no alcanza para la transcripción continua', en: 'is too slow for continuous transcription' },
    'settings.speed_void': { es: 'medición no válida: la PC estaba ocupada', en: 'invalid measurement: the PC was busy' },
    'settings.not_measured': { es: 'sin medir', en: 'not measured' },
    'settings.tested_model': { es: 'Medido con {modelo}', en: 'Measured with {modelo}' },
    'settings.ai_cap': { es: 'Límite diario de IA', en: 'Daily AI limit' },
    'settings.ai_cap_hint': { es: 'Textos y repasos por día. 0 lo apaga.', en: 'Texts and reviews per day. 0 turns it off.' },
    'settings.ai_cap_invalid': { es: 'Escribe un número entero de 0 a 100000 (0 lo apaga).', en: 'Enter a whole number from 0 to 100000 (0 turns it off).' },
    'settings.save': { es: 'Guardar cambios', en: 'Save changes' },
    'settings.saving': { es: 'Guardando…', en: 'Saving…' },
    'settings.saved': { es: 'Cambios guardados', en: 'Changes saved' },
    'settings.no_changes': { es: 'No hay cambios por guardar', en: 'No changes to save' },
    'settings.save_failed': { es: 'No se guardó: {motivo}', en: 'Not saved: {motivo}' },
  };

  function t(key, lang, vars) {
    const row = vars && vars.n === 1 && strings[key + '_one'] || strings[key];
    if (!row) return key;
    const text = row[lang === 'en' ? 'en' : 'es'];
    return vars ? text.replace(/\{(\w+)\}/g, (m, name) => (name in vars ? String(vars[name]) : m)) : text;
  }
  const categoryLabel = (cat, lang) => !cat ? t('cat.none', lang) : (strings['cat.' + cat] ? t('cat.' + cat, lang) : String(cat));

  // `now` and `expires_at` are epoch seconds, as the server sends them; a `now` in milliseconds gives null, never a wrong hour count.
  function expiryText(item, now, lang) {
    if (!item || typeof item.expires_at !== 'number' || !(now <= 1e11)) return null;
    const left = item.expires_at - now;
    if (left > EXPIRY_WARN_HOURS * 3600) return null;
    return t('expiry.in_hours', lang, { n: Math.max(1, Math.ceil(left / 3600)) });
  }

  // the discard answer, read defensively: ids that were discarded, and those refused with their reason
  function batchOutcome(result) {
    const done = result && Array.isArray(result.done) ? result.done.filter(id => typeof id === 'string') : [];
    const failed = result && Array.isArray(result.failed) ? result.failed.filter(f => f && typeof f.id === 'string') : [];
    return { done, failed: failed.map(f => ({ id: f.id, reason: String(f.reason || '') })) };
  }
  // the server refuses more than this many ids per discard request
  const BATCH_MAX = 500;
  const chunk = (list, size) => Array.from({ length: Math.ceil(list.length / size) }, (_, i) => list.slice(i * size, (i + 1) * size));
  const mergeOutcomes = parts => ({ done: [].concat(...parts.map(p => p.done)), failed: [].concat(...parts.map(p => p.failed)) });
  // one sentence for the toast: a clean batch says the count, a partial one says the count of each, a total failure says how many
  function batchText(outcome, lang) {
    const ok = outcome.done.length, fail = outcome.failed.length;
    if (!fail) return t('batch.done', lang, { n: ok });
    return ok ? t('batch.partial', lang, { ok, fail }) : t('batch.failed', lang, { n: fail });
  }

  // ---- settings: keyword tags and the refusals of the settings route
  const TAG_MAX = 40;
  // split on comma or newline, trim, drop empties, cut at the cap, dedupe ignoring case and keep the first spelling; the count is the server's to refuse
  function parseTags(text) {
    const seen = new Set(), out = [];
    for (const part of String(text == null ? '' : text).split(/[,\n]/)) {
      const word = Array.from(part.trim()).slice(0, TAG_MAX).join('').trim();      // by character, like the server's length: an emoji is never cut in half
      const key = word.toLowerCase();
      if (word && !seen.has(key)) { seen.add(key); out.push(word); }
    }
    return out;
  }
  // the server starts each refusal with the name of the field it refused
  const REFUSAL_FIELDS = [['Idioma', 'language'], ['Pasada completa', 'wholepass'], ['Transcripción continua', 'transcript'], ['Palabras clave', 'keywords'],
    ['Tope diario de IA', 'ai_daily_cap'], ['Modelo', 'model'], ['Estilo del post', 'style_on'], ['Instrucción del estilo', 'instruction'], ['Ejemplos del estilo', 'examples']];
  function settingsErrorField(message) {
    const text = String(message == null ? '' : message);
    const hit = REFUSAL_FIELDS.find(([name]) => text.startsWith(name + ':'));
    return hit ? hit[1] : null;
  }

  // ---- row and player text
  const pad2 = n => String(n).padStart(2, '0');
  function clock(epoch) {
    if (typeof epoch !== 'number' || !isFinite(epoch)) return '';
    const d = new Date(epoch * 1000);
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  // the clock time, with the weekday (or day and month after a week) when the moment is not today
  function clockWithDay(epoch, now, lang) {
    const time = clock(epoch);
    if (!time) return '';
    const at = new Date(epoch * 1000), ref = new Date((typeof now === 'number' && now <= 1e11 ? now : Date.now() / 1000) * 1000);
    if (at.toDateString() === ref.toDateString()) return time;
    const days = Math.abs(ref - at) / 864e5, locale = lang === 'en' ? 'en' : 'es';
    const format = days < 6 ? { weekday: 'short' } : { day: 'numeric', month: 'short' };
    return new Intl.DateTimeFormat(locale, format).format(at).replace(/\.$/, '') + ' ' + time;
  }
  function durationText(seconds) {
    if (typeof seconds !== 'number' || !isFinite(seconds) || seconds < 0) return '';
    const total = Math.round(seconds);
    return Math.floor(total / 60) + ':' + pad2(total % 60);
  }
  const clipMeta = (item, lang) => [categoryLabel(item && item.category, lang), durationText(item && item.duration),
    item && strings['origin.' + item.origin] ? t('origin.' + item.origin, lang) : ''].filter(Boolean).join(' · ');
  // post text split by line; a line made only of hashtags is marked so the page can colour it
  const postLines = text => String(text || '').split('\n').map(line => ({ text: line, tags: /^\s*#\S+(\s+#\S+)*\s*$/.test(line) }));

  // an answer fetched while a reload or a local decision happened (or is still running) describes a queue that no longer exists
  const staleAnswer = (saved, now) => saved.gen !== now.gen || !!now.busy || saved.local !== now.local;
  return { staleAnswer, clock, clockWithDay, durationText, clipMeta, postLines, createQueue, nextAfter, markDecided, arrivals, mergeArrivals, markUndecided, position, shortcut, expiryText, parseTags, settingsErrorField, batchOutcome, batchText, batchChunks: ids => chunk(ids, BATCH_MAX), mergeOutcomes, categoryLabel, t, currentLang, strings };
});

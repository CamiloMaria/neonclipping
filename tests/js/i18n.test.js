const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { translate, english } = require('../../i18n.js');

const D = {
  exact: { 'Make clips': 'Hacer clips' },
  patterns: [[/^Clip (\d+) of (\d+)$/, 'Clip $1 de $2']],
};

test('exact entry', () => assert.equal(translate('Make clips', D), 'Hacer clips'));

test('lookup ignores inner whitespace and keeps the outer whitespace', () => {
  assert.equal(translate('  Make clips \n', D), '  Hacer clips \n');
  assert.equal(translate('Make\n   clips', D), 'Hacer clips');
});

test('pattern entry with captures', () => assert.equal(translate('Clip 3 of 10', D), 'Clip 3 de 10'));

test('no entry returns null', () => assert.equal(translate('Bachata Dominicana', D), null));

test('Spanish output is not translated again', () => assert.equal(translate('Hacer clips', D), null));

test('empty and blank text return null', () => {
  assert.equal(translate('', D), null);
  assert.equal(translate('  \n ', D), null);
});

test('a key that is only inherited from Object.prototype is not an entry', () => {
  assert.equal(translate('constructor', D), null);
  assert.equal(translate('toString', D), null);
});

test('run-translate lists only the strings without a translation', () => {
  const out = execFileSync('node', [path.join(__dirname, 'run-translate.js')], {
    input: JSON.stringify(['Edit clip', 'Live', 'Bachata Dominicana']),
  });
  assert.deepEqual(JSON.parse(out), ['Bachata Dominicana']);
});

test('english: a Spanish value goes back to its English key and keeps the outer whitespace', () => {
  assert.equal(english('Hacer clips', D), 'Make clips');
  assert.equal(english(' Hacer\n clips ', D), ' Make clips ');
});

test('english: English keys and unknown text are returned as they are', () => {
  assert.equal(english('Make clips', D), 'Make clips');
  assert.equal(english('Bachata Dominicana', D), 'Bachata Dominicana');
  assert.equal(english('constructor', D), 'constructor');
});

test('english: a value that is also a key is a key', () => {
  const E = { exact: { Viral: 'Viral', Live: 'En vivo' }, patterns: [] };
  assert.equal(english('Viral', E), 'Viral');
  assert.equal(english('En vivo', E), 'Live');
});

test('the real dictionary: no exact value is also an exact key, so no text is both English and Spanish', () => {
  globalThis.window = globalThis;
  delete require.cache[require.resolve('../../i18n-es.js')];
  require('../../i18n-es.js');
  const { exact } = globalThis.I18N_ES, keys = new Set(Object.keys(exact).map(k => k.replace(/\s+/g, ' ').trim()));
  const clash = Object.values(exact).filter(v => keys.has(v.replace(/\s+/g, ' ').trim()));
  assert.deepEqual(clash, []);
  assert.ok(keys.size > 0);
});

test('english: the output of a pattern goes back to the English text it was made from', () => {
  const P = { exact: {}, patterns: [[/^Clip (\d+) of (\d+)$/, 'Clip $1 de $2']] };
  assert.equal(english('Clip 3 de 10', P), 'Clip 3 de 10'); // nothing produced it yet: not known as Spanish
  assert.equal(translate('Clip 3 of 10', P), 'Clip 3 de 10');
  assert.equal(english('Clip 3 de 10', P), 'Clip 3 of 10');
  assert.equal(english('  Clip 3  de 10\n', P), '  Clip 3 of 10\n');
  assert.equal(english('Clip 4 de 10', P), 'Clip 4 de 10'); // another number, never produced
});

test('english: a pattern output that is a key stays a key', () => {
  const P = { exact: { 'Ready 5': 'Listo 5' }, patterns: [[/^Ready (\d+)$/, 'Ready $1']] };
  assert.equal(translate('Ready 7', P), 'Ready 7');
  assert.equal(english('Ready 5', P), 'Ready 5');
});

test('the real dictionary: no two English keys give the same Spanish text, so english() is never ambiguous', () => {
  globalThis.window = globalThis;
  delete require.cache[require.resolve('../../i18n-es.js')];
  require('../../i18n-es.js');
  const seen = new Map(), clash = [];
  for (const [k, v] of Object.entries(globalThis.I18N_ES.exact)) {
    const spanish = v.replace(/\s+/g, ' ').trim();
    if (seen.has(spanish)) clash.push([seen.get(spanish), k, spanish]); else seen.set(spanish, k);
  }
  assert.deepEqual(clash, []);
});

test('pattern replacement: $1 keeps the capture, $t1 translates it when the dictionary can', () => {
  const P = { exact: { 'No space': 'Sin espacio' }, patterns: [[/^Failed: (.+)$/, 'Falló: $t1'], [/^Raw: (.+)$/, 'Crudo: $1']] };
  assert.equal(translate('Failed: No space', P), 'Falló: Sin espacio');
  assert.equal(translate('Failed: Something odd', P), 'Falló: Something odd');
  assert.equal(translate('Raw: No space', P), 'Crudo: No space');
  assert.equal(english('Falló: Sin espacio', P), 'Failed: No space');
});

function realDictionary() {
  globalThis.window = globalThis;
  delete require.cache[require.resolve('../../i18n-es.js')];
  require('../../i18n-es.js');
  return globalThis.I18N_ES;
}

test('the real dictionary: a clip title in the delete confirm stays as written, even when it is a dictionary entry', () => {
  const dict = realDictionary(), tail = '? This cannot be undone. Download anything you want to keep first.';
  assert.match(translate('Permanently delete "Delete"' + tail, dict), /^¿Borrar "Delete" para siempre\?/);
  assert.match(translate('Permanently delete "Make clips" and their source videos' + tail, dict), /^¿Borrar "Make clips" y sus videos originales/);
});

test('the real dictionary: every pattern is the first one that matches its own sample, so none hides another', () => {
  const dict = realDictionary(), samples = require('./pattern-samples.js'), problems = [];
  dict.patterns.forEach(([rx], i) => {
    const sample = samples[rx.source];
    if (sample === undefined) return problems.push('no sample for ' + rx.source);
    const core = sample.replace(/\s+/g, ' ').trim();
    if (Object.prototype.hasOwnProperty.call(dict.exact, core)) return problems.push('an exact entry answers the sample of ' + rx.source);
    const first = dict.patterns.findIndex(([other]) => other.test(core));
    if (first !== i) problems.push(JSON.stringify(core) + ' is taken by ' + (first < 0 ? 'nothing' : dict.patterns[first][0].source) + ' instead of ' + rx.source);
  });
  for (const key of Object.keys(samples)) if (!dict.patterns.some(([rx]) => rx.source === key)) problems.push('sample of a pattern that is gone: ' + key);
  assert.deepEqual(problems, []);
});

// Strings the app really produces (button texts, status lines, server messages), with the Spanish they must show.
const PRODUCED = [
  ['Paste a Twitch or YouTube Live link first.', 'Pega primero un enlace de Twitch o de YouTube en vivo.'],
  ['Starting the recorder…', 'Iniciando la grabadora…'],
  ['The AI reads the transcript to find clips. Next pass in about 5 min. Keywords also cut clips. A clip is also cut every 10 min.',
    'La IA lee la transcripción para encontrar clips. Próxima lectura en unos 5 min. Las palabras clave también cortan clips. También se corta un clip cada 10 min.'],
  ['Backup mode: no AI provider is set up, so clips are cut on a timer. A clip is also cut every 2 min.',
    'Modo respaldo: no hay un proveedor de IA configurado, así que los clips se cortan con un temporizador. También se corta un clip cada 2 min.'],
  ['A clip is cut every 5 min. Keywords also cut clips.', 'Se corta un clip cada 5 min. Las palabras clave también cortan clips.'],
  ['The AI reads the transcript to find clips. Next pass due now.', 'La IA lee la transcripción para encontrar clips. Próxima lectura: ahora.'],
  ['The AI pass is off for this session. Clips come only from Clip now.', 'La lectura de la IA está apagada en esta sesión. Los clips salen solo de Cortar ahora.'],
  ['The clip finder is running, but this page does not know where its clips come from.', 'El buscador de clips está activo, pero esta página no sabe de dónde salen sus clips.'],
  ['12 comments in the last 30 s (usual 4 per 10 s) · chat: connecting', '12 comentarios en los últimos 30 s (lo normal: 4 por 10 s) · chat: conectando'],
  ['Only detected moments', 'Solo momentos detectados'],
  ['The AI reads the transcript to find clips. Next pass in about 4 min.', 'La IA lee la transcripción para encontrar clips. Próxima lectura en unos 4 min.'],
  ['Backup mode: the AI failed twice in a row, so clips are cut on a timer until it works again.', 'Modo respaldo: la IA falló dos veces seguidas, así que los clips se cortan con un temporizador hasta que vuelva a funcionar.'],
  ['Starting', 'Iniciando'],
  ['● Recording 1:05 · clips 2', '● Grabando 1:05 · clips 2'],
  ['● Recording 1:05 · clips 2 · cutting 1…', '● Grabando 1:05 · clips 2 · cortando 1…'],
  ['Starting...', 'Iniciando...'],
  ['Banner bar', 'Barra de banner'],
  ['Import failed. Try the original MP4. HTTP 403', 'La importación falló. Prueba con el MP4 original. HTTP 403'],
  ['Rendering vertical clip with Clean captions', 'Generando el clip vertical con subtítulos Limpio'],
  ['Clean captions', 'subtítulos Limpio'],
  ['Neon glow hook', 'gancho estilo Brillo neón'],
  ['Permanently delete 3 clips and their source videos? This cannot be undone. Download anything you want to keep first.',
    '¿Borrar 3 clips y sus videos originales para siempre? No se puede deshacer. Antes descarga lo que quieras conservar.'],
  ['Permanently delete 1 clip? This cannot be undone. Download anything you want to keep first.',
    '¿Borrar 1 clip para siempre? No se puede deshacer. Antes descarga lo que quieras conservar.'],
  ['Updated 5:20 PM · 12/30 live feeds checked · 1 channel did not answer', 'Actualizado 5:20 PM · 12/30 feeds en vivo revisados · 1 canal no respondió'],
  ['Updated 5:20 PM · 12/30 live feeds checked · 3 channels did not answer', 'Actualizado 5:20 PM · 12/30 feeds en vivo revisados · 3 canales no respondieron'],
  ['Permanently delete 3 clips? This cannot be undone. Download anything you want to keep first.',
    '¿Borrar 3 clips para siempre? No se puede deshacer. Antes descarga lo que quieras conservar.'],
  ['Downloading the part with FFmpeg: 120 MB so far, 45 s (long parts take a few minutes)',
    'Descargando la parte con FFmpeg: 120 MB hasta ahora, 45 s (las partes largas tardan unos minutos)'],
  ['Downloading 720p video: 12 / 40 MB · 1.5 MB/s · 1m 05s left', 'Descargando video 720p: 12 / 40 MB · 1.5 MB/s · faltan 1 min 05 s'],
  ['YouTube Shorts: 9:16 · 1080p · 30 fps. ⚠ This clip is 200 s; limit 180 s.', 'YouTube Shorts: 9:16 · 1080p · 30 fps. ⚠ Este clip dura 200 s; el límite es 180 s.'],
  ['Free 1.2 GB (3)', 'Liberar 1.2 GB (3)'],
  ['$50 balance', 'Saldo de $50'],
  ['✓ 12.5 GB free', '✓ 12.5 GB libres'],
  ['Accurate captions 2/5', 'Subtítulos precisos 2/5'],
  ['Chat spike: 40 msgs/10s vs 8 normal · 12 chatters · funny',
    'Pico del chat: 40 mensajes/10 s frente a 8 normales · 12 personas escribiendo · gracioso'],
  ['12 comments in the last 30 s · usual 4 per 10 s · chat: reconnecting (ConnectionError)',
    '12 comentarios en los últimos 30 s · lo normal: 4 por 10 s · chat: reconectando (ConnectionError)'],
  ['Saved · 1 different moment · Preferences updated.', 'Guardado · 1 momento distinto · Preferencias actualizadas.'],
  ['Saved · 3 different moments · Rate at least eight different moments.', 'Guardado · 3 momentos distintos · Califica al menos ocho momentos distintos.'],
  ['1 piece · 8.0 s', '1 trozo · 8.0 s'],
  ['3 pieces · 25.3 s ⚠ length', '3 trozos · 25.3 s ⚠ duración'],
  ['5 passages shown (maximum 20). YouTube source captions.', '5 pasajes mostrados (máximo 20). Subtítulos originales de YouTube.'],
  ['● Recording 02:05 · chat 4 msgs/10 s (normal 2.5) · chat connected (read-only) · spikes 1 · clips 2',
    '● Grabando 02:05 · chat 4 mensajes/10 s (normal 2.5) · chat conectado (solo lectura) · picos 1 · clips 2'],
  ['● Recording 02:05 · chat 4 msgs/10 s (normal 2.5) · 12 chatters/30 s · chat reconnecting (ConnectionError) · spikes 1 · clips 2 · cutting 1…',
    '● Grabando 02:05 · chat 4 mensajes/10 s (normal 2.5) · 12 personas escribiendo/30 s · chat reconectando (ConnectionError) · picos 1 · clips 2 · cortando 1…'],
  ['● Recording 00:03 · chat 0 msgs/10 s (normal 0) · chat connecting · spikes 0 · clips 0',
    '● Grabando 00:03 · chat 0 mensajes/10 s (normal 0) · chat conectando · picos 0 · clips 0'],
  ['● Recording 00:03 · chat 0 msgs/10 s (normal 0) · chat pytchat is not installed (pip install pytchat) · spikes 0 · clips 0 · cutting 2…',
    '● Grabando 00:03 · chat 0 mensajes/10 s (normal 0) · chat pytchat no está instalado (pip install pytchat) · picos 0 · clips 0 · cortando 2…'],
  ['12% · quiet', '12 % · tranquilo'],
  ['40% · building momentum', '40 % · tomando impulso'],
  ['60% · hot', '60 % · caliente'],
  ['90% · peak viral hype', '90 % · euforia viral máxima'],
  ['Chat spike: 40 msgs/10s vs 8 normal · hype',
    'Pico del chat: 40 mensajes/10 s frente a 8 normales · euforia'],
  ['12 comments in the last 30 s · usual 4 per 10 s · chat: connecting',
    '12 comentarios en los últimos 30 s · lo normal: 4 por 10 s · chat: conectando'],
  ['12 comments in the last 30 s · usual 4 per 10 s · chat: reconnecting (ConnectionError: boom)',
    '12 comentarios en los últimos 30 s · lo normal: 4 por 10 s · chat: reconectando (ConnectionError: boom)'],
  ['Checking…', 'Revisando…'],
  ['Clips are cut when the AI or a keyword finds a moment, on a timer (the one you set, or the backup one when the AI is not available), or when you press Clip now.',
    'Se corta un clip cuando la IA o una palabra clave encuentra un momento, con un temporizador (el que pusiste, o el de respaldo si la IA no está disponible), o cuando pulsas Cortar ahora.'],
  ['Clip length (keywords and Clip now)', 'Duración del clip (palabras clave y Cortar ahora)'],
  ['12 comments in the last 30 s (usual 4 per 10 s) · chat: ended', '12 comentarios en los últimos 30 s (lo normal: 4 por 10 s) · chat: terminó'],
  ['All good', 'Todo listo'],
  ['All good · 1 note', 'Todo listo · 1 nota'],
  ['All good · 2 notes', 'Todo listo · 2 notas'],
  ['Needs attention:', 'Requiere atención:'],
  ['Delete 1 selected', 'Borrar 1 seleccionado'],
  ['Delete 3 selected', 'Borrar 3 seleccionados'],
  ['Impact', 'Impacto'],
  ['Neon', 'Neón'],
  ['Banner bar', 'Barra de banner'],
  ['Box', 'Caja'],
  ['AI', 'IA'],
  ['AI 70', 'IA 70'],
  ['AI –', 'IA –'],
  ['You pressed Clip now', 'Pulsaste Cortar ahora'],
  ['Automatic clip every 5 min', 'Clip automático cada 5 min'],
  ['Pop-in', 'Aparece de golpe'],
  ['Failed', 'Falló'],
  ['German · Deutsch', 'Alemán · Deutsch'],
  ['Japanese · 日本語', 'Japonés · 日本語'],
  // what yt-dlp says when it cannot read a video
  ['ERROR: [youtube] BBBBBBBBBBB: Video unavailable', 'Este video ya no está disponible (lo quitaron, lo borraron o el enlace está mal). Revisa el enlace abriéndolo en tu navegador.'],
  ['ERROR: [youtube] BBBBBBBBBBB: Private video. Sign in if you\'ve been granted access to this video', 'Este video es privado, así que nadie puede descargarlo. Pídele al dueño que lo haga público o no listado, o sube el archivo MP4.'],
  ['ERROR: Unsupported URL: https://example.com/x', 'Este enlace no es un video que Pegao pueda leer. Pega el enlace de un solo video (YouTube, Twitch o Kick), no el de un canal, una búsqueda o una lista de reproducción.'],
];

test('the real dictionary: strings the app produces come out as the expected Spanish', () => {
  const dict = realDictionary();
  assert.deepEqual(PRODUCED.map(([en]) => translate(en, dict)), PRODUCED.map(([, es]) => es));
});

test('the real dictionary: no English word is left in what the app produces', () => {
  const dict = realDictionary(), words = (s) => (s.match(/[A-Za-zÁÉÍÓÚÑáéíóúñ]{3,}/g) || []).map((w) => w.toLowerCase());
  const spanish = new Set();
  for (const v of Object.values(dict.exact)) words(v).forEach((w) => spanish.add(w));
  for (const [, rep] of dict.patterns) words(rep).forEach((w) => spanish.add(w));
  const names = new Set(['ffmpeg', 'youtube', 'twitch', 'tiktok', 'http', 'gta', 'neon']);
  const english = new Set();
  for (const k of Object.keys(dict.exact)) words(k).forEach((w) => { if (!spanish.has(w) && !names.has(w)) english.add(w); });
  const left = PRODUCED.map(([en]) => [en, words(translate(en, dict)).filter((w) => english.has(w))]).filter(([, w]) => w.length);
  assert.deepEqual(left, []);
});

test('pattern replacement: $$ is a dollar sign, also in front of a capture', () => {
  const P = { exact: {}, patterns: [[/^\$(\d+) balance$/, 'Saldo de $$$1'], [/^Cost (\d+)$/, 'Costo $$$$ $1']] };
  assert.equal(translate('$50 balance', P), 'Saldo de $50');
  assert.equal(translate('Cost 7', P), 'Costo $$ 7');
});

test('english: text that translates to itself drops the older source that produced it', () => {
  const P = { exact: {}, patterns: [[/^(\d+) clips ready$/, '$1 clips'], [/^(\d+) clips$/, '$1 clips']] };
  assert.equal(translate('3 clips ready', P), '3 clips');
  assert.equal(english('3 clips', P), '3 clips ready');
  assert.equal(translate('3 clips', P), '3 clips');
  assert.equal(english('3 clips', P), '3 clips');
});

test('the real dictionary: every language of the caption menu shows its name in Spanish and keeps its own', () => {
  const dict = realDictionary(), fs = require('node:fs'), path = require('node:path');
  const html = fs.readFileSync(path.join(__dirname, '..', '..', 'index.html'), 'utf8');
  const menu = html.match(/<select id="language">([\s\S]*?)<\/select>/)[1];
  const named = [...menu.matchAll(/<option value="[^"]*">([^<]+) · ([^<]+)<\/option>/g)].map(m => [m[1], m[2]]);
  assert.equal(named.length, 49);
  const same = new Set(['Urdu', 'Tamil', 'Telugu', 'Malayalam', 'Filipino']); // written the same in Spanish
  for (const [english, own] of named) {
    const shown = translate(english + ' · ' + own, dict);
    assert.ok(shown !== null && shown.endsWith(' · ' + own), english + ' keeps ' + own);
    assert.ok((shown.split(' · ')[0] === english) === same.has(english), english + ' is named in Spanish: ' + shown);
  }
});

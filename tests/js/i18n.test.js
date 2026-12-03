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
  ['Starting', 'Iniciando'],
  ['Starting...', 'Iniciando...'],
  ['Banner bar', 'Barra de banner'],
  ['Import failed. Try the original MP4. HTTP 403', 'La importación falló. Prueba con el MP4 original. HTTP 403'],
  ['Rendering vertical clip with Clean captions', 'Generando el clip vertical con subtítulos Limpio'],
  ['Clean captions', 'subtítulos Limpio'],
  ['Neon glow hook', 'gancho estilo Brillo neón'],
  ['Permanently delete 3 clips and their source videos? This cannot be undone. Download anything you want to keep first.',
    '¿Borrar 3 clips y sus videos originales para siempre? No se puede deshacer. Antes descarga lo que quieras conservar.'],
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

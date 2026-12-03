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

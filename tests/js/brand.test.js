const test = require('node:test');
const assert = require('node:assert/strict');
const { BRAND, fileName } = require('../../brand.js');

test('brand name', () => assert.equal(BRAND, 'Pegao'));

test('slug keeps words and drops accents and punctuation', () => {
  assert.equal(fileName('¿Tirarle un pacho a tu ex?', 'a1b2', 'mp4'), 'pegao-tirarle-un-pacho-a-tu-ex-a1b2.mp4');
});

test('emoji and symbols are dropped', () => {
  assert.equal(fileName('Ñoño 😂 #1', 'x9', 'mp4'), 'pegao-nono-1-x9.mp4');
});

test('a title with nothing usable falls back to the id', () => {
  assert.equal(fileName('!!!', 'x9', 'srt'), 'pegao-x9.srt');
  assert.equal(fileName(undefined, 'x9', 'srt'), 'pegao-x9.srt');
});

test('slug is cut at 40 characters and a suffix goes after the id', () => {
  assert.equal(fileName('a'.repeat(80), 'id', 'jpg', 'portada'), 'pegao-' + 'a'.repeat(40) + '-id-portada.jpg');
});

test('cutting at 40 never leaves a trailing dash', () => {
  assert.equal(fileName('a'.repeat(39) + ' b', 'id', 'mp4'), 'pegao-' + 'a'.repeat(39) + '-id.mp4');
});

test('a leading symbol does not eat a character of the 40', () => {
  assert.equal(fileName('¿' + 'a'.repeat(80), 'id', 'mp4'), 'pegao-' + 'a'.repeat(40) + '-id.mp4');
});

// The server builds subtitle names with the same rule; tests/test_download_names.py reads the same cases.
const cases = require('../fixtures/download-names.json');
for (const c of cases) test('shared case: ' + c.name, () => assert.equal(fileName(c.title, c.id, c.ext, c.suffix), c.expected));

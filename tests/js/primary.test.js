const test = require('node:test');
const assert = require('node:assert/strict');
const { primaryFor, captionText, jobStatus, jobKind } = require('../../ui-state.js');

const video = extra => primaryFor({ mode: 'video', hasUrl: false, running: false, interrupted: false, liveStatus: null, ...extra });
const live = liveStatus => primaryFor({ mode: 'live', hasUrl: false, running: false, interrupted: false, liveStatus });

test('video without a link has no primary', () => assert.equal(video({}), null));
test('video with a link: Make clips', () => assert.equal(video({ hasUrl: true }), 'make'));
test('video while a job runs has no primary', () => assert.equal(video({ hasUrl: true, running: true }), null));
test('an interrupted batch is resumed first', () => {
  assert.equal(video({ interrupted: true }), 'resume-make');
  assert.equal(video({ interrupted: true, hasUrl: true }), 'resume-make');
});
test('an interrupted batch is not offered while a job runs', () => assert.equal(video({ interrupted: true, running: true }), null));

test('live idle: Start live clipping', () => assert.equal(live(null), 'live-start'));
test('live recording: Clip the last 30 s', () => assert.equal(live('recording'), 'live-now'));
test('live starting has no primary', () => assert.equal(live('starting'), null));
test('live over (stopped, ended, error): start again', () => {
  for (const s of ['stopped', 'ended', 'error']) assert.equal(live(s), 'live-start', s);
});
test('live ignores the video state', () => {
  assert.equal(primaryFor({ mode: 'live', hasUrl: true, running: true, interrupted: true, liveStatus: null }), 'live-start');
});
test('one primary at most, always one of the four known ones', () => {
  const known = new Set([null, 'make', 'resume-make', 'live-start', 'live-now']);
  for (const mode of ['live', 'video']) for (const hasUrl of [true, false]) for (const running of [true, false])
    for (const interrupted of [true, false]) for (const liveStatus of [null, 'starting', 'recording', 'stopped', 'ended', 'error', 'x'])
      assert.ok(known.has(primaryFor({ mode, hasUrl, running, interrupted, liveStatus })));
});

test('copied text is the title, a blank line and the caption', () => assert.equal(captionText('Title', 'Caption #tag'), 'Title\n\nCaption #tag'));
test('copied text is the title alone without a caption', () => {
  for (const empty of ['', '  \n', null, undefined]) assert.equal(captionText('Title', empty), 'Title');
});
test('a caption that already starts with the title is copied as it is', () => {
  const written = 'Pleito en la casa\n\nSe armó el lío en la sala\n\n#alofoke #pleito';
  assert.equal(captionText('Pleito en la casa', written), written);
  assert.equal(captionText('Se prendió', 'Se prendió'), 'Se prendió');
});
test('a caption that only mentions the title further in still gets the title first', () => {
  assert.equal(captionText('Pleito', 'Mira el Pleito #viral'), 'Pleito\n\nMira el Pleito #viral');
});

test('a job of the queue shows words the dictionary has, not the ones the server stores', () => {
  const stored = ['queued', 'running', 'done', 'error', 'interrupted', 'canceled'];
  assert.deepEqual(stored.map(jobStatus), ['Waiting', 'Running', 'Done', 'Failed', 'Interrupted', 'Canceled']);
  assert.equal(jobStatus('something new'), 'something new');
  assert.equal(jobKind('make'), 'Make clips');
});

const { mountRows } = require('../../ui-state.js');
// the part of a DOM node list that mountRows uses; `moves` counts the nodes it had to insert, so a poll that changes nothing is seen
const fakeHost = () => ({ kids: [], moves: 0,
  get childNodes() { return this.kids; },
  removeChild(n) { this.kids.splice(this.kids.indexOf(n), 1); },
  insertBefore(n, ref) { const at = this.kids.indexOf(n); if (at >= 0) this.kids.splice(at, 1); this.kids.splice(ref ? this.kids.indexOf(ref) : this.kids.length, 0, n); this.moves++; } });
test('mountRows keeps the node of a row whose signature did not change', () => {
  const host = fakeHost(), cache = new Map();
  let built = 0;
  const row = (key, sig) => ({ key, sig, build: () => ({ key, sig, n: ++built }) });
  mountRows(host, cache, [row('a', 1), row('b', 1)]);
  const [a, b] = host.kids;
  mountRows(host, cache, [row('a', 1), row('b', 2)]);
  assert.equal(host.kids[0], a, 'unchanged row reused');
  assert.notEqual(host.kids[1], b, 'changed row rebuilt');
  assert.equal(built, 3);
});
test('mountRows forgets a row that left the list and keeps the order of the new one', () => {
  const host = fakeHost(), cache = new Map();
  const row = (key, sig) => ({ key, sig, build: () => ({ key }) });
  mountRows(host, cache, [row('a', 1), row('b', 1)]);
  mountRows(host, cache, [row('b', 1)]);
  assert.deepEqual([...cache.keys()], ['b']);
  assert.deepEqual(host.kids.map(n => n.key), ['b']);
  mountRows(host, cache, [row('b', 1), row('a', 1)]);
  assert.deepEqual(host.kids.map(n => n.key), ['b', 'a']);
});

test('mountRows touches no node when nothing changed, and only the changed row when one did', () => {
  const host = fakeHost(), cache = new Map();
  const row = (key, sig) => ({ key, sig, build: () => ({ key, sig }) });
  mountRows(host, cache, [row('a', 1), row('b', 1), row('c', 1)]);
  host.moves = 0;
  mountRows(host, cache, [row('a', 1), row('b', 1), row('c', 1)]);
  assert.equal(host.moves, 0, 'an unchanged list is left alone');
  const [a, , c] = host.kids;
  mountRows(host, cache, [row('a', 1), row('b', 2), row('c', 1)]);
  assert.equal(host.moves, 1, 'one changed row, one insert');
  assert.deepEqual([host.kids[0] === a, host.kids[2] === c], [true, true]);
  assert.deepEqual(host.kids.map(n => n.key), ['a', 'b', 'c']);
});

const { looksLikeLink } = require('../../ui-state.js');
test('looksLikeLink takes a full address and nothing else', () => {
  for (const ok of ['https://www.youtube.com/watch?v=AAAAAAAAAAA', 'http://twitch.tv/alofoke', ' https://youtu.be/zzzzzzzzzzz ']) assert.equal(looksLikeLink(ok), true, ok);
  for (const no of ['', '   ', 'hola esto no es un enlace', 'youtube.com/watch?v=1', 'https://', 'https://localhost', 'https://a.b c', null, undefined]) assert.equal(looksLikeLink(no), false, String(no));
});

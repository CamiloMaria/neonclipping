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

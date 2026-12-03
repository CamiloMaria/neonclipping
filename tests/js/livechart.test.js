const test = require('node:test');
const assert = require('node:assert/strict');
const { bucketize, cutBuckets, liveView, drawBarcode } = require('../../livechart.js');
const { primaryFor } = require('../../ui-state.js');

test('bucketize gives one value per completed server bucket, from the first seen', () => {
  assert.deepEqual(bucketize([{ bucket: 100, count: 3 }, { bucket: 101, count: 5 }]), { first: 100, values: [3, 5] });
});
test('bucketize of nothing is nothing', () => assert.deepEqual(bucketize([]), { first: 0, values: [] }));
test('bucketize fills a bucket the page missed with zero', () => {
  assert.deepEqual(bucketize([{ bucket: 7, count: 7 }, { bucket: 10, count: 9 }]), { first: 7, values: [7, 0, 0, 9] });
});
test('bucketize keeps the latest count of a bucket seen twice', () => {
  assert.deepEqual(bucketize([{ bucket: 4, count: 6 }, { bucket: 5, count: 2 }, { bucket: 4, count: 1 }]), { first: 4, values: [1, 2] });
});

test('cutBuckets puts a clip moment on the server bucket of its wall-clock second', () => {
  assert.deepEqual(cutBuckets([0, 25], 1000), [100, 102]);
  assert.deepEqual(cutBuckets([8], 1005), [101]);
});

const view = state => liveView(state);
const armed = { chat: 'connected (read-only)', chat_armed: true, chat_ready: 6 };

test('no session: idle, start again', () => {
  const v = view(null);
  assert.equal(v.phase, 'idle');
  assert.equal(v.primary, 'live-start');
});
test('starting', () => {
  const v = view({ status: 'starting', chat: 'connecting', clips: [] });
  assert.equal(v.phase, 'starting');
  assert.equal(v.primary, null);
});
test('starting for more than 90 s says it could not connect', () => {
  const v = view({ status: 'starting', chat: 'connecting', clips: [], waited: 91 });
  assert.equal(v.phase, 'starting');
  assert.match(v.message, /^Could not connect to the stream/);
  assert.notEqual(view({ status: 'starting', chat: 'connecting', clips: [], waited: 90 }).message, v.message);
});
test('recording while the chat connects', () => {
  assert.equal(view({ status: 'recording', chat: 'connecting' }).phase, 'chat-connecting');
});
test('recording while the chat reconnects', () => {
  assert.equal(view({ status: 'recording', chat: 'reconnecting (TimeoutError)' }).phase, 'chat-connecting');
});
test('a chat that cannot start is not warm-up', () => {
  const v = view({ status: 'recording', chat: 'pytchat is not installed (pip install pytchat)', chat_armed: true });
  assert.equal(v.phase, 'chat-connecting');
  assert.match(v.message, /pytchat is not installed/);
});
test('warm-up lasts until the server says its spike detector is armed, and counts its buckets', () => {
  const chat = { status: 'recording', chat: 'connected (read-only)' };
  assert.equal(view({ ...chat, chat_armed: false, chat_ready: 0 }).phase, 'warmup');
  assert.equal(view({ ...chat, chat_armed: false, chat_ready: 3 }).message, 'Learning the usual chat speed (3/6)');
  assert.equal(view({ ...chat, chat_armed: false }).message, 'Learning the usual chat speed (0/6)');
  assert.equal(view({ ...chat, chat_armed: true, chat_ready: 6 }).phase, 'recording');
});
test('recording with chat: Clip now is the primary', () => {
  assert.equal(view({ status: 'recording', ...armed }).primary, 'live-now');
});
test('the stream dropped: reconnecting, with the server sentence', () => {
  const stage = 'Connection to the stream dropped. Reconnecting (2/5)';
  const v = view({ status: 'recording', reconnecting: true, stage, ...armed });
  assert.equal(v.phase, 'reconnecting');
  assert.equal(v.primary, 'live-now');
  assert.equal(v.message, stage);
});
test('stopped, ended and error start again', () => {
  for (const status of ['stopped', 'ended', 'error']) {
    const v = view({ status, clips: [], ...armed });
    assert.equal(v.phase, status);
    assert.equal(v.primary, 'live-start');
  }
});
test('an ended session shows the server sentence', () => {
  assert.equal(view({ status: 'ended', stage: 'The stream ended.', clips: [] }).message, 'The stream ended.');
});
test('an error shows its error text', () => {
  assert.equal(view({ status: 'error', error: 'Disk full', clips: [] }).message, 'Disk full');
});
test('the primary always agrees with the one the page highlights by status', () => {
  const chats = ['connecting', 'connected (read-only)', 'reconnecting (X)'];
  for (const status of ['starting', 'recording', 'stopped', 'ended', 'error'])
    for (const chat of chats)
      for (const reconnecting of [false, true])
        for (const chat_armed of [false, true])
          assert.equal(view({ status, chat, reconnecting, chat_armed, clips: [] }).primary, primaryFor({ mode: 'live', liveStatus: status }), `${status}/${chat}/${reconnecting}/${chat_armed}`);
});

// drawBarcode writes the DOM: a stand-in with the two calls it makes
global.document = { createElement: () => ({ style: {}, className: '' }) };
const strip = () => ({ kids: [], replaceChildren(...k) { this.kids = k; } });
const draw = (series, cuts) => { const el = strip(); drawBarcode(el, series, cuts); return el.kids; };

test('no samples: no bars and no cut marks', () => assert.equal(draw({ first: 0, values: [] }, [3, 4]).length, 0));
test('a cut bar is full height and no normal bar reaches it', () => {
  const bars = draw(bucketize([{ bucket: 10, count: 9 }, { bucket: 11, count: 2 }, { bucket: 12, count: 5 }]), [11]);
  assert.deepEqual(bars.map(b => b.style.height), ['80%', '100%', '44%']);
  assert.deepEqual(bars.map(b => b.className), ['', 'cut', '']);
  assert.equal(bars[1].style.background, 'var(--hue-2)');
  assert.equal(bars[0].style.background, 'var(--brand-text)');
});
test('at most 60 bars, the latest ones', () => {
  const values = Array.from({ length: 100 }, (_, k) => k + 1);
  const bars = draw({ first: 500, values }, []);
  assert.equal(bars.length, 60);
  assert.equal(bars[59].style.height, '80%');
});
test('a cut before the first sample is not drawn', () => {
  assert.equal(draw({ first: 50, values: [1, 2] }, [10]).length, 2);
});

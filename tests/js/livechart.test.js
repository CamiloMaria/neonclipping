const test = require('node:test');
const assert = require('node:assert/strict');
const { bucketize, cutBuckets, liveView } = require('../../livechart.js');
const { primaryFor } = require('../../ui-state.js');

test('bucketize keeps the last chat_now of each ten seconds', () => {
  assert.deepEqual(bucketize([{ t: 0, chat_now: 3 }, { t: 4, chat_now: 5 }, { t: 12, chat_now: 2 }]), [5, 2]);
});
test('bucketize of nothing is nothing', () => assert.deepEqual(bucketize([]), []));
test('bucketize fills the gap with zeros', () => {
  assert.deepEqual(bucketize([{ t: 0, chat_now: 7 }, { t: 35, chat_now: 9 }]), [7, 0, 0, 9]);
});
test('bucketize counts from the first sample, not from zero', () => {
  assert.deepEqual(bucketize([{ t: 100, chat_now: 1 }, { t: 111, chat_now: 2 }]), [1, 2]);
});

test('cutBuckets maps session seconds to bucket indexes', () => assert.deepEqual(cutBuckets([0, 25], 0), [0, 2]));
test('cutBuckets drops a cut made before the first sample', () => assert.deepEqual(cutBuckets([5, 130], 100), [3]));

const view = (state, buckets = []) => liveView(state, buckets);
const six = [3, 4, 5, 6, 7, 8];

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
  const v = view({ status: 'recording', chat: 'pytchat is not installed (pip install pytchat)' }, six);
  assert.equal(v.phase, 'chat-connecting');
  assert.match(v.message, /pytchat is not installed/);
});
test('warm-up needs six non-empty ten-second windows', () => {
  const chat = { status: 'recording', chat: 'connected (read-only)' };
  assert.equal(view(chat, [0, 0, 0, 0, 0, 0, 0]).phase, 'warmup');
  assert.equal(view(chat, [1, 0, 2, 0, 3, 0, 4, 0, 5]).phase, 'warmup');
  assert.equal(view(chat, six).phase, 'recording');
});
test('recording with chat: Clip now is the primary', () => {
  const v = view({ status: 'recording', chat: 'connected (read-only)' }, six);
  assert.equal(v.primary, 'live-now');
});
test('the stream dropped: reconnecting, with the server sentence', () => {
  const stage = 'Connection to the stream dropped. Reconnecting (2/5)';
  const v = view({ status: 'recording', reconnecting: true, stage, chat: 'connected (read-only)' }, six);
  assert.equal(v.phase, 'reconnecting');
  assert.equal(v.primary, 'live-now');
  assert.equal(v.message, stage);
});
test('stopped, ended and error start again', () => {
  for (const status of ['stopped', 'ended', 'error']) {
    const v = view({ status, chat: 'connected (read-only)', clips: [] }, six);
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
        for (const b of [[], six])
          assert.equal(view({ status, chat, reconnecting, clips: [] }, b).primary, primaryFor({ mode: 'live', liveStatus: status }), `${status}/${chat}/${reconnecting}`);
});

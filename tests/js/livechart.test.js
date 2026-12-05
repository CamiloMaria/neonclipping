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
// What state.moments says (live_moments publishes it): the card tells where clips really come from.
const moments = (producer, extra) => ({ producer, next_pass: null, fallback: producer === 'fallback', fallback_reason: '', failed_streak: 0, alive_at: 1000, clip_every: 0, keywords: false, ...extra });
const recording = m => ({ status: 'recording', ...armed, moments: m });
const noSpikes = v => assert.doesNotMatch(v.message, /spike|pico|peak/i);
const AI = 'The AI reads the transcript to find clips.';

test('the AI producer says the AI reads the transcript and when the next pass is', () => {
  const v = view(recording(moments('whole', { next_pass: 1000 + 250 })));
  assert.equal(v.phase, 'recording');
  assert.equal(v.primary, 'live-now');
  assert.equal(v.message, AI + ' Next pass in about 5 min.');
  noSpikes(v);
  assert.equal(view(recording(moments('whole', { next_pass: 1000 + 59 }))).message, AI + ' Next pass in under a minute.');
  assert.equal(view(recording(moments('whole'))).message, AI);
});
test('a pass that is late does not claim a time: the next pass is due now', () => {
  assert.equal(view(recording(moments('whole', { next_pass: 1000 - 5 }))).message, AI + ' Next pass due now.');
  assert.equal(view(recording(moments('whole', { next_pass: 1000 }))).message, AI + ' Next pass due now.');
});
test('keywords and the timer that run beside the AI are named when they are on', () => {
  assert.equal(view(recording(moments('whole', { keywords: true }))).message, AI + ' Keywords also cut clips.');
  assert.equal(view(recording(moments('whole', { clip_every: 5 }))).message, AI + ' A clip is also cut every 5 min.');
  assert.equal(view(recording(moments('whole', { next_pass: 1000 + 250, keywords: true, clip_every: 10 }))).message,
    AI + ' Next pass in about 5 min. Keywords also cut clips. A clip is also cut every 10 min.');
});
test('the backup mode says why the AI is not picking the clips', () => {
  const why = r => view(recording(moments('fallback', { fallback_reason: r }))).message;
  assert.equal(why('sin proveedor'), 'Backup mode: no AI provider is set up, so clips are cut on a timer.');
  assert.equal(why('sin transcripción'), 'Backup mode: there is no transcript to read, so clips are cut on a timer.');
  assert.equal(why('fallos'), 'Backup mode: the AI failed twice in a row, so clips are cut on a timer until it works again.');
  assert.equal(why(''), 'Backup mode: the AI is not available, so clips are cut on a timer.');
  assert.equal(why('algo nuevo'), 'Backup mode: the AI is not available, so clips are cut on a timer.');
  noSpikes(view(recording(moments('fallback', { fallback_reason: 'fallos' }))));
  assert.equal(view(recording(moments('fallback', { fallback_reason: 'sin proveedor', keywords: true, clip_every: 2 }))).message,
    'Backup mode: no AI provider is set up, so clips are cut on a timer. Keywords also cut clips. A clip is also cut every 2 min.');
});
test('the backup mode shows while the chat is not connected', () => {
  const v = view({ status: 'recording', chat: 'pytchat is not installed (pip install pytchat)', moments: moments('fallback', { fallback_reason: 'sin proveedor' }) });
  assert.equal(v.phase, 'chat-connecting');
  assert.equal(v.primary, 'live-now');
  assert.equal(v.message, 'Backup mode: no AI provider is set up, so clips are cut on a timer.');
});
test('the AI sentence shows while the chat connects, and without a finder the chat sentence stays', () => {
  assert.equal(view({ status: 'recording', chat: 'connecting', moments: moments('whole') }).message, AI);
  assert.equal(view({ status: 'recording', chat: 'connecting' }).message, 'Recording. Connecting to the chat…');
});
test('the timer producer says how often a clip is cut', () => {
  assert.equal(view(recording(moments('timer', { clip_every: 5 }))).message, 'A clip is cut every 5 min.');
  assert.equal(view(recording(moments('timer', { clip_every: 5, keywords: true }))).message, 'A clip is cut every 5 min. Keywords also cut clips.');
  const v = view(recording(moments('timer')));
  assert.equal(v.message, 'Clips are cut on the timer you chose.');
  noSpikes(v);
});
test('with no producer only keywords and Clip now cut clips', () => {
  const v = view(recording(moments('off', { keywords: true })));
  assert.equal(v.message, 'The AI pass is off for this session. Clips come from keywords or Clip now.');
  noSpikes(v);
  assert.equal(view(recording(moments('off'))).message, 'The AI pass is off for this session. Clips come only from Clip now.');
});
test('a producer this page does not know is not read as the AI', () => {
  const v = view(recording(moments('telepathy', { next_pass: 1000 + 250 })));
  assert.equal(v.message, 'The clip finder is running, but this page does not know where its clips come from.');
  noSpikes(v);
});
test('a session with no clip finder state does not pretend: it says the finder has not reported', () => {
  const v = view({ status: 'recording', ...armed });
  assert.equal(v.phase, 'recording');
  assert.equal(v.message, 'The clip finder has not reported yet. Clip now still works.');
  noSpikes(v);
});
test('the chat baseline warm-up no longer gates clips: the message is the same, the phase stays for the hype meter', () => {
  const chat = { status: 'recording', chat: 'connected (read-only)', moments: moments('whole') };
  const warm = view({ ...chat, chat_armed: false, chat_ready: 3 });
  assert.equal(warm.phase, 'warmup');
  assert.equal(warm.primary, 'live-now');
  assert.equal(warm.message, view({ ...chat, chat_armed: true, chat_ready: 6 }).message);
  assert.equal(view({ ...chat, chat_armed: true, chat_ready: 6 }).phase, 'recording');
  noSpikes(warm);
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

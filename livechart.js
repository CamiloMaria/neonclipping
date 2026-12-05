// The live state card: which phase a session is in, and the barcode of chat speed under it.
// bucketize, cutBuckets and liveView are pure (node tests cover them); drawBarcode only writes the DOM.
// The server counts chat in wall-clock ten-second buckets. The card reads its completed buckets (state.chat_bucket,
// state.chat_last). Where the clips come from is read from state.moments, which the clip finder publishes.

const LIVE_BUCKET = 10;       // seconds of chat per bar: the server's bucket length
const LIVE_STARTING_MAX = 90; // seconds in "starting" before the card says the stream did not open
const LIVE_BARS = 60;         // bars on screen: the last ten minutes
const LIVE_NORMAL_MAX = 80;   // a normal bar never reaches the height of a cut bar, so a cut is not told by colour alone

// Samples {bucket, count}: one per completed server bucket (a repeat of a bucket keeps the latest). -> {first, values},
// one value per bucket from the first one seen to the last, 0 for a bucket the page missed.
function bucketize(samples) {
  if (!samples.length) return { first: 0, values: [] };
  const first = Math.min(...samples.map(s => s.bucket)), values = [];
  for (const s of samples) {
    while (values.length <= s.bucket - first) values.push(0);
    values[s.bucket - first] = s.count;
  }
  return { first, values };
}

// Clip moments in session seconds -> server bucket index, given the unix time of second 0 (state.started).
function cutBuckets(clipTimes, started, bucketSec = LIVE_BUCKET) {
  return clipTimes.map(t => Math.floor((started + t) / bucketSec));
}

// What the card shows for a server state. state.waited is how long this page has seen "starting" (the server has no clock then).
function liveView(state) {
  if (!state || !state.status) return { phase: 'idle', primary: 'live-start', message: '' };
  const over = ['stopped', 'ended', 'error'].includes(state.status);
  if (state.status === 'starting') {
    const late = (state.waited || 0) > LIVE_STARTING_MAX;
    return { phase: 'starting', primary: null, message: late
      ? 'Could not connect to the stream. Check that it is on air and the link is right, then press Stop and try again.'
      : 'Starting the recorder…' };
  }
  if (over) {
    return { phase: state.status, primary: 'live-start', message: state.status === 'error' ? state.error || 'Could not start' : state.stage || '' };
  }
  if (state.reconnecting) return { phase: 'reconnecting', primary: 'live-now', message: state.stage };
  if (state.chat !== 'connected (read-only)') {
    // The finder cuts clips whether or not the chat is up, so its sentence leads; the chat status goes to the hype line (app.js).
    return { phase: 'chat-connecting', primary: 'live-now', message: state.moments ? clipSource(state.moments)
      : !state.chat || state.chat === 'connecting' ? 'Recording. Connecting to the chat…' : 'Chat: ' + state.chat };
  }
  // The chat baseline (state.chat_armed) only feeds the hype meter now, so the warm-up phase keeps its id but not its own message.
  return { phase: state.chat_armed ? 'recording' : 'warmup', primary: 'live-now', message: clipSource(state.moments) };
}

// Backup-mode reasons the finder publishes (Spanish server text) -> the English clause the card shows.
const LIVE_FALLBACK_WHY = {
  'sin proveedor': 'no AI provider is set up, so clips are cut on a timer.',
  'sin transcripción': 'there is no transcript to read, so clips are cut on a timer.',
  'fallos': 'the AI failed twice in a row, so clips are cut on a timer until it works again.',
};

// Where this session's clips come from, from state.moments: the producer, then the sources that run beside it (the keyword
// detector, and the timer the creator chose). next_pass and alive_at are both server unix seconds.
function clipSource(m) {
  if (!m || !m.producer) return 'The clip finder has not reported yet. Clip now still works.';
  const timer = m.clip_every > 0 ? m.clip_every : 0, keywords = m.keywords ? ' Keywords also cut clips.' : '';
  const also = timer ? ' A clip is also cut every ' + timer + ' min.' : '';
  if (m.producer === 'fallback') return 'Backup mode: ' + (LIVE_FALLBACK_WHY[m.fallback_reason] || 'the AI is not available, so clips are cut on a timer.') + keywords + also;
  if (m.producer === 'timer') return (timer ? 'A clip is cut every ' + timer + ' min.' : 'Clips are cut on the timer you chose.') + keywords;
  if (m.producer === 'off') return 'The AI pass is off for this session. Clips come ' + (m.keywords === false ? 'only from' : 'from keywords or') + ' Clip now.';
  if (m.producer !== 'whole') return 'The clip finder is running, but this page does not know where its clips come from.';
  const left = m.next_pass != null && m.alive_at != null ? m.next_pass - m.alive_at : null;
  const pass = left == null ? '' : left <= 0 ? ' Next pass due now.' : left < 60 ? ' Next pass in under a minute.' : ' Next pass in about ' + Math.ceil(left / 60) + ' min.';
  return 'The AI reads the transcript to find clips.' + pass + keywords + also;
}

// One thin bar per ten seconds, at most the last LIVE_BARS. series is bucketize's answer, cuts are bucket indexes. A bar where a
// clip was cut is full height and uses the live hue; normal bars stop short of it. Nothing seen yet: nothing drawn.
function drawBarcode(el, series, cuts) {
  const { first, values } = series;
  if (!values.length) { el.replaceChildren(); return; }
  const last = Math.max(first + values.length - 1, ...cuts);
  const from = Math.max(first, last - LIVE_BARS + 1), cut = new Set(cuts);
  const peak = Math.max(1, ...values.slice(Math.max(0, from - first)));
  const bars = [];
  for (let k = from; k <= last; k++) {
    const bar = document.createElement('i'), isCut = cut.has(k);
    bar.style.height = (isCut ? 100 : Math.max(4, Math.round(LIVE_NORMAL_MAX * (values[k - first] || 0) / peak))) + '%';
    bar.style.background = isCut ? 'var(--hue-2)' : 'var(--brand-text)';
    if (isCut) bar.className = 'cut';
    bars.push(bar);
  }
  el.replaceChildren(...bars);
}

if (typeof module !== 'undefined') module.exports = { bucketize, cutBuckets, liveView, drawBarcode };

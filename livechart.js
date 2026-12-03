// The live state card: which phase a session is in, and the barcode of chat speed under it.
// bucketize, cutBuckets and liveView are pure (node tests cover them); drawBarcode only writes the DOM.

const LIVE_BUCKET = 10;       // seconds of chat per bar
const LIVE_WARMUP = 6;        // non-empty ten-second windows before the spike detector can trust "usual"
const LIVE_STARTING_MAX = 90; // seconds in "starting" before the card says the stream did not open
const LIVE_BARS = 60;         // bars on screen: the last ten minutes

// Samples {t: session seconds, chat_now} -> one value per ten-second window, counted from the first sample.
// A window's value is the last chat_now seen in it; a window with no sample is 0.
function bucketize(samples, bucketSec = LIVE_BUCKET) {
  if (!samples.length) return [];
  const t0 = samples[0].t, out = [];
  for (const s of samples) {
    const k = Math.floor((s.t - t0) / bucketSec);
    if (k < 0) continue;
    while (out.length <= k) out.push(0);
    out[k] = s.chat_now;
  }
  return out;
}

// Clip times in session seconds -> the window each one falls in. A cut made before the first sample has no bar.
function cutBuckets(clipTimes, t0, bucketSec = LIVE_BUCKET) {
  return clipTimes.map(t => Math.floor((t - t0) / bucketSec)).filter(k => k >= 0);
}

// What the card shows for a server state. state.waited is how long this page has seen "starting" (the server has no clock then).
function liveView(state, buckets) {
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
    return { phase: 'chat-connecting', primary: 'live-now',
      message: !state.chat || state.chat === 'connecting' ? 'Recording. Connecting to the chat…' : 'Chat: ' + state.chat };
  }
  const talking = buckets.filter(v => v > 0).length;
  if (talking < LIVE_WARMUP) {
    return { phase: 'warmup', primary: 'live-now', message: 'Learning the usual chat speed (' + talking + '/' + LIVE_WARMUP + ')' };
  }
  return { phase: 'recording', primary: 'live-now', message: 'Watching the chat for spikes.' };
}

// One thin bar per ten seconds, at most the last LIVE_BARS. A bar where a clip was cut is full height and uses the live hue,
// so it does not depend on colour alone.
function drawBarcode(el, buckets, cuts) {
  const cut = new Set(cuts);
  const total = Math.max(buckets.length, cuts.length ? Math.max(...cuts) + 1 : 0);
  const first = Math.max(0, total - LIVE_BARS);
  const peak = Math.max(1, ...buckets.slice(first));
  const bars = [];
  for (let k = first; k < total; k++) {
    const bar = document.createElement('i');
    const isCut = cut.has(k);
    bar.style.height = (isCut ? 100 : Math.max(4, Math.round(100 * (buckets[k] || 0) / peak))) + '%';
    bar.style.background = isCut ? 'var(--hue-2)' : 'var(--brand-text)';
    if (isCut) bar.className = 'cut';
    bars.push(bar);
  }
  el.replaceChildren(...bars);
}

if (typeof module !== 'undefined') module.exports = { bucketize, cutBuckets, liveView, drawBarcode };

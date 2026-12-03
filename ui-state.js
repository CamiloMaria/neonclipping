// Which of the four action buttons is the one filled primary for a state of the Create clips view. null: none.
// Pure on purpose: app.js reads the page and applies the answer.
function primaryFor(s) {
  if (s.mode === 'live') {
    if (s.liveStatus === 'recording') return 'live-now';
    return !s.liveStatus || ['stopped', 'ended', 'error'].includes(s.liveStatus) ? 'live-start' : null;
  }
  if (s.running) return null;
  if (s.interrupted) return 'resume-make';
  return s.hasUrl ? 'make' : null;
}
if (typeof module !== 'undefined') module.exports = { primaryFor };

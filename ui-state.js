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

// Every error the user can see goes through here: one box that stays until it is closed. The sentence is Spanish when the
// dictionary knows the message and the generic one when it does not; the English original is always under Details.
function showError(el, err) {
  const raw = String(err instanceof Error ? err.message : err == null ? '' : err).trim();
  const i18n = window.I18n;
  const sentence = i18n ? i18n.t(i18n.knows(raw) ? raw : 'Something went wrong.') : raw || 'Something went wrong.';
  const part = (tag, cls, text) => { const n = document.createElement(tag); n.className = cls; n.textContent = text; return n; };
  const box = part('div', 'error-box', ''), copy = part('button', 'error-copy', 'Copy text'), close = part('button', 'error-close', '×');
  box.setAttribute('role', 'alert');
  copy.type = close.type = 'button';
  close.setAttribute('aria-label', 'Close');
  copy.onclick = async () => {
    // execCommand needs no permission and works on plain http; the clipboard API is the fallback
    const ta = document.createElement('textarea'); ta.value = raw; document.body.appendChild(ta); ta.select();
    let done = false; try { done = document.execCommand('copy'); } catch (e) { /* use the clipboard API */ }
    ta.remove(); copy.focus();
    if (!done) { try { await navigator.clipboard.writeText(raw); done = true; } catch (e) { return; } }
    copy.textContent = 'Copied';
    setTimeout(() => { copy.textContent = 'Copy text'; }, 1500);
  };
  close.onclick = () => { box.remove(); if (el.id === 'composer-note') el.hidden = true; };
  const actions = part('div', 'error-actions', '');
  actions.append(copy, close);
  box.append(part('p', 'error-text', sentence), actions);
  if (raw) {
    const details = document.createElement('details'), pre = part('pre', '', raw);
    pre.dataset.i18n = 'off'; // the original stays as the server wrote it
    details.append(part('summary', '', 'Details'), pre);
    box.append(details);
  }
  el.replaceChildren(box);
  el.hidden = false;
  if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
}
if (typeof module !== 'undefined') module.exports = { primaryFor };

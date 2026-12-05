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

// What the link field accepts as a link: a full address, because that is what the server takes. Anything else is not one yet.
function looksLikeLink(text) { return /^https?:\/\/[^\s/]+\.[^\s/]+\S*$/i.test(String(text || '').trim()); }

// Every error the user can see goes through here: one box that stays until it is closed. The sentence is Spanish when the
// dictionary knows the message and the generic one when it does not; the English original is always under Details, followed
// by the technical cause when the error carries one (err.detail).
const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])';
function showError(el, err) {
  const raw = String(err instanceof Error ? err.message : err == null ? '' : err).trim();
  const cause = err && err.detail ? String(err.detail).trim() : '';
  const full = cause && cause !== raw ? raw + '\n\n' + cause : raw;
  const i18n = window.I18n;
  const sentence = i18n ? i18n.t(i18n.knows(raw) ? raw : 'Something went wrong.') : raw || 'Something went wrong.';
  const part = (tag, cls, text) => { const n = document.createElement(tag); n.className = cls; n.textContent = text; return n; };
  const box = part('div', 'error-box', ''), copy = part('button', 'error-copy', 'Copy text'), close = part('button', 'error-close', '×');
  const before = document.activeElement; // where the user was when the error came up
  if (!el.closest('[role=status],[role=alert],[aria-live]')) box.setAttribute('role', 'alert'); // a live region host already announces it
  copy.type = close.type = 'button';
  close.setAttribute('aria-label', 'Close');
  copy.onclick = async () => {
    // execCommand needs no permission and works on plain http; the clipboard API is the fallback.
    // Inside a modal dialog everything outside it is inert, so the textarea goes into the dialog.
    const ta = document.createElement('textarea'); ta.value = full; (copy.closest('dialog') || document.body).appendChild(ta); ta.select();
    let done = false; try { done = document.execCommand('copy'); } catch (e) { /* use the clipboard API */ }
    ta.remove(); copy.focus();
    if (!done) { try { await navigator.clipboard.writeText(full); done = true; } catch (e) { /* reported on the button */ } }
    copy.textContent = done ? 'Copied' : 'Could not copy';
    setTimeout(() => { copy.textContent = 'Copy text'; }, 1500);
  };
  close.onclick = () => {
    // focus goes back to where the user was, or to the control just before the box, never to the page
    const usable = n => n && n.isConnected && !box.contains(n) && n.checkVisibility && n.checkVisibility() && !n.disabled;
    let back = usable(before) && before !== document.body ? before : null;
    if (!back) for (const n of document.querySelectorAll(FOCUSABLE)) {
      if (box.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING) break;
      if (usable(n)) back = n;
    }
    box.remove();
    if (el.id === 'composer-note') el.hidden = true;
    if (back) back.focus();
  };
  const actions = part('div', 'error-actions', '');
  actions.append(copy, close);
  box.append(part('p', 'error-text', sentence), actions);
  if (full) {
    const details = document.createElement('details'), pre = part('pre', '', full);
    pre.dataset.i18n = 'off'; // the original stays as the server wrote it
    details.append(part('summary', '', 'Details'), pre);
    box.append(details);
  }
  el.replaceChildren(box);
  el.hidden = false;
  if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
}
// What "Copy text" puts on the clipboard: the title, and the caption under it after a blank line when there is one.
// The clips Pegao writes itself already start their caption with the title, so it is not put in front a second time.
function captionText(title, caption) {
  const t = String(title || '').trim(), c = String(caption || '').trim();
  return c && !(t && c.startsWith(t)) ? t + '\n\n' + c : c || t;
}

// Copy without needing a secure page: the clipboard API first, a hidden textarea and execCommand when it refuses. false when both fail.
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* not a secure page, or denied */ }
  const before = document.activeElement, ta = document.createElement('textarea');
  ta.value = text; ta.setAttribute('aria-hidden', 'true'); ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
  document.body.appendChild(ta); ta.select();
  let done = false; try { done = document.execCommand('copy'); } catch (e) { /* reported by the caller */ }
  ta.remove(); if (before && before.focus) before.focus();
  return done;
}

// A short confirmation that disappears by itself, announced politely.
function toast(text) {
  let host = document.getElementById('toasts');
  if (!host) { host = document.createElement('div'); host.id = 'toasts'; host.setAttribute('role', 'status'); document.body.appendChild(host); }
  const t = document.createElement('div'); t.className = 'toast'; t.textContent = text; host.appendChild(t);
  setTimeout(() => t.remove(), 2500);
}
// The words of a queued job, written in English so the dictionary translates them (the server stores 'queued', 'make', ...).
const JOB_STATUS = { queued: 'Waiting', running: 'Running', done: 'Done', error: 'Failed', interrupted: 'Interrupted', canceled: 'Canceled' };
function jobStatus(status) { return JOB_STATUS[status] || status; }
function jobKind(kind) { return kind === 'make' ? 'Make clips' : kind; }

// Puts a list's rows into its host while a job keeps changing some of them. A row whose signature did not change keeps its
// node, and stays where it is: only the rows that went away are removed and only new or changed ones are inserted, so keyboard
// focus and an opened error box inside an untouched row survive every poll. A changed row is built detached (showError scrolls
// its host into view, and only an attached node moves the page); when the focus was inside the row it replaces, it moves to the
// same control of the new one. `cache` is the caller's Map, one per list.
function mountRows(host, cache, rows) {
  const active = typeof document !== 'undefined' ? document.activeElement : null;
  let refocus = null;
  const nodes = rows.map(row => {
    const hit = cache.get(row.key);
    if (hit && hit.sig === row.sig) return hit.node;
    const node = row.build();
    if (hit && active && hit.node.contains && hit.node.contains(active)) refocus = { node, at: [...hit.node.querySelectorAll(FOCUSABLE)].indexOf(active) };
    cache.set(row.key, { sig: row.sig, node });
    return node;
  });
  const keep = new Set(rows.map(row => row.key)), mine = new Set(nodes);
  for (const key of [...cache.keys()]) if (!keep.has(key)) cache.delete(key);
  for (const old of [...host.childNodes]) if (!mine.has(old)) host.removeChild(old);
  nodes.forEach((node, i) => { if (host.childNodes[i] !== node) host.insertBefore(node, host.childNodes[i] || null); });
  const target = refocus && refocus.at >= 0 && refocus.node.querySelectorAll(FOCUSABLE)[refocus.at];
  if (target) target.focus();
}

if (typeof module !== 'undefined') module.exports = { primaryFor, captionText, jobStatus, jobKind, mountRows, looksLikeLink };

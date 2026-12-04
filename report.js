// "Report a problem" dialog, opened from the sidebar (window.openReport). Everything here is user-triggered; see report.py for what is removed from the text.
(() => {
  const css = `
  #rp-dlg{width:min(720px,94vw);max-height:90vh;overflow:auto;background:var(--panel,#171320);color:var(--white,#fbf6ff);border:1px solid var(--hairline,#2e2923);border-radius:16px;padding:20px 22px;font:14px/1.5 system-ui,sans-serif}
  #rp-dlg::backdrop{background:#000a}
  #rp-dlg h2{margin:0 0 4px;font-size:20px}
  #rp-dlg .rp-card{border:1px solid var(--line,#30263e);border-radius:12px;padding:12px 14px;margin:10px 0}
  #rp-dlg .rp-card b{display:block;margin-bottom:2px}
  #rp-dlg .rp-safe{border-color:var(--lime,#d4fb58)}
  #rp-dlg p{margin:4px 0;color:var(--muted,#a99db7)}
  #rp-dlg textarea{width:100%;box-sizing:border-box;background:var(--sunken,#110f0d);color:var(--white,#f3eee8);border:1px solid var(--line,#30263e);border-radius:8px;padding:8px;font:12px/1.4 ui-monospace,Consolas,monospace}
  #rp-dlg button,#rp-dlg a.rp-a{background:transparent;color:var(--text,#f3eee8);border:1px solid var(--line-strong,#443d34);border-radius:8px;padding:8px 14px;font:600 13px system-ui,sans-serif;cursor:pointer;text-decoration:none;display:inline-block;margin-top:6px}
  #rp-dlg .rp-safe a.rp-a{background:var(--brand,#ff8a1f);color:var(--brand-ink,#1a1208);border-color:transparent}
  #rp-dlg button[disabled]{background:var(--sunken,#110f0d);color:var(--muted,#a39a8f);border-color:transparent;cursor:not-allowed}
  #rp-dlg .rp-x{background:transparent;color:var(--muted,#a99db7);border:1px solid var(--line,#30263e)}
  #rp-dlg label.rp-c{display:flex;gap:8px;align-items:flex-start;margin-top:6px;color:var(--white,#fbf6ff)}
  #rp-msg{margin-top:6px;color:var(--lime,#d4fb58)}`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

  const el = (tag, props = {}, ...kids) => {
    const n = Object.assign(document.createElement(tag), props);
    kids.forEach(k => n.append(k)); return n;
  };
  const en = t => el('p', { textContent: t });

  const dlg = el('dialog', { id: 'rp-dlg' });
  const note = el('textarea', { rows: 2, placeholder: 'What went wrong? (optional)' });
  const diag = el('textarea', { rows: 9, readOnly: true });
  const consent = el('input', { type: 'checkbox', id: 'rp-consent' });
  const sendBtn = el('button', { type: 'button', textContent: 'Send directly', disabled: true });
  const issueA = el('a', { className: 'rp-a', target: '_blank', rel: 'noopener', textContent: 'Open GitHub issue' });
  const dlA = el('a', { className: 'rp-a', textContent: 'Download diagnostics' });
  const msg = el('div', { id: 'rp-msg' });
  let canSend = false, timer = 0;

  const card = (cls, title, ...body) => el('div', { className: 'rp-card ' + cls },
    el('b', { textContent: title }), ...body);

  dlg.append(
    el('h2', { textContent: 'Report a problem' }),
    en('Something broke? Tell us and we can fix it for everyone. You choose how much to share. Nothing is sent unless you press a button.'),
    note,
    card('rp-safe', '1 · GitHub issue (safest)',
      en('Opens a pre-filled page on GitHub. You read it, edit it, and press Submit yourself. It is public, so we remove links, user names, e-mails and IP addresses first.'),
      issueA),
    card('', '2 · Download the diagnostics file',
      en('Saves the same text as a file. Send it to the developer yourself (for example in a GitHub issue). Your log stays on your computer until you share it.'),
      dlA),
    card('', '3 · Send directly to the developer (optional)',
      en('If you want a fix quickly, send the text below straight to the developer. Only technical details: versions and error messages. No personal data, no videos, no links. Used only to fix Pegao. If you prefer not to, use option 1 or 2.'),
      diag,
      el('label', { className: 'rp-c' }, consent, el('span', { textContent: 'I have read this text and allow sending it.' })),
      sendBtn, msg),
    el('button', { className: 'rp-x', type: 'button', textContent: 'Close', onclick: () => dlg.close() }));
  document.body.append(dlg);

  const refresh = async () => {
    try {
      const r = await fetch('/report/info?note=' + encodeURIComponent(note.value));
      const j = await r.json();
      diag.value = j.diagnostics; issueA.href = j.issue_url;
      dlA.href = '/report/download?note=' + encodeURIComponent(note.value); dlA.download = 'pegao-diagnostics.txt';
      canSend = !!j.can_send;
      if (!canSend) msg.textContent = 'Direct sending is not set up in this version. Use option 1 or 2.';
      sendBtn.disabled = !(consent.checked && canSend);
    } catch (e) { diag.value = 'Could not read diagnostics: ' + e.message; }
  };
  window.openReport = () => { msg.textContent = ''; dlg.showModal(); refresh(); };
  note.oninput = () => { clearTimeout(timer); timer = setTimeout(refresh, 400); };
  consent.onchange = () => { sendBtn.disabled = !(consent.checked && canSend); };
  sendBtn.onclick = async () => {
    sendBtn.disabled = true; msg.textContent = '…';
    try {
      const r = await fetch('/report/send', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ consent: consent.checked, note: note.value }) });
      const j = await r.json();
      msg.textContent = j.message || j.detail || 'Done';
    } catch (e) { msg.textContent = 'Could not send: ' + e.message; }
    sendBtn.disabled = !(consent.checked && canSend);
  };

  // Errors the page itself catches are written to the local log (server removes links/paths). Never loops on its own failures.
  let logging = false;
  const logErr = (stage, error) => {
    if (logging) return; logging = true;
    fetch('/report/log', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stage, error: String(error).slice(0, 600) }) })
      .catch(() => {}).finally(() => { logging = false; });
  };
  addEventListener('unhandledrejection', e => logErr('page', (e.reason && e.reason.message) || e.reason));
  addEventListener('error', e => logErr('page', e.message));
})();

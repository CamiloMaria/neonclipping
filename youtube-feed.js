(function () {
  const refreshNote = document.getElementById('youtube-refresh-note');
  const liveGrid = document.getElementById('youtube-live');
  const videoGrid = document.getElementById('youtube-videos');
  const sort = document.getElementById('youtube-sort');
  const scope = document.getElementById('youtube-scope');
  const sidebarCount = document.getElementById('youtube-live-count');
  const status = document.getElementById('youtube-feed-status');
  const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
  const dateLabel = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' });
  let payload;
  let timer;
  let running = false;
  let queued = false;
  const rendered = {};

  function node(tag, css, text) {
    const element = document.createElement(tag);
    if (css) element.className = css;
    if (text) element.textContent = text;
    return element;
  }

  function isSaved(item) {
    return (payload.saved_channels || []).includes(item.channel?.toLowerCase()) ||
      (payload.saved_ids || []).includes(item.channel_id);
  }

  function card(item) {
    const url = 'https://www.youtube.com/watch?v=' + item.id;
    const article = node('article', 'youtube-card');
    const watch = node('a', 'youtube-thumb');
    watch.href = url;
    watch.target = '_blank';
    watch.rel = 'noopener noreferrer';
    watch.setAttribute('aria-label', 'Watch on YouTube: ' + item.title);
    const thumb = node('img');
    thumb.src = 'https://i.ytimg.com/vi/' + item.id + '/mqdefault.jpg';
    thumb.loading = 'lazy';
    thumb.referrerPolicy = 'no-referrer';
    thumb.alt = '';
    watch.append(thumb);
    if (item.live) watch.append(node('span', 'youtube-live-label', '● LIVE'));
    const details = node('div', 'youtube-card-details');
    const heading = node('h3', '', item.title);
    heading.dataset.i18n = 'off';
    details.append(heading);
    const meta = [];
    if (item.replay) meta.push('Replay');
    if (Number.isFinite(item.views)) meta.push(compact.format(item.views) + (item.live ? ' watching' : ' views'));
    if (item.published && !item.live) meta.push(dateLabel.format(item.published * 1000));
    const who = node('span', '', item.creator);
    who.dataset.i18n = 'off';
    const line = node('p');
    line.append(who, ...meta.flatMap(part => [' · ', part]));
    details.append(line);
    const use = node('button', 'mini-btn youtube-use', item.live ? 'Use live link' : 'Use in Create clips');
    use.type = 'button';
    use.onclick = () => {
      if (item.live) showLiveControls();
      else { document.querySelector('[data-view="editor"]').click(); setInputMode('video'); }
      const input = document.getElementById(item.live ? 'live-url' : 'url');
      const panel = input.closest('details');
      if (panel) panel.open = true;
      input.value = url;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.focus();
    };
    const saved = isSaved(item);
    const save = node('button', 'mini-btn', saved ? 'Manage creator' : 'Add to Creators');
    save.type = 'button';
    save.hidden = !item.channel;
    save.onclick = async () => {
      if (saved || isSaved(item)) {
        document.querySelector('[data-view="creators"]').click();
        return;
      }
      save.disabled = true;
      try {
        await saveTrackedCreator('https://www.youtube.com/' + item.channel, false);
        payload.saved_channels = [...(payload.saved_channels || []), item.channel.toLowerCase()];
        status.textContent = item.creator + ' added. Enable auto-clipping in Creators.';
        render();
      } catch (error) {
        showError(status, error);
      } finally {
        save.disabled = false;
      }
    };
    const actions = node('div', 'youtube-card-actions');
    actions.append(use, save);
    details.append(actions);
    article.append(watch, details);
    return article;
  }

  function setText(element, message) {
    const shown = window.I18n ? I18n.original(element) : element.textContent;
    if (shown !== message) element.textContent = message;
  }

  // Before the first answer, and while a refresh has nothing to show yet: 16:9 silhouettes where the cards will be.
  function showLoading(grid) {
    if (rendered[grid.id] === 'loading') return;
    rendered[grid.id] = 'loading';
    grid.replaceChildren(...[1, 2, 3].map(() => {
      const silhouette = node('div', 'skeleton youtube-skeleton');
      silhouette.setAttribute('aria-hidden', 'true');
      return silhouette;
    }));
  }

  // The empty state is one sentence; `action` is the one filled button (label, handler) that goes with it.
  function updateGrid(grid, entries, message, action) {
    const signature = JSON.stringify([entries, message, !!action, entries.map(isSaved)]);
    if (rendered[grid.id] === signature) return;
    rendered[grid.id] = signature;
    if (entries.length) { grid.replaceChildren(...entries.map(card)); return; }
    const empty = node('div', 'empty-state youtube-empty');
    empty.append(node('p', '', message));
    if (action) {
      const button = node('button', 'btn-primary', action[0]);
      button.type = 'button';
      button.onclick = action[1];
      empty.append(button);
    }
    grid.replaceChildren(empty);
  }

  function addChannel() {
    document.querySelector('[data-view="creators"]').click();
    document.getElementById('creator-url').focus();
  }

  function render() {
    const { updated, refreshing, channels, live_checked: liveChecked, failures } = payload;
    const watchingSaved = scope.value === 'saved';
    const selected = watchingSaved ? payload.saved_feed || { live: [], latest: [], popular: [] } : payload;
    const { live, latest, popular } = selected;
    const noSaved = watchingSaved && !(payload.saved_channels || []).length;
    const checked = updated && new Date(updated * 1000).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
    const note = refreshing ? 'Checking YouTube…' :
      !updated ? 'YouTube is temporarily unavailable. Retrying automatically.' :
      'Updated ' + checked + ' · ' + liveChecked + '/' + channels + ' live feeds checked' +
        (failures ? ' · ' + failures + (failures === 1 ? ' channel did not answer' : ' channels did not answer') : '');
    setText(refreshNote, note);
    sidebarCount.hidden = !payload.live.length;
    setText(sidebarCount, payload.live.length ? String(payload.live.length) + ' LIVE' : '');
    if (refreshing && !noSaved && !live.length) showLoading(liveGrid);
    else updateGrid(liveGrid, live, noSaved ? 'Add a YouTube channel in Creators or save one from this feed.' :
      liveChecked ? 'No live streams found among the checked creators.' : 'Live status is temporarily unavailable.');
    const videos = sort.value === 'latest' ? latest : popular;
    if (refreshing && !noSaved && !videos.length) showLoading(videoGrid);
    else if (!updated && !videos.length) updateGrid(videoGrid, videos, 'YouTube is temporarily unavailable. Retrying automatically.', ['Try again', poll]);
    else updateGrid(videoGrid, videos, noSaved ? 'Saved YouTube channels will appear here.' : 'No videos available here yet.',
      videos.length ? null : ['Add creator', addChannel]);
  }

  async function poll() {
    clearTimeout(timer);
    if (document.hidden || running) return;
    running = true;
    try {
      const response = await fetch('/youtube-feed', { cache: 'no-store' });
      if (!response.ok) throw new Error('Feed unavailable');
      payload = await response.json();
      render();
    } catch {
      setText(refreshNote, 'Could not update the feed. Retrying automatically.');
      if (!payload) for (const grid of [liveGrid, videoGrid]) updateGrid(grid, [], 'Could not update the feed. Retrying automatically.');
    } finally {
      running = false;
      timer = setTimeout(poll, queued ? 0 : payload?.refreshing ? 2500 : 45000);
      queued = false;
    }
  }

  sort.onchange = () => { if (payload) render(); };
  scope.onchange = () => { if (payload) render(); };
  document.addEventListener('creator-watchlist-change', () => {
    if (running) queued = true;
    else poll();
  });
  document.addEventListener('visibilitychange', poll);
  showLoading(liveGrid);
  showLoading(videoGrid);
  poll();
})();

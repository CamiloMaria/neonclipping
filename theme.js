// Theme switch. Loaded before the stylesheets so the right palette is set before the first paint.
// Precedence: ?theme= in the address, then the saved choice, then dark.
(function () {
  var KEY = 'pegao-theme';
  var ok = function (t) { return t === 'dark' || t === 'light'; };
  var stored = function () { try { return localStorage.getItem(KEY); } catch (e) { return null; } };
  var fromUrl = new URLSearchParams(location.search).get('theme');
  var root = document.documentElement;
  root.dataset.theme = ok(fromUrl) ? fromUrl : ok(stored()) ? stored() : 'dark';
  window.PegaoTheme = {
    get: function () { return root.dataset.theme === 'light' ? 'light' : 'dark'; },
    set: function (t) {
      if (!ok(t)) return;
      root.dataset.theme = t;
      try { localStorage.setItem(KEY, t); } catch (e) { /* private mode: the choice lasts until reload */ }
      window.dispatchEvent(new CustomEvent('pegao-theme', { detail: t }));
    }
  };
})();

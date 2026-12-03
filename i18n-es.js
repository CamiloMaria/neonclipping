// English -> Spanish (Dominican) dictionary for the runtime translator in i18n.js.
// exact: whole strings (whitespace-collapsed); patterns: [RegExp, replacement with $1 captures] for dynamic text.
// A key is always English; a Spanish value is never a key.
(function () {
  // ytdl.GUIDE, word for word (ytdl.py)
  var GUIDE = 'YouTube blocked this download (its bot check). This happens on shared, mobile-data or VPN internet. Fix, easiest first: ' +
    '1) Click Upload video and upload the MP4 instead (always works). ' +
    '2) Sign in to YouTube in Chrome, then set NEONCLIPPING_COOKIES_BROWSER=chrome (Edge or Firefox also work) and restart ' +
    '(see README: YouTube bot check). ' +
    '3) Try another network (home Wi-Fi, VPN off). ' +
    'The tool already updated its downloader and tried several other YouTube modes.';
  var exact = {
    'Live': 'En vivo',
    'Edit clip': 'Editar clip',
    'Face + gameplay': 'Invitado + set',
    'Impact (bold pop)': 'Impacto (fuerte)',
    'Copy prompt': 'Copiar prompt',
    'Copied ✓': 'Copiado ✓',
    'Preset set. Fine-tune by drawing in step 03 if your cam sits a bit differently.':
      'Preset aplicado. Ajústalo dibujando en el paso 03 si tu cámara está un poco distinta.',
    "Sign in to confirm you're not a bot": 'Inicia sesión para confirmar que no eres un bot'
  };
  exact[GUIDE] = 'YouTube bloqueó esta descarga (su verificación de bot). Pasa con internet compartido, de datos móviles o con VPN. ' +
    'Arréglalo, lo más fácil primero: ' +
    '1) Toca Subir video y sube el MP4 (siempre funciona). ' +
    '2) Inicia sesión en YouTube en Chrome, luego pon NEONCLIPPING_COOKIES_BROWSER=chrome (Edge o Firefox también sirven) y reinicia ' +
    '(mira el README: verificación de bot de YouTube). ' +
    '3) Prueba con otra red (el wifi de la casa, sin VPN). ' +
    'La herramienta ya actualizó su descargador y probó otros modos de YouTube.';
  window.I18N_ES = {
    exact: exact,
    patterns: [
      // yt-dlp wraps it: "ERROR: [youtube] <id>: Sign in to confirm you’re not a bot. Use --cookies-from-browser ..."
      [/^(.*?)Sign in to confirm you['’]re not a bot\.?(.*)$/, '$1Inicia sesión para confirmar que no eres un bot.$2']
    ]
  };
})();

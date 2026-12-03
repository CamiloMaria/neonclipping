var BRAND = 'Pegao'; // var, so it is also window.BRAND
// Download name: pegao-<slug of the title, max 40>-<id>[-<suffix>].<ext>; no usable title leaves pegao-<id>.
function fileName(title, id, ext, suffix) {
  const slug = String(title || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40).replace(/-+$/, '');
  return [BRAND.toLowerCase(), slug, id, suffix].filter(Boolean).join('-') + '.' + ext;
}
if (typeof module !== 'undefined') module.exports = { BRAND, fileName };

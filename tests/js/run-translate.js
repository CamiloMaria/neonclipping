// Reads a JSON array of strings on stdin; prints the JSON list of those the dictionary cannot translate.
globalThis.window = globalThis;
require('../../i18n-es.js');
const { translate } = require('../../i18n.js');
let raw = '';
process.stdin.on('data', c => { raw += c; }).on('end', () => {
  console.log(JSON.stringify(JSON.parse(raw).filter(s => translate(s, window.I18N_ES) === null)));
});

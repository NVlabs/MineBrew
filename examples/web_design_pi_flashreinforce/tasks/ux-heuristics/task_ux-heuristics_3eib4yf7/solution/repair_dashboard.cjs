const fs = require('node:fs');
const path = require('node:path');

function updateRendering(publicDir) {
  const file = path.join(publicDir, 'app.js');
  let source = fs.readFileSync(file, 'utf8');
  source = source.replace(
    'document.documentElement.lang = language;',
    "document.documentElement.lang = language;\n document.documentElement.dir = arabic ? 'rtl' : 'ltr';"
  );
  source = source.replace("Intl.NumberFormat('en-US'", 'Intl.NumberFormat(formatLocale');
  source = source.replace("Intl.DateTimeFormat('en-US'", 'Intl.DateTimeFormat(formatLocale');
  for (const cls of ['reference', 'phone', 'clock', 'equation']) {
    source = source.replaceAll(
      new RegExp(`<span class="${cls}">(.*?)</span>`, 'g'),
      `<bdi class="${cls}" dir="ltr">$1</bdi>`
    );
  }
  fs.writeFileSync(file, source);
}

function updateLayout(publicDir) {
  const file = path.join(publicDir, 'styles.css');
  let source = fs.readFileSync(file, 'utf8');
  const replacements = [
    ['direction:ltr;text-align:left', 'direction:inherit;text-align:start'],
    ['text-align:left', 'text-align:start'],
    ['direction:ltr;', 'direction:inherit;'],
    ['.arabic .summary-card{transform:scaleX(-1)}', ''],
    ['border-right:1px solid #d5dce7;', 'border-inline-end:1px solid #d5dce7;'],
    ['margin-right:8px', 'margin-inline-end:8px'],
    ['width:136px;height:44px;', 'width:auto;max-width:100%;min-height:44px;'],
    ['white-space:nowrap;overflow:hidden;', 'white-space:normal;overflow:visible;'],
    ['.action span{flex-shrink:0}', '.action span{flex-shrink:1;min-width:0;overflow-wrap:anywhere}'],
    ['#composer-actions{display:flex;', '#composer-actions{display:flex;flex-wrap:wrap;'],
  ];
  for (const [before, after] of replacements) source = source.replaceAll(before, after);
  source += `
/* Response/navigation symbols follow the reading direction. */
.arabic :is(.back-icon,.next-icon,.reply-icon){transform:scaleX(-1)}
.facts dd{overflow-wrap:anywhere}
`;
  fs.writeFileSync(file, source);
}

const publicDir = path.join(process.argv[2], 'public');
updateRendering(publicDir);
updateLayout(publicDir);

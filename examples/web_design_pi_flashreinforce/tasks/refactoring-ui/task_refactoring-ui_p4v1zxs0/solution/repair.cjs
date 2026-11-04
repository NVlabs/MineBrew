const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(process.argv[2] || '/work/relay-docs');
const page = path.join(root, 'release-notes.html');
let html = fs.readFileSync(page, 'utf8');
for (const [className, tag] of [['page-title','h1'], ['release-title','h2'], ['section-title','h3']]) {
  const pattern = new RegExp('<span class="' + className + '">(.*?)</span>', 'g');
  html = html.replace(pattern, (_, text) => `<${tag} class="${className}">${text}</${tag}>`);
}
// The summaries belong to the complete release history here.
html = html.replace(/class="card-summary"/g, '');
fs.writeFileSync(page, html);
fs.writeFileSync(path.join(root, 'assets/site.css'), `
@font-face {
  font-family: Relay Sans;
  src: url("fonts/Inter.ttf");
  font-weight: 100 900;
  font-display: swap;
}
* { box-sizing: border-box; }
html { font-size: 100%; }
body {
  margin: 0;
  background: #f8fafc;
  color: #27364a;
  font-family: Relay Sans, sans-serif;
  font-size: 1.125rem;
  font-weight: 400;
  line-height: 1.625;
}
a { color: #254fab; text-underline-offset: .2em; }
a:hover { color: #172c60; }
a:focus-visible { outline: 2px solid #254fab; outline-offset: 4px; }
.site-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  padding: 24px 32px;
  border-bottom: 1px solid #dce3ed;
}
.site-header nav { display: flex; flex-wrap: wrap; gap: 16px 24px; }
.brand { color: #27364a; font-size: 1.5rem; font-weight: 600; text-decoration: none; }
main { padding: 32px 24px; }
.page-intro, .contents, .help-note { max-width: 65ch; margin-inline: auto; }
.page-intro { margin-bottom: 32px; }
.page-title, .release-title, .section-title { font-weight: 600; line-height: 1.2; overflow-wrap: anywhere; }
.page-title { font-size: 2.25rem; margin: 0 0 16px; }
.page-intro p { margin: 0 0 16px; }
.docs-layout { display: flex; flex-direction: column; gap: 32px; }
.contents { width: 100%; border-bottom: 1px solid #dce3ed; padding-bottom: 24px; font-size: .875rem; }
.contents-label { font-weight: 600; margin-bottom: 8px; }
.contents ul {
  list-style: none; padding: 0; margin: 0;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
  gap: 8px 24px;
}
.contents li { min-width: 0; }
.nav-label { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.release-feed { width: 100%; max-width: calc(65ch + 48px); margin-inline: auto; }
.release-entry {
  padding: 24px; margin: 0 0 48px;
  background: white; border: 1px solid #dce3ed; border-radius: 8px;
  text-align: left;
}
.release-title { font-size: 1.5rem; margin: 0 0 8px; }
.release-date { font-size: .875rem; margin: 0 0 24px; color: #526175; }
.release-body p { margin: 0 0 16px; overflow-wrap: anywhere; }
.release-body > p:last-child { margin-bottom: 0; }
.section-title { font-size: 1.25rem; margin: 32px 0 16px; }
.migration-warning { background: #fff7e5; border-left: 4px solid #a56216; padding: 16px; margin-bottom: 24px; }
.migration-warning p { margin: 0; }
.help-note { font-size: .875rem; }
footer { padding: 24px; text-align: center; border-top: 1px solid #dce3ed; font-size: .875rem; }
@media (max-width: 640px) {
  .site-header { padding: 16px; }
  main { padding: 24px 16px; }
  .release-entry { padding: 16px; }
}
`);

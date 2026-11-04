import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const project = process.argv[2];
const here = path.dirname(fileURLToPath(import.meta.url));
const cssPath = path.join(project, 'src/style.css');
let css = fs.readFileSync(cssPath, 'utf8');
css = css.replace('[data-reveal]{opacity:0;transform:translateY(35px)}', '[data-reveal]{opacity:1}');
if (!css.includes('.river-motion .scene')) css += `
/* The illustrations hold a beat while the reading column remains in flow. */
@media (min-width:701px) and (prefers-reduced-motion:no-preference) {
  .river-motion .scene { position:sticky; top:12vh; }
}
`;
fs.writeFileSync(cssPath, css);
fs.copyFileSync(path.join(here, 'story.js'), path.join(project, 'src/story.js'));

import {readFile, writeFile, copyFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {join, dirname} from 'node:path';
const root = process.argv[2] || '/app';
const here = dirname(fileURLToPath(import.meta.url));
const path = join(root, 'index.html');
let html = await readFile(path, 'utf8');
html = html.replace(/<script type="module">[\s\S]*?<\/script>/, '<script type="module" src="./upload-ui.js"></script>');
html = html.replace('</head>', `<style>
progress{width:min(80%,540px);height:18px;accent-color:#007da0}
#task-card[data-state="committed"] progress{accent-color:#176336}
#task-card[data-state="failed"] progress{accent-color:#9d2424}
#task-card h2{font-size:1rem}pre{white-space:pre-wrap;overflow-wrap:anywhere}
.sr-only{position:absolute;width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
</style></head>`);
await copyFile(join(here, 'upload-ui.js'), join(root, 'upload-ui.js'));
await writeFile(path, html);

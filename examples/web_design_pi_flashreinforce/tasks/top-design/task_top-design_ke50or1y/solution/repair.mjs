import fs from 'node:fs';
import path from 'node:path';
const root=process.argv[2];
const studio=path.join(root,'src/styles/studio.css');
const tokens='\n:root {\n  --page-gutter:clamp(1rem,4vw,6rem);\n  --section-space:clamp(4rem,9vw,10rem);\n  --reading-measure:65ch;\n}\n';
if(!fs.readFileSync(studio,'utf8').includes('--reading-measure:'))fs.appendFileSync(studio,tokens);
fs.writeFileSync(path.join(root,'src/styles/courtyard.css'),fs.readFileSync(new URL('./layout.css',import.meta.url)));

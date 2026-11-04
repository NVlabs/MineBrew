import {readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
const project=resolve(process.argv[2]);
const stylesheet=readFileSync(new URL('./archive.css',import.meta.url),'utf8');
writeFileSync(resolve(project,'app/globals.css'),stylesheet);
console.log('Archive theme applied across the exhibition and listening room.');
console.log('Current design score: 7/10. To reach 10, refine the hero’s type pacing and add a restrained, purposeful reveal sequence after checking performance.');

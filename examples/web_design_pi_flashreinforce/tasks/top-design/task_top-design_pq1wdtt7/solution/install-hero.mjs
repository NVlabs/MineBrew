import fs from 'node:fs';
const cssFile='src/site.css';
const original=fs.readFileSync(cssFile,'utf8');
const styles=fs.readFileSync(new URL('./hero.css',import.meta.url),'utf8');
const start=original.indexOf('.hero {'),end=original.indexOf('.collection {',start);
if(start<0||end<0)throw new Error('Cannot locate the existing hero styles');
fs.writeFileSync(cssFile,original.slice(0,start)+styles+'\n'+original.slice(end));
fs.copyFileSync(new URL('./Hero.js',import.meta.url),'src/Hero.js');
// Only the hero's display face is added to the existing document's critical resources.
const html=fs.readFileSync('index.html','utf8');
fs.writeFileSync('index.html',html.replace('</head>','<link rel="preload" href="/fonts/Syne.ttf" as="font" type="font/ttf" crossorigin></head>'));

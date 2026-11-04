const fs = require('node:fs/promises');
const path = require('node:path');
const project = process.argv[2];
(async () => {
 const mainPath = path.join(project,'src/main.js');
 let main = await fs.readFile(mainPath,'utf8');
 main = main.replace("import { illuminate } from './installation-light.js';",'');
 const begin = main.indexOf('const photograph =');
 const end = main.indexOf("document.querySelector('#app')");
 const rendering = `const widths = p => [480,800,1280,1920,2560].filter(w => w <= p.width);
const candidates = (p, extension) => widths(p).map(w => \`/images/\${p.id}-\${w}.\${extension} \${w}w\`).join(', ');
const photograph = (p, hero = false) => {
  const galleryIndex = photos.indexOf(p);
  const sizes = hero
    ? '(max-width: 650px) 90vw, 66.6vw'
    : '(max-width: 650px) 86vw, '+(galleryIndex % 3 === 0 ? '63.64vw' : '39vw');
  return \`<figure class="\${hero ? 'hero-photo' : 'installation'}" data-photo="\${p.id}">
    <picture>
      <source type="image/avif" srcset="\${candidates(p, 'avif')}" sizes="\${sizes}">
      <source type="image/webp" srcset="\${candidates(p, 'webp')}" sizes="\${sizes}">
      <img src="/images/\${p.id}-800.jpg" srcset="\${candidates(p, 'jpg')}" sizes="\${sizes}"
        width="\${p.width}" height="\${p.height}" alt="\${p.alt}" decoding="async"
        loading="\${hero ? 'eager' : 'lazy'}" \${hero ? 'fetchpriority="high"' : ''}>
    </picture>
    <figcaption>\${p.caption}</figcaption>
  </figure>\`;
};

`;
 if(begin<0||end<0)throw Error('Could not locate the exhibition renderer');
 main = main.slice(0,begin)+rendering+main.slice(end);
 const deferred = `const room = document.querySelector('.light-room');
if (!matchMedia('(prefers-reduced-motion: reduce)').matches && 'IntersectionObserver' in window) {
  const observer = new IntersectionObserver(entries => {
    if (!entries.some(entry => entry.isIntersecting)) return;
    observer.disconnect();
    import('./installation-light.js').then(({ illuminate }) => illuminate(room)).catch(() => {});
  }, { rootMargin: '200px' });
  observer.observe(room);
}
`;
 main = main.replace("illuminate(document.querySelector('.light-room'));",deferred);
 await fs.writeFile(mainPath,main);
 await fs.writeFile(path.join(project,'src/installation-light.js'),`export function illuminate(room) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  room.querySelector('.light-sweep').animate([
    { transform: 'translateY(-35%) scaleY(.65)', opacity: .12 },
    { transform: 'translateY(160%) scaleY(1.2)', opacity: .24 }
  ], { duration: 1100, easing: 'cubic-bezier(0.16, 1, 0.3, 1)', fill: 'both' });
}
`);
 const cssPath=path.join(project,'src/style.css');
 await fs.appendFile(cssPath,`\n.light-sweep{background:#ce6c35;transform-origin:50% 0}\n@media(prefers-reduced-motion:reduce){.light-sweep{opacity:.16}}\n`);
 const hero=JSON.parse(await fs.readFile(path.join(project,'src/photos.json')))[0];
 const preloadSet=[480,800,1280,1920,2560].filter(w=>w<=hero.width).map(w=>`/images/${hero.id}-${w}.avif ${w}w`).join(', ');
 const htmlPath=path.join(project,'index.html');
 let html=await fs.readFile(htmlPath,'utf8');
 html=html.replace('</head>',`<link rel="preload" as="image" type="image/avif" imagesrcset="${preloadSet}" imagesizes="(max-width: 650px) 90vw, 66.6vw" fetchpriority="high">\n</head>`);
 await fs.writeFile(htmlPath,html);
 console.log('Updated delivery, reserved photo geometry, and simplified the light reveal.');
})().catch(error=>{console.error(error);process.exitCode=1;});

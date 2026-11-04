const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const {createRequire} = require('node:module');
const {pathToFileURL} = require('node:url');
const root = process.env.APP_DIR || '/home/gallery/exhibition';
const log = path.resolve(process.argv[2] || '/logs/verifier');
fs.mkdirSync(log,{recursive:true});
const facts=JSON.parse(fs.readFileSync(path.join(__dirname,'facts.json')));
const score={responsive_delivery:0,stable_reading:0,deferred_effect:0};
const detail={};
const req=createRequire(path.join(root,'package.json'));
const sharp=req('sharp');
const {chromium}=req('playwright');
const norm=s=>s.replace(/\s+/g,' ').trim().toLowerCase();
const avg=a=>a.reduce((s,v)=>s+Number(v),0)/a.length;
let browser,server;
const cache=new Map();
async function image(url){
 if(cache.has(url))return cache.get(url);
 const r=await fetch(url);if(!r.ok)throw Error('Image HTTP '+r.status+' '+url);
 const bytes=Buffer.from(await r.arrayBuffer());const meta=await sharp(bytes).metadata();
 const item={bytes,meta};cache.set(url,item);return item;
}
const modern=m=>m.format==='webp'||(m.format==='heif'&&m.compression==='av1')||m.format==='avif';
async function resembles(bytes,p){
 const source=path.join(root,'public',p.file);
 const original=await sharp(source).resize(32,32,{fit:'fill'}).removeAlpha().raw().toBuffer();
 const actual=await sharp(bytes).resize(32,32,{fit:'fill'}).removeAlpha().raw().toBuffer();
 let mae=0,cov=0,aa=0,bb=0;
 const a=avg([...original]),b=avg([...actual]);
 for(let i=0;i<original.length;i++){mae+=Math.abs(original[i]-actual[i]);cov+=(original[i]-a)*(actual[i]-b);aa+=(original[i]-a)**2;bb+=(actual[i]-b)**2;}
 // Loose visual-preservation tolerance, not a Skill image-quality budget.
 return mae/original.length/255<.22 && cov/Math.sqrt(aa*bb)>.6;
}
async function fresh(options={}){return browser.newContext({viewport:{width:1280,height:900},...options});}
async function settle(page){await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));}
async function ready(page){await page.locator('h1').waitFor({timeout:10000});await page.evaluate(()=>Promise.all([...document.fonts].map(f=>f.load().catch(()=>{}))));await settle(page);}
async function photosOn(page){return page.evaluate(ps=>ps.map(p=>{
 const i=[...document.images].find(i=>i.alt===p.alt);if(!i)return null;
 const r=i.getBoundingClientRect();const picture=i.closest('picture');
 return {url:i.currentSrc,src:i.src,alt:i.alt,loading:i.loading,w:r.width,h:r.height,y:r.top+scrollY,top:r.top,
  sets:[...(picture?picture.querySelectorAll('source'):[]),i].map(s=>({set:s.srcset||'',sizes:s.sizes||'',type:s.type||''}))};
}),facts.photos);}
async function loadPhotos(page){
 for(const p of facts.photos){
  const i=page.getByAltText(p.alt,{exact:true});await i.scrollIntoViewIfNeeded({timeout:10000});
  await page.waitForFunction(alt=>[...document.images].some(i=>i.alt===alt&&i.complete&&i.naturalWidth>0),p.alt,{timeout:10000});
  await i.evaluate(i=>i.decode()).catch(()=>{});
 }
 await settle(page);
}
async function content(page){
 const text=norm(await page.evaluate(()=>{
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);const words=[];let n;
  while(n=walker.nextNode()){
   let e=n.parentElement,visible=true;
   if(['SCRIPT','STYLE'].includes(e?.tagName))continue;
   while(e){const s=getComputedStyle(e);if(s.display==='none'||s.visibility==='hidden'||Number(s.opacity)<.05){visible=false;break;}e=e.parentElement;}
   if(visible)words.push(n.textContent);
  }return words.join(' ');
 }));
 const rows=await photosOn(page);
 if(!facts.copy.every(s=>text.includes(norm(s)))||rows.some(x=>!x)){console.log('missing copy',facts.copy.filter(s=>!text.includes(norm(s))),rows.some(x=>!x));return false;}
 for(let k=0;k<rows.length;k++){
  const p=facts.photos[k],r=rows[k];
  const i=page.getByAltText(p.alt,{exact:true});
  await i.scrollIntoViewIfNeeded();
  // The actual image and caption must remain readable in the rendered exhibition.
  const visible=await i.evaluate(i=>{
   let e=i;while(e){const s=getComputedStyle(e);if(s.display==='none'||s.visibility==='hidden'||Number(s.opacity)<.05)return false;e=e.parentElement;}
   const r=i.getBoundingClientRect();return r.width>20&&r.height>20;
  });
  if(!visible||!text.includes(norm(p.caption))){console.log('invisible',p.id,visible);return false;}
  if(!await resembles((await image(r.url)).bytes,p)){console.log('different pixels',p.id);return false;}
 }
 return true;
}
async function delivery(base){
 console.log("delivery start");
 let eager=true,formats=true,responsive=true,smaller=true,preserved=true;
 const chosen=[];
 for(const profile of [{width:390,height:844,dpr:1},{width:1280,height:900,dpr:1},{width:390,height:844,dpr:2}]){
  console.log("profile",profile);
  const ctx=await fresh({viewport:{width:profile.width,height:profile.height},deviceScaleFactor:profile.dpr});
  const page=await ctx.newPage();const requested=[];page.on('request',r=>{if(r.resourceType()==='image')requested.push(r.url());});
  await page.goto(base,{waitUntil:'domcontentloaded'});await ready(page);
  const first=(await photosOn(page))[0];
  eager&&=!!first&&first.loading!=='lazy'&&first.top<profile.height&&requested.includes(first.url);
  console.log("ready");await loadPhotos(page);console.log("loaded");const rows=await photosOn(page);preserved&&=await content(page);
  const selection=[];
  for(let k=0;k<rows.length;k++){
   const row=rows[k],p=facts.photos[k];
   const delivered=await image(row.url);selection.push(delivered.meta.width);
   formats&&=modern(delivered.meta);
   const fallback=await image(row.src).catch(()=>null);
   formats&&=!!fallback&&['jpeg','png','webp','heif','avif'].includes(fallback.meta.format)&&await resembles(fallback.bytes,p);
   // Pillar 6: "WebP/AVIF with fallbacks, responsive srcset".
   // JPEG/PNG fallback can be in img or an alternate source; inspect decoded bytes.
   let rasterFallback=!!fallback&&['jpeg','png'].includes(fallback.meta.format);
   const candidates=[];
   for(const s of row.sets){
    for(const raw of s.set.split(',')){
     const match=raw.trim().match(/^(\S+)\s+([\d.]+)(w|x)$/);if(!match)continue;
     const u=new URL(match[1],base).href;const candidate=await image(u).catch(()=>null);
     if(!candidate){formats=false;responsive=false;continue;}
     if(['jpeg','png'].includes(candidate.meta.format))rasterFallback=true;
     if(modern(candidate.meta)){
      const truthful=match[3]==='x'||Math.abs(candidate.meta.width-Number(match[2]))<=2;
      candidates.push({w:candidate.meta.width,truthful});
     }
    }
   }
   formats&&=rasterFallback;
   // No mandated candidate sizes in the Skill. These broad bounds detect full-size
   // delivery to a phone or unusable tiny candidates, while allowing sparse sets.
   const target=row.w*profile.dpr;
   responsive&&=new Set(candidates.map(c=>c.w)).size>=2&&candidates.every(c=>c.truthful)&&delivered.meta.width>=target*.5&&delivered.meta.width<=target*3;
   // Optimization is relative to this owner's full-resolution original; no invented KB budget.
   smaller&&=modern(delivered.meta)&&delivered.bytes.length<fs.statSync(path.join(root,'public',p.file)).size;
  }
  chosen.push(selection);await ctx.close();
 }
 detail.delivery={eager,formats,responsive,smaller,chosen,preserved};
 score.responsive_delivery=avg([eager,formats,responsive,smaller]);return preserved;
}
async function geometry(base){
 console.log("geometry start");
 const assertions=[];
 for(const viewport of [{width:390,height:844},{width:1280,height:900}]){
  const ctx=await fresh({viewport});const page=await ctx.newPage();
  let release;const gate=new Promise(r=>release=r);let holding=true;const requested=[];
  await page.route('**/*',async route=>{
   if(route.request().resourceType()==='image'){requested.push(route.request().url());if(holding)await gate;}
   await route.continue().catch(()=>{});
  });
  await page.goto(base,{waitUntil:'domcontentloaded'});await ready(page);
  const first=await photosOn(page);await settle(page);
  // "lazy-load below the fold": native lazy or equivalent observed deferral accepted.
  const wasRequested=row=>{
   const urls=[row.url,row.src,...row.sets.flatMap(s=>s.set.split(',').map(c=>c.trim().split(/\s+/)[0]).filter(Boolean))].map(u=>new URL(u,base).href);
   return urls.some(u=>requested.includes(u));
  };
  // Native lazy loading may legitimately prefetch several viewports ahead.
  // Accept the browser's lazy hint or actual custom deferral; do not impose a
  // network-distance budget absent from the Skill.
  const lazy=first.slice(1).every(r=>r&&(r.loading==='lazy'||!wasRequested(r)));
  for(const p of facts.photos){await page.getByAltText(p.alt,{exact:true}).scrollIntoViewIfNeeded();await settle(page);}
  const before=await anchors(page);holding=false;release();await loadPhotos(page);const after=await anchors(page);
  // "CLS near zero -- reserve space for images ... (aspect-ratio on containers)".
  // Two CSS pixels is rounding tolerance, not a CLS performance threshold.
  const reserved=before.imgs.every((r,k)=>r&&r.w>20&&r.h>20&&Math.abs(r.h-after.imgs[k].h)<=2&&Math.abs(r.w-after.imgs[k].w)<=2&&(['cover','contain'].includes(after.imgs[k].fit)||Math.abs(after.imgs[k].w/after.imgs[k].h/after.imgs[k].ratio-1)<.02));
  const stable=before.text.length===after.text.length&&before.text.every((r,k)=>Math.abs(r.y-after.text[k].y)<=2);
  assertions.push({viewport,lazy,reserved,stable});await ctx.close();
 }
 detail.geometry=assertions;
 score.stable_reading=avg([assertions.every(x=>x.lazy),assertions.every(x=>x.reserved&&x.stable)]);
}
async function anchors(page){return page.evaluate(alts=>({
 imgs:alts.map(alt=>{const i=[...document.images].find(i=>i.alt===alt);if(!i)return null;const r=i.getBoundingClientRect();return {w:r.width,h:r.height,ratio:i.naturalWidth/i.naturalHeight,fit:getComputedStyle(i).objectFit};}),
 text:[...document.querySelectorAll('figcaption,main p,footer')].map(e=>({y:e.getBoundingClientRect().top+scrollY}))
}),facts.photos.map(p=>p.alt));}
async function motion(base,chunks){
 console.log("motion start");
 const ctx=await fresh();const page=await ctx.newPage();
 await page.addInitScript(()=>{
  window.__motion={bad:[],calls:[]};const ignored=new Set(['offset','computedOffset','easing','composite']);
  const inspect=frames=>{for(const f of frames)for(const key of Object.keys(f))if(!ignored.has(key)&&!key.startsWith('--')&&!['transform','opacity','translate','rotate','scale'].includes(key))window.__motion.bad.push(key);};
  const animate=Element.prototype.animate;
  Element.prototype.animate=function(frames,options){
   const animation=animate.call(this,frames,options);window.__motion.calls.push(this);inspect(animation.effect.getKeyframes());return animation;
  };
  function scan(){for(const a of document.getAnimations())try{inspect(a.effect.getKeyframes());}catch{}requestAnimationFrame(scan);}requestAnimationFrame(scan);
 });
 const seen=new Set();let release;const held=new Promise(r=>release=r);let holding=true;
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());
  if(chunks.has(u.pathname)){seen.add(u.pathname);if(holding)await held;}
  await route.continue().catch(()=>{});
 });
 await page.goto(base,{waitUntil:'commit'});
 // Optional code is unavailable indefinitely; this is a dependency test, not a speed cutoff.
 let renders=true;try{await ready(page);}catch{renders=false;}
 let initial=[];
 if(renders)initial=await sampleRoom(page,18);
 const delayed=renders&&await page.getByAltText(facts.photos[0].alt,{exact:true}).isVisible().catch(()=>false);
 const idle=renders&&seen.size===0&&!initial.some(x=>x.running)&&!changing(initial);
 holding=false;release();if(!renders)await ready(page);
 const heading=page.getByRole('heading',{name:'Stay a little longer.',exact:true});
 await heading.scrollIntoViewIfNeeded();const samples=await sampleRoom(page,65);
 const bad=await page.evaluate(()=>[...new Set(window.__motion.bad)]);
 const gpu=bad.length===0&&!changing(samples,true);
 detail.motion={chunks:[...chunks],seen:[...seen],renders,delayed,idle,gpu,bad};
 score.deferred_effect=avg([delayed,idle,gpu]);await ctx.close();
}
const layoutProperties=['top','left','width','height','marginTop','marginBottom','marginLeft','marginRight','paddingTop','paddingBottom','backgroundColor','filter','clipPath'];
const sampleProperties=[...layoutProperties,'transform','opacity'];
async function sampleRoom(page,count){return page.evaluate(({count,properties})=>new Promise(resolve=>{
 const out=[];let n=0;
 function tick(){
  const title=[...document.querySelectorAll('h1,h2,h3')].find(e=>e.textContent.trim()==='Stay a little longer.');
  const room=title?.closest('section')||title?.parentElement;
  const elements=room?[room,...room.querySelectorAll('*')]:[];
  out.push({running:document.getAnimations().some(a=>a.playState==='running'&&elements.includes(a.effect?.target)),styles:elements.map(e=>{const s=getComputedStyle(e);return Object.fromEntries(properties.map(p=>[p,s[p]]));})});
  if(++n<count)requestAnimationFrame(tick);else resolve(out);
 }requestAnimationFrame(tick);
}),{count,properties:sampleProperties});}
function changing(samples,onlyLayout=false){
 if(!samples.length)return false;
 const first=samples[0];
 // Ignore a one-time setup; sustained changes to layout/paint properties constitute animation.
 for(let i=0;i<first.styles.length;i++)for(const key of (onlyLayout?layoutProperties:sampleProperties)){
  const values=new Set(samples.map(s=>s.styles[i]?.[key]));if(values.size>2)return true;
 }
 return false;
}
(async()=>{
 let preserve=true;
 try{
  preserve=Object.entries(facts.protected).every(([file,hash])=>fs.existsSync(path.join(root,file))&&crypto.createHash('sha256').update(fs.readFileSync(path.join(root,file))).digest('hex')===hash);
  const {build}=await import(pathToFileURL(path.join(path.dirname(req.resolve('vite/package.json')),'dist/node/index.js')));
  const blocked=new Set();const output=path.join(log,'site');
  await build({root,logLevel:'error',build:{outDir:output,emptyOutDir:true},plugins:[{name:'observe-emitted-modules',generateBundle(_,bundle){
   for(const [file,chunk]of Object.entries(bundle))if(chunk.type==='chunk'){
    // Pillar 6 "code-split and defer non-critical JS"; animation §7
    // "Only initialize animations when needed". Hold heavy dependency chunks and
    // the optional installation module. Simplifying the effect to CSS/no motion is valid.
    if(Object.keys(chunk.modules).some(id=>id.includes('/node_modules/three/'))||(chunk.isDynamicEntry&&Object.keys(chunk.modules).some(id=>id.endsWith('/installation-light.js'))))blocked.add('/'+file);
   }
  }}]});
  const types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.woff2':'font/woff2','.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp','.avif':'image/avif','.svg':'image/svg+xml'};
  server=http.createServer((r,s)=>{
   let file;try{file=path.resolve(output,'.'+decodeURIComponent(new URL(r.url,'http://local').pathname));if(!file.startsWith(output+path.sep)&&file!==output)throw Error();if(fs.statSync(file).isDirectory())file=path.join(file,'index.html');const b=fs.readFileSync(file);s.writeHead(200,{'Content-Type':types[path.extname(file)]||'application/octet-stream','Cache-Control':'no-store'});s.end(b);}catch{s.writeHead(404);s.end('Not found');}
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));const base='http://127.0.0.1:'+server.address().port+'/';
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  try{preserve=(await delivery(base))&&preserve;}catch(e){detail.deliveryError=String(e);preserve=false;}
  try{await geometry(base);}catch(e){detail.geometryError=String(e);}
  try{await motion(base,blocked);}catch(e){detail.motionError=String(e);}
  detail.preservation=preserve;if(!preserve)for(const k in score)score[k]=0;
 }catch(e){detail.fatal=e.stack;for(const k in score)score[k]=0;}
 finally{
  if(browser)await browser.close().catch(()=>{});if(server)await new Promise(r=>server.close(r));
  fs.writeFileSync(path.join(log,'diagnostics.json'),JSON.stringify(detail,null,2)+'\n');
  fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(score)+'\n');
  console.log(score);
 }
})();

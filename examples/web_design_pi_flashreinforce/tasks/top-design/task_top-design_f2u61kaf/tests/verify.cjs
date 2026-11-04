const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { createHash } = require('crypto');
const { createRequire } = require('module');
const app = process.env.TASK_APP;
const { chromium } = createRequire(path.join(app, 'package.json'))('@playwright/test');
const out = process.env.VERIFY_OUT;
const port = process.env.VERIFY_PORT || '5179';
const base = 'http://127.0.0.1:'+port;
const expected = [
 '01 — First light, before the boats return.', '02 — Reeds hold the last of the rain.',
 '03 — The wall that keeps the village dry.', '04 — Blue paint, salt and a quiet afternoon.',
 '05 — The river draws a different map each day.', '06 — Windows come on along the harbor.',
 '07 — One more walk before the light goes.'
];
const normalize = s => s.replace(/\s+/g,' ').trim();
const server = spawn(process.execPath, [path.join(app,'node_modules/vite/bin/vite.js'), '--host','127.0.0.1','--port',port,'--strictPort'], {cwd:app, stdio:['ignore','pipe','pipe']});
server.stdout.on('data',d=>process.stdout.write(d)); server.stderr.on('data',d=>process.stdout.write(d));
let browser;
const evidence = {};
// Poll actual readiness, not a fixed startup delay.
async function ready() { for(let i=0;i<120;i++) {try {if((await fetch(base)).ok)return;}catch{} await new Promise(r=>setTimeout(r,250));} throw Error('Vite did not start'); }
async function settle(page) {
 // Wait for scroll/animation to settle with a generous bound; no speed budget is graded.
 await page.waitForFunction(()=>new Promise(resolve=>{
  let old='', same=0, n=0;
  function tick(){const v=[window.scrollX,window.scrollY,...[...document.querySelectorAll('*')].filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>e.scrollLeft)].join(',');
   same=v===old?same+1:0;old=v;if(same>=8||++n>180)resolve(true);else requestAnimationFrame(tick);}
  requestAnimationFrame(tick);
 }),null,{timeout:15000});
}
// Locate the authored preview, allowing its heading and component markup to change.
async function mount(page, route) {
 await page.goto(base+route, {waitUntil:'networkidle'});
 await page.evaluate(()=>document.fonts.ready);
 await page.locator('img').first().waitFor({state:'attached'});
 await page.evaluate(()=>{
  const imgs=[...document.querySelectorAll('img')];
  const img=imgs.find(e=>/(?:^|\/)(?:0[1-7])\.(?:svg|webp|png|jpe?g)(?:\?|$)/.test(e.getAttribute('src')||''))||imgs[0];
  if(!img)throw Error('Preview artwork missing');
  let root=img.closest('section');
  if(!root){
   const region=img.closest('[role=region],[aria-roledescription=carousel]');
   if(region)root=region.parentElement;
   else {root=img.parentElement;while(root.parentElement&&root.querySelectorAll('img').length<Math.min(7,imgs.length))root=root.parentElement;}
  }
  window.__preview=root;
  root.scrollIntoView({block:'center', inline:'nearest'});
 });
 await settle(page);
}
async function snapshot(page) {
 return page.evaluate(expected=>{
  const root=window.__preview;
  const rect=e=>e.getBoundingClientRect();
  const norm=s=>s.replace(/\s+/g,' ').trim();
  const shown=e=>{const c=getComputedStyle(e);return c.display!=='none'&&c.visibility!=='hidden'&&+c.opacity>.01&&rect(e).width>0&&rect(e).height>0;};
  function bounds(e){let l=0,r=innerWidth,t=0,b=innerHeight;
   for(let a=e.parentElement;a;a=a.parentElement){const c=getComputedStyle(a),q=rect(a);if(/auto|scroll|hidden|clip/.test(c.overflowX)){l=Math.max(l,q.left);r=Math.min(r,q.right);}if(/auto|scroll|hidden|clip/.test(c.overflowY)){t=Math.max(t,q.top);b=Math.min(b,q.bottom);}}
   return {l,r,t,b};}
  const images=[...root.querySelectorAll('img')].map(img=>{
   const q=rect(img), clip=bounds(img);
   let wrap=img.parentElement;
   // Find the smallest association containing just this spread's caption (figure or div both work).
   while(wrap && wrap!==root && !expected.some(s=>norm(wrap.textContent).includes(norm(s))))wrap=wrap.parentElement;
   let cap=expected.findIndex(s=>norm(wrap?.textContent||'').includes(norm(s)));
   let label=img;while(label&&label!==root){const refs=[label.getAttribute('aria-describedby'),label.getAttribute('aria-labelledby')].filter(Boolean).join(' ').split(/\s+/).map(id=>document.getElementById(id)).filter(Boolean);const match=refs.find(e=>expected.some(s=>norm(e.textContent).includes(norm(s))));if(match){wrap=match;cap=expected.findIndex(s=>norm(match.textContent).includes(norm(s)));break;}label=label.parentElement;}
   const visible=shown(img)&&img.complete&&img.naturalWidth>0;
   const fullX=q.left>=clip.l-2&&q.right<=clip.r+2;
   let caption=false;
   if(cap>=0){const walker=document.createTreeWalker(wrap,NodeFilter.SHOW_TEXT);let n;
    while(n=walker.nextNode()){if(norm(n.textContent).includes(norm(expected[cap]))){const rg=document.createRange();rg.selectNodeContents(n);const cq=rg.getBoundingClientRect(), cb=bounds(n.parentElement);caption=shown(n.parentElement)&&cq.left>=cb.l-2&&cq.right<=cb.r+2;break;}}}
   const id=(img.getAttribute('src')||'').match(/(?:^|\/)(0[1-7])\.(?:svg|webp|png|jpe?g)(?:\?|$)/)?.[1];
   return {id: id?+id-1:cap, associated:cap, full:visible&&fullX&&caption&&q.bottom>0&&q.top<innerHeight,
    partial:visible&&q.right>clip.l+2&&q.left<clip.r-2&&!fullX,
    left:q.left,right:q.right,top:q.top,width:q.width, clipWidth:clip.r-clip.l, loaded:img.complete&&img.naturalWidth>0};
  });
  const rr=rect(root);
  return {images, docWidth:document.documentElement.scrollWidth, viewport:innerWidth, root:{left:rr.left,right:rr.right,width:rr.width},
   scrollables:[...root.querySelectorAll('*')].filter(e=>e.scrollWidth>e.clientWidth+2 && /auto|scroll/.test(getComputedStyle(e).overflowX)).length};
 },expected);
}
function collect(s,set) {s.images.filter(i=>i.full&&i.id===i.associated).forEach(i=>set.add(i.id));}
async function swipe(page, direction=1, vertical=false) {
 const pos=await page.evaluate(()=>{
  const root=window.__preview;
  const candidates=[...root.querySelectorAll('*')].filter(e=>e.scrollWidth>e.clientWidth+2 && /auto|scroll/.test(getComputedStyle(e).overflowX));
  const track=candidates[0]||root, q=track.getBoundingClientRect();
  const img=track.querySelector('img'), ir=(img||track).getBoundingClientRect();
  const l=Math.max(0,q.left),r=Math.min(innerWidth,q.right);
  return {l,r,y:Math.min(innerHeight-25,Math.max(25,ir.top+Math.min(ir.height,innerHeight/2)/2))};
 });
 const cdp=await page.context().newCDPSession(page);
 const w=pos.r-pos.l;
 const start=vertical?page.viewportSize().height*(direction>0?.8:.2):pos.l+w*(direction>0?.9:.1);
 const end=vertical?page.viewportSize().height*(direction>0?.2:.8):pos.l+w*(direction>0?.1:.9);
 const point=v=>vertical?{x:(pos.l+pos.r)/2,y:v}:{x:v,y:pos.y};
 await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[point(start)]});
 for(let i=1;i<=24;i++) {
  await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[point(start+(end-start)*i/24)]});
  await page.evaluate(()=>new Promise(r=>requestAnimationFrame(r)));
 }
 // Pause a finger before lifting so a fling does not skip unobserved spreads.
 await page.waitForTimeout(150);
 await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
 await cdp.detach(); await settle(page);
}
// Discover actual controls, including numbered links, tabs and sliders. Names are not prescribed.
async function controls(page) {
 return page.evaluate(()=>[...window.__preview.querySelectorAll('button,a[href],input,[role=button],[role=tab]')].filter(e=>{
  const r=e.getBoundingClientRect();return !e.disabled&&e.getAttribute('aria-disabled')!=='true'&&r.width>0&&r.height>0;
 }).map((e,i)=>{e.setAttribute('data-browser-control',i);return {i,label:(e.getAttribute('aria-label')||e.textContent||'').trim(),tag:e.tagName,type:e.type};}));
}
async function activate(page,c,keyboard=false) {
 const el=page.locator(`[data-browser-control="${c.i}"]`);
 try {
  if(c.tag==='INPUT'&&['range','number'].includes(c.type)) {await el.focus();await page.keyboard.press('ArrowRight');}
  else if(keyboard){await el.focus();await page.keyboard.press('Enter');}
  else await el.tap({timeout:2000});
  await settle(page);
 } catch(e){ console.log('Control action:',e.message.split('\n')[0]); }
}
async function browse(page,kind) {
 const seen=new Set(), all=new Set();let association=true, focusSeen=false;
 async function record(){const s=await snapshot(page); collect(s,seen);s.images.forEach(i=>{if(i.id>=0){all.add(i.id);if(i.id!==i.associated)association=false;}});return s;}
 const initial=await record();
 const stacked=initial.images.some((i,n)=>initial.images.slice(n+1).some(j=>Math.abs(i.top-j.top)>10)) && initial.scrollables===0;
 if(stacked){
  if(kind==='touch'){for(let i=0;i<12;i++){await swipe(page,-1,true);const s=await record();if(s.images.some(x=>x.id===0&&x.full))break;}for(let i=0;i<20&&seen.size<7;i++){await swipe(page,1,true);await record();}}
  else {await page.keyboard.press('Control+Home');for(let i=0;i<24&&seen.size<7;i++){await page.keyboard.press('PageDown');await settle(page);await record();}}
 }
 if(kind==='touch') {
  for(let n=0;n<8&&seen.size<7;n++){const cs=await controls(page);if(!cs.length)break;for(const c of cs.filter(c=>!/prev|back|earlier|←|‹|⟵/i.test(c.label))){await activate(page,c);await record();}}
  let old='',stuck=0;for(let n=0;n<20&&seen.size<7;n++){await swipe(page);const s=await record();const now=JSON.stringify(s.images.map(i=>[i.id,i.left,i.full]));stuck=now===old?stuck+1:0;old=now;if(stuck>=2)break;}
 } else {
  // Native tab traversal is a complete alternative to explicit previous/next controls.
  await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0);});
  for(let n=0;n<32&&seen.size<7;n++){
   await page.keyboard.press('Tab');await settle(page); await record();
   const inside=await page.evaluate(()=>window.__preview.contains(document.activeElement));
   if(inside){focusSeen=focusSeen||await focusVisible(page);
    for(let j=0;j<8&&seen.size<7;j++){await page.keyboard.press('ArrowRight');await settle(page);await record();}
   }
  }
 }
 // Touch users may tap controls instead of swiping; keyboard users may activate them.
 if(seen.size<7) {
  const cs=await controls(page);
  const forward=cs.filter(c=>!/prev|back|earlier|←|‹|⟵/i.test(c.label));
  for(let n=0;n<9&&seen.size<7;n++)for(const c of forward){await activate(page,c,kind==='keyboard');await record();}
 }
 const atEnd=await snapshot(page);
 // Reverse with native gestures, keys, or the gallery's own controls.
 let reverse=false;
 if(seen.has(6)) {
  if(kind==='touch') {for(let i=0;i<20;i++){await swipe(page,-1,stacked);const s=await record();if(s.images.some(i=>i.id===0&&i.full)){reverse=true;break;}}}
  else {
   // Native focusable figures support reverse navigation through Shift+Tab.
   for(let n=0;n<24&&!reverse;n++){await page.keyboard.press('Shift+Tab');await settle(page);const s=await record();reverse=s.images.some(x=>x.id===0&&x.full);}
   if(stacked){await page.keyboard.press('Control+Home');for(let i=0;i<24&&!reverse;i++){await page.keyboard.press('PageDown');await settle(page);const s=await record();reverse=s.images.some(x=>x.id===0&&x.full);}}
   const focusables=await page.evaluate(()=>{const r=window.__preview;const es=[...r.querySelectorAll('[tabindex],button,a,input')];es.forEach((e,i)=>e.setAttribute('data-key-target',i));return es.length;});
   for(let i=0;i<focusables&&!reverse;i++) {
    await page.locator(`[data-key-target="${i}"]`).focus();
    for(const key of ['Home',...Array(12).fill('ArrowLeft')]) {await page.keyboard.press(key);await settle(page);const s=await record();if(s.images.some(x=>x.id===0&&x.full)){reverse=true;break;}}
   }
  }
  if(!reverse){const cs=await controls(page);for(let n=0;n<8&&!reverse;n++)for(const c of cs){await activate(page,c,kind==='keyboard');const s=await record();if(s.images.some(i=>i.id===0&&i.full)){reverse=true;break;}}}
 }
 return {seen:[...seen],all:[...all],association,reverse,focusSeen,atEnd};
}
async function focusVisible(page) {
 return page.evaluate(()=>{
  const e=document.activeElement,s=getComputedStyle(e), r=e.getBoundingClientRect();
  if(!r.width||!r.height||r.right<=0||r.left>=innerWidth)return false;
  const outline=parseFloat(s.outlineWidth)>0&&s.outlineStyle!=='none'&&!/rgba\([^)]*, 0\)/.test(s.outlineColor);
  const shadow=s.boxShadow!=='none';
  // A background, border or pseudo-element change also counts as a designed focus treatment.
  const before={bg:s.backgroundColor,border:s.borderColor,shadow:s.boxShadow,outline:[s.outlineWidth,s.outlineStyle,s.outlineColor].join()};
  const pseudo=['::before','::after'].map(p=>{const c=getComputedStyle(e,p);return c.content!=='none'&&c.display!=='none'&&(c.outlineStyle!=='none'||c.boxShadow!=='none');}).some(Boolean);
  e.blur();const plain=getComputedStyle(e);const changed=before.bg!==plain.backgroundColor||before.border!==plain.borderColor||before.shadow!==plain.boxShadow;const outlineChanged=before.outline!==[plain.outlineWidth,plain.outlineStyle,plain.outlineColor].join();e.focus({preventScroll:true});
  return (outline&&outlineChanged)||pseudo||changed;
 });
}
async function cue(page,canBrowse) {
 const s=await snapshot(page);
 if(!canBrowse)return false;
 if(s.images.some(i=>i.id>0&&i.partial))return true;
 if(s.images.some((i,n)=>s.images.slice(n+1).some(j=>Math.abs(i.top-j.top)>10))&&s.scrollables===0)return true;
 const native=await page.evaluate(()=>[...window.__preview.querySelectorAll('*')].some(e=>{
  const s=getComputedStyle(e);const bar=getComputedStyle(e,'::-webkit-scrollbar');
  return e.scrollWidth>e.clientWidth+2&&/auto|scroll/.test(s.overflowX)&&s.scrollbarWidth!=='none'&&bar.display!=='none';
 }));
 if(native)return true;
 const cs=await controls(page);const before=s.images.filter(i=>i.full).map(i=>i.id).join();
 for(const c of cs){await activate(page,c);const after=await snapshot(page);if(after.images.filter(i=>i.full).map(i=>i.id).join()!==before)return true;}
 // A truthful, visible textual invitation is valid when the gesture really reaches the content.
 return page.evaluate(()=>[...window.__preview.querySelectorAll('p,span,small,div')].some(e=>{
  const r=e.getBoundingClientRect(),s=getComputedStyle(e);return e.children.length===0&&r.width&&r.height&&s.visibility!=='hidden'&&+s.opacity>0&&/swipe|scroll|drag|browse|more.*spread|spread.*[2-9]/i.test(e.textContent);
 }));
}
async function verticalFlow(page) {
 await page.evaluate(()=>window.__preview.scrollIntoView({block:'center'}));await settle(page);
 const q=await page.evaluate(()=>{const r=window.__preview.querySelector('img').getBoundingClientRect();return {x:Math.min(innerWidth-25,Math.max(25,r.left+Math.min(r.width,innerWidth)/2)), y:Math.min(innerHeight-25,Math.max(25,r.top+Math.min(r.height,innerHeight)/2))};});
 const start=await page.evaluate(()=>scrollY);
 await page.mouse.move(q.x,q.y);await page.mouse.wheel(0,160);await settle(page);
 const moves=await page.evaluate(start=>scrollY>start+2,start);
 // Continue the actual page gesture until the inquiry is available, without completing the rail.
 for(let i=0;i<12;i++){await page.mouse.wheel(0,500);await settle(page);}
 await page.evaluate(()=>{const e=[...document.querySelectorAll('a[href]')].find(e=>!e.closest('header,nav')&&new URL(e.href).pathname==='/contact');if(e)e.setAttribute('data-inquiry-link','');});
 const link=page.locator('[data-inquiry-link]').first();
 const visible=await link.evaluate(e=>{const r=e.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;}).catch(()=>false);
 if(!visible)return false;
 try {await link.click({timeout:3000});await page.waitForURL(/\/contact/,{timeout:5000});
  return moves && await page.getByRole('heading',{name:'Let’s talk.'}).isVisible();
 } catch {return false;}
}
(async()=>{
 try{
  await ready();browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const ctx=await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true,reducedMotion:'reduce'});
  const page=await ctx.newPage();page.on('pageerror',e=>console.log('pageerror:',e.message));
  const routes=['/books/tide-lines','/journal/field-notes'];
  const records=[];
  for(const route of routes){
   await mount(page,route);const initial=await snapshot(page);
   const touch=await browse(page,'touch');
   await mount(page,route);const keyboard=await browse(page,'keyboard');
   await mount(page,route);const hasCue=await cue(page,touch.seen.length===7);
   records.push({route,touch,keyboard,hasCue,initial});console.log('Browse',route,JSON.stringify({touch:touch.seen,keyboard:keyboard.seen,hasCue}));
  }
  const layouts=[];
  for(const width of [1440,1024,390,320])for(const route of routes){
   await page.setViewportSize({width,height:900});await mount(page,route);const first=await snapshot(page);
   // Test last card via actual input, not scrollLeft assignment or scrollIntoView on a card.
   const trip=await browse(page,'touch');
   layouts.push({width,route,first,last:trip.atEnd});console.log('Layout',width,route,trip.seen);
  }
  await page.setViewportSize({width:390,height:844});await mount(page,routes[0]);
  const flow=await verticalFlow(page);
  await mount(page,routes[0]);let focus=false;
  // Tab to a gallery target AND the inquiry link, checking the rendered focus style.
  await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0);});
  let galleryFocus=false,inquiryFocus=false;
  for(let i=0;i<36;i++){
   await page.keyboard.press('Tab');await settle(page);
   const where=await page.evaluate(()=>({gallery:window.__preview.contains(document.activeElement),inquiry:document.activeElement.matches('a[href*="/contact"]')&&!document.activeElement.closest('header,nav')}));
   if(where.gallery)galleryFocus=galleryFocus||await focusVisible(page);
   if(where.inquiry){inquiryFocus=await focusVisible(page);break;}
  }
  focus=galleryFocus&&inquiryFocus;
  const content=await page.evaluate(()=>document.body.textContent);
  const inquiryPresent=await page.evaluate(()=>[...document.querySelectorAll('a[href]')].some(e=>!e.closest('header,nav')&&new URL(e.href).pathname==='/contact'));
  // User explicitly protects the finished spread files. No implementation files are protected.
  const artwork=JSON.parse(fs.readFileSync(path.join(__dirname,'artwork.json'),'utf8'));
  const artworkIntact=Object.entries(artwork).every(([p,hash])=>fs.existsSync(path.join(app,p))&&createHash('sha256').update(fs.readFileSync(path.join(app,p))).digest('hex')===hash);
  const preserved=artworkIntact && inquiryPresent && records.every(r=>new Set([...r.touch.all,...r.keyboard.all]).size===7&&r.touch.association&&r.keyboard.association)
    && ['Tide Lines','112 pages','Edition of 300','A year of returning to the same shoreline.'].every(s=>content.includes(s));
  const atPhone=layouts.filter(l=>l.width<=390);
  // Pillar 5: "Horizontal scroll galleries need clear visual affordance" and
  // "users must always be able to scroll at their own pace and reach all content."
  const discovery=[records.every(r=>r.hasCue),records.every(r=>r.touch.seen.length===7&&r.touch.reverse),records.every(r=>r.keyboard.seen.length===7&&r.keyboard.reverse)];
  // Layout anti-patterns: "Fixed pixel widths", "Content touching viewport edges on mobile".
  // Section 2: "Container queries for component-level responsiveness" (example, no method mandate).
  // All pixel margins below are rounding tolerances, not design targets.
  const layout=[
   layouts.every(l=>l.first.docWidth<=l.width+2&&l.last.docWidth<=l.width+2),
   layouts.every(l=>l.first.images.every(i=>i.width<=Math.min(l.width,l.first.root.width)+2)) && layouts.filter(l=>l.route===routes[0]).every(l=>{const imgs=l.first.images.filter(i=>i.width>0);return l.first.scrollables>0 || imgs.length===1 || imgs.some((i,n)=>imgs.slice(n+1).some(j=>j.left>i.left+2&&Math.abs(j.top-i.top)<2));}),
   atPhone.every(l=>[l.first,l.last].every(s=>s.images.filter(i=>i.full).some(i=>i.left>0&&i.right<l.width)))
  ];
  // Pillar 5 ethical boundary: "Scroll hijacking is hostile UX".
  // Pillar 7: "Focus states are visible AND beautiful"; keyboard visibility is measured here.
  const control=[flow,focus];
  const mean=a=>a.reduce((x,y)=>x+Number(y),0)/a.length;
  const reward={discovery_and_browsing:mean(discovery),responsive_containment:mean(layout),visitor_control:mean(control)};
  if(!preserved)Object.keys(reward).forEach(k=>reward[k]=0);
  Object.assign(evidence,{preserved,artworkIntact,discovery,layout,control,records,layouts});
  fs.writeFileSync(path.join(out,'observations.json'),JSON.stringify(evidence,null,2));
  fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(reward)+'\n');console.log(reward);
 }finally{if(browser)await browser.close();server.kill('SIGTERM');}
})().catch(e=>{console.error(e);process.exitCode=1;});

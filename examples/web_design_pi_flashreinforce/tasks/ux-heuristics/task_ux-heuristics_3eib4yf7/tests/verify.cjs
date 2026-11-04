const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const {spawn} = require('child_process');
const {createRequire} = require('module');
const app = process.env.APP_DIR || '/app/support-desk';
const output = process.env.VERIFIER_LOG_DIR || '/logs/verifier';
fs.mkdirSync(output,{recursive:true});
const rewardFile=path.join(output,'reward.json');
const metrics={directional_layout:[[],[],[],[]],content_integrity:[[],[],[],[]],localized_display:[[],[],[],[]]};
const diagnostic=[];
let gate=true, browser, server;
const record=(metric,i,value,label)=>{metrics[metric][i].push(!!value);if(!value)diagnostic.push(`${metric}/${i}: ${label}`);};
const normalize=s=>String(s).normalize('NFC').replace(/[\u200e\u200f\u061c\u2066-\u2069]/g,'').replace(/[٠-٩۰-۹]/g,c=>String(c.charCodeAt(0)>1775?c.charCodeAt(0)-1776:c.charCodeAt(0)-1632)).replace(/\s/g,'');
const originals=JSON.parse(fs.readFileSync(path.join(app,'public/data/tickets.json')));
const dictionaries=Object.fromEntries(['en','ar','en-XA','ar-XB'].map(l=>[l,JSON.parse(fs.readFileSync(path.join(app,'public/locales',l+'.json')))]));
function checkProtected(){
 const hashes=JSON.parse(fs.readFileSync(path.join(__dirname,'protected.json')));
 for(const [f,hash] of Object.entries(hashes)) {
  try {if(crypto.createHash('sha256').update(fs.readFileSync(path.join(app,f))).digest('hex')!==hash)throw Error('changed');}
  catch {gate=false;diagnostic.push('Protected input changed/missing: '+f);}
 }
}
async function ready(p){await p.locator('main h1').waitFor();await p.evaluate(()=>document.fonts.ready);}
async function safe(fn){try{return await fn();}catch(e){diagnostic.push(String(e.message));return false;}}
// These helpers measure the rendered result; they impose no CSS-property requirement.
async function inspect(p){return p.evaluate(()=>{
 const rect=e=>e.getBoundingClientRect();
 const els=s=>[...document.querySelectorAll(s)];
 const oriented=e=>{
  let m=new DOMMatrix();
  for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);if(c.transform!=='none')m=new DOMMatrix(c.transform).multiply(m);if(c.scale!=='none'){const [x,y=x]=c.scale.split(' ').map(Number);m=new DOMMatrix().scale(x,y).multiply(m);}}
  return m.a>0 && m.d>0 && Math.abs(m.b)<0.001 && Math.abs(m.c)<0.001;
 };
 const textOrder=e=>{
  if(!rect(e).width || !rect(e).height)return false;
  const chars=[];const walk=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);
  while(walk.nextNode()){const node=walk.currentNode;for(let i=0;i<node.length;i++){if(/[\s\u200e\u200f\u061c\u2066-\u2069]/.test(node.textContent[i]))continue;const r=document.createRange();r.setStart(node,i);r.setEnd(node,i+1);const q=r.getBoundingClientRect();chars.push({x:q.x+q.width/2,y:q.y,h:q.height});}}
  return chars.length>0 && chars.every((q,i)=>!i || q.y>chars[i-1].y+q.h/2 || (Math.abs(q.y-chars[i-1].y)<q.h/2 && q.x>=chars[i-1].x));
 };
 const align=e=>{const c=getComputedStyle(e);return c.direction==='rtl' && ['right','start'].includes(c.textAlign);};
 // Rasterize the actual SVG paths through their screen matrices. The upper arm
 // of these navigation chevrons slopes toward the arrow tip; reflection changes
 // the sign. This checks geometry, including transforms on ancestors.
 const arrow=e=>{
  if(!e)return 0;
  const b=rect(e),canvas=document.createElement('canvas');canvas.width=canvas.height=112;
  const ctx=canvas.getContext('2d'),scale=112/Math.max(b.width,b.height);
  for(const q of e.querySelectorAll('path')){const m=q.getScreenCTM();ctx.setTransform(scale*m.a,scale*m.b,scale*m.c,scale*m.d,scale*(m.e-b.x),scale*(m.f-b.y));const c=getComputedStyle(q);ctx.strokeStyle='#000';ctx.fillStyle='#000';ctx.lineWidth=parseFloat(c.strokeWidth)||2;const d=new Path2D(q.getAttribute('d'));if(c.fill!=='none')ctx.fill(d);if(c.stroke!=='none')ctx.stroke(d);}
  const data=ctx.getImageData(0,0,112,112).data;const dots=[];
  for(let y=0;y<112;y++)for(let x=0;x<112;x++)if(data[(y*112+x)*4+3]>0)dots.push({x,y});
  if(!dots.length)return 0;
  const low=Math.min(...dots.map(q=>q.y)),high=Math.max(...dots.map(q=>q.y)),h=high-low;
  const upper=dots.filter(q=>q.y>low+h*.1 && q.y<low+h*.3),lower=dots.filter(q=>q.y>low+h*.3 && q.y<low+h*.45);
  const avg=a=>a.reduce((s,q)=>s+q.x,0)/a.length;
  return Math.sign(avg(lower)-avg(upper));
 };
 const fit=e=>{
  const b=rect(e),c=getComputedStyle(e);if(!b.width||!b.height)return false;
  const clipX=e.matches('button')||['hidden','clip','scroll','auto'].includes(c.overflowX),clipY=['hidden','clip','scroll','auto'].includes(c.overflowY);
  const walk=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);while(walk.nextNode()){if(!walk.currentNode.textContent.trim())continue;const r=document.createRange();r.selectNodeContents(walk.currentNode);for(const q of r.getClientRects()){
   // One CSS pixel is rounding tolerance, not an expansion or design threshold.
   if(q.width<=0 || q.height<=0 || (clipX&&(q.left<b.left-1 || q.right>b.right+1)) || (clipY&&(q.top<b.top-1 || q.bottom>b.bottom+1)))return false;
  }}return e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1;
 };
 const nav=rect(document.querySelector('aside')),main=rect(document.querySelector('main'));
 return {
  navRight:nav.left>=main.right-1,navLeft:nav.right<=main.left+1,
  alignment:els('main h1,#ticket-detail h2,.conversation,#steps li,#message').every(align),
  steps:els('#steps li').map(e=>({x:rect(e).x,y:rect(e).y,text:e.textContent,current:e.getAttribute('aria-current')})),
  nextX:document.querySelector('#next')?rect(document.querySelector('#next')).x:null,
  previousX:document.querySelector('#previous')?rect(document.querySelector('#previous')).x:null,
  nextY:document.querySelector('#next')?rect(document.querySelector('#next')).y:null,
  previousY:document.querySelector('#previous')?rect(document.querySelector('#previous')).y:null,
  arrows:Object.fromEntries(['back','next','reply','play'].map(k=>[k,els(`[data-icon="${k}"]`).map(arrow)])),
  logos:els('img[src*="lumen"]').length>0 && els('img[src*="lumen"]').every(oriented),
  media:els('[data-icon="play"]').every(oriented),
  identifiers:els('.reference,.phone').length>0 && els('.reference,.phone').every(textOrder),
  notation:els('.clock,.equation').length>0 && els('.clock,.equation').every(textOrder),
  fits:els('.action,#steps li').every(fit) && document.documentElement.scrollWidth<=innerWidth+1,
  dates:els('.opened').map(e=>e.textContent),prices:els('.amount').map(e=>e.textContent),
  labels:els('.action').map(e=>e.textContent),
  phones:els('.phone').map(e=>e.textContent),references:els('.reference').map(e=>e.textContent),
  equations:els('.equation').map(e=>e.textContent),clocks:els('.clock').map(e=>e.textContent),
  video:document.querySelector('video')?{controls:document.querySelector('video').controls,src:document.querySelector('video').getAttribute('src')}:null,
  videoOriented:document.querySelector('video')?oriented(document.querySelector('video')):false
 };
});}
function currencyOK(text,t,locale){
 const candidates=[];
 for(const numberingSystem of ['arab','latn'])for(const currencyDisplay of ['symbol','narrowSymbol','code','name'])for(const useGrouping of [true,false])for(const minimumFractionDigits of [0,1,2]){
  candidates.push(new Intl.NumberFormat(locale,{style:'currency',currency:t.currency,numberingSystem,currencyDisplay,useGrouping,minimumFractionDigits}).format(t.amount));
 }
 return candidates.some(x=>normalize(x)===normalize(text));
}
function dateOK(text,t,locale){
 const norm=s=>normalize(s).replace(/[^\p{L}\p{N}]/gu,'').toLowerCase();
 const candidates=[];for(const dateStyle of ['full','long','medium','short'])candidates.push(new Intl.DateTimeFormat(locale,{dateStyle,timeZone:'UTC'}).format(new Date(t.opened)));
 for(const month of ['long','short','numeric','2-digit'])for(const day of ['numeric','2-digit'])for(const year of ['numeric','2-digit'])for(const weekday of [undefined,'long','short'])candidates.push(new Intl.DateTimeFormat(locale,{month,day,year,weekday,timeZone:'UTC'}).format(new Date(t.opened)));
 return candidates.some(x=>norm(text).startsWith(norm(x)));
}
const allDirections=(a,sign)=>a.length>0 && a.every(x=>x===sign);
function labelOK(actual,expected){return actual.some(s=>normalize(s).includes(normalize(expected)));}
async function scenario(p,locale,tickets,width,label){
 const ar=locale.startsWith('ar'),prod=ar?'ar-EG':'en-US',copy=dictionaries[locale],t=tickets[0];
 await p.setViewportSize({width,height:950});
 await p.route('**/data/tickets.json',route=>route.fulfill({contentType:'application/json',body:JSON.stringify(tickets)}));
 await p.goto(`http://127.0.0.1:4178/?locale=${locale}`);await ready(p);
 const list=await inspect(p);
 const rows=p.locator('.ticket-row');if(await rows.count()!==tickets.length)gate=false;
 for(const item of tickets){if(!(await p.locator('#ticket-list').textContent()).includes(item.subject[ar?'ar':'en']))gate=false;}
 const first=p.locator('.ticket-row a').first();await first.click();await ready(p);
 if(!p.url().includes('/tickets/'))gate=false;
 const detail=await inspect(p);
 if(!(await p.locator('#ticket-detail').textContent()).includes(t.body[ar?'ar':'en']))gate=false;
 if(![detail.references,detail.phones,detail.equations,detail.clocks,detail.dates,detail.prices].every(values=>values.length>0))gate=false;
 if(!detail.references.every(s=>normalize(s)===normalize(t.id))||!detail.phones.every(s=>normalize(s).replace(/[^\p{N}]/gu,'')===t.phone.replace(/\D/g,'')))gate=false;
 if(!detail.equations.every(s=>normalize(s).replace(/\*/g,'×')===normalize(t.equation).replace(/\*/g,'×')) || !detail.clocks.every(s=>normalize(s)===normalize(t.clock)))gate=false;
 await p.locator('#launch-guide').click();await p.locator('dialog[open]').waitFor();
 await p.locator('video').evaluate(async v=>{if(v.readyState<1)await new Promise((r,j)=>{v.addEventListener('loadedmetadata',r,{once:true});v.addEventListener('error',j,{once:true});});await v.play();v.pause();});
 const media=await inspect(p);await p.locator('dialog button').click();
 await p.locator('#reply-start').click();await p.locator('#message').fill('Hello مرحبًا — invoice follow-up.');
 const compose=await inspect(p);
 await p.locator('#save').click();
 if(!(await p.locator('#notice').textContent()).includes(copy.draft))gate=false;
 await p.locator('#next').click();
 if(!(await p.locator('#review-message').textContent()).includes('Hello مرحبًا'))gate=false;
 const review=await inspect(p);
 await p.locator('#previous').click();
 if(!(await p.locator('#message').inputValue()).includes('Hello مرحبًا'))gate=false;
 await p.locator('#next').click();await p.locator('#next').click();
 if(!(await p.locator('#composer').textContent()).includes(copy.saved))gate=false;
 await p.locator('#cancel').click();if(await p.locator('#composer').isVisible())gate=false;
 // Copy must survive the fix. This is part of the single preservation gate.
 for(const [state,keys] of [[detail,['guide','reply']],[compose,['save','next','cancel']],[review,['back','send','cancel']]])for(const key of keys)if(!labelOK(state.labels,copy[key]))gate=false;
 const forward=ar?-1:1,back=-forward;
 // cultural-ux / What to Mirror: “Navigation | Left side | Right side”
 record('directional_layout',0,ar?list.navRight&&detail.navRight:list.navLeft&&detail.navLeft,label+' sidebar');
 // What to Mirror: “Text alignment | Left | Right”; Localization / Design:
 // “Consider reading order in complex layouts”. English regression remains LTR.
 record('directional_layout',1,ar?compose.alignment:await p.locator('main').evaluate(e=>getComputedStyle(e).direction==='ltr'),label+' alignment and reading direction');
 // What to Mirror: “Progress indicators | Left to right | Right to left”
 const steps=compose.steps;const order=steps.length===copy.steps.length && steps.every((s,i)=>s.text.includes(copy.steps[i]) && (!i || (ar?s.x<steps[i-1].x:s.x>steps[i-1].x)));
 record('directional_layout',2,order && (review.nextY>review.previousY || (ar?review.nextX<review.previousX:review.nextX>review.previousX)),label+' reply progression');
 // RTL Icons: back, forward, reply “Yes”; Back buttons “← | →”.
 record('directional_layout',3,allDirections(detail.arrows.back,back)&&allDirections(detail.arrows.reply,back)&&allDirections(compose.arrows.next,forward)&&allDirections(review.arrows.back,back),label+' directional glyphs');
 // What NOT to Mirror: “Brand logos | Design integrity”.
 record('content_integrity',0,detail.logos,label+' logos');
 // What NOT to Mirror: “Video player controls | Universal convention”;
 // RTL Icons: “Play button | No | Universal media convention”.
 record('content_integrity',1,detail.media&&allDirections(detail.arrows.play,1)&&media.videoOriented&&media.video?.controls,label+' play and native media');
 // What NOT to Mirror: “Numbers | Always LTR”, “Phone numbers | Universal format”.
 record('content_integrity',2,detail.identifiers&&list.identifiers,label+' references/phones visual order');
 // What NOT to Mirror: “Clocks | Universal format”, “Math equations | Universal notation”.
 record('content_integrity',3,detail.notation,label+' clock/equation visual order');
 // Form Conventions / Dates: “Display in user's locale”. Accept styles and numbering
 // choices, including numeric formats; ISO storage itself is protected, not rewritten.
 record('localized_display',0,detail.dates.length>0&&detail.dates.every(s=>dateOK(s,t,prod))&&list.dates.every((s,i)=>dateOK(s,tickets[i],prod)),label+' dates');
 // Currency: “Format according to user locale”, “Always show currency symbol/code”.
 record('localized_display',1,detail.prices.length>0&&detail.prices.every(s=>currencyOK(s,t,prod))&&list.prices.every((s,i)=>currencyOK(s,tickets[i],prod)),label+' currency');
 // Text Expansion: “Allow buttons and labels to expand”; Checklist:
 // “Text can expand 30% without breaking”. The shipped preview exports exercise
 // that expansion in both language contexts; no exact control size is prescribed.
 const preview=locale.includes('-');
 record('localized_display',preview?3:2,detail.fits&&compose.fits&&review.fits,label+' complete control text');
 await p.unroute('**/data/tickets.json');
}
(async()=>{
 try {
  checkProtected();
  const {chromium}=createRequire(path.join(app,'package.json'))(process.env.PLAYWRIGHT_MODULE || 'playwright');
  server=spawn(process.execPath,['server.mjs'],{cwd:app,env:{...process.env,PORT:'4178'},stdio:['ignore','pipe','pipe']});
  server.stderr.on('data',x=>diagnostic.push(String(x)));
  await new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(Error('Server did not start')),20000);server.stdout.once('data',()=>{clearTimeout(timeout);resolve();});server.once('error',reject);server.once('exit',code=>{if(code)reject(Error('Server exit '+code));});});
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const heldout=originals.map((t,i)=>i?t:{...t,opened:'2027-02-17T18:47:00Z',amount:9087.65,currency:'CHF',phone:'+4930123456789',clock:'18:47',equation:'6 + 7 = 13'});
  for(const [tickets,width,suffix] of [[originals,1280,'pilot'],[heldout,900,'alternate record']])for(const locale of ['en','ar','en-XA','ar-XB']){
   const p=await browser.newPage();p.setDefaultTimeout(15000);
   const ok=await safe(()=>scenario(p,locale,tickets,width,`${locale}/${suffix}`));
   if(ok===false){gate=false;diagnostic.push('User flow could not complete');}
   await p.close();
  }
  checkProtected();
 } catch(e){gate=false;diagnostic.push(e.stack||String(e));}
 finally {
  if(browser)await browser.close();if(server)server.kill();
  const reward=Object.fromEntries(Object.entries(metrics).map(([name,assertions])=>[name,gate?assertions.reduce((sum,values)=>sum+(values.length&&values.every(Boolean)?1:0),0)/assertions.length:0]));
  fs.writeFileSync(path.join(output,'diagnostics.json'),JSON.stringify({preservation:gate,assertions:metrics,failures:diagnostic},null,2));
  fs.writeFileSync(rewardFile,JSON.stringify(reward)+'\n');
  console.log(JSON.stringify(reward));
 }
})();

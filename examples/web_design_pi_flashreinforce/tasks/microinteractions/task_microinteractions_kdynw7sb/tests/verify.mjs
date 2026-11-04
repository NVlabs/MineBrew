import {createRequire} from 'node:module';
import {readFile,writeFile} from 'node:fs/promises';
import {spawn} from 'node:child_process';
import path from 'node:path';
import assert from 'node:assert/strict';
const root=process.env.PLANNER_ROOT||'/app/planner';
const require=createRequire(path.join(root,'package.json'));
const {chromium}=require('playwright');
const reward={control:[],response:[],durability:[]};
const log=[];
const server=spawn(process.execPath,[path.join(root,'service/server.mjs')],{cwd:root,env:{...process.env,PORT:'4187'},stdio:'ignore'});
const origin='http://127.0.0.1:4187';
let browser;const timedPages=new WeakSet();
async function until(fn){for(let i=0;i<200;i++){try{const v=await fn();if(v)return v;}catch{}await new Promise(r=>setTimeout(r,10));}throw Error('Fixture did not settle');}
const api=async(p,body)=>{const r=await fetch(origin+p,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return r.json();};
const state=()=>api('/__dev/state');
const release=id=>api('/__dev/release',{id});
const writes=n=>until(async()=>{const s=await state();return s.writes.length>=n?s:false;});
const control=p=>p.getByRole('switch',{name:/quiet hours/i}).first();
async function check(metric,name,fn){try{await fn();reward[metric].push(1);log.push({name,pass:true});}catch(e){reward[metric].push(0);log.push({name,pass:false,error:String(e)});}}
async function fresh(options={}){
 await api('/__dev/reset',{quietHours:false,manual:true,...options});
 const ctx=await browser.newContext({viewport:{width:390,height:844},deviceScaleFactor:1,hasTouch:true,reducedMotion:options.reduced?'reduce':'no-preference'});
 const p=await ctx.newPage();p.setDefaultTimeout(5000);
 await p.goto(origin);
 await until(async()=>await control(p).count()&&await control(p).getAttribute('aria-disabled')!=='true');
 await p.clock.install({time:new Date('2026-11-02T12:00:00Z')});
 await p.clock.pauseAt(new Date('2026-11-02T12:00:00Z'));timedPages.add(p);
 return p;
}
async function tick(p,ms){await p.clock.runFor(ms);await p.evaluate(()=>Promise.resolve());}
async function hit(p,position){const b=await control(p).boundingBox();assert(b);await p.mouse.click(b.x+b.width*(position??.5),b.y+b.height*.5);}
async function finish(p){await p.evaluate(()=>document.getAnimations().forEach(a=>{if(Number.isFinite(a.effect.getComputedTiming().endTime))try{a.finish();}catch{}}));}
async function snapshot(p){return control(p).evaluate(el=>{
 const root=el.closest('section')||el.parentElement;
 const box=el.getBoundingClientRect();
 const items=[el,...el.querySelectorAll('*')].map(e=>{const b=e.getBoundingClientRect(),s=getComputedStyle(e);return {e,b,s};}).filter(x=>x.b.width>0&&x.b.height>0);
 const pseudo=(e,p)=>{const s=getComputedStyle(e,p);return {transform:s.transform,translate:s.translate,left:s.left,right:s.right,content:s.content,background:s.backgroundColor};};
 const positions=items.map(({e,b,s})=>({x:b.x-box.x,y:b.y-box.y,width:b.width,transform:s.transform,translate:s.translate,before:pseudo(e,'::before'),after:pseudo(e,'::after')}));
 // Compare movement independently of colors, including controls drawn with pseudo-elements.
 const positionSignature=JSON.stringify(positions,(k,v)=>k==='background'?undefined:v);
 const colors=items.flatMap(({e,s})=>[s.backgroundColor,getComputedStyle(e,'::before').backgroundColor,getComputedStyle(e,'::after').backgroundColor]).filter(c=>c!=='rgba(0, 0, 0, 0)'&&c!=='transparent');
 return {checked:el.getAttribute('aria-checked'),label:root.innerText,icons:items.filter(x=>x.e.tagName==='IMG').map(x=>x.e.src).join(','),positionSignature,colors};
 });}
async function on(p,v){if(timedPages.has(p)&&await control(p).getAttribute('aria-checked')!==String(v))await tick(p,99);await until(async()=>await control(p).getAttribute('aria-checked')===String(v));}
async function dependency(p,value){return p.evaluate(value=>{
 const inputs=[...document.querySelectorAll('input[type=time]')];
 return inputs.length===2&&inputs.every(e=>value?(!e.matches(':disabled')&&e.getBoundingClientRect().height>0):e.matches(':disabled')||e.getBoundingClientRect().height===0);
 },value);}
async function saved(p,v){const s=await state();assert.equal(s.account.quietHours,v);await on(p,v);}
async function close(p){await p.context().close();}
const mean=a=>a.reduce((x,y)=>x+y,0)/a.length;
let preservation=true;
try{
 await until(async()=>{const r=await fetch(origin+'/__dev/state');return r.ok;});
 browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 // User protects service/data; compare service and CSV to their immutable shipped hashes.
 const {createHash}=await import('node:crypto');
 const protectedHashes=JSON.parse(await readFile(new URL('./protected.json',import.meta.url),'utf8'));
 for(const [file,hash] of Object.entries(protectedHashes)){
  const digest=createHash('sha256').update(await readFile(path.join(root,file))).digest('hex');
  if(digest!==hash)preservation=false;
 }
 await api('/__dev/reset',{quietHours:false,manual:true});
 const initialContext=await browser.newContext();const p0=await initialContext.newPage();await p0.goto(origin);
 // Preserve usable schedule content, not its initial DOM layout.
 preservation&&=await p0.locator('input[type=time]').evaluateAll(a=>a.length===2&&a.map(x=>x.value).sort().join(',')==='07:00,22:00');
 await close(p0);
 if(!preservation)throw Error('Required page, schedule, or protected service changed');
 // Case Study 2: "tap/click anywhere on the toggle (track or thumb)";
 // "Minimum 44x44pt including padding around toggle". Fixture uses 1 CSS px per point.
 await check('control','whole control and touch target',async()=>{
  const p=await fresh();const b=await control(p).boundingBox();assert(b.width>=44&&b.height>=44);
  const points=await control(p).evaluate(el=>{const b=el.getBoundingClientRect();let track=el.querySelector('.track')||el;const t=track.getBoundingClientRect();return [{x:t.x+t.width*.85,y:t.y+t.height*.5},{x:t.x+t.width*.85,y:t.y+t.height*.5}];});
  await p.touchscreen.tap(points[0].x,points[0].y);await on(p,true);await finish(p);
  // The occupied end is the thumb after enabling; both track and thumb receive activation.
  await p.touchscreen.tap(points[1].x,points[1].y);await on(p,false);await close(p);
 });
 // Case Study 2 Keyboard: "Space bar toggles; no Enter (per switch role spec)".
 await check('control','keyboard semantics',async()=>{
  const p=await fresh();await control(p).focus();await p.keyboard.press('Space');await on(p,true);await p.keyboard.press('Enter');await tick(p,99);assert.equal(await control(p).getAttribute('aria-checked'),'true');await p.keyboard.press('Space');await on(p,false);await close(p);
 });
 // Feedback Accessibility: "do not rely on color alone"; Case Study 2 ARIA role/state.
 await check('control','computed accessible and noncolor states',async()=>{
  const p=await fresh();const a=await snapshot(p);await hit(p);await on(p,true);await finish(p);const b=await snapshot(p);
  assert.equal(a.checked,'false');assert.equal(b.checked,'true');
  assert.notEqual(a.positionSignature,b.positionSignature);
  await hit(p);await on(p,false);await finish(p);const c=await snapshot(p);assert.equal(c.positionSignature,a.positionSignature);await close(p);
 });
 // Case Study 2 Focus indicator; Feedback Accessibility: "Focus indicators must be visible".
 await check('control','visible keyboard focus',async()=>{
  const p=await fresh();await p.mouse.move(1,1);await p.keyboard.press('Tab');
  for(let i=0;i<12&&!await control(p).evaluate(e=>e===document.activeElement);i++)await p.keyboard.press('Tab');
  const s=await control(p).evaluate(e=>{const s=getComputedStyle(e);return {focused:e===document.activeElement,w:parseFloat(s.outlineWidth),style:s.outlineStyle,shadow:s.boxShadow};});
  assert(s.focused&&((s.w>=2&&s.style!=='none')||s.shadow!=='none'));await close(p);
 });
 // Feedback Accessibility: "3:1 minimum for state changes". Accept state colors contrasting
 // each other OR visible state-bearing track/thumb contrast in each state.
 await check('control','state contrast',async()=>{
  const lum=c=>{const v=c?.match(/[\d.]+/g)?.slice(0,3).map(Number);assert(v?.length===3);return v.map(n=>{n/=255;return n<=.04045?n/12.92:((n+.055)/1.055)**2.4;}).reduce((s,n,i)=>s+n*[.2126,.7152,.0722][i],0);};
  const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
  const p=await fresh();const a=await snapshot(p);await hit(p);await on(p,true);await finish(p);const b=await snapshot(p);
  const maxRatio=(xs,ys)=>Math.max(0,...xs.flatMap(x=>ys.map(y=>ratio(x,y))));
  assert(maxRatio(a.colors,b.colors)>=3||(maxRatio(a.colors,a.colors)>=3&&maxRatio(b.colors,b.colors)>=3));await close(p);
 });
 // SKILL: "Feedback must be immediate -- under 100ms for direct manipulation".
 await check('response','immediate interruptible feedback',async()=>{
  const p=await fresh();for(const expected of [true,false,true,false,true]){const before=await snapshot(p);await hit(p);await tick(p,99);assert.equal(await control(p).getAttribute('aria-checked'),String(expected));const after=await snapshot(p);assert(before.label!==after.label||before.icons!==after.icons||before.positionSignature!==after.positionSignature);}
  assert.equal((await state()).writes.length,0);await close(p);
 });
 // Case Study 2: "150-200ms" synchronized thumb/track; Feedback Patterns gives
 // "Toggle slide | 150-250ms". Union accepted, including both endpoints.
 await check('response','synchronized transition range',async()=>{
  const p=await fresh();await hit(p);await tick(p,99);
  const animations=await p.evaluate(()=>document.getAnimations().map(a=>({duration:a.effect.getTiming().duration,frames:a.effect.getKeyframes()})));
  const thumb=animations.filter(a=>a.frames.some(f=>f.transform!==undefined||f.translate!==undefined||f.left!==undefined));
  const track=animations.filter(a=>a.frames.some(f=>f.backgroundColor!==undefined||f.background!==undefined||f.fill!==undefined));
  if(thumb.length&&track.length){const d=thumb[0].duration,t=track[0].duration;assert(d>=150&&d<=250&&t>=150&&t<=250&&Math.abs(d-t)<=1);}
  else{
   // Permit timer/rAF implementations as well as CSS and Web Animations. Virtual frames
   // quantize endpoints by one 60Hz frame. Include the permitted sub-100ms start
   // delay in the endpoint bound (99 + 250 + 17); no wall-clock measurement.
   await on(p,true);let prior=await snapshot(p),move=0,color=0;
   for(let t=1;t<=400;t++){await tick(p,1);const next=await snapshot(p);if(next.positionSignature!==prior.positionSignature)move=t+99;if(JSON.stringify(next.colors)!==JSON.stringify(prior.colors))color=t+99;prior=next;}
   assert(move>=133&&move<=366&&color>=133&&color<=366&&Math.abs(move-color)<=17);
  }
  await close(p);
 });
 // Case Study 2 Reduced motion: "Skip animation; instant state change".
 await check('response','reduced motion',async()=>{
  const p=await fresh({reduced:true});const a=await snapshot(p);await hit(p);await tick(p,99);const b=await snapshot(p);
  assert.equal(b.checked,'true');assert.notEqual(b.positionSignature,a.positionSignature);
  assert(await p.evaluate(()=>document.getAnimations().every(a=>a.effect.getComputedTiming().activeDuration===0)));await close(p);
 });
 // Case Study 2: "Debounce 500ms; only send final state to server".
 await check('response','burst persistence',async()=>{
  const p=await fresh();for(let i=0;i<5;i++){await hit(p);await tick(p,60);}
  await tick(p,499-60);assert.equal((await state()).writes.length,0);
  await tick(p,1);const s=await writes(1);assert.equal(s.writes.length,1);assert.equal(s.writes[0].quietHours,true);await release(s.pending[0]);await on(p,true);await close(p);
 });
 // Feedback Accessibility: loading states have an accessible label; minimum feedback rule:
 // "Use the least amount of feedback that still communicates the message."
 await check('response','pending feedback stays contextual',async()=>{
  const p=await fresh();const before=await p.locator('body').innerText();await hit(p);await tick(p,900);await writes(1);
  const after=await p.locator('body').innerText();assert.notEqual(after,before);
  const present=await p.evaluate(()=>[...document.querySelectorAll('[role=status],[aria-live],[aria-busy=true]')].some(e=>e.getBoundingClientRect().height>0&&(e.textContent.trim()||e.getAttribute('aria-label')||e.getAttribute('aria-busy')==='true')));
  assert(present);assert.equal(await p.getByRole('dialog').count(),0);await close(p);
 });
 // Optimistic UI step 3b: "Revert to previous state with error". Feedback Accessibility:
 // "assertive for errors". Toggle failure example 3 seconds; persistent errors also allowed.
 await check('durability','reject and recover',async()=>{
  const p=await fresh({reject:[1,3]});await hit(p);await tick(p,600);const s=await writes(1);await release(s.pending[0]);
  await on(p,false);const alert=p.locator('[role=alert],[aria-live=assertive]');
  await until(async()=>await alert.count()&&(await alert.allTextContents()).join('').trim());
  assert(await alert.first().isVisible());await tick(p,2900);assert((await alert.allTextContents()).join('').trim());
  assert(await dependency(p,false));assert.equal((await state()).account.quietHours,false);
  await hit(p);await tick(p,600);const retry=await writes(2);await release(retry.pending[0]);await saved(p,true);
  await hit(p);await tick(p,600);const rejectedOff=await writes(3);await release(rejectedOff.pending[0]);await on(p,true);assert.equal((await state()).account.quietHours,true);assert(await dependency(p,true));await close(p);
 });
 // Case Study 2: "Toggling on may trigger additional UI"; State Constraints "Dependency".
 await check('durability','dependent schedule follows intent',async()=>{
  const p=await fresh();assert(await dependency(p,false));await hit(p);await tick(p,99);assert(await dependency(p,true));await hit(p);await tick(p,99);assert(await dependency(p,false));await close(p);
 });
 // State Persistence: "Persistent | Across sessions, survives app close | ... notification preferences".
 await check('durability','confirmed preference survives reopening',async()=>{
  const p=await fresh();await hit(p);await tick(p,600);const s=await writes(1);await release(s.pending[0]);await saved(p,true);await close(p);
  const ctx=await browser.newContext();const q=await ctx.newPage();await q.goto(origin);await on(q,true);assert(await dependency(q,true));await close(q);
 });
 // State Management: "users always know ... what happened"; persistence must represent
 // current intent, not a stale snapshot. Exercise both concurrent and serialized saves.
 async function stale(fail){
  const p=await fresh({reject:fail?[1]:[]});await hit(p);await tick(p,600);await writes(1);
  await hit(p);await tick(p,600);
  let s=await state();
  if(s.writes.length>=2){await release(2);await on(p,false);await release(1);}
  else{await release(1);await tick(p,600);s=await writes(2);await release(2);}
  await until(async()=>!(await state()).pending.length);await tick(p,1000);
  await saved(p,false);await finish(p);assert(await dependency(p,false));
  const q=await p.context().newPage();await q.goto(origin);await on(q,false);await close(p);
 }
 await check('durability','late success cannot overwrite newer intent',()=>stale(false));
 await check('durability','late rejection cannot undo newer confirmation',()=>stale(true));
}catch(e){log.push({fatal:String(e)});}finally{
 if(browser)await browser.close();server.kill();
 for(const k of Object.keys(reward)){while(reward[k].length<5)reward[k].push(0);}
 const result=Object.fromEntries(Object.entries(reward).map(([k,v])=>[k,preservation?mean(v):0]));
 await writeFile('/logs/verifier/reward.json',JSON.stringify(result)+'\n');
 await writeFile('/logs/verifier/details.json',JSON.stringify({preservation,assertions:log},null,2));
 console.log(JSON.stringify({result,preservation,assertions:log},null,2));
}

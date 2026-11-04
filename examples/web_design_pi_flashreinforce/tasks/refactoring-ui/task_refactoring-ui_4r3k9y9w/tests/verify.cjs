const fs=require('node:fs'),path=require('node:path'),http=require('node:http');
const root=process.env.TASK_WORKSPACE||'/workspace/attachment-panel';
const logs=process.env.VERIFY_LOG_DIR||'/logs/verifier';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||path.join(root,'node_modules/playwright'));
const scores={loading_feedback:[],motion_feedback:[],accessible_pending_states:[]};
let gate=true,browser,server;
const diagnostics=[];
function check(metric,name,ok,detail){scores[metric].push(Number(!!ok));diagnostics.push({name,ok:!!ok,detail});}
// The user protects lib/ and fixtures/. Restore the real service, then exercise its contract.
for(const dir of ['lib','fixtures'])fs.cpSync(path.join(__dirname,'service',dir),path.join(root,dir),{recursive:true});
const configs={
 ordinary:{validationMs:80,steps:[[120,.17],[450,.49],[920,.86],[1400,1]],commitMs:180},
 'slow-validation':{validationMs:1800,steps:[[130,.19],[550,.61],[1100,1]],commitMs:180},
 'long-upload':{validationMs:90,steps:[[120,.07],[1300,.34],[2900,.68],[5500,1]],commitMs:180},
 failure:{validationMs:80,steps:[[120,.18],[450,.63],[900,1]],commitMs:180,error:'The case store is unavailable. Please try again.'}
};
function instrument(){
 const data=window.__audit={events:[],frames:[],motions:[]};const seen=new WeakSet();
 const visible=e=>e instanceof Element&&e.checkVisibility({checkVisibilityCSS:true});
 function animations(){
  for(const a of document.getAnimations()){
   if(seen.has(a)||!a.effect?.target||!visible(a.effect.target))continue;seen.add(a);
   const target=a.effect.target,t=a.effect.getTiming();
   data.motions.push({at:performance.now(),duration:t.duration,iterations:t.iterations===Infinity?'infinite':t.iterations,easing:t.easing,frames:a.effect.getKeyframes(),button:!!target.closest('button,input,select'),progress:!!target.closest('progress,[role=progressbar]')});
  }
 }
 window.__snapshot=()=>{
  animations();
  const meters=[...document.querySelectorAll('progress,[role=progressbar]')].filter(visible).map(e=>{
   const native=e.tagName==='PROGRESS';const raw=native?e.getAttribute('value'):e.getAttribute('aria-valuenow');
   const max=Number(native?e.max:e.getAttribute('aria-valuemax')||100),min=Number(native?0:e.getAttribute('aria-valuemin')||0);
   return raw===null?null:100*(Number(raw)-min)/(max-min);
  });
  const loops=document.getAnimations().some(a=>a.effect&&visible(a.effect.target)&&!a.effect.target.closest('progress,[role=progressbar][aria-valuenow]')&&a.effect.getTiming().iterations===Infinity&&Number(a.effect.getTiming().duration)>1);
  const regions=[...document.querySelectorAll('[role=status],[role=alert],[aria-live]')];
  data.frames.push({at:performance.now(),meters,spinner:loops||meters.includes(null),live:regions.map(e=>({text:e.textContent,polite:e.getAttribute('role')==='status'||e.getAttribute('aria-live')==='polite',announced:['status','alert'].includes(e.getAttribute('role'))||['polite','assertive'].includes(e.getAttribute('aria-live')),visible:visible(e)})),text:document.body?.innerText||''});
 };
 addEventListener('attachment-service',e=>{data.events.push({...e.detail,at:performance.now()});queueMicrotask(()=>window.__snapshot());});
 addEventListener('DOMContentLoaded',()=>{
  new MutationObserver(()=>window.__snapshot()).observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true});
  window.__snapshot();
 });
}
async function open(mode='ordinary',reduced=false,alter=false){
 const context=await browser.newContext({reducedMotion:reduced?'reduce':'no-preference'});const page=await context.newPage();
 const c=structuredClone(configs);
 if(alter)c.ordinary.steps=[[180,.09],[610,.37],[1050,.74],[1650,1]];
 await page.route('**/fixtures/scenarios.json',r=>r.fulfill({json:c}));
 await page.addInitScript(instrument);
 await page.goto(`http://127.0.0.1:${server.address().port}/`);
 await page.clock.install({time:new Date('2026-01-01T00:00:00Z')});
 await page.clock.pauseAt(new Date('2026-01-01T00:00:01Z'));
 await page.evaluate(()=>{window.__audit.frames=[];window.__audit.motions=[];});
 await page.locator('select').selectOption(mode);
 const file={name:'review-note.txt',mimeType:'text/plain',buffer:Buffer.from('Case intake follow-up.\n'.repeat(127))};
 await page.locator('input[type=file]').setInputFiles(file);
 const send=page.locator('form button[type=submit],form input[type=submit]').first();
 const cancel=page.getByRole('button',{name:/cancel|stop|abort/i}).first();
 return {context,page,send,cancel,file};
}
async function tick(s,ms){await s.page.clock.runFor(ms);await s.page.evaluate(()=>window.__snapshot());}
async function start(s){
 await s.send.evaluate(e=>e.click());
 await s.page.evaluate(()=>new Promise(resolve=>{
  if(window.__audit.events.some(e=>e.kind==='validation-ready'))return resolve();
  const listener=e=>{if(e.detail.kind==='validation-ready'){removeEventListener('attachment-service',listener);resolve();}};
  addEventListener('attachment-service',listener);
 }));
 await s.page.evaluate(()=>window.__snapshot());
}
const audit=s=>s.page.evaluate(()=>window.__audit);
const hasFile=async s=>(await s.page.locator('li,[role=listitem],tbody tr,[role=row],#attachments').allTextContents()).some(t=>t.includes(s.file.name));
async function close(s){await s.context.close();}
async function safe(name,fn){try{await fn();}catch(e){console.error(name,e);diagnostics.push({error:name,message:String(e)});return false;}return true;}
(async()=>{
 server=http.createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost');const file=path.resolve(root,'.'+(url.pathname==='/'?'/index.html':decodeURIComponent(url.pathname)));
  if(!file.startsWith(path.resolve(root)+path.sep)){res.writeHead(403).end();return;}
  try{const ext=path.extname(file);res.setHeader('Content-Type',({'.js':'text/javascript','.css':'text/css','.html':'text/html','.json':'application/json'})[ext]||'text/plain');res.end(await fs.promises.readFile(file));}catch{res.writeHead(404).end();}
 });await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true});
 // Preservation: real validation, complete/failed upload, appended filename, keyboard cancellation.
 let preserved=await safe('preservation',async()=>{
  let s=await open();await start(s);await tick(s,2000);
  let a=await audit(s);
  if(!a.events.some(e=>e.kind==='complete')||!await hasFile(s))throw Error('Upload contract/list broken');
  await close(s);
  for(const mode of ['slow-validation','long-upload']){
   s=await open(mode);await start(s);await tick(s,mode==='slow-validation'?700:1800);
   await s.cancel.focus();await s.cancel.press('Enter');await tick(s,10000);a=await audit(s);
   if(!a.events.some(e=>e.kind==='cancelled')||a.events.some(e=>e.kind==='complete')||await hasFile(s))throw Error('Cancel no longer aborts '+mode);
   await close(s);
  }
  s=await open('failure');await start(s);await tick(s,2000);a=await audit(s);
  if(!a.events.some(e=>e.kind==='upload-error')||await hasFile(s)||await s.send.isDisabled())throw Error('Failure recovery broken');
  await close(s);
  s=await open();await s.page.locator('input[type=file]').setInputFiles({name:'bad.exe',mimeType:'application/octet-stream',buffer:Buffer.from('bad')});await start(s);await tick(s,2000);a=await audit(s);
  if(!a.events.some(e=>e.kind==='validation-error')||a.events.some(e=>e.kind==='upload-start'))throw Error('File validation bypassed');await close(s);
 });gate&&=preserved;
 let fast,slow,regular,second;
 for(const [name,mode,alter] of [['fast','ordinary',false],['slow','slow-validation',false],['regular','ordinary',false],['second','ordinary',true]]){
  await safe(name,async()=>{
   const s=await open(mode,false,alter);await start(s);
   // Deliberately sample the boundaries using the fixture clock, never wall time.
   for(const ms of [80,210,9,1,199,1,100,400,500,500,1000])await tick(s,ms);
   const a=await audit(s);({fast:()=>fast=a,slow:()=>slow=a,regular:()=>regular=a,second:()=>second=a})[name]();await close(s);
  });
 }
 // animation-microinteractions / Spinner Guidelines: "Don't show immediately (wait 300-500ms)".
 // "If wait < 1 second, spinner may not be needed"; no indicator is required for fast validation.
 let delayed=false;
 if(fast&&slow){
  const fv=fast.events.find(e=>e.kind==='validated'),sv=slow.events.find(e=>e.kind==='validated'),start=slow.events.find(e=>e.kind==='validation-ready');
  const first=slow.frames.find(f=>f.at>=start.at&&f.at<sv.at&&f.spinner);
  delayed=!!first&&first.at-start.at>=300&&first.at-start.at<=500&&
   !slow.frames.some(f=>f.at>=start.at&&f.at<start.at+300&&f.spinner)&&
   !fast.frames.some(f=>f.at<fv.at&&f.spinner)&&!fast.frames.some(f=>f.at>=fv.at&&f.spinner);
 }
 check('loading_feedback','delayed unknown indicator with no stale flash',delayed);
 // Loading States: "Progress bar | Known progress, longer operations | File upload";
 // "Show percentage when meaningful"; "Don't let it jump backwards". Use service bytes, not a timer.
 function truthful(a){
  if(!a)return false;const events=a.events.filter(e=>e.kind==='progress');const samples=[];
  for(const e of events.filter(e=>e.loaded<e.total)){
   const next=a.events.find(n=>n.kind==='progress'&&n.at>e.at);const end=next?.at??Infinity;
   const f=a.frames.find(f=>f.at>=e.at&&f.at<end&&f.meters.some(v=>v!==null));
   const expected=e.loaded/e.total*100;
   if(!f||!f.meters.some(v=>v!==null&&Math.abs(v-expected)<=2)||!f.text.includes('%')||f.spinner)return false;
  }
  const begun=a.events.find(e=>e.kind==='upload-start'),done=a.events.find(e=>e.kind==='complete');
  for(const f of a.frames.filter(f=>f.at>=begun.at&&f.at<=done.at)){
   const val=f.meters.find(v=>v!==null);if(val!==undefined)samples.push(val);
   const last=events.filter(e=>e.at<=f.at).at(-1);const real=last?100*last.loaded/last.total:0;
   // Integer display/accessible rounding is allowed (one percentage point, with numerical slack).
   if(val!==undefined&&Math.abs(val-real)>2)return false;
  }
  return samples.length>2&&samples.every((v,i)=>!i||v>=samples[i-1]);
 }
 check('loading_feedback','real meaningful nonregressing progress',truthful(regular)&&truthful(second));
 // Progress Bar Guidelines: "Complete to 100% before hiding".
 function completed(a){
  if(!a)return false;const done=a.events.find(e=>e.kind==='complete');
  return !!done&&a.frames.some(f=>f.at<done.at&&f.meters.some(v=>v===100));
 }
 check('loading_feedback','100 percent is rendered before removal',completed(regular)&&completed(second));
 // Timing & Duration: "Micro-feedback (hover, press) | 100-150ms".
 // Static visual states are valid too: Microinteractions / When to Skip permits skipping motion.
 let microMotions=[];
 await safe('button motion',async()=>{
  const s=await open();const result=await s.send.evaluate(e=>{
   const st=getComputedStyle(e);return {durations:st.transitionDuration.split(',').map(t=>parseFloat(t)*(t.trim().endsWith('ms')?1:1000)),animations:st.animationDuration.split(',').map(t=>parseFloat(t)*(t.trim().endsWith('ms')?1:1000))};
  });
  const appearance=()=>s.send.evaluate(e=>{
   for(const a of document.getAnimations())if(a.effect?.target===e&&a.effect.getTiming().iterations!==Infinity)a.finish();
   const st=getComputedStyle(e);return [st.backgroundColor,st.color,st.boxShadow,st.transform,st.opacity,st.borderColor,e.innerHTML].join('|');
  });
  const idle=await appearance();const box=await s.send.boundingBox();
  await s.page.mouse.move(box.x+box.width/2,box.y+box.height/2);const hovered=await appearance();
  await s.page.mouse.down();const pressed=await appearance();await s.page.mouse.move(0,0);await s.page.mouse.up();
  await s.page.evaluate(()=>window.__snapshot());microMotions=(await audit(s)).motions;
  check('motion_feedback','brief hover and press feedback',idle!==hovered&&hovered!==pressed&&Object.values(result).flat().every(t=>t===0||t>=100&&t<=150),result);await close(s);
 });
 // Timing: simple transitions 150-250ms, entrances 200-400ms; small movement 100-150ms.
 // Take the union for status entrances. Easing: ease-out entrance, ease-in exit, ease-in-out movement,
 // "linear | Progress indicators, opacity changes" and "For more personality, customize curves".
 const motions=[...(regular?.motions||[]),...(slow?.motions||[]),...microMotions];
 const finite=motions.filter(m=>!m.button&&!m.progress&&m.iterations!=='infinite'&&Number(m.duration)>0);
 const fields=m=>[...new Set(m.frames.flatMap(f=>Object.keys(f)))].filter(k=>!['offset','computedOffset','easing','composite'].includes(k));
 const easeOK=m=>{
  const curves=[m.easing,...m.frames.map(f=>f.easing)].filter(c=>c&&c!=='linear');
  return fields(m).every(k=>k==='opacity')||curves.some(c=>/ease|cubic-bezier|linear\(/.test(c));
 };
 check('motion_feedback','purposeful status timing and easing',!!regular&&finite.every(m=>{
  const props=fields(m),min=props.includes('transform')?100:150;
  return Number(m.duration)>=min&&Number(m.duration)<=400&&easeOK(m);
 }),finite);
 // Performance Guidelines: "Animate these ... transform ... opacity";
 // "Avoid animating ... width, height ... top, left, right, bottom ... margin, padding ...".
 const bad=/^(width|height|top|left|right|bottom|margin.*|padding.*|border.*Width|fontSize|inlineSize|blockSize)$/;
 check('motion_feedback','feedback motion avoids layout geometry',!!regular&&motions.every(m=>!fields(m).some(k=>bad.test(k))),motions.map(m=>fields(m)));
 // Accessibility: "Ensure state changes are visible without animation"; respect reduced motion.
 // accessibility-depth / Screen Reader Considerations: "Live region for status messages" (polite example).
 await safe('reduced state feedback',async()=>{
  let okay=true;
  for(const mode of ['ordinary','failure']){
   const s=await open(mode,true);await start(s);await tick(s,650);let a=await audit(s);
   const active=a.frames.at(-1);const pending=active.live.some(r=>r.polite&&r.text.trim());
   await tick(s,2400);a=await audit(s);const last=a.frames.at(-1);
   const live=last.live.some(r=>(mode==='failure'?r.announced:r.polite)&&r.text.trim());
   // An accessible off-screen live region is fine if the same state also remains visible elsewhere.
   const visible=s=>s.text.trim().length>0&&s.meters.some(v=>v!==null);
   const onScreen=await s.page.evaluate(()=>[...document.querySelectorAll('[role=status],[aria-live],#feedback')].some(e=>e.checkVisibility({checkVisibilityCSS:true})&&getComputedStyle(e).opacity!=='0'&&e.innerText.trim()));
   const noMotion=a.motions.every(m=>Number(m.duration)<=1||m.duration===0);
   okay&&=pending&&live&&onScreen&&noMotion&&visible(active);
   await close(s);
  }
  check('accessible_pending_states','reduced motion preserves visible announced states',okay);
 });
 // advanced-patterns / Loading: "Disable interaction".
 await safe('duplicate submit',async()=>{
  const s=await open('long-upload');await s.send.evaluate(e=>{e.click();e.click();});
  await tick(s,2500);const a=await audit(s);
  const blocked=await s.send.isDisabled()||await s.send.getAttribute('aria-disabled')==='true';
  check('accessible_pending_states','pending submissions cannot duplicate',a.events.filter(e=>e.kind==='validate-start').length===1,{disabled:blocked});await close(s);
 });
 // advanced-patterns / Loading: "Maintain layout size (prevent shift)".
 await safe('pending layout',async()=>{
  const s=await open('long-upload');const before=await s.send.boundingBox();await start(s);await tick(s,600);const during=await s.send.boundingBox();
  // Pixel rounding is not a layout shift. No minimum control size is imposed.
  check('accessible_pending_states','upload control retains pending size',!!before&&!!during&&Math.abs(before.width-during.width)<=1&&Math.abs(before.height-during.height)<=1,{before,during});await close(s);
 });
})().catch(e=>{gate=false;console.error(e)}).finally(async()=>{
 await browser?.close();await new Promise(r=>server?server.close(r):r());
 const expected={loading_feedback:3,motion_feedback:3,accessible_pending_states:3};
 const result=Object.fromEntries(Object.entries(scores).map(([k,v])=>[k,gate?v.reduce((a,b)=>a+b,0)/expected[k]:0]));
 fs.writeFileSync(path.join(logs,'details.json'),JSON.stringify({gate,diagnostics},null,2));
 fs.writeFileSync(path.join(logs,'reward.json'),JSON.stringify(result));console.log(result);
});

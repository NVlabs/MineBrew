import {spawn} from 'node:child_process';
import {writeFile,readFile} from 'node:fs/promises';
import {setTimeout as delay} from 'node:timers/promises';
import {pathToFileURL} from 'node:url';
const app=process.env.APP_DIR || '/app', logs=process.env.VERIFIER_LOG_DIR || '/logs/verifier';
const {chromium}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE || app+'/node_modules/playwright/index.mjs'));
const server=spawn(process.execPath,['server.mjs'],{cwd:app,env:{...process.env,PORT:'4317'},stdio:['ignore','pipe','pipe']});
server.stderr.on('data',b=>process.stdout.write(b));
const base='http://127.0.0.1:4317';
const results={constraints_and_repetition:[],feedback:[],recovery:[]};
let browser, guard=true;
// Waiting for server/HTTP work uses generous harness timeouts. All interaction time
// measurements and stalls use Playwright's seeded clock, never elapsed wall time.
async function ready(){for(let n=0;n<200;n++){try{await fetch(base+'/__venue/ledger');return;}catch{}await delay(25);}throw Error('Venue did not start');}
const api=async(path,body)=>{const r=await fetch(base+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return r.json();};
function assert(ok,why){if(!ok)throw Error(why);}
async function check(group,name,fn){try{await fn();results[group].push(1);console.log('PASS',name);}catch(e){results[group].push(0);console.log('FAIL',name,e.stack || e);}}
async function until(fn,why){for(let i=0;i<200;i++){if(await fn())return;await delay(10);}throw Error(why);}
async function session(id='kiln-basics',mode='auto'){
 await api('/__venue/reset',{});
 const context=await browser.newContext();const page=await context.newPage();
 page.setDefaultTimeout(4000);page.on('dialog',d=>d.accept());
 page.on('pageerror',e=>console.log('BROWSER',e.message));
 // Fixed, paused time. Timers only advance through tick().
 await page.clock.install({time:new Date('2026-11-03T12:00:00Z')});

 const net={mode,calls:0,held:[]};
 await page.route('**/api/bookings',async route=>{
  net.calls++;
  if(net.mode==='fail'){await route.abort('failed');return;}
  if(net.mode==='hang'){net.held.push({route});return;}
  try{const response=await route.fetch();if(net.mode==='hold')net.held.push({route,response});else await route.fulfill({response});}catch{}
 });
 await page.goto(base+'/workshops/'+id);
 const field=k=>{
  const label=k==='name'?/^(your |full |booking )?name\b/i:k==='email'?/e.?mail/i:/(seats|places|quantity)/i;
  return page.getByLabel(label).filter({visible:true}).first();
 };
 await field('name').waitFor();
 await page.clock.pauseAt(new Date('2026-11-03T12:01:00Z'));
 const act=()=>page.getByRole('button').filter({visible:true}).first();
 async function retry(){const r=page.getByRole('button',{name:/retry|try.*again/i}).filter({visible:true});return await r.count()?r.first():act();}
 async function tick(ms){await page.clock.runFor(ms);await page.evaluate(()=>Promise.resolve());}
 async function fill(v){for(const k of ['name','email','seats'])await field(k).fill(String(v[k]));}
 async function values(){return Object.fromEntries(await Promise.all(['name','email','seats'].map(async k=>[k,await field(k).inputValue()])));}
 const ledger=()=>api('/__venue/ledger');
 async function release(){const batch=net.held.splice(0);for(const h of batch){try{h.response?await h.route.fulfill({response:h.response}):await h.route.abort('failed');}catch{}}}
 async function close(){await context.close();}
 return {page,context,net,field,act,retry,tick,fill,values,ledger,release,close};
}
const sample={name:'Renée 鈴木 🪡',email:'renee.suzuki+kiln@example.org',seats:'2'};
const same=(a,b)=>['name','email','seats'].every(k=>String(a[k])===String(b[k]));
const success=/booked|confirmed|reserved|success|thank|all set|^done|(?:booking|reservation).{0,20}(?:complete|created)|reference\s*[:#]/i;
const negative=/\b(not|couldn't|could not|unable|failed|failure|error|lost|retry|try again|taking too long|waiting)\b/i;
const confirmedText=text=>text.split('\n').some(line=>success.test(line)&&!negative.test(line));
async function visibleState(s){return s.page.evaluate(()=>{
 const visible=e=>!!(e.getClientRects().length && getComputedStyle(e).visibility!=='hidden');
 const extras=[...document.querySelectorAll('input[type=submit],[role=progressbar]')].filter(visible).map(e=>e.value || e.getAttribute('aria-label') || '');
 return [document.body.innerText,...extras].join('\n');
});}
async function hasSuccess(s){return confirmedText(await visibleState(s));}
async function pending(s,initial){
 const text=await visibleState(s);const b=await s.act().isDisabled();
 const busy=await s.page.locator('[aria-busy=true], [role=progressbar]').count();
 // Text or progress must communicate activity; merely blocking a button is insufficient.
 const activity=await s.page.locator('[role=progressbar],svg,[aria-label*=loading i],[aria-label*=processing i]').filter({visible:true}).count();
 return (b||busy>0) && (text!==initial||activity>0) && text.trim().length>0 && !confirmedText(text);
}
async function errorNear(input){return input.evaluate(el=>{
 const visible=e=>!!e?.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
 const ids=[...(el.getAttribute('aria-describedby')||'').split(/\s+/),...(el.getAttribute('aria-errormessage')||'').split(/\s+/)];
 if(ids.some(id=>{const e=document.getElementById(id);return visible(e)&&e.textContent.trim();}))return true;
 for(let p=el.parentElement,i=0;p && p.tagName!=='FORM' && i<2;p=p.parentElement,i++){
  if([...p.querySelectorAll('[role=alert],[aria-live],.error')].some(e=>visible(e)&&e.textContent.trim()))return true;
 }
 return !el.validity.valid && document.activeElement===el;
 });}
async function idleFor(s){await s.tick(500);await s.page.evaluate(()=>Promise.resolve());}
// Case Study 1 permits a "Validating ... 0-500ms" state before transport.
async function waitCalls(s,n=1){if(s.net.calls<n)await s.tick(500);await until(()=>s.net.calls>=n,'No booking request');}
async function waitBooking(s,n=1){await s.tick(500);await until(async()=>((await s.ledger()).bookings.length>=n),'No confirmed booking');}
async function waitOutcome(s){await until(async()=>{
 const disabled=await (await s.retry()).isDisabled();
 return !disabled || await hasSuccess(s);
 },'No usable outcome');}
try{
 await ready();browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 const g=await session();const fixture=JSON.parse(await readFile(new URL('venue/workshops.json',import.meta.url)))[0];
 const content=await g.page.locator('body').innerText();
 guard=[fixture.title,fixture.date,fixture.venue,fixture.description].every(x=>content.includes(x));await g.close();
 // Case Study 1: "validate all required fields client-side before sending";
 // "prevent submission and highlight first invalid field". Error State Principles:
 // "Never erase input on error". Use native validation OR inline identification.
 await check('constraints_and_repetition','required and format validation',async()=>{
  for(const [v,first] of [[{name:'',email:'',seats:'1'},'name'],[{...sample,email:'unfinished@'},'email']]){
   const s=await session();try{await s.fill(v);await s.act().evaluate(b=>b.click());await idleFor(s);
    assert(s.net.calls===0,'Invalid input reached venue');assert(same(await s.values(),v),'Validation erased input');
    assert(await errorNear(s.field(first)),'First invalid field has no identifiable problem');
   }finally{await s.close();}
  }
 });
 // rules-and-state Edge Case Testing: "0, 1, max-1, max, and max+1".
 // Constraints: "Range", "Type", "Capacity". Values come from venue facts.
 await check('constraints_and_repetition','seat boundaries',async()=>{
  for(const q of [0,1,3,4,5,1.5]){
   const s=await session();try{await s.fill({...sample,seats:String(q)});
    const reflected=await s.field('seats').inputValue(), n=Number(reflected);
    // Constraints: "Prevent rather than punish"; "Limit input to min/max values".
    // Both prevention in the visible control and inline rejection are valid.
    const legal=reflected!=='' && Number.isInteger(n) && n>=1 && n<=4;
    const requestedLegal=q===1||q===3||q===4;
    await s.act().evaluate(b=>b.click());await idleFor(s);
    if(requestedLegal||legal){await waitBooking(s);const l=await s.ledger();assert(l.bookings.length===1 && l.bookings[0].seats===(requestedLegal?q:n),'Valid boundary rejected or silently changed');}
    else{assert(s.net.calls===0,'Out of range quantity sent');assert(await errorNear(s.field('seats')),'No range explanation');}
   }finally{await s.close();}
  }
 });
 await check('constraints_and_repetition','sold out capacity',async()=>{
  const s=await session('lino-printing');try{await s.fill({...sample,seats:'1'});
   await s.field('seats').press('Enter');await s.act().evaluate(b=>b.click());await idleFor(s);
   assert(s.net.calls===0,'Sold-out workshop was submitted');
   assert((await s.act().isDisabled()) || await errorNear(s.field('seats')),'No capacity feedback');
  }finally{await s.close();}
 });
 // rules-and-state: "Rapid repeated trigger ... clicks 10 times fast";
 // "Double submission ... Disable trigger on first click; debounce".
 await check('constraints_and_repetition','mixed rapid activation',async()=>{
  const s=await session('kiln-basics','hold');try{await s.fill(sample);await s.act().click();
   for(let n=1;n<10;n++){if(n%2)await s.field('seats').press('Enter');else await s.act().evaluate(b=>b.click());}
   await idleFor(s);await waitCalls(s);await until(()=>s.net.held.length>0,'No pending response');
   assert(s.net.calls===1,'More than one request while pending');await s.release();await waitBooking(s);
   assert((await s.ledger()).bookings.length===1,'Duplicate booking');
  }finally{await s.close();}
 });
 // SKILL Feedback: "under 100ms for direct manipulation"; feedback-patterns
 // Perception Thresholds and Feedback Layering also include "0-100ms". Accept
 // their union at 100ms of virtual time, including the inclusive endpoint.
 await check('feedback','immediate acknowledgment',async()=>{
  const s=await session('kiln-basics','hold');try{await s.fill(sample);const before=await visibleState(s);
   await s.act().click();await s.tick(100);assert(await pending(s,before),'No immediate visible acknowledgment');
  }finally{await s.close();}
 });
 // Case Study 1 "show loading state" and "On server success ... show success";
 // rules-and-state testing: "3-second delay". Confirm actual venue payload too.
 await check('feedback','ongoing then confirmed result',async()=>{
  const s=await session('kiln-basics','hold');try{await s.fill(sample);const before=await visibleState(s);
   await s.act().click();await waitCalls(s);await until(()=>s.net.held.length>0,'Response not held');await s.tick(3000);
   assert(await pending(s,before),'Pending request has no honest ongoing indication');await s.release();await waitBooking(s);
   await until(()=>hasSuccess(s),'No success feedback after confirmation');
   const l=await s.ledger();assert(l.bookings.length===1 && same(l.bookings[0],sample),'Confirmed wrong payload');
  }finally{await s.close();}
 });
 // Case Study 1: "On network timeout (>15 seconds), show retry option with
 // preserved input". At 15001ms the request exceeds that threshold. Button
 // wording and retry architecture are unrestricted; success must not be claimed.
 await check('feedback','finite wait with retry',async()=>{
  const s=await session('kiln-basics','hang');try{await s.fill(sample);const before=await visibleState(s);
   await s.act().click();await waitCalls(s);await s.tick(15001);
   assert(!await hasSuccess(s),'Unconfirmed request claims success');
   const usable=await s.page.getByRole('button').evaluateAll(bs=>bs.some(b=>!b.disabled&&b.getClientRects().length));
   assert(usable && (await visibleState(s))!==before,'No retry after timeout');
   assert(same(await s.values(),sample),'Timeout lost entered values');
  }finally{await s.close();}
 });
 // feedback-patterns Accessibility: "polite for status, assertive for errors".
 // Check rendered meaningful text in semantic live regions, not exact copy.
 await check('feedback','announced states',async()=>{
  const s=await session('kiln-basics','hang');try{await s.fill(sample);await s.act().click();await s.tick(100);
   const live=async selector=>s.page.locator(selector).evaluateAll(es=>es.some(e=>e.getClientRects().length&&e.textContent.trim()));
   assert(await live('[role=status],[aria-live=polite],output'),'No polite pending status');await waitCalls(s);await s.tick(15001);
   assert(await live('[role=alert],[aria-live=assertive]'),'No announced error');
  }finally{await s.close();}
 });
 // rules-and-state Error State Principles 1,2,4; Taxonomy allows system errors
 // in a banner OR modal. Test both HTTP rejection and a broken transport.
 await check('recovery','system and transport recovery',async()=>{
  for(const mode of ['http','fail']){
   const s=await session('kiln-basics',mode==='http'?'auto':'fail');try{
    if(mode==='http')await api('/__venue/plan',{responses:['unavailable','ok']});
    await s.fill(sample);await s.act().click();await waitCalls(s);await waitOutcome(s);
    assert(same(await s.values(),sample),'Failure erased input');assert(!await hasSuccess(s),'Failure claims success');
    assert((await visibleState(s)).trim().length>0,'No failure explanation');
    s.net.mode='auto';await (await s.retry()).click();await waitBooking(s);await until(()=>hasSuccess(s),'Retry has no confirmed result');
    assert((await s.ledger()).bookings.length===1,'Retry did not complete exactly once');
   }finally{await s.close();}
  }
 });
 // Error State Principles: "Show the error next to the field that caused it";
 // Taxonomy conflict: "Inline with suggestion".
 await check('recovery','field conflict and corrected retry',async()=>{
  const s=await session();try{await api('/__venue/plan',{responses:['conflict','ok']});await s.fill(sample);await s.act().click();await waitCalls(s);await waitOutcome(s);
   assert(same(await s.values(),sample),'Conflict erased data');assert(await errorNear(s.field('email')),'Conflict is not near email');
   const corrected={...sample,email:'renee.alternate@example.org'};await s.field('email').fill(corrected.email);await (await s.retry()).click();await waitBooking(s);
   const l=await s.ledger();assert(l.bookings.length===1&&same(l.bookings[0],corrected),'Corrected booking is wrong');
  }finally{await s.close();}
 });
 // Preserve and retry a timed-out intent whose first request reached the server:
 // double submissions must still be prevented when the reply was lost.
 await check('recovery','timeout recovery with late response',async()=>{
  const s=await session('kiln-basics','hold');try{await s.fill(sample);await s.act().click();await waitCalls(s);await until(()=>s.net.held.length>0,'No held reply');await s.tick(15001);
   assert(same(await s.values(),sample),'Lost timeout draft');assert(!await (await s.retry()).isDisabled(),'Timeout prevents recovery');
   s.net.mode='auto';await (await s.retry()).click();await waitCalls(s,2);await until(()=>hasSuccess(s),'Retry never confirms');await s.release();await s.tick(3000);
   const l=await s.ledger();assert(l.bookings.length===1&&same(l.bookings[0],sample),'Late/retried request duplicated booking');
  }finally{await s.close();}
 });
 // State Persistence: "Session ... Across page navigations"; Case Study 1:
 // "User navigates away mid-submission ... save draft". The case's 30-second
 // inactivity autosave example is allowed; do not require saving every keystroke.
 await check('recovery','interrupted draft',async()=>{
  const s=await session('kiln-basics','hang');try{await s.fill(sample);await s.tick(30000);await s.act().click();await waitCalls(s);await s.tick(3000);
   s.net.mode='auto';await s.page.reload();await s.field('name').waitFor();
   assert(same(await s.values(),sample),'Reload lost interrupted draft');
   await s.act().click();await waitBooking(s);const l=await s.ledger();assert(l.bookings.length===1&&same(l.bookings[0],sample),'Restored draft cannot finish once');
  }finally{await s.close();}
 });
}catch(e){guard=false;console.log('HARNESS',e.stack||e);}finally{
 if(browser)await browser.close();server.kill();
 const reward=Object.fromEntries(Object.entries(results).map(([k,v])=>[k,guard&&v.length?v.reduce((a,b)=>a+b,0)/v.length:0]));
 console.log(JSON.stringify({guard,results,reward},null,2));await writeFile(logs+'/reward.json',JSON.stringify(reward));
}

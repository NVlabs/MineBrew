const {chromium} = require('playwright');
const fs = require('fs');
const path = require('path');
const http = require('http');
const crypto = require('crypto');
const assert = require('assert/strict');
const ROOT=process.env.APP_ROOT;
const reward={discovery:[],deliberate_gesture:[],feedback_and_loops:[]};
let gate=true, browser, server;
const EPOCH=Date.parse('2026-11-03T12:00:00Z');
const cache=JSON.parse(fs.readFileSync(path.join(ROOT,'public/bulletins.json')));
// Held-out service snapshots: the app must use returned content, including errors.
const fresh=cache.map((b,i)=>({...b,id:`new-${i}`,title:`Dispatch update ${i+1}`,body:`Sector ${i+7}: report at the yard shelter. Reference K${i*17+11}.`}));
async function check(metric,name,fn){
  try {await fn();reward[metric].push(1);console.log('PASS',name);}
  catch(e){reward[metric].push(0);console.log('FAIL',name,e.message);}
}
async function eventually(fn,message='asynchronous update did not finish'){
  for(let n=0;n<2000;n++){if(await fn())return;await new Promise(setImmediate);}
  throw Error(message);
}
async function open(prefs={successfulPulls:0,lastRefreshAt:EPOCH-10000}){
  const context=await browser.newContext({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true});
  const p=await context.newPage();
  await p.clock.install({time:new Date(EPOCH)});await p.clock.pauseAt(new Date(EPOCH+1000));
  await p.addInitScript(()=>{
    window.__wire={calls:[],responses:0};
    const original=window.fetch.bind(window);
    window.fetch=async(...args)=>{
      const watched=String(args[0]?.url||args[0]).includes('/api/bulletins');
      if(watched)window.__wire.calls.push(Date.now());
      const r=await original(...args);
      if(watched){await r.clone().text();window.__wire.responses++;}
      return r;
    };
  });
  const pending=[];
  let mode='instant', ready=false;
  await p.route('**/api/bulletins*',async route=>{
    const response={status:mode==='error'?503:200,contentType:'application/json',body:JSON.stringify(mode==='error'?{error:'Depot link unavailable'}:{bulletins:ready?fresh:cache})};
    if(mode==='held')pending.push(()=>route.fulfill(response));else await route.fulfill(response);
  });
  await p.goto(base+'contacts.html');
  await p.evaluate(async prefs=>(await import('/preferences.js')).writePreferences(prefs),prefs);
  await p.goto(base);await p.getByText(cache[0].title,{exact:true}).first().waitFor({state:'attached',timeout:10000});
  const cdp=await context.newCDPSession(p);
  const f={p,context,cdp,pending,mode:x=>mode=x};
  f.count=()=>p.evaluate(()=>window.__wire.calls.length);
  f.advance=ms=>p.clock.runFor(ms);
  f.scroll=async value=>{
    await p.evaluate(v=>{let el=[...document.querySelectorAll('*')].find(e=>e.scrollHeight>e.clientHeight+100&&/auto|scroll/.test(getComputedStyle(e).overflowY));if(!el)throw Error('no scrolling feed');el.scrollTop=v;},value);
    await f.advance(17);
  };
  f.panel=()=>p.evaluate(()=>{const el=[...document.querySelectorAll('*')].find(e=>e.scrollHeight>e.clientHeight+100&&/auto|scroll/.test(getComputedStyle(e).overflowY));const r=el.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,scroll:el.scrollTop,overscroll:getComputedStyle(el).overscrollBehaviorY};});
  f.start=async()=>{const r=await f.panel();f.x=Math.round(r.x+r.w*.5);f.y=Math.round(r.y+Math.min(130,r.h/3));await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:f.x,y:f.y,id:1}]});};
  f.move=async distance=>{
    // A first small move ensures that native scrolling can be claimed normally.
    await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:f.x,y:f.y+distance,id:1}]});await f.advance(17);
  };
  f.end=async()=>{await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await f.advance(0);};
  f.pull=async d=>{await f.start();await f.move(3);await f.move(d);await f.end();};
  f.settle=async()=>{let n=await f.count();await eventually(()=>p.evaluate(n=>window.__wire.responses>=n,n),'service never returned');await p.evaluate(async()=>{for(let i=0;i<12;i++)await Promise.resolve();});for(let i=0;i<600;i++){await f.advance(50);if(!await loading(p))return;}throw Error('activity did not finish');};
  f.close=()=>context.close();
  // Optional first-visit automatic refresh is valid. Isolate later user actions.
  if(await f.count()>0){await f.settle();await f.advance(6000);}
  await p.evaluate(()=>{window.__wire.calls=[];window.__wire.responses=0;});ready=true;
  return f;
}
async function withFeed(fn,prefs){const f=await open(prefs);try{return await fn(f);}finally{await f.close();}}
const refreshControl=p=>p.getByRole('button',{name:/refresh|reload|updat|sync|fetch|check|get|latest|bulletin/i}).or(p.getByRole('link',{name:/refresh|reload|updat|sync|fetch|check|get|latest|bulletin/i})).first();
async function hint(p){return p.evaluate(()=>[...document.querySelectorAll('body *')].some(e=>{
  if(e.children.length)return false;const s=getComputedStyle(e),r=e.getBoundingClientRect();
  return /pull|drag|swipe/i.test(e.textContent)&&/refresh|reload|update|bulletin/i.test(e.textContent)&&s.visibility!=='hidden'&&s.display!=='none'&&r.width>0&&r.height>0&&r.bottom>0&&r.top<innerHeight;
}));}
async function loading(p){return p.evaluate(()=>[...document.querySelectorAll('body *')].some(e=>{
  const s=getComputedStyle(e),r=e.getBoundingClientRect();if(r.width===0||r.height===0||s.visibility==='hidden')return false;
  return (e.children.length===0&&/refreshing|loading|getting bulletins|fetching|checking for|updating|syncing/i.test(e.textContent)) || (s.animationName!=='none'&&s.animationIterationCount==='infinite') || e.getAttribute('role')==='progressbar';
}));}
async function errorVisible(p){return p.evaluate(()=>[...document.querySelectorAll('body *')].some(e=>{
  const r=e.getBoundingClientRect(),s=getComputedStyle(e);return !e.children.length&&r.width>0&&r.height>0&&r.top<innerHeight&&r.bottom>0&&s.visibility!=='hidden'&&/could not|couldn't|unable|failed|unavailable|connection|try again|offline|error/i.test(e.textContent);
}));}
async function newContent(p){assert.ok(await p.getByText(fresh[0].body,{exact:true}).count());}
async function foreground(f,age){await f.p.evaluate(async age=>{const prefs=await import('/preferences.js');prefs.writePreferences({lastRefreshAt:Date.now()-age});window.dispatchEvent(new CustomEvent('field:foreground',{detail:{returnedAt:Date.now()}}));},age);await f.advance(0);}
async function visual(p){return p.screenshot({animations:'allow'});}
(async()=>{
 server=http.createServer((req,res)=>{
  const pathname=decodeURIComponent(new URL(req.url,'http://localhost').pathname);
  const file=path.join(ROOT,'public',pathname==='/'?'index.html':pathname);
  if(!file.startsWith(path.join(ROOT,'public'))){res.writeHead(403);res.end();return;}
  fs.readFile(file,(err,data)=>{if(err){res.writeHead(404);res.end();return;}res.setHeader('Content-Type',({'.js':'text/javascript','.html':'text/html','.json':'application/json','.css':'text/css'})[path.extname(file)]||'application/octet-stream');res.end(data);});
 });await new Promise(r=>server.listen(0,'127.0.0.1',r));base=`http://127.0.0.1:${server.address().port}/`;
 browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 // Preservation: user explicitly asked to keep bulletin content, interfaces and Contacts.
 try{await withFeed(async f=>{
   const originals=cache.filter(b=>/^b-(?:[1-9]|1[0-8])$/.test(b.id)).map(b=>[b.id,b.title,b.body,b.author]).sort((a,b)=>a[0]<b[0]?-1:a[0]>b[0]?1:0);
   assert.equal(crypto.createHash('sha256').update(JSON.stringify(originals)).digest('hex'),'638447493182a2b82ebb3fef70afd66093ae687a35a85b7c4bdb737af9eb6e4a','bulletin content changed');
   for(const item of cache){if(!(await f.p.locator('body').innerText()).includes(item.body)){gate=false;throw Error('Missing cached bulletin '+item.id);}}
   await f.p.evaluate(async()=>{
     const prefs=await import('/preferences.js'), service=await import('/service.js'), shell=await import('/shell.js');
     for(const fn of [prefs.readPreferences,prefs.writePreferences,service.loadBulletins,shell.onForeground])if(typeof fn!=='function')throw Error('public module interface missing');
     const before=prefs.readPreferences();prefs.writePreferences({lastRefreshAt:before.lastRefreshAt});
     if(prefs.readPreferences().successfulPulls!==before.successfulPulls)throw Error('preference patch lost data');
     let observed=null;const stop=shell.onForeground(t=>{observed=t;});
     window.dispatchEvent(new CustomEvent('field:foreground',{detail:{returnedAt:Date.now()}}));
     if(observed!==Date.now())throw Error('shell timestamp stream broken');if(typeof stop==='function')stop();
     const items=await service.loadBulletins();if(!Array.isArray(items)||!items[0]?.body)throw Error('service snapshot contract broken');
   });
   const contacts=f.p.getByRole('link',{name:/shift contacts/i});assert.equal(await contacts.count(),1);await contacts.focus();await f.p.keyboard.press('Enter');
   await f.p.waitForURL('**/contacts.html');assert.ok(await f.p.getByText('Dispatch: radio channel 2',{exact:true}).count());
 });}catch(e){gate=false;console.log('PRESERVATION',e.message);}
 // trigger-design: "Touch triggers must be at least 44x44 points ... or 48x48dp";
 // Invisible Trigger Checklist: "Is there a visible alternative for the same action?"
 await check('discovery','Permanent reachable control works by keyboard',()=>withFeed(async f=>{
   const b=refreshControl(f.p);await b.waitFor({state:'visible',timeout:2000});const r=await b.boundingBox();assert.ok(r.width>=44&&r.height>=44&&r.y>=0&&r.y+r.height<=844);
   await b.focus();await f.p.keyboard.press('Enter');assert.equal(await f.count(),1);await f.settle();await newContent(f.p);
   await f.scroll(300);assert.ok(await b.isVisible());await f.advance(5000);await b.focus();await f.p.keyboard.press('Space');assert.equal(await f.count(),2);
 }));
 // Case Study 3 Discoverability: "After 3 successful pull-to-refresh actions".
 await check('discovery','Coaching survives failed pulls and button refreshes',()=>withFeed(async f=>{
   assert.ok(await hint(f.p),'initial coaching missing');await f.pull(40);assert.ok(await hint(f.p),'coaching lost after short pull');
   f.mode('error');await f.pull(85);await f.settle();assert.ok(await hint(f.p),'coaching lost after failed request or button');
   await f.advance(5000);f.mode('instant');await refreshControl(f.p).click();await f.settle();assert.ok(await hint(f.p),'coaching lost after failed request or button');
   const prefs=await f.p.evaluate(async()=> (await import('/preferences.js')).readPreferences());assert.equal(prefs.successfulPulls,0);
 }));
 // Visible refresh button: "Never (always keep as alternative)".
 await check('discovery','Coaching retires only after learned gesture; both controls remain',()=>withFeed(async f=>{
   for(let n=1;n<=3;n++){await f.scroll(0);await f.pull(85);await f.settle();if(n<3)assert.ok(await hint(f.p),'coaching missing at successful pull '+n);await f.advance(5000);}
   assert.equal(await hint(f.p),false);assert.ok(await refreshControl(f.p).isVisible());
   // Close/reopen with actual device state rather than reseeding the preference count.
   const saved=await f.p.evaluate(async()=>(await import('/preferences.js')).readPreferences());
   assert.equal(saved.successfulPulls,3);
   await f.p.reload();await f.advance(100);
   assert.equal(await hint(f.p),false);await f.pull(85);await f.settle();assert.equal(await f.count(),1);await newContent(f.p);assert.ok(await refreshControl(f.p).isVisible());
 }));
 // Case Study 3: "User must be scrolled to the top of the list for pull to activate".
 await check('deliberate_gesture','Older bulletins scroll without refresh',()=>withFeed(async f=>{
   await f.scroll(500);await f.pull(95);assert.equal(await f.count(),0);assert.ok((await f.panel()).scroll<500);
   await f.scroll(0);await f.pull(85);assert.equal(await f.count(),1);
 }));
 // "Pulling past threshold (typically 60-80pt)". Both endpoints accepted.
 await check('deliberate_gesture','Threshold is inside the allowed range',async()=>{
   await withFeed(async f=>{await f.pull(59);assert.equal(await f.count(),0);});
   await withFeed(async f=>{await f.pull(80);assert.equal(await f.count(),1);});
 });
 // "Releasing after passing threshold triggers the refresh request".
 await check('deliberate_gesture','Request waits for release',()=>withFeed(async f=>{
   await f.start();await f.move(3);await f.move(85);await f.advance(1200);assert.equal(await f.count(),0);await f.end();assert.equal(await f.count(),1);await f.settle();await newContent(f.p);
 }));
 // "Releasing before threshold snaps back with no refresh".
 await check('deliberate_gesture','Short pulls cancel and the next full pull works',()=>withFeed(async f=>{
   await f.pull(35);assert.equal(await f.count(),0);await f.advance(700);assert.equal(await loading(f.p),false);await f.pull(85);assert.equal(await f.count(),1);
 }));
 // rules-and-state: "Interruption ... switches apps mid-action"; predictable cancellation.
 await check('deliberate_gesture','Cancelled touches cannot refresh or poison later pulls',()=>withFeed(async f=>{
   await f.start();await f.move(3);await f.move(90);await f.cdp.send('Input.dispatchTouchEvent',{type:'touchCancel',touchPoints:[]});await f.advance(700);assert.equal(await f.count(),0);
   await f.pull(85);assert.equal(await f.count(),1);assert.ok(['contain','none'].includes((await f.panel()).overscroll));
 }));
 // Feedback table: "Spinner icon appears, partially rotated proportional to pull";
 // loosest rendered check: visual feedback changes between two subthreshold distances.
 await check('feedback_and_loops','Pull feedback follows finger before release',()=>withFeed(async f=>{
   const before=await visual(f.p);await f.start();await f.move(3);await f.move(25);const first=await visual(f.p);await f.move(50);const second=await visual(f.p);
   assert.equal(await f.count(),0);assert.ok(!first.equals(before),'no pull affordance');assert.ok(!first.equals(second),'feedback does not follow pull');await f.end();
 }));
 // "Minimum spinner display: 500ms" and "list is still scrollable".
 await check('feedback_and_loops','Instant and delayed requests show activity without blocking the board',async()=>{
   await withFeed(async f=>{
     await f.pull(85);assert.equal(await f.count(),1);assert.ok(await loading(f.p));
     await eventually(()=>f.p.evaluate(()=>window.__wire.responses===1));const began=await f.p.evaluate(()=>window.__wire.calls[0]);const now=await f.p.evaluate(()=>Date.now());await f.advance(499-(now-began));assert.ok(await loading(f.p));await f.settle();assert.equal(await loading(f.p),false);await newContent(f.p);
   });
   await withFeed(async f=>{
     f.mode('held');await f.pull(85);assert.equal(await f.count(),1);await f.advance(1500);assert.ok(await loading(f.p));
     for(const item of cache){if(!(await f.p.locator('body').innerText()).includes(item.body)){gate=false;throw Error('Missing cached bulletin '+item.id);}}
     const initial=(await f.panel()).scroll;await f.start();await f.move(-100);await f.move(-220);await f.end();assert.ok((await f.panel()).scroll>initial);
     const contacts=f.p.getByRole('link',{name:/shift contacts/i});await contacts.focus();
     await eventually(async()=>f.pending.length===1);await f.pending.shift()();await f.settle();await newContent(f.p);assert.ok(await contacts.evaluate(e=>document.activeElement===e));
   });
 });
 // Loops: "ignore pull-to-refresh if last refresh was < 5 seconds ago".
 await check('feedback_and_loops','Repeated activation shares an in-flight lock and five-second cooldown',()=>withFeed(async f=>{
   f.mode('held');await f.pull(85);assert.equal(await f.count(),1);await f.pull(85);await f.pull(85);assert.equal(await f.count(),1);
   await eventually(async()=>f.pending.length===1);await f.pending.shift()();await f.settle();
   const start=await f.p.evaluate(()=>window.__wire.calls[0]);
   // Both request-time and completion-time cooldown anchors are defensible.
   await f.pull(85);assert.equal(await f.count(),1);const now=await f.p.evaluate(()=>Date.now());await f.advance(Math.max(0,4900-(now-start)));await f.pull(85);assert.equal(await f.count(),1);
   await f.advance(1700);f.mode('instant');await f.pull(85);assert.equal(await f.count(),2);
 }));
 // Loops: "if user has not pulled-to-refresh in 5+ minutes and returns to app";
 // Rules: "On failure ... error message appears briefly"; duplicates must not hide it.
 await check('feedback_and_loops','Stale foreground refresh deduplicates and exposes service errors',async()=>{
   await withFeed(async f=>{await foreground(f,299000);assert.equal(await f.count(),0);});
   await withFeed(async f=>{
     f.mode('error');await foreground(f,301000);assert.equal(await f.count(),1);
     await foreground(f,301000);await f.pull(85);assert.equal(await f.count(),1);
     await f.settle();assert.ok(await errorVisible(f.p));
     for(const item of cache){if(!(await f.p.locator('body').innerText()).includes(item.body)){gate=false;throw Error('Missing cached bulletin '+item.id);}}
     await foreground(f,301000);assert.equal(await f.count(),1);assert.ok(await errorVisible(f.p));
   });
 });
 console.log('Preservation gate:',gate);
 const result=Object.fromEntries(Object.entries(reward).map(([key,values])=>[key,gate?values.reduce((a,b)=>a+b,0)/values.length:0]));
 fs.writeFileSync('/logs/verifier/reward.json',JSON.stringify(result)+'\n');console.log(result);
})().catch(e=>{console.error(e);fs.writeFileSync('/logs/verifier/reward.json',JSON.stringify({discovery:0,deliberate_gesture:0,feedback_and_loops:0})+'\n');}).finally(async()=>{if(browser)await browser.close();if(server)server.close();});

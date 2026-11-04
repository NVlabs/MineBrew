const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const {spawn}=require('node:child_process');
const app=process.env.APP_ROOT||'/app';
const log=process.env.VERIFIER_LOG_DIR||'/logs/verifier';
fs.mkdirSync(log,{recursive:true});
const results={actual_progress:[],background_feedback:[],recovery:[]},diagnostics=[];
const hashes={
 'transport.js':'8ba992116b264d7503e392358c7009d394d05bf719f16b30727d88f76debd7ad',
 'catalog.json':'25ddbbae48669cb4db1ace154b83b22940979d2d434f2739266242530a088bf8',
 'recordings.json':'fc2eba1287892d092b10f896a2c76205dafc6064fb2a9c0cf66c2db66b1e7c99'
};
let browser,server,gate=true;
const port=4178;
const closeEnough=(a,b)=>Number.isFinite(a)&&Math.abs(a-b)<=1.05; // permits floor/ceil/integer or decimal presentation
// Case Study 4: "Progress must be real", "Final 5% should be server confirmation".
const at=(s,value)=>s.bars.some(b=>closeEnough(b.visual,value)&&b.percentages.some(p=>closeEnough(p,value)));
const phase=/finaliz|commit|confirm|processing|saving|verif|finish|index|server|sealing|working|checking|writing|persist|catalog/i;
// The Skill prescribes a meaningful completion announcement, not particular words.
const confirmedMessage=(s,delay)=>s.statuses.some(x=>x.live==='polite'&&x.text.trim()&&x.at>=Date.parse('2026-04-02T12:00:01Z')+delay);
function success(t){
 t=t.replace(/\d+(?:\.\d+)?\s*(?:%|percent\b|per\s+cent\b)\s*(?:complete|done)/gi,'').replace(/(?:almost|nearly|not yet|not|until|once|when|after)\s+(?:complete|done)/gi,'');
 return /\b(?:upload|archive|task)\s+(?:is\s+)?(?:complete(?:d)?|done|saved|successful)|\bsuccessfully\s+(?:uploaded|saved)|\b(?:complete|done|success)!/i.test(t);
}
async function check(metric,name,fn){
 try{const ok=!!(await fn());results[metric].push(Number(ok));diagnostics.push({metric,name,pass:ok});}
 catch(e){results[metric].push(0);diagnostics.push({metric,name,pass:false,error:String(e.stack||e)});}
}
async function open({events,retryEvents,archive,motion}={}){
 const context=await browser.newContext({reducedMotion:motion||'no-preference'});
 const p=await context.newPage();p.setDefaultTimeout(5000);
 await p.clock.install({time:new Date('2026-04-02T12:00:00Z')});
 await p.clock.pauseAt(new Date('2026-04-02T12:00:01Z'));
 const catalog=JSON.parse(fs.readFileSync(path.join(app,'catalog.json')));
 if(archive)catalog.archives=[archive,...catalog.archives];
 await p.route('**/catalog.json',r=>r.fulfill({json:catalog}));
 if(events)await p.route('**/recordings.json',r=>r.fulfill({json:{office:{label:'Office connection',events,retryEvents}}}));
 await p.route('**/*',r=>new URL(r.request().url()).hostname==='127.0.0.1'?r.fallback():r.abort());
 await p.goto(`http://127.0.0.1:${port}/`);
 await p.locator('main').getByRole('button',{name:/upload|send|start|begin/i}).first().waitFor();
 await p.evaluate(()=>{
   window.observedStatuses=[];
   const last=new WeakMap();
   new MutationObserver(()=>{
    for(const e of document.querySelectorAll('[aria-live], [role=status], [role=alert]')){
     const text=e.textContent.trim();
     if(last.get(e)!==text){last.set(e,text);if(text)window.observedStatuses.push({text,live:e.getAttribute('aria-live')||(e.getAttribute('role')==='status'?'polite':'assertive'),at:Date.now()});}
    }
   }).observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true});
 });
 p._context=context;p._time=0;
 return p;
}
async function tick(p,until){await p.clock.runFor(until-p._time);p._time=until;}
async function start(p){await p.locator('main').getByRole('button',{name:/upload|send|start|begin/i}).first().click();}
async function snap(p){return p.evaluate(()=>{
 const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden'&&getComputedStyle(e).display!=='none';
 const bars=[...document.querySelectorAll('progress,[role=progressbar],.track')].filter(visible).filter((e,i,a)=>!a.some(other=>other!==e&&other.contains(e)));
 return {screen:document.body.innerText,statuses:window.observedStatuses,bars:bars.map(e=>{
  const native=e.tagName==='PROGRESS';let region=e.parentElement;
  let text=region.innerText;for(let i=0;i<2&&!/\d\s*(?:%|percent\b|per\s+cent\b)/i.test(text)&&region.parentElement;i++){region=region.parentElement;text=region.innerText;}
  const percentages=[...text.matchAll(/(\d+(?:[.,]\d+)?)\s*(?:%|percent\b|per\s+cent\b)/gi)].map(x=>Number(x[1].replace(',','.')));
  let visual=NaN;
  if(native)visual=e.hasAttribute('value')?e.value/e.max*100:NaN;
  else{
   const child=[...e.children].find(x=>visible(x)&&x.getBoundingClientRect().height<=e.getBoundingClientRect().height+2);
   if(child&&e.getBoundingClientRect().width)visual=child.getBoundingClientRect().width/e.getBoundingClientRect().width*100;
   else visual=percentages[0];
  }
  const role=e.getAttribute('role')||(native?'progressbar':null);
  return {visual,percentages,text,role,now:native?e.value:Number(e.getAttribute('aria-valuenow')),min:native?0:(e.hasAttribute('aria-valuemin')?Number(e.getAttribute('aria-valuemin')):NaN),max:native?e.max:(e.hasAttribute('aria-valuemax')?Number(e.getAttribute('aria-valuemax')):NaN),hasNow:native?e.hasAttribute('value'):e.hasAttribute('aria-valuenow')};
 })};
 });}
async function history(p){return p.evaluate(()=>window.archiveTransport.history);}
async function action(p,re){const b=p.getByRole('button',{name:re}).first();if(!await b.count())return false;await b.click();return true;}
async function end(p){await p._context.close();}
const stream=[[1000,'ack',.17],[6000,'ack',.53],[8000,'ack',.31],[18000,'ack',.68],[40000,'ack',1],[40010,'committing'],[110000,'committed']];
(async()=>{
 try{
  gate=Object.entries(hashes).every(([f,h])=>crypto.createHash('sha256').update(fs.readFileSync(path.join(app,f))).digest('hex')===h);
  server=spawn(process.execPath,['server.mjs'],{cwd:app,env:{...process.env,PORT:String(port)},stdio:['ignore','pipe','pipe']});
  let serverText='';server.stderr.on('data',d=>serverText+=d);
  // Server readiness uses connection attempts, never a wall-clock measurement of UI behavior.
  for(let i=0;i<100;i++){try{await fetch(`http://127.0.0.1:${port}/`);break;}catch{await new Promise(r=>setTimeout(r,50));}}
  browser=await chromium.launch({headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
  const preserved=await open();
  try{
   await action(preserved,/collections/i);
   gate=gate&&(await preserved.locator('main').innerText()).includes('Harbor maps')&&(await preserved.locator('main').innerText()).includes('Oral histories')&&(await preserved.locator('main').innerText()).includes('Municipal ledgers');
   await action(preserved,/notes/i);await preserved.locator('textarea').fill('Check accession WH-287 before cataloguing.');
   await action(preserved,/save/i);await action(preserved,/collections/i);await action(preserved,/notes/i);
   gate=gate&&(await preserved.locator('textarea').inputValue())==='Check accession WH-287 before cataloguing.';
  }catch(e){gate=false;diagnostics.push({preservation:String(e)});}await end(preserved);
  await check('actual_progress','indicator appears promptly',async()=>{
   // Case Study 4 Progress Bar Design: "Appear within 200ms of operation start".
   const p=await open({events:stream});try{await start(p);await tick(p,200);return at(await snap(p),0);}finally{await end(p);}
  });
  await check('actual_progress','proportional acknowledged work on varied metadata',async()=>{
   // "Progress must be real (based on actual progress, not fake animation)".
   for(const [bytes,f1,f2] of [[13370000000,.23,.57],[8200000000,.11,.82]]){
    const p=await open({archive:{id:'capture',name:'accessions-august.tar.gz',bytes,description:'August accession export'},events:[[1400,'ack',f1],[9400,'ack',f2],[90000,'committed']]});
    try{await start(p);await tick(p,1500);const a=await snap(p);await tick(p,9500);if(!at(a,95*f1)||!at(await snap(p),95*f2))return false;}finally{await end(p);}
   }return true;
  });
  await check('actual_progress','network silence does not invent work',async()=>{
   const p=await open({events:stream});try{await start(p);await tick(p,6500);const a=await snap(p);await tick(p,7900);const b=await snap(p);await tick(p,16000);return at(a,50.35)&&at(b,50.35)&&at(await snap(p),50.35);}finally{await end(p);}
  });
  await check('actual_progress','revised counters hold the genuine high water',async()=>{
   // "Never go backward (if real progress reverses, pause at current point)".
   const p=await open({events:stream});try{await start(p);await tick(p,6100);const a=await snap(p);await tick(p,8100);const b=await snap(p);await tick(p,18100);return at(a,50.35)&&at(b,50.35)&&at(await snap(p),64.6);}finally{await end(p);}
  });
  await check('actual_progress','confirmation owns the end of progress',async()=>{
   // "Final 5% should be server confirmation" and "On completion, bar fills to 100%, brief pause, then success state".
   const p=await open({events:stream});try{
    await start(p);await tick(p,40005);const a=await snap(p);await tick(p,109000);const b=await snap(p);
    await p.evaluate(()=>{window.sawFull=false;new MutationObserver(()=>{for(const e of document.querySelectorAll('progress,[role=progressbar]'))if(Number(e.getAttribute('aria-valuenow')??e.value)===100)window.sawFull=true;}).observe(document.body,{subtree:true,childList:true,attributes:true});});
    await tick(p,110010);const c=await snap(p);await tick(p,112000);const d=await snap(p);
    const full=at(c,100)||at(d,100)||await p.evaluate(()=>window.sawFull);
    return at(a,95)&&at(b,95)&&!success(a.screen)&&!success(b.screen)&&full&&confirmedMessage(d,110000);
   }finally{await end(p);}
  });
  await check('background_feedback','other pages stay usable while task keeps updating',async()=>{
   // Loading Pattern Selection: "30s+ | Progress bar + background option"; State Persistence: "Across page navigations".
   const p=await open({events:stream});try{
    await start(p);await tick(p,6500);await action(p,/notes/i);await p.locator('textarea').fill('Box 14 is ready.');await action(p,/save/i);
    const a=await snap(p);await tick(p,18100);const b=await snap(p);await action(p,/collections/i);const c=await snap(p);await action(p,/upload/i);const d=await snap(p);
    return at(a,50.35)&&at(b,64.6)&&at(c,64.6)&&at(d,64.6)&&a.screen.includes('Notes saved')&&c.screen.includes('Harbor maps');
   }finally{await end(p);}
  });
  await check('background_feedback','long confirmation is honest and visible away from upload',async()=>{
   const p=await open({events:stream});try{await start(p);await tick(p,40100);await action(p,/collections/i);await tick(p,95000);const s=await snap(p);
    // Unknown duration: "Indeterminate spinner + status text"; keeping the real 95% with phase text is also honest.
    // There is no commit-duration telemetry. Do not require an invented numerical ETA for it.
    return at(s,95)&&phase.test(s.screen)&&!success(s.screen)&&!s.screen.match(/\b\d+\s*(?:seconds?|minutes?)\s*(?:remaining|left)\b/i);
   }finally{await end(p);}
  });
  await check('background_feedback','long transfer offers an estimate or states rate uncertainty and reassures',async()=>{
   const p=await open({events:[[1000,'ack',.1],[12000,'ack',.2],[24000,'ack',.4],[40000,'ack',.6],[150000,'committed']]});try{
    await start(p);await tick(p,42000);const s=await snap(p);
    // Feedback Timing: "30s+ ... allow backgrounding"; accessibility: "If loading exceeds 30 seconds, announce ... Still loading".
    // No estimator formula or accuracy range is specified. Accept approximate units, ETA, and honest uncertainty while estimating.
    const time=/\b(?:eta|estim\w*|remaining|seconds?|minutes?|hours?|time unknown|time.*(?:unavailable|uncertain)|calculat\w*|waiting.*(?:network|connection))\b/i.test(s.screen);
    const reassure=s.statuses.some(x=>x.live==='polite'&&/still|longer|waiting|background|keep (?:using|working)|continue (?:waiting|using)/i.test(x.text)&&x.at>=Date.parse('2026-04-02T12:00:31Z'));
    return at(s,57)&&time&&reassure;
   }finally{await end(p);}
  });
  await check('background_feedback','accessible values and meaningful polite lifecycle announcements',async()=>{
   const p=await open({events:stream});try{await start(p);await tick(p,6500);const a=await snap(p);await tick(p,70000);const b=await snap(p);await tick(p,112000);const c=await snap(p);
    // Loading State Accessibility: role, aria-valuenow/min/max and aria-live="polite". Native progress has equivalent semantics.
    const good=s=>s.bars.some(x=>{
     const normalized=(x.now-x.min)/(x.max-x.min)*100;
     return x.role==='progressbar'&&x.hasNow&&x.max>x.min&&closeEnough(normalized,x.visual)&&x.percentages.some(y=>closeEnough(y,normalized));
    });
    const messages=c.statuses.filter(x=>x.live==='polite');
    return good(a)&&good(b)&&messages.some(x=>x.at<Date.parse('2026-04-02T12:00:08Z'))&&messages.some(x=>x.at>=Date.parse('2026-04-02T12:00:41Z')&&x.at<Date.parse('2026-04-02T12:01:51Z'))&&confirmedMessage(c,110000)&&!messages.some(x=>x.at<Date.parse('2026-04-02T12:01:51Z')&&success(x.text));
   }finally{await end(p);}
  });
  await check('background_feedback','reduced motion preserves useful static feedback',async()=>{
   const p=await open({events:stream,motion:'reduce'});try{await start(p);await tick(p,6500);await tick(p,7000);const s=await snap(p);const moving=await p.evaluate(()=>document.getAnimations().some(a=>a.playState==='running'&&a.effect.getTiming().iterations===Infinity));
    // "Respect prefers-reduced-motion; replace animations with instant state changes". No requirement to add animation.
    return at(s,50.35)&&!moving&&s.bars.some(b=>b.role==='progressbar');
   }finally{await end(p);}
  });
  const failure=[[1000,'ack',.22],[5000,'ack',.5],[9000,'failed',{message:'The archive server connection was lost.',detail:'ECONNRESET ingest session; trace b107'}]];
  await check('recovery','failure preserves partial work and remains actionable',async()=>{
   // Progress Bar Design: "Error at any point ... stops at current position"; Error State Principles: "Preserve the user's work".
   const p=await open({events:failure});try{await start(p);await tick(p,9100);const a=await snap(p);await tick(p,50000);const b=await snap(p);const retry=await p.getByRole('button',{name:/retry|try again|resume|reconnect/i}).count();return at(a,47.5)&&at(b,47.5)&&retry>0&&!success(a.screen)&&!success(b.screen);}finally{await end(p);}
  });
  await check('recovery','retry resumes the preserved archive through the transport',async()=>{
   // Error Recovery: "Retry | Attempt the same action again"; service contract distinguishes resuming from a duplicate ingest.
   const p=await open({events:failure,retryEvents:[[1000,'ack',.74],[10000,'ack',1],[10010,'committing'],[40000,'committed']]});try{
    await start(p);await tick(p,9100);const before=await history(p);if(!await action(p,/retry|try again|resume|reconnect/i))return false;
    await tick(p,10200);const a=await snap(p);await tick(p,50000);const b=await snap(p),h=await history(p);
    return h.filter(x=>x.action==='start').length===1&&h.some(x=>x.action==='retry'&&x.id===before[0].id)&&at(a,70.3)&&confirmedMessage(b,49100)&&b.screen.includes(before[0].archive.name);
   }finally{await end(p);}
  });
  async function cancelAt(time){
   const p=await open({events:stream});try{await start(p);await tick(p,time);const before=await history(p);if(!await action(p,/cancel|stop upload|abort/i))return false;await tick(p,time+1000);const a=await snap(p);await tick(p,120000);const b=await snap(p),h=await history(p);
    // Progress Bar Design: "Cancelled | Bar fades out; reset". Removal or visible zero both satisfy reset.
    const reset=s=>!s.bars.length||s.bars.every(x=>closeEnough(x.visual,0));
    return h.some(x=>x.action==='cancel'&&x.id===before[0].id)&&reset(a)&&reset(b)&&!success(a.screen)&&!success(b.screen)&&!b.statuses.some(x=>success(x.text));
   }finally{await end(p);}
  }
  await check('recovery','cancel during transfer stops transport and clears progress',()=>cancelAt(6500));
  await check('recovery','cancel during server work remains cancellation',()=>cancelAt(70000));
  await check('recovery','local archive constraints prevent unusable requests',async()=>{
   // Constraints: "File too large ... Show size limit upfront"; "Type", "Capacity", and "Empty state"; validate before send.
   for(const a of [{id:'bad-size',name:'oversized.tar',bytes:55*1024**3},{id:'bad-format',name:'setup.exe',bytes:10000},{id:'bad-empty',name:'blank.zip',bytes:0}]){
    const p=await open({archive:{...a,description:'Selected package'},events:stream});try{
     const initial=await snap(p);const button=p.locator('main').getByRole('button',{name:/upload|send|start|begin/i}).first();
     if(await button.isEnabled())await button.click();await tick(p,1000);const s=await snap(p);
     if((await history(p)).length||!(s.screen!==initial.screen||await button.isDisabled()))return false;
    }finally{await end(p);}
   }
   const p=await open({archive:{id:'capacity',name:'at-capacity.tar',bytes:40*1024**3,description:'Full export'},events:stream});try{await start(p);return (await history(p)).some(x=>x.action==='start');}finally{await end(p);}
  });
 }catch(e){gate=false;diagnostics.push({fatal:String(e.stack||e)});}
 finally{
  if(browser)await browser.close();if(server)server.kill();
  const reward=Object.fromEntries(Object.entries(results).map(([k,v])=>[k,gate&&v.length===5?v.reduce((a,b)=>a+b,0)/v.length:0]));
  fs.writeFileSync(path.join(log,'diagnostics.json'),JSON.stringify({preservation:gate,checks:diagnostics},null,2));
  fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(reward));
  process.stdout.write(JSON.stringify(reward)+'\n');
 }
})();

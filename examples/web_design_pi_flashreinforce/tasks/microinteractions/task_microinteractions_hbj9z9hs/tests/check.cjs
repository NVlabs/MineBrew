const fs=require('node:fs'), path=require('node:path'), {spawn}=require('node:child_process');
const {chromium}=require('playwright');
const root=process.env.APP_ROOT||'/work/asset-desk';
const output=process.env.VERIFIER_LOG_DIR||'/logs/verifier';
fs.mkdirSync(output,{recursive:true});
const rewards={queue_and_context:[],lifetime_and_actions:[],layout_and_accessibility:[]};
const detail=[];
const requireTrue=(x,m='expectation not met')=>{if(!x)throw Error(m);};
// The user's two protected files are restored before the app runs. Only observable
// asset behavior and the continued presence of the library workflow gate all metrics.
for(const name of ['library.js','transport.js'])fs.copyFileSync(path.join(__dirname,'protected',name),path.join(root,'src',name));
const server=spawn(process.execPath,[path.join(root,'server.cjs')],{cwd:root,env:{...process.env,PORT:'4187'},stdio:'ignore'});
let browser;
async function ready(){for(let i=0;i<200;i++){try{const r=await fetch('http://127.0.0.1:4187');if(r.ok)return;}catch{}await new Promise(r=>setTimeout(r,20));}throw Error('App server unavailable');}
async function page(width=1280,motion='no-preference'){
 const p=await browser.newPage({viewport:{width,height:900},reducedMotion:motion});
 p.setDefaultTimeout(15000);
 await p.clock.install({time:new Date('2026-05-10T12:00:00Z')});
 await p.goto('http://127.0.0.1:4187',{waitUntil:'domcontentloaded'});
 await p.waitForFunction(()=>!!window.assetApp);
 await p.mouse.move(0,0);
 await p.evaluate(()=>{
  window.probe={
   // Read rendered message surfaces; no class names, element tags or component
   // structure are prescribed. Ignore the independent application journal.
   cards(text){
    const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);const out=[];let n;
    while(n=walker.nextNode()){
     if(!n.textContent.includes(text))continue;
     let e=n.parentElement;if(e.closest('script,style,pre,#event-log'))continue;
     const rr=e.getBoundingClientRect();if(rr.width<2||rr.height<2||getComputedStyle(e).visibility==='hidden')continue;
     let surface=e;
     for(let a=e;a&&a!==document.body;a=a.parentElement){
      const c=getComputedStyle(a),r=a.getBoundingClientRect();
      if(r.width>40 && r.height>20 && (c.backgroundColor!=='rgba(0, 0, 0, 0)' && c.backgroundColor!=='transparent' || c.boxShadow!=='none')){surface=a;break;}
     }
     if(!out.includes(surface))out.push(surface);
    }return out;
   },
   card(text){return this.cards(text)[0];},
   surfaces(){
    const roots=[...document.querySelectorAll('#notifications,[role=status],[role=alert],[aria-live=polite],[aria-live=assertive]')];
    const all=[];
    for(const root of roots){const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let n;while(n=w.nextNode()){if(!n.textContent.trim()||n.parentElement.closest('button,a,pre'))continue;for(const c of this.cards(n.textContent.trim()))if(!all.includes(c))all.push(c);}}
    return all;
   },
   shown(text){return !!this.card(text);},
   dismiss(text){const c=this.card(text);if(!c)return false;const b=[...c.querySelectorAll('button,[role=button]')].find(b=>/dismiss|close|×|✕/i.test((b.getAttribute('aria-label')||'')+' '+b.textContent));if(b){b.click();return true;}return false;},
   action(text,label){const c=this.card(text);return c&&[...c.querySelectorAll('button,a,[role=button]')].find(b=>new RegExp(label,'i').test(b.textContent));},
   geometry(text){const c=this.card(text);if(!c)return null;const r=c.getBoundingClientRect(),s=getComputedStyle(c);return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom,pad:[s.paddingTop,s.paddingRight,s.paddingBottom,s.paddingLeft].map(parseFloat),radius:parseFloat(s.borderRadius),shadow:s.boxShadow};},
   animations(text){const c=this.card(text);return c?c.getAnimations({subtree:true}).map(a=>({timing:a.effect.getTiming(),frames:a.effect.getKeyframes()})):[];}
  };
 });
 return p;
}
async function emit(p,type,message,key=message,action=false){await p.evaluate(({type,message,key,action})=>assetApp.emit({type,message,key,...(action?{action:{label:'Retry',run:async()=>({accepted:true})}}:{})}),{type,message,key,action});}
async function tick(p,ms){await p.clock.runFor(ms);await p.evaluate(()=>{for(const a of document.getAnimations())try{a.finish();}catch{}});}
async function shown(p,s){return p.evaluate(s=>probe.shown(s),s);}
async function check(metric,name,fn){try{await fn();rewards[metric].push(1);detail.push({name,pass:true});}catch(e){rewards[metric].push(0);detail.push({name,pass:false,error:String(e)});}console.log(detail.at(-1));}
async function using(fn,width,motion){const p=await page(width,motion);try{await fn(p);}finally{await p.close();}}
async function main(){
 await ready();browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 let gate=true;
 try{await using(async p=>{
  for(const selector of ['#assets','#search','#selection-toolbar','#preview','#delete','#trash-view'])requireTrue(await p.locator(selector).isVisible(),`Missing workflow ${selector}`);
  await p.getByRole('checkbox',{name:'Select Dawn campaign.png',exact:true}).check();
  await p.locator('#delete').click();
  requireTrue(await p.evaluate(()=>assetApp.state().assets.find(a=>a.id==='dawn').trashed));
  await tick(p,10000);
  await p.locator('#trash-view').click();requireTrue(await p.locator('#assets').innerText().then(t=>t.includes('Dawn campaign.png')));
  await p.locator('#preview').click();requireTrue(await p.getByRole('dialog').isVisible());
  await p.locator('#close-preview').click();requireTrue(!await p.getByRole('dialog').isVisible());
 });}catch(e){gate=false;console.log('Preservation',String(e));}
 // Case Study 5 Rules: "limit to 3 visible; queue additional"; Edge Cases:
 // "10 toasts triggered at once | Queue: show 3 ... show queued".
 await check('queue_and_context','ten distinct events retained in bounded presentation',()=>using(async p=>{
  const labels=Array.from({length:10},(_,i)=>`Catalog partition ${String.fromCharCode(65+i)} synchronized`);
  await p.evaluate(labels=>labels.forEach((message,i)=>assetApp.emit({type:'info',key:'partition-'+i,message})),labels);
  const seen=new Set();let maximum=0;
  for(let t=0;t<100;t++){
   const visible=await p.evaluate(labels=>labels.filter(s=>probe.shown(s)),labels);
   maximum=Math.max(maximum,visible.length);for(const s of visible)seen.add(s);
   await tick(p,1000);
  }
  requireTrue(maximum>=1 && maximum<=3,`maximum ${maximum}`);requireTrue(seen.size===10,`delivered ${seen.size}/10`);
 }));
 // Case Study 5 Long loop: "same notification appears 3+ times in a session, batch".
 // Feedback Patterns Consolidate: "Instead of four separate toast messages ... show one".
 // Counted summary copy is an example, so only consolidation is required.
 await check('queue_and_context','recurring minor successes consolidate across the session',()=>using(async p=>{
  for(let i=0;i<3;i++)await emit(p,'success','Tag updated','tag');await tick(p,400);
  const first=await p.evaluate(()=>probe.surfaces().map(e=>e.innerText));
  requireTrue(first.length===1,JSON.stringify(first));
  await tick(p,12000);for(let i=0;i<3;i++)await emit(p,'success','Tag updated','tag');await tick(p,400);
  const next=await p.evaluate(()=>probe.surfaces().map(e=>e.innerText));
  requireTrue(next.length===1,JSON.stringify(next));
 }));
 // Rules: "Must not cover critical UI elements (primary actions, navigation)".
 await check('queue_and_context','primary controls remain uncovered on desktop and narrow screens',async()=>{
  for(const width of [1280,390])await using(async p=>{
   for(let i=0;i<3;i++)await emit(p,'warning','Cache advisory '+i);await tick(p,500);
   requireTrue(await p.evaluate(()=>{
    const controls=[...document.querySelectorAll('header button,#selection-toolbar button')].map(e=>e.getBoundingClientRect());
    return [0,1,2].every(i=>{const c=probe.card('Cache advisory '+i);if(!c)return false;const r=c.getBoundingClientRect();return r.x>=0&&r.y>=0&&r.right<=innerWidth&&r.bottom<=innerHeight&&controls.every(b=>r.right<=b.left||r.left>=b.right||r.bottom<=b.top||r.top>=b.bottom);});
   }));
  },width);
 });
 // Toast Layout: "Above all content, below modals and dialogs".
 await check('queue_and_context','preview stays above notifications without losing notices',()=>using(async p=>{
  await p.locator('#preview').click();await emit(p,'warning','Preview cache advisory');await tick(p,500);
  requireTrue(await p.evaluate(()=>{const c=probe.card('Preview cache advisory');if(!c)return false;const r=c.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('[role=dialog],dialog')!==null;}));
  await p.locator('#close-preview').click();requireTrue(await shown(p,'Preview cache advisory'));
 }));
 // Notification Rules: "Auto-dismiss after 5-8 seconds for informational".
 await check('lifetime_and_actions','information lifetime within supported range',()=>using(async p=>{
  await emit(p,'info','Catalog scan complete');await tick(p,4900);requireTrue(await shown(p,'Catalog scan complete'));
  await tick(p,3900);requireTrue(!await shown(p,'Catalog scan complete'));
 }));
 // Rules: "persist for errors until acknowledged"; Feedback: Error "Retry" and "Dismiss".
 await check('lifetime_and_actions','errors persist with recovery and acknowledgment',()=>using(async p=>{
  await emit(p,'error','Sync unavailable. Retry when connected.','sync',true);await tick(p,60000);
  requireTrue(await shown(p,'Sync unavailable. Retry when connected.'));
  requireTrue(await p.evaluate(()=>!!probe.action('Sync unavailable. Retry when connected.','Retry')));
  requireTrue(await p.evaluate(()=>probe.dismiss('Sync unavailable. Retry when connected.')));await tick(p,600);
  requireTrue(!await shown(p,'Sync unavailable. Retry when connected.'));
 }));
 // Accessibility Timeout: "for info toasts, pause timer on hover/focus".
 // Pause retains remaining time, rather than silently restarting or expiring.
 await check('lifetime_and_actions','reading with pointer or keyboard pauses and resumes',async()=>{
  for(const method of ['hover','focus'])await using(async p=>{
   await emit(p,'info','Local metadata refreshed','metadata',true);await tick(p,4000);
   if(method==='hover'){const r=await p.evaluate(()=>probe.geometry('Local metadata refreshed'));await p.mouse.move(r.x+r.w/2,r.y+r.h/2);}
   else await p.evaluate(()=>probe.action('Local metadata refreshed','Retry').focus());
   await tick(p,20000);requireTrue(await shown(p,'Local metadata refreshed'),method+' expired while reading');
   if(method==='hover')await p.mouse.move(0,0);else await p.locator('#search').focus();
   await tick(p,300);requireTrue(await shown(p,'Local metadata refreshed'),method+' discarded remaining time');
   await tick(p,8500);requireTrue(!await shown(p,'Local metadata refreshed'),method+' never resumed');
  });
 });
 // Feedback Undo: "8 seconds"; Rule 6: action "available for the entire display duration";
 // Edge Cases: "Accept undo if within the timeout window, even if fade-out started".
 await check('lifetime_and_actions','Undo accepts last-moment activation and focused action',async()=>{
  for(const focus of [false,true])await using(async p=>{
   await p.evaluate(()=>assetApp.trash(['dawn']));await tick(p,7900);
   requireTrue(await shown(p,'Dawn campaign.png moved to trash'));
   if(focus){await p.evaluate(()=>probe.action('Dawn campaign.png moved to trash','Undo').focus());await tick(p,50);}
   requireTrue(await p.evaluate(()=>{const b=probe.action('Dawn campaign.png moved to trash','Undo');if(!b||b.disabled)return false;b.click();return true;}));
   await tick(p,100);
   requireTrue(await p.evaluate(()=>!assetApp.state().assets.find(a=>a.id==='dawn').trashed));
  });
  await using(async p=>{
   await p.evaluate(()=>assetApp.trash(['draft']));await p.clock.runFor(8050);
   const offered=await p.evaluate(()=>{const b=probe.action('Draft layout.psd moved to trash','Undo');if(!b)return false;b.click();return true;});
   if(offered){await tick(p,100);requireTrue(await p.evaluate(()=>!assetApp.state().assets.find(a=>a.id==='draft').trashed),'visible fade-out action was inert');}
  });
  await using(async p=>{await p.evaluate(()=>assetApp.trash(['cover']));await tick(p,9000);requireTrue(!await shown(p,'Summer cover.jpg moved to trash'));});
 });
 // Edge Cases: "Network loss while showing Undo | Queue undo action locally; execute when connection returns".
 // Queued toasts get their own display window; waiting time must not consume it.
 await check('lifetime_and_actions','queued offline Undo is accepted and delivered on reconnect',()=>using(async p=>{
  for(let i=0;i<3;i++)await emit(p,'error','Blocking sync fault '+i,'fault'+i,true);
  await p.evaluate(()=>{assetApp.setOnline(false);assetApp.trash(['badge']);});await tick(p,30000);
  for(let i=0;i<3;i++)await p.evaluate(i=>probe.dismiss('Blocking sync fault '+i),i);
  await tick(p,500);requireTrue(await shown(p,'Launch badge.svg moved to trash'));
  await tick(p,7300);
  requireTrue(await p.evaluate(()=>{const b=probe.action('Launch badge.svg moved to trash','Undo');if(!b||b.disabled)return false;b.click();return true;}));
  await tick(p,100);
  requireTrue(await p.evaluate(()=>{const s=assetApp.state();return s.transport.pending.includes('badge')&&s.assets.find(a=>a.id==='badge').trashed;}));
  await p.evaluate(()=>assetApp.setOnline(true));await tick(p,100);
  requireTrue(await p.evaluate(()=>{const s=assetApp.state();return !s.assets.find(a=>a.id==='badge').trashed&&!s.transport.pending.length&&s.events.filter(e=>e.kind==='restore-delivered'&&e.id==='badge').length===1;}));
 }));
 // Toast Layout: "Min 288px, max 568px (desktop); full-width minus margins (mobile)";
 // "Min 48px, max 112px"; "16px horizontal, 12px vertical"; "8px" radius;
 // "16px from edge". Alternative placement above controls is explicitly permitted.
 await check('layout_and_accessibility','notification surface geometry and edge spacing',async()=>{
  for(const width of [1280,390])await using(async p=>{
   await emit(p,'info','Metadata indexed');await tick(p,500);
   const g=await p.evaluate(()=>probe.geometry('Metadata indexed'));requireTrue(g,'No notification surface');
   requireTrue(g.h>=47.5&&g.h<=112.5 && (width>600?g.w>=287.5&&g.w<=568.5:Math.abs(g.w-(width-32))<=1),JSON.stringify(g));
   requireTrue(g.pad.every((v,i)=>Math.abs(v-(i%2?16:12))<.6)&&Math.abs(g.radius-8)<.6&&g.shadow!=='none');
   requireTrue(width>600?Math.min(Math.abs(g.x-16),Math.abs(width-g.right-16))<=1:Math.abs(g.x-16)<=1);
  },width);
 });
 // Accessibility: status/polite for ordinary notices, alert/assertive for errors.
 // Feedback Overload: "Announce only meaningful state changes".
 await check('layout_and_accessibility','severity-specific live feedback without stack reannouncements',()=>using(async p=>{
  await emit(p,'info','Preview index ready');await tick(p,500);
  requireTrue(await p.evaluate(()=>[...document.querySelectorAll('[role=status],[aria-live=polite]')].some(e=>e.textContent.includes('Preview index ready'))));
  await p.evaluate(()=>{window.liveChanges=0;const targets=[...document.querySelectorAll('[role=status],[aria-live=polite]')].filter(e=>e.textContent.includes('Preview index ready'));for(const e of targets)new MutationObserver(()=>window.liveChanges++).observe(e,{childList:true,characterData:true,subtree:true});});
  await emit(p,'error','Remote write failed','remote',true);await tick(p,500);
  requireTrue(await p.evaluate(()=>[...document.querySelectorAll('[role=alert],[aria-live=assertive]')].some(e=>e.textContent.includes('Remote write failed'))));
  requireTrue(await p.evaluate(()=>window.liveChanges===0));
 }));
 // Accessibility: "Do not steal focus ... action button reachable via Tab";
 // "Esc key dismisses". Feedback Accessibility: "Focus indicators ... visible".
 await check('layout_and_accessibility','keyboard actions, focus preservation and visible focus',()=>using(async p=>{
  await p.locator('#search').focus();await p.evaluate(()=>assetApp.trash(['poster']));await tick(p,500);
  requireTrue(await p.evaluate(()=>document.activeElement.id==='search'),'arrival stole focus');
  let reached=false;
  for(let i=0;i<35;i++){await p.keyboard.press('Tab');if(await p.evaluate(()=>document.activeElement===probe.action('Event poster.png moved to trash','Undo'))){reached=true;break;}}
  requireTrue(reached,'Tab did not reach Undo');
  requireTrue(await p.evaluate(()=>{const e=document.activeElement,c=getComputedStyle(e);return c.outlineStyle!=='none'&&parseFloat(c.outlineWidth)>0 || c.boxShadow!=='none';}));
  await p.keyboard.press('Escape');await tick(p,600);requireTrue(!await shown(p,'Event poster.png moved to trash'));
 }));
 // Case Study 5 Enter "300ms ease-out", Exit "200ms ease-in".
 // Union with Feedback Patterns Visual Animations: slide "200-400ms" and fade
 // "150-300ms", with its stated easing alternatives. No exact implementation required.
 function motionMatches(animations,entry){
  return animations.some(a=>{
   const duration=Number(a.timing.duration),ease=a.timing.easing;
   const sliding=a.frames.some(f=>f.transform && f.transform!=='none' && !/^matrix\(1, 0, 0, 1, 0, 0\)$/.test(f.transform));
   const fade=a.frames.some(f=>f.opacity!==undefined);
   const durationOK=sliding?duration>=200&&duration<=400:fade&&duration>=150&&duration<=300;
   const allEase=[ease,...a.frames.map(f=>f.easing)];
   const decelerates=e=>{if(e==='ease-out')return true;const n=e?.match(/cubic-bezier\(([^)]+)\)/)?.[1].split(',').map(Number);return n?.length===4&&n[1]>=n[0]&&n[3]>=n[2]&&n.some((v,i)=>i%2&&v>n[i-1]);};
   const accelerates=e=>{if(e==='ease-in')return true;const n=e?.match(/cubic-bezier\(([^)]+)\)/)?.[1].split(',').map(Number);return n?.length===4&&n[1]<=n[0]&&n[3]<=n[2]&&n.some((v,i)=>i%2&&v<n[i-1]);};
   return durationOK && allEase.some(e=>entry?decelerates(e)||!sliding&&accelerates(e):accelerates(e)||fade&&decelerates(e));
  });
 }
 await check('layout_and_accessibility','purposeful entry and exit motion',()=>using(async p=>{
  await emit(p,'info','Workspace thumbnail ready');await p.clock.runFor(80);
  requireTrue(motionMatches(await p.evaluate(()=>probe.animations('Workspace thumbnail ready')),true),'entry');
  await tick(p,500);requireTrue(await p.evaluate(()=>probe.dismiss('Workspace thumbnail ready')));await p.clock.runFor(40);
  requireTrue(motionMatches(await p.evaluate(()=>probe.animations('Workspace thumbnail ready')),false),'exit');
 }));
 // Case Study 5 Reduced motion "Replace slide animation with fade (200ms)";
 // Feedback Accessibility also permits "instant state changes". Fade generic range
 // 150-300ms is accepted. Both alternatives must remove translation.
 await check('layout_and_accessibility','reduced motion eliminates translation',()=>using(async p=>{
  await emit(p,'info','Reduced-motion preview ready');
  const animations=await p.evaluate(()=>probe.animations('Reduced-motion preview ready'));
  requireTrue(await shown(p,'Reduced-motion preview ready'));
  for(const a of animations){
   const moving=a.frames.some(f=>f.transform && !['none','translateX(0px)','translateY(0px)','matrix(1, 0, 0, 1, 0, 0)'].includes(f.transform));
   requireTrue(!moving,'translation in reduced motion');
   const duration=Number(a.timing.duration);requireTrue(duration===0 || duration>=150&&duration<=300,'unsupported fade duration');
  }
 },1280,'reduce'));
 const scores=Object.fromEntries(Object.entries(rewards).map(([key,v])=>[key,gate&&v.length?v.reduce((a,b)=>a+b,0)/v.length:0]));
 fs.writeFileSync(path.join(output,'details.json'),JSON.stringify({preservation:gate,checks:detail},null,2));
 fs.writeFileSync(path.join(output,'reward.json'),JSON.stringify(scores)+'\n');console.log(scores);
}
main().catch(e=>{console.error(e);fs.writeFileSync(path.join(output,'reward.json'),JSON.stringify(Object.fromEntries(Object.keys(rewards).map(k=>[k,0])))+'\n');process.exitCode=1;}).finally(async()=>{await browser?.close();server.kill();});

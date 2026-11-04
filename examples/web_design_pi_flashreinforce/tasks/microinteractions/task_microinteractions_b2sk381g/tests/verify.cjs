const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {spawn}=require('node:child_process');
const crypto=require('node:crypto');
const app=process.argv[2]||'/app/reading-list', out=process.argv[3]||'/logs/verifier';
fs.mkdirSync(out,{recursive:true});
const {chromium}=createRequire(path.join(app,'package.json'))('playwright');
const inputs=JSON.parse(fs.readFileSync(path.join(__dirname,'inputs.json')));
const checks={layout:[],visual:[],accessible:[]};const details={};
const add=(group,name,value)=>{checks[group].push(Boolean(value));details[name]=Boolean(value);};
const near=(a,b,t=1.5)=>Math.abs(a-b)<=t; // Pixel rounding tolerance, not an interaction threshold.
const sameBox=(a,b)=>a&&b&&['x','y','w','h'].every(k=>near(a[k],b[k]));
const mean=(a,n)=>a.filter(Boolean).length/n;
let browser,server,gate=true;
// Observe actual animations and accessible status updates, without requiring implementation names.
function observe() {
 window.__observed={animations:[],statuses:[]};
 window.__pendingImages=new Set();
 const decode=HTMLImageElement.prototype.decode;
 HTMLImageElement.prototype.decode=function(){const p=decode.call(this);window.__pendingImages.add(p);p.then(()=>window.__pendingImages.delete(p),()=>window.__pendingImages.delete(p));return p;};
 const seen=new WeakSet();
 function capture(){
  for(const a of document.getAnimations()){
   if(seen.has(a)||!a.effect?.target?.closest('main'))continue;seen.add(a);
   const t=a.effect.getTiming();window.__observed.animations.push({duration:t.duration,iterations:t.iterations,frames:a.effect.getKeyframes().map(f=>({opacity:f.opacity,offset:f.computedOffset}))});
  }
  const statuses=[...document.querySelectorAll('[aria-live="polite"],[role="status"]')].filter(e=>e.getAttribute('aria-live')!=='off'&&!e.closest('[aria-hidden="true"],[hidden]')).map(e=>e.textContent.trim()).filter(Boolean);
  const text=statuses.join(' | '),log=window.__observed.statuses;if(text&&text!==log.at(-1))log.push(text);
 }
 const original=Element.prototype.animate;
 Element.prototype.animate=function(...args){const a=original.apply(this,args);capture();return a;};
 new MutationObserver(capture).observe(document,{subtree:true,childList:true,characterData:true,attributes:true});
 document.addEventListener('animationstart',capture,true);document.addEventListener('transitionrun',capture,true);
 window.__capture=capture;
}
function snapshot(fixtures){
 const near=(a,b,t=1.5)=>Math.abs(a-b)<=t;
 const box=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height};};
 const visible=e=>{const s=getComputedStyle(e),r=box(e);return s.display!=='none'&&s.visibility!=='hidden'&&r.w>0&&r.h>0;};
 let cards=[...document.querySelectorAll('article,[role="article"],.article-card')];cards=cards.filter((c,i)=>visible(c)&&!cards.some((p,j)=>i!==j&&p.contains(c)));
 const data=cards.map(card=>{
  const all=[card,...card.querySelectorAll('*')].filter(visible);
  const shapes=[];
  for(const e of all){
   for(const pseudo of [null,'::before','::after']){
    const s=getComputedStyle(e,pseudo);if(pseudo&&['none','normal',''].includes(s.content))continue;
    const color=['rect','circle','ellipse'].includes(e.localName)?s.fill:s.backgroundColor;
    if(!color||['rgba(0, 0, 0, 0)','transparent','none','rgb(255, 255, 255)'].includes(color))continue;
    const gray=['rgb(229, 231, 235)','#e5e7eb'].includes(color.toLowerCase());
    let r=box(e);if(pseudo){const w=parseFloat(s.width),h=parseFloat(s.height);if(w>0&&h>0)r={...r,w,h};}
    const animations=[];for(let p=e;p&&p!==card.parentElement;p=p.parentElement)for(const a of p.getAnimations())animations.push({duration:a.effect.getTiming().duration,iterations:a.effect.getTiming().iterations,frames:a.effect.getKeyframes().map(f=>({opacity:f.opacity}))});
    // SVG carries roundness in geometry attributes rather than CSS border-radius.
    let radius=s.borderTopLeftRadius;
    if(!pseudo&&e.localName==='circle')radius=(r.w/2)+'px';
    if(!pseudo&&e.localName==='rect'&&e.rx?.baseVal?.value>0)radius=e.rx.baseVal.value+'px';
    shapes.push({...r,radius,gray,animations});
   }
  }
  const heading=card.querySelector('h2,h3,[role="heading"]');
  const record=fixtures.find(a=>card.textContent.includes(a.title));
  const lines=record?record.lines.map(line=>all.find(e=>e.textContent.trim()===line&&!Array.from(e.children).some(c=>c.textContent.trim()===line))).filter(Boolean):[...card.querySelectorAll('p')];
  const imgs=[...card.querySelectorAll('img')].filter(visible);
  const cover=imgs.find(e=>box(e).w>100),avatar=imgs.find(e=>near(box(e).w,32));
  return {design:{headingSize:heading&&getComputedStyle(heading).fontSize,lineSize:lines[0]&&getComputedStyle(lines[0]).fontSize},box:box(card),text:card.innerText,shapes,heading:heading&&box(heading),lines:lines.map(box),cover:cover&&{...box(cover),done:cover.complete&&cover.naturalWidth>0,src:cover.getAttribute('src')},avatar:avatar&&box(avatar)};
 });
 window.__capture();
 return {cards:data,text:document.querySelector('main')?.innerText||'',observed:structuredClone(window.__observed),focus:document.activeElement?.textContent?.trim()};
}
async function snap(page){return page.evaluate(snapshot,[...inputs.saved,...inputs.discover]);}
async function settleImages(page){await page.evaluate(async()=>{for(let i=0;i<3;i++){await Promise.all([...window.__pendingImages].map(p=>p.catch(()=>{})));await Promise.all([...document.images].map(i=>i.decode().catch(()=>{})));}});}
async function advance(page,ms){for(let left=ms;left>0;left-=250){await page.clock.runFor(Math.min(left,250));await settleImages(page);}}
async function openPage(motion,variant){
 const page=await browser.newPage({viewport:{width:1160,height:900},reducedMotion:motion});
 await page.clock.install({time:new Date('2026-01-01T00:00:00Z')});
 await page.clock.pauseAt(new Date('2026-01-01T00:01:00Z'));
 await page.addInitScript(observe);
 if(variant)await page.route('**/src/fixtures.js',route=>{const original=fs.readFileSync(path.join(app,'src/fixtures.js'),'utf8');return route.fulfill({contentType:'text/javascript',body:original+'\nconst variation='+JSON.stringify(variant)+';for(const [id,a] of Object.entries(articles))Object.assign(a,variation[id]);'});});
 await page.goto('http://127.0.0.1:4186',{waitUntil:'load',timeout:20000});return page;
}
async function click(page,label){
 // DOM activation is synchronous; virtual time, rather than the machine's speed, measures feedback.
 await page.getByRole('button',{name:label,exact:true}).evaluate(e=>{e.focus();e.click();});
}
function hasAll(s,items){return items.every(a=>[a.title,...a.lines,a.author].every(t=>s.cards.some(c=>c.text.includes(t))));}
function pulse(a){const op=a.frames.map(f=>Number(f.opacity)).filter(Number.isFinite);return near(Number(a.duration),1500,1)&&a.iterations===Infinity&&near(Math.min(...op),.3,.01)&&near(Math.max(...op),.6,.01);}
(async()=>{
 try{
  for(const [file,hash] of Object.entries(inputs.protected))if(crypto.createHash('sha256').update(fs.readFileSync(path.join(app,file))).digest('hex')!==hash)gate=false;
  server=spawn(process.execPath,['server.mjs'],{cwd:app,env:{...process.env,PORT:'4186'},stdio:['ignore','pipe','pipe']});
  let serverLog='';server.stdout.on('data',d=>serverLog+=d);server.stderr.on('data',d=>serverLog+=d);
  let ready=false;for(let n=0;n<200;n++){try{if((await fetch('http://127.0.0.1:4186')).ok){ready=true;break;}}catch{}await new Promise(r=>setTimeout(r,25));}
  if(!ready)throw new Error('App did not start: '+serverLog);
  browser=await chromium.launch({headless:true});
  const page=await openPage('no-preference');await settleImages(page);
  const initial=await snap(page); // Cache is synchronous: no simulated timer is allowed before this sample.
  await page.clock.runFor(1000);await settleImages(page);const saved=await snap(page);
  await page.evaluate(()=>window.__observed.statuses=[]);await click(page,'Discover');await page.clock.runFor(100);const cold=await snap(page);
  await advance(page,1400);const text=await snap(page);
  const textAnimations=text.observed.animations;
  // Case Study 4: "Show skeleton immediately on navigation (within 100ms)" and "match the final layout precisely".
  await advance(page,7000);const final=await snap(page);
  // Complete finite visual transitions without depending on wall-clock animation sampling.
  await page.evaluate(()=>document.getAnimations().forEach(a=>{if(a.effect.getTiming().iterations!==Infinity)try{a.finish();}catch{}}));
  const end=await snap(page);
  const coldCards=cold.cards.length===3&&cold.cards.every(c=>c.shapes.length>=4);
  add('layout','immediate_layout',coldCards&&cold.cards.every((c,i)=>sameBox(c.box,end.cards[i]?.box)));
  // Case Study 4 visual spec: "Circle, matching avatar size"; image "matching aspect ratio".
  const geometry=coldCards&&cold.cards.every((c,i)=>{
   const f=end.cards[i];return f?.cover&&f?.avatar&&c.shapes.some(s=>sameBox(s,f.cover))&&c.shapes.some(s=>sameBox(s,f.avatar)&&parseFloat(s.radius)>=16);
  });
  add('layout','reserved_media',geometry);
  // "Load content progressively: text first, then images" while the waiting/final layout remains related.
  add('layout','progressive_text',hasAll(text,inputs.discover)&&text.cards.every(c=>!c.cover?.done&&c.shapes.some(s=>s.w>100&&near(s.w/s.h,16/9,.02))));
  add('layout','stable_reveal',coldCards&&text.cards.length===3&&text.cards.every((c,i)=>sameBox(c.box,end.cards[i]?.box)&&sameBox(c.heading,end.cards[i]?.heading)&&sameBox(cold.cards[i].box,c.box)));
  // Case Study 4: heading "40-50% width", text "60-80% width". Relevant width is the final text block.
  add('visual','placeholder_widths',coldCards&&cold.cards.every((c,i)=>{
   const f=end.cards[i];if(!f?.heading)return false;
   const heading=c.shapes.find(s=>near(s.y,f.heading.y)&&near(s.h,f.heading.h));
   const lines=f.lines.slice(0,2).map(l=>c.shapes.find(s=>near(s.y,l.y)&&near(s.h,l.h)));
   return heading&&heading.w/f.heading.w>=.4-.005&&heading.w/f.heading.w<=.5+.005&&lines.length===2&&lines.every((s,j)=>s&&s.w/f.lines[j].w>=.6-.005&&s.w/f.lines[j].w<=.8+.005);
  }));
  // Visual Specification: 'Gray-200 (#E5E7EB)'; rounded rectangles for heading/text/image.
  // Identify rendered color independently of class naming or CSS syntax.
  add('visual','gray_shapes',coldCards&&cold.cards.every(c=>c.shapes.length>=5&&c.shapes.every(s=>s.gray&&parseFloat(s.radius)>0)));
  // "opacity 0.3 to 0.6, 1.5s loop". Keyframes are inspected, never a real-time screenshot sample.
  add('visual','subtle_pulse',coldCards&&cold.cards.every(c=>c.shapes.every(s=>s.animations.some(pulse))));
  // Case Study 4: "Crossfade ... (200ms)"; feedback-patterns Animations: "Skeleton to content | 200-400ms".
  // Accept the union, and any method (CSS transition, CSS animation, Web Animations).
  const fades=textAnimations.filter(a=>a.iterations!==Infinity&&Number(a.duration)>=199&&Number(a.duration)<=401&&a.frames.length>=2);
  const direction=a=>Number(a.frames.at(-1).opacity)-Number(a.frames[0].opacity);
  add('visual','crossfade',fades.some(a=>direction(a)>.1)&&fades.some(a=>direction(a)<-.1));
  // "Never show skeleton for content already in cache"; <300ms pattern is no indicator.
  await click(page,'Saved');const warmSaved=await snap(page);await advance(page,10000);const savedEnd=await snap(page);
  await click(page,'Discover');const warmDiscover=await snap(page);
  const instant=s=>s.cards.length===3&&s.cards.every(c=>!c.shapes.length);
  add('accessible','cache_immediate',hasAll(initial,inputs.saved)&&instant(initial)&&hasAll(warmSaved,inputs.saved)&&instant(warmSaved)&&hasAll(warmDiscover,inputs.discover)&&instant(warmDiscover));
  const reduced=await openPage('reduce');await advance(reduced,1000);await reduced.evaluate(()=>window.__observed.statuses=[]);await click(reduced,'Discover');await reduced.clock.runFor(100);const still=await snap(reduced);
  // Loading State Accessibility: "Replace pulse animation with static gray".
  add('accessible','static_reduced_motion',still.cards.length===3&&still.cards.every(c=>c.shapes.length>=4&&c.shapes.every(s=>!s.animations.some(a=>a.iterations===Infinity||Number(a.duration)>0))));
  await advance(reduced,1400);const reducedText=await snap(reduced);
  await advance(reduced,7000);const reducedFinal=await snap(reduced);
  // "aria-live=polite region announces [loading and completion]" and "Announce only meaningful state changes".
  // No literal wording required: a concise nonempty status in each state, changing on completion.
  const statusOK=(a,b,c)=>{
   const before=a.observed.statuses,last=c.observed.statuses;
   return before.length>0&&last.some(t=>!before.includes(t))&&last.every(t=>!inputs.discover.every(article=>t.includes(article.title)))&&a.focus==='Discover'&&b.focus==='Discover'&&c.focus==='Discover';
  };
  add('accessible','polite_lifecycle',statusOK(cold,text,end)&&statusOK(still,reducedText,reducedFinal));
  // One preservation gate: original inputs plus the user's content and operable navigation.
  gate=gate&&hasAll(savedEnd,inputs.saved)&&hasAll(end,inputs.discover)&&hasAll(reducedFinal,inputs.discover)&&end.cards.length===3&&end.cards.every((c,i)=>c.cover?.done&&inputs.discover.some(a=>c.text.includes(a.title)&&c.cover.src.endsWith(a.cover)));
  const variants=Object.fromEntries([...inputs.saved,...inputs.discover].map(a=>[a.id,{title:'Notes from '+a.id,lines:['A new view from the reading desk.','Another page for the afternoon.'],author:'Sam Harper'}]));
  const alternate=await openPage('no-preference',variants);await advance(alternate,10000);const alternateSaved=await snap(alternate);await click(alternate,'Discover');await advance(alternate,9000);const alternateEnd=await snap(alternate);
  const changed=list=>list.map(a=>({...a,...variants[a.id]}));gate=gate&&hasAll(alternateSaved,changed(inputs.saved))&&hasAll(alternateEnd,changed(inputs.discover));
  // The request keeps the existing card design. These dimensions derive from the original CSS, not the Skill.
  const cardWidth=(1120-48-48)/3,coverWidth=cardWidth-34,cardHeight=34+coverWidth*9/16+16+28+12+44+20+32;
  gate=gate&&end.cards.every(c=>near(c.box.w,cardWidth)&&near(c.box.h,cardHeight)&&near(c.cover.w,coverWidth)&&near(c.cover.w/c.cover.h,16/9,.01)&&c.avatar&&near(c.avatar.w,32)&&near(c.avatar.h,32)&&c.design.headingSize==='20px'&&c.design.lineSize==='14px');
  details.observations={initial,cold,text,end,still,reducedText,reducedFinal};
 }catch(e){details.error=e.stack;}
 finally{
  if(browser)await browser.close();if(server)server.kill();
  const reward={layout_and_progressive:gate?mean(checks.layout,4):0,skeleton_visual:gate?mean(checks.visual,4):0,cache_and_accessibility:gate?mean(checks.accessible,3):0};
  details.preservation=gate;details.checks=checks;fs.writeFileSync(path.join(out,'diagnostics.json'),JSON.stringify(details,null,2));fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(reward));console.log(JSON.stringify(reward));
 }
})();

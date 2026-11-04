const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const net = require('node:net');
const app = path.resolve(process.argv[2] || '/work/story-gallery');
const logs = path.resolve(process.argv[3] || '/logs/verifier');
const stories = JSON.parse(fs.readFileSync(path.join(__dirname, 'stories.json')));
const reward = {adaptive_typography:0, readable_content:0, heading_hierarchy:0};
const evidence = {};
const mean = xs => xs.filter(Boolean).length / xs.length;
const all = xs => xs.length > 0 && xs.every(Boolean);

(async () => {
 let context, server;
 try {
  // Use the user's server and rendered application, not CSS source matching.
  const socket=net.createServer(); await new Promise(r=>socket.listen(0,'127.0.0.1',r));
  const port=socket.address().port; await new Promise(r=>socket.close(r));
  server=spawn(process.execPath, ['server.cjs'], {cwd:app,env:{...process.env,PORT:String(port)},stdio:'ignore'});
  const extension=path.join(__dirname,'zoom-extension');
  context=await chromium.launchPersistentContext('', {
   headless:true, channel:'chromium', viewport:{width:1440,height:900},
   args:[`--disable-extensions-except=${extension}`,`--load-extension=${extension}`]
  });
  context.setDefaultTimeout(15000);
  const worker=context.serviceWorkers()[0] || await context.waitForEvent('serviceworker');
  const page=await context.newPage();
  const url=`http://127.0.0.1:${port}`;
  // Navigation retry is readiness polling, never a timing-based grade.
  for(let attempt=0;;attempt++) {
   try {await page.goto(url,{waitUntil:'networkidle'}); break;}
   catch(e) {if(attempt>=20) throw e; await new Promise(r=>setTimeout(r,100));}
  }
  await page.evaluate(()=>window.gallery.ready);
  async function settle() {
   await page.evaluate(async()=>{
    await document.fonts.ready;
    await Promise.all([...document.images].map(i=>i.decode().catch(()=>{})));
    await Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})));
    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(r))));
   });
  }
  async function width(slot,w) {await page.evaluate(([s,n])=>gallery.setWidth(s,n),[slot,w]); await settle();}
  async function zoom(factor) {
   await worker.evaluate(async({url,factor})=>{
    const tabs=await chrome.tabs.query({}); const tab=tabs.find(t=>t.url?.startsWith(url));
    await chrome.tabs.setZoom(tab.id,factor);
   },{url,factor});
   await page.waitForFunction(n=>Math.abs(devicePixelRatio-n)<.01,factor);
   await settle();
  }
  async function snapshot() {
   return page.evaluate(stories=>{
    const norm=s=>s.replace(/\s+/g,' ').trim();
    const find=(root,text)=>[...root.querySelectorAll('*')].find(e=>norm(e.textContent)===norm(text) && ![...e.children].some(c=>norm(c.textContent)===norm(text)));
    const css=e=>getComputedStyle(e);
    const heading=e=>e?.closest('h1,h2,h3,h4,h5,h6,[role="heading"]');
    const level=e=>e ? +(e.getAttribute('aria-level') || e.tagName.slice(1)) : 0;
    const type=e=>{
     const h=heading(e), s=css(h||e);
     return {size:parseFloat(s.fontSize),weight:s.fontWeight,color:s.color,level:level(h)};
    };
    function visibleText(el) {
     if(!el || !el.getClientRects().length) return false;
     const range=document.createRange(); range.selectNodeContents(el);
     const rects=[...range.getClientRects()].filter(r=>r.width>0 && r.height>0);
     if(!rects.length) return false;
     for(let a=el;a;a=a.parentElement) {
      const s=css(a), box=a.getBoundingClientRect();
      if(s.visibility!=='visible' || s.display==='none' || +s.opacity===0) return false;
      // "Fix overflow and truncation at 200%" (SKILL.md Quick Diagnostic).
      if(/hidden|clip|auto|scroll/.test(s.overflowY) && rects.some(r=>r.bottom>box.bottom+2 || r.top<box.top-2)) return false;
      if(/hidden|clip|auto|scroll/.test(s.overflowX) && rects.some(r=>r.right>box.right+2 || r.left<box.left-2)) return false;
     }
     return rects.every(r=>r.left>=-2 && r.right<=innerWidth+2);
    }
    const result={slots:{},preserved:true,noOverflow:document.documentElement.scrollWidth<=innerWidth+2,viewport:innerWidth,dpr:devicePixelRatio};
    for(const name of ['main','rail','split']) {
     const slot=document.querySelector(`[data-slot="${name}"]`);
     if(!slot) {result.preserved=false;continue;}
     const records=[];
     for(const story of stories) {
      const fields=Object.fromEntries(['title','subheading','standfirst','description','section'].map(k=>[k,find(slot,story[k])]));
      if(Object.values(fields).some(e=>!e)) {result.preserved=false;continue;}
      let root=fields.title;
      while(root && !Object.values(fields).every(e=>root.contains(e))) root=root.parentElement;
      while(root && root!==slot && !root.querySelector('img')) root=root.parentElement;
      const image=root?.querySelector('img');
      if(!image || !image.complete || !image.naturalWidth || !image.src.endsWith(story.image) || image.getBoundingClientRect().width<1) result.preserved=false;
      records.push({title:type(fields.title), sub:type(fields.subheading), body:['standfirst','description'].map(k=>{
       const e=fields[k],s=css(e);return {size:parseFloat(s.fontSize),leading:parseFloat(s.lineHeight)/parseFloat(s.fontSize)};
      }),full:Object.values(fields).every(visibleText)});
     }
     result.slots[name]={width:slot.getBoundingClientRect().width,records};
    }
    return result;
   },stories);
  }
  await settle();
  const initial=await snapshot();
  await width('main',903); await width('rail',277); await width('split',523);
  const side=await snapshot();
  // Preserve content, imagery and independent resizing as requested. No file hashes,
  // class names, template layout or CSS implementation are prescribed.
  let preserved=initial.preserved && side.preserved;
  preserved &&= side.slots.main?.width>initial.slots.main?.width+1 && Math.abs(side.slots.rail?.width-277)<2;
  const pair=side.slots.main?.records || [];
  // Container Queries: "type respond to component size, not viewport";
  // use case: "Same card component ... sidebar vs. main content area."
  const distinct=all(pair.map((x,i)=>x.title.size>side.slots.rail.records[i].title.size+.1));
  const sweep=[];
  for(const w of [277,310,343,376,409,442,475,508,541,574,607,640,673,706,739,772,805,838,871,904,937]) {
   await width('main',w); sweep.push(await snapshot());
  }
  // Fluid Typography: "scales smoothly between minimum and maximum values."
  // Tolerances describe sampling/rounding only, not a required font scale.
  const smooth=all(stories.map((_,i)=>{
   const sizes=sweep.map(s=>s.slots.main.records[i].title.size), span=sizes.at(-1)-sizes[0];
   const deltas=sizes.slice(1).map((v,j)=>v-sizes[j]);
   return span>.1 && new Set(sizes.map(v=>v.toFixed(2))).size>=3 && deltas.every(d=>d>=-.05 && d<=span/2+.05);
  }));
  const extremes=[];
  for(const w of [2048,8192,32768]) {
   await page.setViewportSize({width:w+512,height:900}); await width('main',w); extremes.push(await snapshot());
  }
  // clamp(): "Floor - never smaller" / "Ceiling - never larger".
  // At extreme contexts bounded type must stop accelerating. This accepts plateaus,
  // gradual saturation and both CSS and measured-width implementations. An uncapped
  // vw/cqi formula keeps accelerating over these widening intervals.
  const bounded=all(stories.map((_,i)=>{
   const v=extremes.map(s=>s.slots.main.records[i].title.size);
   return v.every(n=>Number.isFinite(n)&&n>0) && v[2]-v[1]<=Math.max(0,v[1]-v[0])+.1;
  }));
  reward.adaptive_typography=mean([distinct,smooth,bounded]);

  const states=[];
  await page.setViewportSize({width:1440,height:900}); await width('main',903);
  states.push(await snapshot());
  await page.setViewportSize({width:320,height:900}); await settle(); states.push(await snapshot());
  // Actual browser zoom via Chrome tabs API, not CSS zoom or device scale alone.
  await page.setViewportSize({width:640,height:900}); await zoom(2); states.push(await snapshot());
  await page.setViewportSize({width:1280,height:900}); await settle(); states.push(await snapshot());
  await zoom(1);
  preserved &&= states.every(s=>s.preserved);
  const records=states.flatMap(s=>Object.values(s.slots).flatMap(x=>x.records));
  // Responsive Checklist: "Body text at least 16px equivalent everywhere".
  const bodyFloor=all(records.flatMap(r=>r.body.map(b=>b.size>=16-.01)));
  // SKILL.md Quick Diagnostic: "Is line height 1.4+ for body?"
  const leading=all(records.flatMap(r=>r.body.map(b=>b.leading>=1.4-.005)));
  // Responsive Checklist: "Text readable at 320px viewport width", "No horizontal
  // scroll on mobile", "Tested with browser zoom at 200%"; diagnostic forbids truncation.
  const full=states.every(s=>s.noOverflow) && all(records.map(r=>r.full));
  reward.readable_content=mean([bodyFloor,leading,full]);

  const headings=[...records,...sweep.flatMap(s=>s.slots.main.records)];
  // Building Type Hierarchies: "modular ratio (1.2-1.5) between heading levels".
  const scale=all(headings.map(r=>r.title.size/r.sub.size>=1.2-.005 && r.title.size/r.sub.size<=1.5+.005));
  // "vary one or two between adjacent levels, never all three" and "Don't skip levels".
  const controlled=all(headings.map(r=>{
   const changed=Number(Math.abs(r.title.size-r.sub.size)>.05)+Number(r.title.weight!==r.sub.weight)+Number(r.title.color!==r.sub.color);
   return changed>=1 && changed<=2 && r.title.level>0 && r.sub.level===r.title.level+1;
  }));
  reward.heading_hierarchy=mean([scale,controlled]);
  evidence.checks={preserved,distinct,smooth,bounded,bodyFloor,leading,full,scale,controlled};
  evidence.side=side; evidence.states=states;
  evidence.sweep=sweep.map(s=>({width:s.slots.main.width,title:s.slots.main.records[0].title.size}));
  evidence.extremes=extremes.map(s=>({width:s.slots.main.width,title:s.slots.main.records[0].title.size}));
  if(!preserved) for(const k of Object.keys(reward)) reward[k]=0;
 } catch(e) {evidence.error=e.stack; console.error(e);}
 finally {
  if(context) await context.close().catch(()=>{});
  if(server) server.kill();
  fs.mkdirSync(logs,{recursive:true});
  fs.writeFileSync(path.join(logs,'measurements.json'),JSON.stringify(evidence,null,2));
  fs.writeFileSync(path.join(logs,'reward.json'),JSON.stringify(reward)+'\n');
  console.log(reward,evidence.checks||evidence.error);
 }
})();

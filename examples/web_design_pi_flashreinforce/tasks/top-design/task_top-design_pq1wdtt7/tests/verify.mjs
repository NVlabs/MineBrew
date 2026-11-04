import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import {createRequire} from 'node:module';
const root=process.env.SITE_ROOT, out=process.env.VERIFY_OUTPUT;
const require=createRequire(path.join(root,'package.json'));
const {chromium}=require('playwright');
const expected=JSON.parse(fs.readFileSync(new URL('./content.json',import.meta.url)));
const result={type_architecture:0,readable_responsive:0,composition:0};
const diagnostics={};
const mime={'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml','.webp':'image/webp','.ttf':'font/ttf','.woff2':'font/woff2','.json':'application/json'};
const server=http.createServer((req,res)=>{
 let pathname=decodeURIComponent(new URL(req.url,'http://local').pathname);
 let file=path.resolve(root,'dist','.'+pathname);
 if(!file.startsWith(path.resolve(root,'dist')+path.sep)) file=path.join(root,'dist/index.html');
 if(!fs.existsSync(file)||fs.statSync(file).isDirectory()) file=path.join(root,'dist/index.html');
 res.setHeader('Content-Type',mime[path.extname(file)]||'application/octet-stream');
 fs.createReadStream(file).pipe(res);
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
try {
 const page=await browser.newPage();
 const url=`http://127.0.0.1:${server.address().port}`;
 const samples=[];
 // Spacious desktop is the display-scale context. Narrow layouts must adapt, not retain 10:1.
 for(const [width,height] of [[1440,1080],[320,740],[390,844],[768,1024],[1024,900]]) {
  await page.setViewportSize({width,height});
  await page.goto(url,{waitUntil:'networkidle',timeout:30000});
  await page.evaluate(async()=>{
   // Force layout before observing the font set, then settle all authored local faces.
   document.body.getBoundingClientRect();
   await Promise.all([...document.fonts].map(f=>f.load().catch(()=>{})));
   await document.fonts.ready;
   await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
   await Promise.all([...document.images].map(i=>i.decode().catch(()=>{})));
   // Finish finite entrance animations before measuring; looping decoration need not finish.
   const finite=document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity);
   await Promise.all(finite.map(a=>a.finished.catch(()=>{})));
  });
  const data=await page.evaluate((expected)=>{
   const canon=s=>s.toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
   const byText=(s,selector='*')=>[...document.querySelectorAll(selector)].filter(e=>canon(e.textContent)===canon(s)).sort((a,b)=>a.querySelectorAll('*').length-b.querySelectorAll('*').length)[0];
   const h=byText(expected.title,'h1,[role="heading"][aria-level="1"]');
   const intro=byText(expected.intro);
   const cta=[...document.querySelectorAll('a')].find(a=>canon(a.textContent).includes(canon('Explore the collection')) && !a.closest('header,nav'));
   const nav=document.querySelector('nav');
   const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,cx:r.x+r.width/2,cy:r.y+r.height/2}};
   const painted=e=>{
    if(!e||!e.getClientRects().length)return false;
    for(let a=e;a;a=a.parentElement){const s=getComputedStyle(a);if(s.visibility==='hidden'||s.display==='none'||+s.opacity<.05)return false;}
    return true;
   };
   const textRuns=e=>{
    const runs=[];const w=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);let n;
    while(n=w.nextNode())if(n.textContent.trim()) {
     const s=getComputedStyle(n.parentElement),r=document.createRange();r.selectNodeContents(n);
     runs.push({size:parseFloat(s.fontSize),tracking:parseFloat(s.letterSpacing)||0,font:s.fontFamily,weight:s.fontWeight,rects:[...r.getClientRects()].map(r=>({x:r.x,y:r.y,w:r.width,h:r.height})),node:n});
    }
    return runs;
   };
   // Read every glyph: a hidden overflow wrapper must not make clipped text look responsive.
   const readable=e=>{
    if(!painted(e))return false;
    for(const run of textRuns(e))for(let k=0;k<run.node.textContent.length;k++) {
     if(!run.node.textContent[k].trim())continue;
     const range=document.createRange();range.setStart(run.node,k);range.setEnd(run.node,k+1);
     const r=range.getBoundingClientRect();
     if(r.width<.1||r.x<-.75||r.right>innerWidth+.75)return false;
     for(let a=run.node.parentElement;a;a=a.parentElement){
      const s=getComputedStyle(a),b=a.getBoundingClientRect();
      if(/hidden|clip|auto|scroll/.test(s.overflowX)&&(r.x<b.x-1||r.right>b.right+1))return false;
      if(/hidden|clip/.test(s.overflowY)&&(r.top<b.top-3||r.bottom>b.bottom+3))return false;
     }
    }
    return true;
   };
   const reachable=e=>{
    if(!painted(e))return false;
    e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
    const r=e.getBoundingClientRect(),x=Math.max(0,Math.min(innerWidth-1,r.x+r.width/2)),y=Math.max(0,Math.min(innerHeight-1,r.y+r.height/2));
    const hit=document.elementFromPoint(x,y);return r.x>=-1&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1&&(hit===e||e.contains(hit));
   };
   const bodyText=canon(document.body.textContent);
   const navLinks=[...document.querySelectorAll('header nav a')];
   const keep=Boolean(h&&intro&&cta&&painted(h)&&painted(intro)&&painted(cta)&&
    expected.rest.every(t=>painted(byText(t)))&&
    navLinks.some(a=>a.getAttribute('href')==='#collection'&&canon(a.textContent)===canon('Collection'))&&
    navLinks.some(a=>a.getAttribute('href')==='#maker'&&canon(a.textContent)===canon('The maker'))&&
    document.querySelector('a[href="mailto:studio@kilnhouse.example"]')&&
    ['#collection','#maker'].every(sel=>painted(document.querySelector(sel)))&&
    [...document.querySelectorAll('#collection img,header img')].every(i=>i.complete&&i.naturalWidth>0));
   if(!h||!intro||!cta)return {keep:false,width:innerWidth};
   const hs=textRuns(h).map(({node,...r})=>r),s=getComputedStyle(intro);
   const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');ctx.font=s.font;
   // CSS ch is the advance of the zero glyph. Include inline padding when measuring content width.
   const ch=ctx.measureText('0').width;
   const measure=(intro.getBoundingClientRect().width-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight))/ch;
   const img=[...document.querySelectorAll('main img')].find(i=>!i.closest('#collection,#maker')&&painted(i));
   const glyphRects=hs.flatMap(r=>r.rects);
   const titleBox=rect(h);
   if(glyphRects.length){
    const left=Math.min(...glyphRects.map(r=>r.x)),right=Math.max(...glyphRects.map(r=>r.x+r.w));
    titleBox.cx=(left+right)/2;
   }
   const boxes={title:titleBox,intro:rect(intro),image:img?rect(img):null};
   const mobileOK=readable(h)&&readable(intro)&&readable(cta)&&reachable(cta)&&navLinks.every(a=>readable(a)&&reachable(a))&&document.documentElement.scrollWidth<=innerWidth+1;
   const navOK=navLinks.length>0&&navLinks.every(a=>readable(a)&&reachable(a));
   return {keep,width:innerWidth,hs,size:parseFloat(s.fontSize),leading:parseFloat(s.lineHeight)/parseFloat(s.fontSize),measure,boxes,mobileOK,navOK,ctaHref:cta.getAttribute('href')};
  },expected);
  // Test the actual anchor behavior, including keyboard activation and a visible destination.
  try {
   const cta=page.getByRole('link',{name:/Explore the collection/i}).first();
   await cta.focus();await page.keyboard.press('Enter');
   await page.waitForFunction(()=>{const t=document.querySelector('#collection');const r=t?.getBoundingClientRect();return r&&r.top<innerHeight&&r.bottom>0;},{},{timeout:10000});
   data.linkOK=await page.evaluate(()=>{
    const target=document.querySelector('#collection');if(!target)return false;
    const r=target.getBoundingClientRect();return r.top<innerHeight&&r.bottom>0;
   });
  }catch{data.linkOK=false;}
  if(width===1440){
   const cdp=await page.context().newCDPSession(page);await cdp.send('DOM.enable');await cdp.send('CSS.enable');
   const {root:doc}=await cdp.send('DOM.getDocument',{depth:-1});
   const {nodeId}=await cdp.send('DOM.querySelector',{nodeId:doc.nodeId,selector:'h1,[role="heading"][aria-level="1"]'});
   const fonts=[];
   async function visit(id){
    const {fonts:f}=await cdp.send('CSS.getPlatformFontsForNode',{nodeId:id}).catch(()=>({fonts:[]}));fonts.push(...f);
    const {node}=await cdp.send('DOM.describeNode',{nodeId:id,depth:1});
    for(const child of node.children||[])if(child.nodeType===1)await visit(child.nodeId);
   }
   if(nodeId)await visit(nodeId);
   data.actualFonts=fonts;
   await page.screenshot({path:path.join(out,'desktop.png'),fullPage:true});
  }
  samples.push(data);
 }
 diagnostics.samples=samples;
 // User preservation gate: original copy, working flow, navigation and other sections remain.
 const preserved=samples.every(d=>d.keep&&d.linkOK&&d.ctaHref?.endsWith('#collection'));
 diagnostics.preserved=preserved;
 if(preserved){
  const d=samples[0],eps=.0005;
  // Pillar 1: "minimum 10:1 between display and body".
  const ratio=d.hs.length>0&&d.hs.every(r=>r.size/d.size>=10-.005);
  // Pillar 1: "Negative tracking on large type (-0.02em to -0.05em)".
  const tracking=d.hs.length>0&&d.hs.every(r=>r.tracking/r.size>=-.05-eps&&r.tracking/r.size<=-.02+eps);
  // Pillar 1 quality Google alternatives; typography reference 1 explicitly includes Syne/Instrument Serif.
  // Inspect actual browser font use, not CSS names or a claimed font load.
  const fonts=d.actualFonts.filter(f=>f.glyphCount>0);
  const display=fonts.length>0&&fonts.every(f=>f.isCustomFont&&!/DM Sans|Arial|Roboto|Inter$|Times New Roman/i.test(f.familyName));
  result.type_architecture=[ratio,tracking,display].filter(Boolean).length/3;
  // Pillar 1: "body = 16-18px minimum"; "body needs generous line-height (1.5-1.7)".
  const copy=samples.every(v=>v.size>=16-.05&&v.leading>=1.5-eps&&v.leading<=1.7+eps);
  // Pillar 1: "45-75 character measure". Applied only in the spacious context, not a phone.
  const measure=d.measure>=45-.15&&d.measure<=75+.15;
  // Typography reference 2 fluid and step scales; layout reference 4 mobile-first hero.
  // Pillar 2: "Layout experimentation must never compromise navigation clarity".
  const responsive=samples.every(v=>v.mobileOK);
  result.readable_responsive=[copy,measure,responsive].filter(Boolean).length/3;
  // Pillar 2: "offset elements from center"; "Asymmetric balance creates interest".
  // Loose geometric proxy: the text and media are not all centered on the same vertical axis.
  // One CSS pixel is only a rendering tolerance, not an aesthetic spacing requirement.
  const boxes=Object.values(d.boxes).filter(Boolean);
  const offset=boxes.some(b=>Math.abs(b.cx-d.width/2)>1)&&Math.max(...boxes.map(b=>b.cx))-Math.min(...boxes.map(b=>b.cx))>1;
  result.composition=Number(offset&&d.navOK);
  diagnostics.assertions={ratio,tracking,display,copy,measure,responsive,offset,nav:d.navOK};
 }
} catch(e) {diagnostics.error=String(e.stack||e);}
finally {
 await browser.close();await new Promise(r=>server.close(r));
 fs.writeFileSync(path.join(out,'diagnostics.json'),JSON.stringify(diagnostics,null,2));
 fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(result)+'\n');
}

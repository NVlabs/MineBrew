import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import {createRequire} from 'node:module';
const [root,out]=process.argv.slice(2);
const {chromium}=createRequire(path.join(root,'package.json'))('playwright');
const facts=JSON.parse(fs.readFileSync(new URL('./content.json',import.meta.url)));
const norm=s=>s.normalize('NFKD').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
const mime={'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml','.jpg':'image/jpeg','.woff2':'font/woff2'};
const server=http.createServer((req,res)=>{
  let file=path.resolve(root,'dist','.'+decodeURIComponent(new URL(req.url,'http://local').pathname));
  if(!file.startsWith(path.resolve(root,'dist')+path.sep)&&file!==path.resolve(root,'dist')){res.writeHead(403).end();return;}
  if(fs.existsSync(file)&&fs.statSync(file).isDirectory())file=path.join(file,'index.html');
  if(!fs.existsSync(file)){res.writeHead(404).end();return;}
  res.setHeader('Content-Type',mime[path.extname(file)]||'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const base=`http://127.0.0.1:${server.address().port}`;
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const page=await browser.newPage();
page.setDefaultTimeout(30000);
const results=[];
let preserved=true;
try {
for(const width of [360,430,768,820,1024,1440,1920]) {
  await page.setViewportSize({width,height:900});
  await page.goto(base+'/projects/courtyard/',{waitUntil:'networkidle'});
  await page.evaluate(async()=>{
    [...document.images].forEach(i=>i.loading='eager');
    await Promise.all([...document.images].map(i=>i.decode().catch(()=>{})));
    await document.fonts.ready;
    // Exercise scroll reveals before inspecting the fully available content.
    for(let y=0;y<document.documentElement.scrollHeight;y+=innerHeight*.8){scrollTo(0,y);await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));}
    await Promise.allSettled(document.getAnimations().filter(a=>Number.isFinite(a.effect?.getComputedTiming().endTime)).map(a=>a.finished));
    scrollTo(0,0);
  });
  const data=await page.evaluate(f=>{
    const n=s=>s.normalize('NFKD').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
    const elements=[...document.querySelectorAll('body *')].filter(e=>!['SCRIPT','STYLE','NOSCRIPT'].includes(e.tagName));
    const matches=t=>{
      const exact=elements.filter(e=>n(e.textContent)===n(t)&&![...e.children].some(c=>n(c.textContent)===n(t)));
      return exact.length?exact:elements.filter(e=>n(e.textContent).includes(n(t))&&![...e.children].some(c=>n(c.textContent).includes(n(t))));
    };
    const find=t=>matches(t)[0];
    const box=e=>{if(!e)return null;const r=e.getBoundingClientRect();return {x:r.x,y:r.y+scrollY,w:r.width,h:r.height,right:r.right,bottom:r.bottom+scrollY};};
    const image=i=>[...document.images].find(e=>e.alt===i.alt||new URL(e.currentSrc||e.src).pathname===i.src);
    const images=f.images.map(image);
    const all=f.texts.map(find);
    const gate=f.texts.every(t=>matches(t).length===1)&&images.every(e=>e&&e.complete&&e.naturalWidth>0)&&f.links.every(l=>{
      const e=find(l.text)?.closest('a');return e&&new URL(e.href).pathname===new URL(l.href,location.href).pathname&&new URL(e.href).origin===new URL(l.href,location.href).origin&&new URL(e.href).protocol===new URL(l.href,location.href).protocol;
    });
    const shown=e=>{
      if(!e)return false;
      for(let p=e;p;p=p.parentElement){const s=getComputedStyle(p);if(s.display==='none'||s.visibility!=='visible'||+s.opacity===0||p.getAttribute('aria-hidden')==='true'||p.inert)return false;}
      return true;
    };
    const nodes=new Set();
    for(const e of all.filter(Boolean)){
      const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);
      while(walker.nextNode())if(walker.currentNode.textContent.trim())nodes.add(walker.currentNode);
    }
    const issues=[];const lines=[];let visible=gate&&all.every(shown);
    for(const node of nodes){
      const range=document.createRange();range.selectNodeContents(node);
      for(const r of range.getClientRects())if(r.width>.1&&r.height>.1)lines.push({node,x:r.x,y:r.y+scrollY,w:r.width,h:r.height});
    }
    // SKILL Pillar 2: "Layout experimentation must never compromise navigation clarity";
    // layout-systems 2–4 reflow responsive columns. Bounds and hit tests catch hidden overflow.
    for(const r of lines){
      if(r.x < -1 || r.x+r.w > innerWidth+1){visible=false;issues.push(['bounds',r.node.textContent.slice(0,30),r.x,r.w]);}
      scrollTo(0,Math.max(0,r.y-innerHeight/2));
      const y=r.y-scrollY+r.h/2,x=r.x+r.w/2;
      const hit=document.elementFromPoint(x,y),owner=r.node.parentElement;
      for(let p=owner;p&&p!==document.body&&p!==document.documentElement;p=p.parentElement){
        const s=getComputedStyle(p),b=p.getBoundingClientRect();
        if(['hidden','clip'].includes(s.overflowX)&&(r.x<b.left-1||r.x+r.w>b.right+1))visible=false;
        const top=r.y-scrollY;
        if(['hidden','clip'].includes(s.overflowY)&&(top<b.top-1||top+r.h>b.bottom+1))visible=false;
      }
      if(y<0||y>innerHeight||!hit||!(hit===owner||hit.contains(owner)||owner.contains(hit))){visible=false;issues.push(['hit',r.node.textContent.slice(0,30),hit?.tagName,x,y]);}
    }
    scrollTo(0,0);
    const overlap=(a,b)=>a&&b&&Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x)>1&&Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y)>1;
    // Font line boxes can overlap within a tightly led display heading while the ink is
    // perfectly clear. Compare different reading units, not lines of the same unit.
    const unit=node=>node.parentElement.closest('h1,h2,h3,h4,h5,h6,p,figcaption,blockquote,dt,dd,a')||node.parentElement;
    for(let i=0;i<lines.length;i++)for(let j=0;j<i;j++)if(unit(lines[i].node)!==unit(lines[j].node)&&overlap(lines[i],lines[j])){visible=false;issues.push(['text',lines[i].node.textContent.slice(0,30),lines[j].node.textContent.slice(0,30)]);}
    // Skill layout-systems 3 permits backed information/photo overlap. A caption painted
    // across the drawing without its own surface is a collision, not that layered pattern.
    for(const r of lines)for(const img of images.filter(Boolean))if(overlap(r,box(img))){
      let backed=false;
      for(let p=r.node.parentElement;p&&!p.contains(img);p=p.parentElement){
        const s=getComputedStyle(p),c=s.backgroundColor;
        if((c!=='transparent'&&!/rgba\([^)]*,\s*0\)/.test(c))||s.backgroundImage!=='none')backed=true;
      }
      if(!backed){visible=false;issues.push(['image',r.node.textContent.slice(0,30),img.alt]);}
    }
    const contentWidth=e=>{
      const s=getComputedStyle(e);let w=e.clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight);
      for(let p=e;p&&p!==document.body;p=p.parentElement){
        const a=getComputedStyle(p),count=parseInt(a.columnCount),cw=parseFloat(a.columnWidth);
        const pw=p.clientWidth-parseFloat(a.paddingLeft)-parseFloat(a.paddingRight),gap=parseFloat(a.columnGap)||parseFloat(a.fontSize);
        if(count>1){w=Math.min(w,(pw-gap*(count-1))/count);break;}
        if(cw>0&&pw>=2*cw+gap){const k=Math.floor((pw+gap)/(cw+gap));w=Math.min(w,(pw-gap*(k-1))/k);break;}
      }
      return w;
    };
    const measure=t=>{
      const e=find(t);if(!e)return 0;
      const s=getComputedStyle(e),probe=document.createElement('span');
      probe.style.cssText='all:initial!important;position:fixed!important;width:100ch!important;';
      for(const key of ['font-family','font-size','font-weight','font-stretch','font-style','font-variation-settings'])probe.style.setProperty(key,s.getPropertyValue(key),'important');
      document.body.append(probe);const ch=probe.getBoundingClientRect().width/100;probe.remove();return contentWidth(e)/ch;
    };
    // SKILL Pillar 1: "body = 16–18px minimum, 45–75 character measure."
    // The measure applies to reading, not captions, display quotations or capacity-limited phones.
    // 0.15ch is layout rounding tolerance, not an extra design band.
    const measured=ts=>ts.every(t=>{const m=measure(t);return m>=45-.15&&m<=75+.15;});
    let panel=find(f.facts[0]);while(panel&&!f.facts.every(t=>panel.contains(find(t))))panel=panel.parentElement;
    const photo=box(images[1]),info=box(panel),pano=box(images[0]);
    const gallery=f.images.slice(3).map(i=>box(image(i)));
    const wide=pano&&pano.x<=1&&pano.right>=innerWidth-1;
    const layered=overlap(photo,info);
    const offset=gallery.every(Boolean)&&Math.abs((gallery[0].x+gallery[0].w/2)-(gallery[1].x+gallery[1].w/2))>1;
    // Pillar 2: "Alternate full-width immersion with contained reading sections."
    // Anti-patterns: "Content touching viewport edges on mobile"; prefer "Consistent edge
    // margins with breathing room". No prescribed gutter/breakpoint/grid count is graded.
    const inward=t=>{const e=find(t),r=box(e);if(!r)return false;
      const range=document.createRange();range.selectNodeContents(e);
      const rr=[...range.getClientRects()].filter(x=>x.width>0);return r.w>0&&rr.length>0&&rr.every(x=>x.left>1&&x.right<innerWidth-1);
    };
    const readings=[...f.story,f.plan];
    const margins=readings.concat(f.captions).every(inward);
    const readingBoxes=readings.map(t=>box(find(t)));
    const contrast=wide&&readingBoxes.every(r=>r&&r.x>1&&r.right<innerWidth-1&&pano.w>r.w+1)&&gallery.some(r=>r&&readingBoxes.every(t=>r.w>t.w+1));
    const links=f.links.every(l=>{const e=find(l.text)?.closest('a'),r=box(e);return shown(e)&&r&&r.w>0&&r.h>0&&r.x>=-1&&r.right<=innerWidth+1;});
    return {issues:issues.slice(0,15),width:innerWidth,gate,fits:document.documentElement.scrollWidth<=innerWidth+1,visible,links,
      desktopStory:measured(f.story)&&wide,desktopPlan:measured([f.plan])&&layered&&offset,
      margins,contrast,storyMeasure:f.story.map(measure),planMeasure:measure(f.plan)};
  },facts);
  for(const link of facts.links.filter(l=>!l.href.startsWith('mailto:'))){
    try {
      const handle=await page.evaluateHandle(t=>[...document.querySelectorAll('a')].find(a=>a.textContent.normalize('NFKD').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'')===t),norm(link.text));
      await handle.asElement().click({timeout:10000});
      await page.waitForURL(base+link.href,{timeout:10000});
    } catch {data.links=false;}
    await page.goto(base+'/projects/courtyard/',{waitUntil:'load'});
  }
  results.push(data);preserved&&=data.gate;
}
// Actual local link destinations must still build and open. The preservation gate contains
// only content/flow preservation, not any responsiveness or composition requirement.
for(const link of facts.links.filter(l=>!l.href.startsWith('mailto:'))){
  const response=await page.goto(base+link.href,{waitUntil:'load'});
  preserved&&=!!response?.ok()&&(await page.locator('body').innerText()).trim().length>0;
}
const all=key=>results.every(r=>r[key]);
const desktop=results.filter(r=>r.width>=1440),mobile=results.filter(r=>r.width<=430);
const mean=a=>a.reduce((s,b)=>s+Number(b),0)/a.length;
const reward={
  responsive_clarity:mean([all('fits'),all('visible'),all('links')]),
  desktop_composition:mean([desktop.every(r=>r.desktopStory),desktop.every(r=>r.desktopPlan)]),
  mobile_rhythm:mean([mobile.every(r=>r.margins),mobile.every(r=>r.contrast)])
};
if(!preserved)for(const k in reward)reward[k]=0;
fs.writeFileSync(path.join(out,'geometry.json'),JSON.stringify({preserved,results},null,2));
fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(reward));
console.log(reward);
} finally {await browser.close();await new Promise(r=>server.close(r));}

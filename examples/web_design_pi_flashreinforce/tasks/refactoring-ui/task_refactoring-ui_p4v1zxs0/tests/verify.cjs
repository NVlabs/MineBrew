const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const { chromium } = require('playwright');
const facts = require('./content.json');
const root = path.resolve(process.argv[2] || '/work/relay-docs');
const out = process.argv[3] || '/logs/verifier';
fs.mkdirSync(out, {recursive:true});
const zero = {reading_layout:0, typography:0, accessible_content:0};
const report = {checks:{}, samples:[]};
const mean = a => a.reduce((s,v)=>s+Number(v),0)/a.length;
const normalize = s => s.replace(/\s+/g,' ').trim();
let browser, server;

// Measure rendered text, including range rectangles below a clamp. No solution CSS names
// or particular DOM arrangement are required: original paragraphs identify the prose.
function inspect(facts) {
  const norm = s => s.replace(/\s+/g,' ').trim();
  const els = [...document.body.querySelectorAll('*')];
  function locate(text) {
    return els.find(e => norm(e.textContent).includes(text) &&
      ![...e.children].some(c=>norm(c.textContent).includes(text)));
  }
  function textRange(e,text) {
    const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT), nodes=[];
    let n, raw='';
    while(n=walker.nextNode()) {nodes.push({n,start:raw.length});raw+=n.textContent;}
    const escape=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    const match=new RegExp(text.split(/\s+/).map(escape).join('\\s+')).exec(raw);
    if(!match) return null;
    const start=match.index,end=start+match[0].length;
    const a=nodes.find(x=>x.start+x.n.length>start), b=nodes.find(x=>x.start+x.n.length>=end);
    if(!a||!b) return null;
    const r=document.createRange(); r.setStart(a.n,start-a.start);r.setEnd(b.n,end-b.start);return r;
  }
  function shown(e,r,viewport=false) {
    if(!e||!r) return false;
    const rects=[...r.getClientRects()].filter(r=>r.width>.1&&r.height>.1);
    if(!rects.length) return false;
    for(let a=e;a;a=a.parentElement) {
      const s=getComputedStyle(a);
      if(s.display==='none'||s.visibility!=='visible'||+s.opacity===0||s.color==='rgba(0, 0, 0, 0)')return false;
      // advanced-patterns / When NOT to Truncate: "Body text", "Important information".
      // Ignore inert clamp declarations on normal blocks: their natural height
      // already includes every line. An effective clamp shortens the text box.
      if(s.webkitLineClamp && !['none','unset','0'].includes(s.webkitLineClamp) && a.scrollHeight>a.clientHeight+1)return false;
      const b=a.getBoundingClientRect();
      const x=b.left+a.clientLeft, y=b.top+a.clientTop;
      for(const q of rects) {
        if(/hidden|clip|auto|scroll/.test(s.overflowX) && (q.left<x-1||q.right>x+a.clientWidth+1))return false;
        if(/hidden|clip|auto|scroll/.test(s.overflowY) && (q.top<y-1||q.bottom>y+a.clientHeight+1))return false;
      }
    }
    return !viewport || rects.every(q=>q.left>=-1 && q.right<=innerWidth+1);
  }
  function leading(s) {
    if(s.lineHeight!=='normal')return parseFloat(s.lineHeight)/parseFloat(s.fontSize);
    // The keyword normal can itself produce an acceptable line box. Measure
    // two lines in the actual loaded face instead of prescribing CSS syntax.
    const probe=document.createElement('span');
    probe.style.cssText='position:absolute;visibility:hidden;display:block;white-space:pre;padding:0;border:0;margin:0;line-height:normal;';
    for(const key of ['fontFamily','fontSize','fontWeight','fontStyle','fontStretch','fontVariationSettings'])probe.style[key]=s[key];
    probe.textContent='M\nM';document.body.append(probe);
    const ratio=probe.getBoundingClientRect().height/2/parseFloat(s.fontSize);probe.remove();return ratio;
  }
  const paragraphs=facts.paragraphs.map(text=>{
    const e=locate(text),r=e&&textRange(e,text);
    if(!e)return {missing:true,visible:false,inViewport:false};
    const s=getComputedStyle(e), c=document.createElement('span');
    c.style.cssText='position:absolute;display:block;visibility:hidden;width:1ch;padding:0;border:0;';
    for(const key of ['fontFamily','fontSize','fontWeight','fontStyle','fontStretch','fontVariationSettings'])c.style[key]=s[key];
    document.body.append(c); const ch=c.getBoundingClientRect().width;c.remove();
    const b=e.getBoundingClientRect();
    const width=b.width-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight)-parseFloat(s.borderLeftWidth)-parseFloat(s.borderRightWidth);
    return {size:parseFloat(s.fontSize),weight:parseFloat(s.fontWeight),leading:leading(s),
      align:s.textAlign,ch:width/ch, visible:shown(e,r),inViewport:shown(e,r,true),
      // Inset warnings can have a narrower measure than the ordinary reading column.
      inset:text===facts.warning||!!e.closest('aside,[role="note"],[role="alert"]'),length:text.length};
  });
  const titles=facts.headings.map((text,index)=>{
    const e=(index===0?document.querySelector('h1'):null)||els.find(e=>/^H[1-6]$/.test(e.tagName)&&norm(e.textContent).includes(text))||locate(text);if(!e)return {semantic:false,leading:0,visible:false,size:0};
    const s=getComputedStyle(e),h=e.closest('h1,h2,h3,h4,h5,h6');
    return {semantic:!!h,level:h?+h.tagName.slice(1):0,leading:leading(s),size:parseFloat(s.fontSize),visible:shown(e,textRange(e,index===0&&e.tagName==='H1'?norm(e.textContent):text))};
  });
  const outline=[...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].map(h=>+h.tagName.slice(1));
  const textEls=els.filter(e=>[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim()) &&
    getComputedStyle(e).display!=='none' && e.getClientRects().length);
  const sizes=textEls.map(e=>parseFloat(getComputedStyle(e).fontSize));
  const families=[...new Set(textEls.map(e=>getComputedStyle(e).fontFamily.split(',')[0].replace(/["']/g,'').trim().toLowerCase()))];
  const links=[...document.querySelectorAll('a[href]')].map(a=>({href:a.getAttribute('href'),text:norm(a.textContent)}));
  return {paragraphs,titles,outline,sizes,families,links,body:norm(document.body.textContent),
    h1:document.querySelectorAll('h1').length};
}

(async()=>{
  server=http.createServer((req,res)=>{
    let file;
    try {file=path.resolve(root,'.'+decodeURIComponent(new URL(req.url,'http://local').pathname));}catch{res.writeHead(400).end();return;}
    if(!file.startsWith(root+path.sep)){res.writeHead(403).end();return;}
    fs.readFile(file,(err,data)=>{
      if(err){res.writeHead(404).end();return;}
      const type={'.html':'text/html; charset=utf-8','.css':'text/css','.ttf':'font/ttf','.js':'text/javascript'}[path.extname(file)];
      if(type)res.setHeader('Content-Type',type);res.end(data);
    });
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin=`http://127.0.0.1:${server.address().port}`;
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const page=await browser.newPage();page.setDefaultTimeout(30000);
  // No network is needed or allowed for the static documentation project.
  await page.route('**/*',route=>route.request().url().startsWith(origin)?route.continue():route.abort());
  async function sample(width,height,enlarged=false){
    await page.setViewportSize({width,height});
    await page.goto(origin+'/release-notes.html',{waitUntil:'networkidle',timeout:30000});
    if(enlarged) await page.evaluate(()=>document.documentElement.style.setProperty('font-size','200%','important'));
    await page.evaluate(()=>document.fonts.ready);
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
    return await page.evaluate(inspect,facts);
  }
  const wide=await sample(1920,1080);
  let intact=facts.fragments.every(t=>wide.body.includes(t)) && facts.paragraphs.every(t=>wide.body.includes(t));
  const canonical=u=>{const v=new URL(u,origin+'/release-notes.html');return v.pathname+v.search+v.hash;};
  for(const [href,text] of facts.links){
    const found=wide.links.find(a=>canonical(a.href)===canonical(href)&&a.text===text);
    if(!found){intact=false;continue;}
    const url=new URL(found.href,origin+'/release-notes.html');
    const response=await page.request.get(url.href.split('#')[0]);
    if(!response.ok())intact=false;
    if(url.hash) {
      const target=await browser.newPage();
      await target.goto(url.href,{waitUntil:'load'});
      if(!await target.evaluate(id=>!!document.getElementById(id),decodeURIComponent(url.hash.slice(1))))intact=false;
      await target.close();
    }
    if(href==='downloads/changelog.txt' && normalize(await response.text())!==facts.download)intact=false;
  }
  report.preservation=intact;
  const p=wide.paragraphs;
  // SKILL §2: "Constrain widths: text to 45-75 characters (`max-w-prose`)".
  // Allow half a character for font metrics / layout rounding. Short copy and inset
  // warnings only need the upper bound; the range applies to long reading lines.
  const ordinary=p.filter(x=>!x.inset&&x.length>300);
  const measure=ordinary.length>0&&ordinary.every(x=>x.ch>=44.5&&x.ch<=75.5)&&p.every(x=>x.ch<=75.5);
  // SKILL §7: "Left-align by default; center only short headlines, heroes,
  // single-action CTAs, and empty states". All seeded release paragraphs are prose.
  const aligned=p.every(x=>['left','start'].includes(x.align));
  // SKILL §3: "Headings: tight line height (1.0-1.25); body: relaxed (1.5-1.75)".
  const bodyLeading=p.every(x=>x.leading>=1.495&&x.leading<=1.755);
  const headingLeading=wide.titles.every(x=>x.leading>=.995&&x.leading<=1.255);
  // SKILL §3: "Avoid weights below 400 for body text".
  const weight=p.every(x=>x.weight>=400);
  // SKILL §3: "Scale: 12, 14, 16, 18, 20, 24, 30, 36px".
  const scale=wide.sizes.length>0&&wide.sizes.every(v=>[12,14,16,18,20,24,30,36].some(n=>Math.abs(n-v)<.1));
  // SKILL §3: "Two fonts max ... (or one family with weight variation)".
  // Ask Chromium which fonts actually painted, so aliases and fallback stacks
  // do not create false extra families.
  let usedFamilies=wide.families;
  try {
    const cdp=await page.context().newCDPSession(page);await cdp.send('DOM.enable');await cdp.send('CSS.enable');
    const {root:doc}=await cdp.send('DOM.getDocument');
    const {nodeIds}=await cdp.send('DOM.querySelectorAll',{nodeId:doc.nodeId,selector:'body, body *'});
    const used=new Set();
    for(const nodeId of nodeIds){
      const {fonts}=await cdp.send('CSS.getPlatformFontsForNode',{nodeId});
      fonts.filter(f=>f.glyphCount>0).forEach(f=>used.add(f.familyName));
    }
    if(used.size)usedFamilies=[...used];await cdp.detach();
  } catch(e){report.fontDiagnostic=String(e);}
  const fonts=usedFamilies.length>0&&usedFamilies.length<=2;
  // accessibility-depth / Perceivable: "One `<h1>` per page", "Don't skip
  // levels (h1 → h3)", "Headings describe content structure".
  const semantic=wide.h1===1&&wide.outline[0]===1&&wide.outline.every((n,i)=>i===0||n<=wide.outline[i-1]+1)&&
    wide.titles.every(x=>x.semantic)&&wide.titles.slice(1,9).every(x=>x.level>1)&&
    wide.titles.slice(9).every((x,i)=>x.level>wide.titles[[1,2,4,8][i]].level);
  const normal=[wide];for(const [w,h] of [[768,1024],[375,812],[320,740]])normal.push(await sample(w,h));
  // advanced-patterns: "When NOT to Truncate ... Body text ... Important information".
  const complete=normal.every(s=>s.paragraphs.every(x=>x.visible&&x.inViewport)&&s.titles.every(x=>x.visible));
  // accessibility-depth / Text resize: "Content must be readable at 200% zoom"
  // and "Use relative units (rem, em) not px for text". Exercise full-page zoom's
  // reduced CSS viewport, plus 200% default text size (which also exposes px text).
  // Horizontal scrolling at enlarged text sizes is allowed: resize requires
  // availability without clipping, rather than the stricter WCAG reflow criterion.
  const enlarged=[];
  for(const [w,h] of [[1920,1080],[375,812]])enlarged.push(await sample(w,h,true));
  const zoomed=await sample(960,540);
  const resized=enlarged.every((s,i)=>s.paragraphs.every((x,j)=>x.visible&&
      x.size>=normal[i===0?0:2].paragraphs[j].size*1.95)&&s.titles.every((x,j)=>x.visible&&x.size>=normal[i===0?0:2].titles[j].size*1.95))&&zoomed.paragraphs.every(x=>x.visible&&x.inViewport)&&zoomed.titles.every(x=>x.visible);
  report.checks={reading_layout:{measure,aligned,bodyLeading,headingLeading},typography:{weight,scale,fonts},
    accessible_content:{semantic,complete,resized}};
  report.fonts=usedFamilies;report.samples=[{wide},{mobile:normal[2]},{enlargedMobile:enlarged[1]}];
  const reward=Object.fromEntries(Object.entries(report.checks).map(([key,checks])=>[key,intact?mean(Object.values(checks)):0]));
  fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(reward)+'\n');
})().catch(e=>{report.error=e.stack;fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(zero)+'\n');}).finally(async()=>{
  fs.writeFileSync(path.join(out,'diagnostics.json'),JSON.stringify(report,null,2)+'\n');
  if(browser)await browser.close();if(server)await new Promise(r=>server.close(r));
});

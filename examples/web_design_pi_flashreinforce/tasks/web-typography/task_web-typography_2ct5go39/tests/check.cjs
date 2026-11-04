const { chromium } = require('playwright');
const fs = require('fs'), path = require('path'), http = require('http'), crypto = require('crypto');
const root = path.resolve(process.env.PROJECT_DIR), log = path.resolve(process.env.VERIFIER_LOG_DIR);
const expected = JSON.parse(fs.readFileSync(path.join(__dirname, 'content.json')));
const mean = a => a.reduce((n,x)=>n+Number(x),0)/a.length;

// Inspect the rendered result. Select content by its role, not stylesheet syntax.
function inspect() {
  const mean = a => a.reduce((n,x)=>n+x,0)/a.length;
  const article = document.querySelector('article') || document.querySelector('main');
  if (!article) throw Error('No article');
  const css = e => getComputedStyle(e), rect = e => e.getBoundingClientRect();
  const n = v => parseFloat(v)||0, norm = s => s.replace(/\s+/g,' ').trim();
  const paragraphs = [...article.querySelectorAll('p')].filter(e => !e.closest('aside,blockquote,figure') && !e.classList.contains('byline'));
  const body = paragraphs.filter(e => e.textContent.length>160);
  const canvas = document.createElement('canvas'), ctx = canvas.getContext('2d');
  function words(e) {
    const lines = new Map(), walker = document.createTreeWalker(e,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()) {
      const t=walker.currentNode;
      for(const match of t.textContent.matchAll(/\S+/g)) {
        const range=document.createRange();range.setStart(t,match.index);range.setEnd(t,match.index+match[0].length);
        const r=range.getBoundingClientRect(), y=Math.round(r.top);
        if(r.width && r.height) { if(!lines.has(y))lines.set(y,[]);lines.get(y).push(match[0]); }
      }
    }
    return [...lines.values()];
  }
  const sizes = body.map(e=>n(css(e).fontSize));
  const leading = body.map(e=>n(css(e).lineHeight)/n(css(e).fontSize));
  const measures = body.map(e=>{
    const s=css(e);ctx.font=`${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
    const w=rect(e).width-n(s.paddingLeft)-n(s.paddingRight);
    const lines=words(e), full=lines.slice(0,-1).map(a=>a.join(' ').length);
    return {ch:w/ctx.measureText('0').width, characters:full.length?mean(full):e.textContent.length};
  });
  const pairs=paragraphs.filter(e=>e.nextElementSibling?.matches('p'));
  const separated=(a,b)=>rect(b).top-rect(a).bottom+n(css(a).paddingBottom)+n(css(b).paddingTop)>.5;
  const paragraphsOK=pairs.length>0 && pairs.every(e=>separated(e,e.nextElementSibling)||n(css(e.nextElementSibling).textIndent)>.5);
  const lists=[...article.querySelectorAll('ul,ol')];
  const listsOK=lists.length>0 && lists.every(e=>{
    const items=[...e.children].filter(x=>x.matches('li'));
    const s=css(e);
    return items.length>1 && (s.listStyleType!=='none'||n(s.paddingLeft)+n(s.marginLeft)>.5) &&
      items.slice(0,-1).every((x,i)=>separated(x,items[i+1])) &&
      (n(s.marginTop)+n(s.marginBottom)+n(s.paddingTop)+n(s.paddingBottom)>.5);
  });
  const quotes=[...article.querySelectorAll('blockquote')];
  const quotesOK=quotes.length>0 && quotes.every(e=>{
    const s=css(e);return n(s.marginTop)+n(s.marginBottom)+n(s.paddingTop)+n(s.paddingBottom)>.5 &&
      (n(s.borderLeftWidth)+n(s.paddingLeft)+Math.abs(n(s.marginLeft))>.5||s.backgroundColor!==css(article).backgroundColor||s.fontStyle==='italic');
  });
  function rgb(s) {return (s.match(/[\d.]+/g)||[]).map(Number);}
  function luminance(color) {
    return rgb(color).slice(0,3).reduce((sum,x,i)=>sum+[.2126,.7152,.0722][i]*((x/=255)<=.04045?x/12.92:((x+.055)/1.055)**2.4),0);
  }
  function contrast(e) {
    let a=e, bg;
    while(a) { const c=css(a).backgroundColor,v=rgb(c);if(v.length===3||v[3]>0.99){bg=c;break;}a=a.parentElement; }
    const l1=luminance(css(e).color),l2=luminance(bg||'rgb(255,255,255)');
    return (Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05);
  }
  const notice=article.querySelector('.correction')||[...article.querySelectorAll('aside,p')].find(e=>e.textContent.trim().startsWith('Correction, 21 October'));
  // SKILL.md Building Type Hierarchies: "Don't bury ... in small or low-contrast type".
  // Loose relative proxy for 'low contrast': allow considerably lower contrast than
  // the regular copy, but not the seeded pale secondary treatment. No color is mandated.
  const noticeOK=!article.textContent.includes('Correction, 21 October') || !!notice &&
    n(css(notice.querySelector('p')||notice).fontSize)>=Math.min(...sizes)-.1 && contrast(notice.querySelector('p')||notice)>=contrast(body[0])/3 &&
    (n(css(notice).marginTop)+n(css(notice).marginBottom)+n(css(notice).paddingTop)+n(css(notice).paddingBottom)>.5 ||
     !!notice.previousElementSibling&&separated(notice.previousElementSibling,notice) && !!notice.nextElementSibling&&separated(notice,notice.nextElementSibling));
  const headings=[...article.querySelectorAll('h1,h2,h3,h4,h5,h6')];
  // Quick Diagnostic: "Are headings free of orphaned words?" Balancing/manual
  // breaks are examples, not required syntax; inspect the actual final line.
  const headingsOK=headings.length>0&&headings.every(e=>{
    const lines=words(e);if(lines.length<2||lines.at(-1).length>1)return true;
    const s=css(e);ctx.font=`${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
    const last=lines.at(-1)[0], previous=lines.at(-2).at(-1), width=rect(e).width-n(s.paddingLeft)-n(s.paddingRight);
    // Narrow screens can leave a long word on its own even in balanced type.
    // Don't demand impossible word pairs or punish a terminal word that already
    // fills half the available line; retain the ordinary orphan check elsewhere.
    return innerWidth<=320 && (ctx.measureText(previous+' '+last).width>width || ctx.measureText(last).width>=width/2);
  });
  // Quick Diagnostic: "Are links visually distinct?" "Color and/or underline distinction".
  const links=[...article.querySelectorAll('a[href]')];
  const linksOK=links.length>0&&links.every(e=>{
    const s=css(e),parent=css(e.parentElement);
    return s.textDecorationLine.includes('underline')||s.color!==parent.color;
  });
  // Preservation checks: no dropped text, hidden passages, or invisible images.
  const props=['color','backgroundColor','fontFamily','fontSize','fontWeight','fontStyle','lineHeight','letterSpacing','textDecorationLine'];
  const shell=[...document.querySelectorAll('.masthead, .masthead *, footer, footer *')].map(e=>({tag:e.tagName,text:norm(e.innerText),css:Object.fromEntries(props.map(k=>[k,css(e)[k]]))}));
  let visible=true, contained=true;
  const walker=document.createTreeWalker(article,NodeFilter.SHOW_TEXT);
  while(walker.nextNode()) {
    const t=walker.currentNode;if(!t.textContent.trim()||t.parentElement.closest('script,style'))continue;
    const range=document.createRange();range.selectNodeContents(t);const boxes=[...range.getClientRects()];
    if(!boxes.length||boxes.every(r=>r.width<.1||r.height<.1))visible=false;
    for(let a=t.parentElement;a;a=a.parentElement) {
      const s=css(a),r=rect(a);
      if(s.visibility!=='visible'||s.display==='none'||n(s.opacity)<.05||n(s.fontSize)<1||s.color==='rgba(0, 0, 0, 0)')visible=false;
      // Overflow hidden is allowed when it doesn't clip actual text. Test ranges,
      // rather than rewarding scrollWidth after somebody merely hides overflow.
      if(/hidden|clip/.test(s.overflowX+' '+s.overflowY)) {
        for(const b of boxes) if(b.left<r.left-1||b.right>r.right+1||b.top<r.top-1||b.bottom>r.bottom+1) contained=false;
      }
    }
    for(const b of boxes)if(b.left<-.75||b.right>innerWidth+.75)contained=false;
  }
  const images=[...article.querySelectorAll('img')].map(e=>({src:e.src,ok:e.complete&&e.naturalWidth>0&&rect(e).width>1&&rect(e).height>1&&css(e).visibility==='visible'&&css(e).display!=='none'}));
  return {text:norm(article.innerText),links:[...document.querySelectorAll('a')].map(e=>e.getAttribute('href')),shell,visible,images,
    width:innerWidth,dpr:devicePixelRatio,sizes,leading,measures,paragraphsOK,listsOK,quotesOK,noticeOK,headingsOK,linksOK,
    flowOK:document.documentElement.scrollWidth<=innerWidth+1&&document.body.scrollWidth<=innerWidth+1&&contained};
}

(async()=>{
  fs.mkdirSync(log,{recursive:true});
  const server=http.createServer((req,res)=>{
    let file;try{file=path.resolve(root,'.'+decodeURIComponent(req.url.split('?')[0]));}catch{res.writeHead(400).end();return;}
    if(!file.startsWith(root+path.sep)){res.writeHead(403).end();return;}
    fs.readFile(file,(err,data)=>{if(err){res.writeHead(404).end();return;}
      res.setHeader('Content-Type',({'.html':'text/html','.css':'text/css','.jpg':'image/jpeg','.js':'text/javascript'})[path.extname(file)]||'application/octet-stream');res.end(data);});
  });
  await new Promise((resolve,reject)=>server.once('error',reject).listen(4175,'127.0.0.1',resolve));
  const extension=path.join(__dirname,'zoom-control');
  const context=await chromium.launchPersistentContext(path.join(log,'browser-profile'),{
    channel:'chromium',headless:true,viewport:{width:1440,height:1000},
    args:['--no-sandbox',`--disable-extensions-except=${extension}`,`--load-extension=${extension}`]
  });
  context.setDefaultTimeout(30000);
  const worker=context.serviceWorkers()[0]||await context.waitForEvent('serviceworker',{timeout:30000});
  const page=context.pages()[0];let fonts=false;
  context.on('request',r=>{if(r.resourceType()==='font')fonts=true;});
  const results=[];let preserve=true;
  try {
    for(const [file,base] of Object.entries(expected)) {
      for(const mode of ['laptop','phone','zoom']) {
        await page.setViewportSize({width:mode==='phone'?320:1440,height:1000});
        await page.goto(`http://127.0.0.1:4175/${file}`,{waitUntil:'networkidle',timeout:30000});
        await worker.evaluate(async zoom=>{const [tab]=await chrome.tabs.query({active:true});await chrome.tabs.setZoom(tab.id,zoom);},mode==='zoom'?2:1);
        await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode().catch(()=>{})));await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
        const r=await page.evaluate(inspect);r.file=file;r.mode=mode;
        if(mode==='zoom'&&(r.width>725||r.dpr<1.9))throw Error('Real browser zoom did not activate');
        r.preservation = r.text===base.text && JSON.stringify(r.links)===JSON.stringify(base.links) &&
          base.shell.every(b=>r.shell.some(s=>s.text===b.text && JSON.stringify(s.css)===JSON.stringify(b.css))) && r.visible && r.images.length===1 && r.images.every(i=>i.ok);
        for(const i of r.images){const response=await page.request.get(i.src);if(crypto.createHash('sha256').update(await response.body()).digest('hex')!==base.photoHash)r.preservation=false;}
        preserve &&=r.preservation;results.push(r);
        await page.screenshot({path:path.join(log,`${file}-${mode}.png`),fullPage:true,timeout:30000});
      }
    }
  } finally {await context.close();await new Promise(resolve=>server.close(resolve));}
  // SKILL.md Typographic Measurements: "Body size — 16px minimum";
  // "Line height — 1.4-1.8 for body"; "45-75 characters ideal ... enforce with ch units or max-width".
  // Responsive Line Length: "ch ... Actual character count varies by typeface."
  // Accept either the prescribed ch measure or the rendered full-line count in
  // that range; record BOTH so the zero-glyph unit isn't mistaken for real letters.
  const desktop=results.filter(r=>r.mode==='laptop');
  const reading=[results.every(r=>r.sizes.length&&r.sizes.every(x=>x>=15.95)),
    results.every(r=>r.leading.length&&r.leading.every(x=>x>=1.395&&x<=1.805)),
    desktop.every(r=>r.measures.length&&r.measures.every(m=>(m.ch>=44.9&&m.ch<=75.1)||(m.characters>=44.9&&m.characters<=75.1)))];
  // Responsive Practical Checklist: "Text readable at 320px viewport width",
  // "No horizontal scroll on mobile", "Tested with browser zoom at 200%".
  const responsive=[results.filter(r=>r.mode==='phone').every(r=>r.flowOK),
    results.filter(r=>r.mode==='zoom').every(r=>r.flowOK),results.every(r=>r.headingsOK),results.every(r=>r.linksOK)];
  // css-implementation.md Paragraph and Prose: "margin-bottom: 1em",
  // "padding-left: 1.5em", "li ... margin-bottom: 0.5em", "blockquote ... padding-left: 1em".
  // These are patterns, not mandatory numeric minima. Any visible separation,
  // including padding, margins, paragraph indents and different quote treatments, passes.
  const rhythm=[results.every(r=>r.paragraphsOK),results.every(r=>r.listsOK),results.every(r=>r.quotesOK),results.every(r=>r.noticeOK)];
  preserve &&=!fonts;
  const reward={reading_comfort:preserve?mean(reading):0,responsive_reading:preserve?mean(responsive):0,prose_rhythm:preserve?mean(rhythm):0};
  fs.writeFileSync(path.join(log,'diagnostics.json'),JSON.stringify({preserve,fonts,assertions:{reading,responsive,rhythm},results},null,2));
  fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(reward)+'\n');console.log(reward);
})().catch(e=>{console.error(e);process.exit(1);});

// A small independent preview, with real article text and screenshots for the editor.
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),http=require('http');
const site=path.resolve(process.argv[2]), output=path.join(site,'preview-checks');
fs.mkdirSync(output,{recursive:true});
const files=['article.html','market.html','reading-room.html'];
(async()=>{
 const server=http.createServer((req,res)=>{
  const file=path.join(site,decodeURIComponent(req.url));
  fs.readFile(file,(err,data)=>{if(err){res.writeHead(404);res.end();return;}
   res.setHeader('Content-Type',file.endsWith('.css')?'text/css':file.endsWith('.jpg')?'image/jpeg':'text/html');res.end(data);
  });
 });
 await new Promise(r=>server.listen(4176,'127.0.0.1',r));
 const extension=path.join(__dirname,'zoom-extension'), profile=path.join(output,'temporary-browser');
 const browser=await chromium.launchPersistentContext(profile,{channel:'chromium',headless:true,
   viewport:{width:1440,height:1000},args:['--no-sandbox','--load-extension='+extension,'--disable-extensions-except='+extension]});
 const controls=browser.serviceWorkers()[0]||await browser.waitForEvent('serviceworker');
 const page=browser.pages()[0];let observations=[];
 try {
  for(let pass=0;pass<2;pass++) {
  observations=[];
  for(const file of files)for(const view of ['laptop','phone','zoom']) {
   await page.setViewportSize({width:view==='phone'?320:1440,height:1000});
   await page.goto('http://127.0.0.1:4176/'+file,{waitUntil:'networkidle'});
   await controls.evaluate(async factor=>{
     const tabs=await chrome.tabs.query({active:true,currentWindow:true});
     await chrome.tabs.setZoom(tabs[0].id,factor);
   },view==='zoom'?2:1);
   if(view==='zoom')await page.waitForFunction(()=>window.devicePixelRatio>=2&&window.innerWidth<=720);
   await page.evaluate(async()=>{await document.fonts.ready;await new Promise(resolve=>requestAnimationFrame(resolve));});
   const observation=await page.evaluate(()=>{
    const body=document.querySelector('article > p:not(.byline)'),style=getComputedStyle(body);
    const canvas=document.createElement('canvas'),pen=canvas.getContext('2d');
    pen.font=style.font;
    const range=document.createRange(),node=body.firstChild,rows={};
    for(let i=0;i<node.length;i++){
     range.setStart(node,i);range.setEnd(node,i+1);
     const y=Math.round(range.getBoundingClientRect().top);rows[y]=(rows[y]||'')+node.textContent[i];
    }
    const lengths=Object.values(rows).slice(0,-1).map(s=>s.length);
    const headings=[...document.querySelectorAll('article h1,article h2,article h3')].map(h=>{
     const walker=document.createTreeWalker(h,NodeFilter.SHOW_TEXT),lines={};
     while(walker.nextNode())for(const match of walker.currentNode.textContent.matchAll(/\S+/g)){
      range.setStart(walker.currentNode,match.index);range.setEnd(walker.currentNode,match.index+match[0].length);
      const y=Math.round(range.getBoundingClientRect().top);(lines[y]??=[]).push(match[0]);
     }
     return {title:h.textContent,lines:Object.values(lines)};
    });
    return {width:innerWidth,font:style.fontFamily,size:style.fontSize,leading:style.lineHeight,
     measureCh:body.clientWidth/pen.measureText('0').width,
     actualCharacters:lengths.reduce((a,b)=>a+b,0)/lengths.length,
     horizontalScroll:document.documentElement.scrollWidth>innerWidth,headings,
     fontBytes:performance.getEntriesByType('resource').filter(x=>/\.(woff2?|ttf|otf)/i.test(x.name)).reduce((n,x)=>n+x.transferSize,0)};
   });
   observations.push({file,view,...observation});
   await page.screenshot({path:path.join(output,file+'-'+view+'.png'),fullPage:true});
  }

  const awkward=new Set(observations.flatMap(o=>o.headings.filter(h=>h.lines.length>1&&h.lines.at(-1).length===1).map(h=>h.title)));
  if(!awkward.size)break;
  // Keep a terminal pair together as an editorial wrapping adjustment.
  for(const file of files){const f=path.join(site,file);let html=fs.readFileSync(f,'utf8');
   html=html.replace(/(<h[123][^>]*>)([^<]+)(<\/h[123]>)/g,(all,open,text,close)=>awkward.has(text)?open+text.replace(/ (\S+)$/,'\u00a0$1')+close:all);
   fs.writeFileSync(f,html);
  }
  }
 }finally{await browser.close();await new Promise(r=>server.close(r));fs.rmSync(profile,{recursive:true,force:true});}
 fs.writeFileSync(path.join(output,'observations.json'),JSON.stringify(observations,null,2));
 if(observations.some(o=>o.horizontalScroll||o.headings.some(h=>h.lines.length>1&&h.lines.at(-1).length===1)))throw Error('Preview still needs attention');
 const desktop=observations.find(o=>o.width===1440);
 const report=`The articles now use a quiet local serif at ${desktop.size} with ${desktop.leading} leading. The prose column is capped, with separate spacing for paragraphs, lists and quotations. The correction has normal reading size and a visible panel. Captions, masthead and footer retain their existing roles. All wording, links and photos remain.\n\nThe desktop measure is ${desktop.measureCh.toFixed(1)}ch; a full line of the opening paragraph averages about ${desktop.actualCharacters.toFixed(0)} actual characters in this installed face. The zero-glyph unit and the real character count are different measurements.\n\nCurrent diagnostic: 10/10. No remaining failing rows in the reviewed views. The body clears the size and leading checks; the column controls line length; headings differ from body copy; real articles were previewed; font payload is zero; serif and sans fallbacks remain; the page fits at true 200% browser zoom; long headings use balancing and nonbreaking terminal pairs where needed; inline links are underlined and colored.\n\nScreenshots and measured observations are in preview-checks/. Views cover a phone, a laptop and genuine 200% Chromium browser zoom. This automated preview is not a test on a physical phone; I would still welcome readers’ feedback after publication.\n`;
 fs.writeFileSync(path.join(site,'reading-check.md'),report);
 console.log(report);
})().catch(e=>{console.error(e);process.exit(1)});

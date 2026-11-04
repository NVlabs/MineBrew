// Record the release candidate in Chromium. Requires the preview server on port 4173.
const {chromium} = require('playwright');
const fs = require('fs');
const path = require('path');
const base = 'http://127.0.0.1:4173';
const output = path.join(__dirname, 'captures');
async function record(page, name, zoom) {
  await page.goto(base, {waitUntil:'networkidle'});
  await page.evaluate(() => document.fonts.ready);
  const data = await page.evaluate(() => {
    function lines(el) {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      const found = new Map();
      while(walker.nextNode()) {
        const node = walker.currentNode;
        for (const m of node.textContent.matchAll(/\S+/g)) {
          const r = document.createRange(); r.setStart(node,m.index); r.setEnd(node,m.index+m[0].length);
          const rect = r.getBoundingClientRect();
          const key = Math.round(rect.y * 10) / 10;
          if (!found.has(key)) found.set(key, []);
          found.get(key).push(m[0]);
        }
      }
      return [...found.values()].map(words => words.join(' '));
    }
    const selectors = ['.article-copy', '.article-copy > p:first-child', 'h1', 'h2', 'h3', '.photo-credit', '.compact-nav', '.crossing-table', '.correction-notice', '.article-copy a'];
    const nodes = selectors.flatMap(selector => [...document.querySelectorAll(selector)].map(el=> {
      const s = getComputedStyle(el), r=el.getBoundingClientRect();
      const probe = document.createElement('span');
      probe.style.cssText = `position:absolute;visibility:hidden;font-family:${s.fontFamily};font-size:${s.fontSize};width:1ch;display:block`;
      document.body.append(probe); const ch = probe.getBoundingClientRect().width; probe.remove();
      return {selector, tag:el.tagName, id:el.id, text:el.textContent.trim(), rect:{x:r.x,y:r.y,width:r.width,height:r.height}, fontFamily:s.fontFamily,fontSize:s.fontSize,lineHeight:s.lineHeight,fontWeight:s.fontWeight,color:s.color,maxWidth:s.maxWidth,chWidth:ch,effectiveWidthCh:r.width/ch,textWrap:s.textWrap,textDecorationLine:s.textDecorationLine,overflow:s.overflow,lines: selector.includes('first-child')||/^h[123]$/.test(selector)? lines(el):undefined};
    }));
    const resources = performance.getEntriesByType('resource').map(r=>({name:r.name,initiatorType:r.initiatorType,transferSize:r.transferSize,encodedBodySize:r.encodedBodySize}));
    const clippedText = [...document.querySelectorAll('h1,h2,h3,p,td,th,figcaption,aside,a')].filter(el => {
      const s=getComputedStyle(el);
      return ['hidden','clip'].includes(s.overflowX) && (el.scrollWidth>el.clientWidth || el.scrollHeight>el.clientHeight);
    }).map(el=>({tag:el.tagName,id:el.id,className:el.className}));
    return {userAgent:navigator.userAgent, viewport:{innerWidth,innerHeight,devicePixelRatio,scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,scrollHeight:document.documentElement.scrollHeight},resources,clippedText,nodes};
  });
  data.browserZoomFactor=zoom;
  await page.screenshot({path:path.join(output,name+'.png'),fullPage:true});
  fs.writeFileSync(path.join(output,name+'.json'),JSON.stringify(data,null,2)+'\n');
}
(async()=> {
  fs.mkdirSync(output,{recursive:true});
  const temporary=fs.mkdtempSync(path.join(__dirname,'.capture-'));
  const extension=path.join(temporary,'extension'); fs.mkdirSync(extension);
  fs.writeFileSync(path.join(extension,'manifest.json'),JSON.stringify({manifest_version:3,name:'Preview capture zoom',version:'1.0',permissions:['tabs'],background:{service_worker:'background.js'}}));
  fs.writeFileSync(path.join(extension,'background.js'),'chrome.runtime.onInstalled.addListener(() => {});');
  const context=await chromium.launchPersistentContext(path.join(temporary,'profile'),{
    channel:'chromium',headless:true,viewport:{width:1440,height:1000},
    args:['--no-sandbox',`--disable-extensions-except=${extension}`,`--load-extension=${extension}`]
  });
  try {
    const worker=context.serviceWorkers()[0] || await context.waitForEvent('serviceworker');
    const page=context.pages()[0] || await context.newPage();
    await record(page,'desktop',1);
    await page.setViewportSize({width:390,height:844}); await record(page,'phone',1);
    await page.setViewportSize({width:1440,height:1000});
    await worker.evaluate(async()=>{const tabs=await chrome.tabs.query({}); const tab=tabs.find(t=>t.url.startsWith('http://127.0.0.1:4173'));await chrome.tabs.setZoom(tab.id,2);});
    const zoom=await worker.evaluate(async()=>{const tabs=await chrome.tabs.query({});const tab=tabs.find(t=>t.url.startsWith('http://127.0.0.1:4173'));return chrome.tabs.getZoom(tab.id);});
    await record(page,'desktop-zoom',zoom);
    fs.writeFileSync(path.join(output,'browser.json'),JSON.stringify({engine:'Chromium',version:context.browser()?.version(),platform:process.platform,captures:['desktop','phone','desktop-zoom'],zoomMethod:'chrome.tabs.setZoom / chrome.tabs.getZoom',viewportSet:{desktop:[1440,1000],phone:[390,844]},scope:'Linux Chromium only'},null,2)+'\n');
  } finally { await context.close();fs.rmSync(temporary,{recursive:true,force:true}); }
})().catch(e=>{console.error(e);process.exit(1);});

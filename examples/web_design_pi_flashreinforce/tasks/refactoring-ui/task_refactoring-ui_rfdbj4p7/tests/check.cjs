const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {createRequire} = require('node:module');
const app = process.env.APP_DIR;
const {chromium} = createRequire(path.join(app, 'package.json'))('playwright');
const log = process.env.VERIFIER_LOG_DIR;
const scores = {keyboard_context:[], confirmation_context:[], dialog_presentation:[]};
let integrity = true, browser, server;
const original = {collections:[{id:'research', name:'Research notes'}, {id:'handbook', name:'Team handbook'}],
  documents:Array.from({length:10}, (_,i)=>({id:`doc-${i+1}`,title:`Document ${i+1}`,collectionId:i<7?'research':'handbook'}))};
const alternate = {collections:[{id:'field-72',name:'Field interviews – Malmö'}, {id:'plan-29',name:'Planning & drafts'}],
  documents:Array.from({length:7}, (_,i)=>({id:`paper-${i}`,title:`Paper ${i}`,collectionId:i<5?'field-72':'plan-29'}))};
const esc = s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
const assert = (value, message)=>{if(!value) throw Error(message);};
const sleep = ms=>new Promise(r=>setTimeout(r,ms));
async function settled(page) {
  await page.evaluate(async()=>{
    const finite=document.getAnimations().filter(a=>Number.isFinite(a.effect?.getComputedTiming().endTime));
    await Promise.all(finite.map(a=>a.finished.catch(()=>{})));
  });
}
function modal(page) {return page.locator('dialog[open]:visible, [role="dialog"]:visible, [role="alertdialog"]:visible, .delete-dialog:visible').last();}
async function trigger(page, collection) {
  const named=page.getByRole('button',{name:new RegExp(`(?=.*(?:delete|remove))(?=.*${esc(collection.name)})`,'i'),includeHidden:true});
  if(await named.count()===1) return named;
  let ancestor=page.getByText(collection.name,{exact:true}).first();
  for(let i=0;i<4;i++) {
    ancestor=ancestor.locator('..');
    const buttons=ancestor.getByRole('button',{name:/delete|remove/i});
    if(await buttons.count()===1) return buttons;
  }
  throw Error('No meaningful collection action found');
}
function cancel(panel) {return panel.getByRole('button',{name:/cancel|keep|never mind|go back/i}).first();}
function confirm(panel) {return panel.getByRole('button',{name:/delete|remove/i}).first();}
async function total(page) {
  const candidates=page.getByText(/All documents\s*\d+/i);
  const text=await candidates.last().innerText();
  return Number(text.match(/All documents\s*(\d+)/i)?.[1]);
}
async function contents(page, data, remaining=data.collections) {
  const names=await Promise.all(remaining.map(c=>page.getByText(c.name,{exact:true}).count()));
  const counts=await Promise.all(remaining.map(async c=>{
    let node=page.getByText(c.name,{exact:true}).first();
    const count=data.documents.filter(d=>d.collectionId===c.id).length;
    for(let i=0;i<4;i++) {node=node.locator('..'); if(new RegExp(`\\b${count}\\s+documents?\\b`,'i').test(await node.innerText())) return true;}
    return false;
  }));
  return names.every(n=>n>0) && counts.every(Boolean) && await total(page)===data.documents.length;
}
async function start(page,data,heldout) {
  await page.setViewportSize({width:1280,height:900});
  await page.unrouteAll({behavior:'wait'});
  if(heldout) await page.route('**/data/library.json',route=>route.fulfill({json:data}));
  await page.goto('http://127.0.0.1:4173',{timeout:15000});
  await page.getByText(data.collections[0].name,{exact:true}).first().waitFor();
  if(!await contents(page,data)) integrity=false;
}
async function open(page,c) {
  const button=await trigger(page,c);
  await button.focus();
  await page.keyboard.press('Enter');
  await modal(page).waitFor();
  await settled(page);
  return {button,panel:modal(page)};
}
async function inside(panel, allowChrome=false) {return panel.evaluate((el, chrome)=>el.contains(document.activeElement) || (chrome && document.activeElement===document.body && el.matches('dialog:modal')),allowChrome);}
async function eventually(predicate) {
  for(let i=0;i<100;i++){if(await predicate())return true;await sleep(50);}
  return false;
}
async function gone(panel) {await panel.waitFor({state:'hidden',timeout:5000});}
async function sensibleFocus(page,remaining) {
  return page.evaluate(names=>{
    const a=document.activeElement;
    if(!a || !a.isConnected || ['BODY','HTML','MAIN'].includes(a.tagName) || a.closest('dialog,[role="dialog"],[role="alertdialog"]')) return false;
    if(!a.getClientRects().length) return false;
    const container=a.closest('#collection-list, [role="list"], [role="region"][aria-label*="Collection"], article, li, ul, ol, tbody, table, section, [data-collection-id]');
    return Boolean(container && (names.length===0 || names.some(n=>container.textContent.includes(n)))) || /^collections$/i.test(a.textContent.trim());
  },remaining.map(c=>c.name));
}
async function check(metric, name, body) {
  try {await body(); scores[metric].push(1); console.log('PASS',metric,name);}
  catch(e) {scores[metric].push(0); console.log('FAIL',metric,name, e.message);}
}
// All checks below observe the rendered app. No implementation, modal library,
// exact prose, CSS selector, animation duration or focus-trap algorithm is prescribed.
async function suite(page,data,heldout) {
  const fresh=()=>start(page,data,heldout), first=data.collections[0];
  // accessibility-depth / Focus Management: "Modal opens | Focus first element inside modal".
  // 2.1: "Focus must be visible". Accept native outlines, shadows, or changed borders.
  await check('keyboard_context','entry and visible focus',async()=>{
    await fresh(); const {panel}=await open(page,first);
    assert(await inside(panel),'Focus did not enter the confirmation');
    assert(await panel.evaluate(el=>{
      const a=document.activeElement, s=getComputedStyle(a);
      const obvious=(s.outlineStyle!=='none' && parseFloat(s.outlineWidth)>0) || s.boxShadow!=='none';
      if(obvious) return true;
      const focused=[s.borderColor,s.backgroundColor,s.textDecorationLine];
      a.blur(); const t=getComputedStyle(a); const plain=[t.borderColor,t.backgroundColor,t.textDecorationLine]; a.focus();
      return focused.some((v,i)=>v!==plain[i]);
    }),'No visible focus indicator');
  });
  // accessibility-depth / 2.1: "Modal dialogs should trap focus inside".
  // Exercise more than one complete cycle in each direction, including repeated opens.
  for(const reverse of [false,true]) await check('keyboard_context',reverse?'reverse containment':'forward containment',async()=>{
    await fresh();
    for(let round=0;round<2;round++) {
      const {button,panel}=await open(page,first);
      const actions=panel.locator('button, a[href], input, select, textarea, [tabindex="0"]');
      await actions.first().focus();
      const seen=new Set();
      const n=await actions.count();
      for(let i=0;i<2*n+3;i++) {
        await page.keyboard.press(reverse?'Shift+Tab':'Tab');
        // Native modal dialogs may move to browser chrome at the page boundary,
        // represented by BODY. The browser still makes background page controls inert.
        assert(await inside(panel,true),'Tab reached the background');
        seen.add(await panel.evaluate(el=>[...el.querySelectorAll('*')].indexOf(document.activeElement)));
      }
      assert(seen.size>=Math.min(n,2),'Focus is stuck on one action');
      await cancel(panel).click(); await gone(panel);
      // A native close event can run after the open attribute is removed.
      // Let restoration finish before issuing another user interaction.
      await eventually(()=>button.evaluate(el=>el===document.activeElement));
    }
  });
  // accessibility-depth / 2.1: "Escape | Close modals, dropdowns, cancel actions";
  // Focus Management: "Modal closes | Return focus to trigger element".
  for(const escape of [true,false]) await check('keyboard_context',escape?'Escape restores context':'Cancel restores context',async()=>{
    await fresh();
    for(const c of [...data.collections].reverse()) {
      const {button,panel}=await open(page,c);
      if(escape) await page.keyboard.press('Escape'); else {await cancel(panel).focus();await page.keyboard.press('Space');}
      // Any deletion through dismissal violates the user's existing local semantics.
      if(!await contents(page,data)) integrity=false;
      await gone(panel);
      assert(await eventually(()=>button.evaluate(el=>el===document.activeElement)),'Dismissal lost the invoking trigger');
    }
  });
  // accessibility-depth / Robust: "Unique IDs", "Proper nesting", "Better: just use <button>".
  // Screen Reader Considerations: "Provide Context". Accept dialog or alertdialog,
  // native or correctly implemented ARIA buttons, and varied meaningful wording.
  await check('confirmation_context','dialog and action semantics',async()=>{
    await fresh(); const {panel}=await open(page,first);
    const named=page.getByRole('dialog',{name:/\S/}).or(page.getByRole('alertdialog',{name:/\S/}));
    assert(await named.count()>0,'Dialog lacks an accessible role/name');
    const text=await panel.innerText(), count=data.documents.filter(d=>d.collectionId===first.id).length;
    assert(text.includes(first.name) && new RegExp(`\\b${count}\\b`).test(text),'Collection context missing');
    assert(await cancel(panel).count() && await confirm(panel).count(),'Meaningful confirmation actions missing');
    assert(await page.evaluate(()=>{
      const ids=[...document.querySelectorAll('[id]')].map(el=>el.id);
      return new Set(ids).size===ids.length && ![...document.querySelectorAll('[tabindex]')].some(el=>el.tabIndex>0) && !document.querySelector('button button,button a,a button');
    }),'Invalid control semantics or focus order');
  });
  // accessibility-depth / Focus Management: "Item deleted | Focus previous/next item or container".
  // Understandable: "Confirm destructive actions". Confirm using both native activation keys.
  for(const last of [false,true]) await check('confirmation_context',last?'last deletion context':'surviving deletion context',async()=>{
    await fresh(); let remaining=[...data.collections];
    const targets=last?remaining:[first];
    for(const c of targets) {
      const {panel}=await open(page,c);
      if(!await contents(page,data,remaining)) integrity=false;
      await confirm(panel).focus(); await page.keyboard.press(last?'Space':'Enter');
      await gone(panel); remaining=remaining.filter(item=>item.id!==c.id);
      if(await page.getByText(c.name,{exact:true}).count() || !await contents(page,data,remaining)) integrity=false;
      const restored=await eventually(()=>sensibleFocus(page,remaining));
      if(!last || remaining.length===0) assert(restored,'Deletion left focus outside the surviving collection context');
    }
  });
  // advanced-patterns / Modal Sizing: "Confirmation dialog | 400-500px | Auto (minimal)".
  // Tolerance is for browser subpixel rounding only; neither form nor content modal ranges apply.
  await check('dialog_presentation','desktop confirmation width',async()=>{
    await fresh(); const {panel}=await open(page,first); const box=await panel.boundingBox();
    assert(box.width>=399.5 && box.width<=500.5,'Confirmation is not within the confirmation width range');
  });
  // Same "Auto (minimal)" rule plus Mobile-First principles. Check unused space,
  // viewport overflow and accessible actions; no prescribed height or gutter size.
  await check('dialog_presentation','content height and narrow viewport',async()=>{
    await fresh(); const {panel}=await open(page,first);
    assert(await panel.evaluate(el=>{
      const p=el.getBoundingClientRect(), s=getComputedStyle(el);
      const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);let text,bottom=p.top;
      while(text=walker.nextNode()){if(!text.textContent.trim())continue;const r=document.createRange();r.selectNodeContents(text);for(const b of r.getClientRects())bottom=Math.max(bottom,b.bottom);}
      for(const control of el.querySelectorAll('button,input,select,textarea')) bottom=Math.max(bottom,control.getBoundingClientRect().bottom);
      return p.bottom-bottom <= Math.max(parseFloat(s.paddingBottom)||0,32)*2+32;
    }),'Large unused fixed-height space');
    await page.setViewportSize({width:320,height:720});
    await settled(page);
    const b=await panel.boundingBox(); assert(b.x>=-.5 && b.x+b.width<=320.5,'Dialog overflows mobile viewport');
    for(const action of [cancel(panel),confirm(panel)]) {
      await action.scrollIntoViewIfNeeded(); const r=await action.boundingBox();
      assert(r && r.x>=0 && r.x+r.width<=321 && r.y>=0 && r.y+r.height<=721,'Mobile action is offscreen');
    }
    await page.setViewportSize({width:1280,height:900});
  });
  // advanced-patterns / Backdrop uses a tint OR blur (example, not exact opacity).
  // SKILL / Depth: "large = floating (modals, dropdowns)"; allow other depth cues.
  await check('dialog_presentation','backdrop and elevation',async()=>{
    await fresh(); const {panel}=await open(page,first);
    assert(await panel.evaluate(el=>{
      const alpha=s=>{const m=s.match(/[\d.]+/g);return m?.length===4?Number(m[3]):s==='transparent'?0:1;};
      let backdrop=false;
      if(el.tagName==='DIALOG' && el.matches(':modal')) {const s=getComputedStyle(el,'::backdrop');backdrop=alpha(s.backgroundColor)>0 || s.backdropFilter!=='none';}
      for(let a=el.parentElement;a && a!==document.body;a=a.parentElement){const s=getComputedStyle(a),b=a.getBoundingClientRect();if(b.width>=innerWidth*.9 && b.height>=innerHeight*.9 && (alpha(s.backgroundColor)>0 || s.backdropFilter!=='none'))backdrop=true;}
      const s=getComputedStyle(el);
      const depth=s.boxShadow!=='none' || s.filter.includes('drop-shadow') || (parseFloat(s.borderTopWidth)>0 && s.borderTopColor!==s.borderBottomColor);
      return backdrop && depth;
    }),'Modal lacks visible separating backdrop/elevation');
  });
  // advanced-patterns / Button Hierarchy: "One primary action per view";
  // "Danger: Red but not screaming (bg-red-600 for confirm, text-red-600 for trigger)".
  // Compare rendered fill prominence, not example colors/classes or exact saturation.
  await check('dialog_presentation','destructive action hierarchy',async()=>{
    await fresh(); const {panel}=await open(page,first);
    const cancelHandle=await cancel(panel).elementHandle(), confirmHandle=await confirm(panel).elementHandle(), triggerHandle=await (await trigger(page,first)).elementHandle();
    assert(await panel.evaluate((el,{quiet,strong,trigger})=>{
      const rgba=c=>{const a=c.match(/[\d.]+/g)?.map(Number)||[0,0,0,0];return [...a.slice(0,3),a.length>3?a[3]:1];};
      const fill=el=>{const a=rgba(getComputedStyle(el).backgroundColor);if(a[3]===1)return a.slice(0,3);const under=el.parentElement?fill(el.parentElement):[255,255,255];return a.slice(0,3).map((v,i)=>v*a[3]+under[i]*(1-a[3]));};
      const distance=(a,b)=>Math.sqrt(a.reduce((n,v,i)=>n+(v-b[i])**2,0))/442;
      const base=fill(el),primary=fill(strong),q=fill(quiet),t=fill(trigger);
      const row=trigger.closest('article,li,[data-collection-id]')||trigger.parentElement;
      return primary[0]>primary[1] && primary[0]>primary[2] && distance(primary,base)>distance(q,base)+.02 && distance(primary,base)>distance(t,fill(row))+.02;
    },{quiet:cancelHandle,strong:confirmHandle,trigger:triggerHandle}),'Secondary actions compete with destructive confirmation');
  });
}
(async()=>{
  try {
    server=spawn('npm',['start'],{cwd:app,env:{...process.env,PORT:'4173'},stdio:['ignore','pipe','pipe'],detached:true});
    const stream=fs.createWriteStream(path.join(log,'server.log'));
    server.stdout.pipe(stream);server.stderr.pipe(stream);
    let ready=false;
    for(let i=0;i<150;i++){try{if((await fetch('http://127.0.0.1:4173')).ok){ready=true;break;}}catch{}await sleep(100);}
    assert(ready,'Application server did not start');
    browser=await chromium.launch({headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
    const page=await browser.newPage({viewport:{width:1280,height:900},reducedMotion:'reduce'});
    page.setDefaultTimeout(5000);
    page.on('pageerror',e=>console.log('APP ERROR',e.message));
    for(const [data,heldout] of [[original,false],[alternate,true]]) await suite(page,data,heldout);
  } catch(e) {console.log(e.stack);integrity=false;}
  finally {
    if(browser) await browser.close();
    if(server?.pid) try{process.kill(-server.pid,'SIGTERM');}catch{}
    const result=Object.fromEntries(Object.entries(scores).map(([key,v])=>[key,integrity&&v.length?v.reduce((a,b)=>a+b,0)/v.length:0]));
    console.log('PRESERVATION',integrity,'REWARD',JSON.stringify(result));
    fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(result)+'\n');
  }
})();

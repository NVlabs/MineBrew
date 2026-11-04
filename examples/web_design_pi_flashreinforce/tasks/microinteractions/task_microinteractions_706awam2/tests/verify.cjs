const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {createHash} = require('node:crypto');
const APP = process.env.APP_DIR || '/app/recipe-board';
const {chromium} = require(process.env.BROWSER_MODULE || path.join(APP, 'node_modules/playwright'));
const expected = require('./data-hashes.json');
const reward = {feature_learning:0, recoverable_actions:0, remembered_experience:0};
const checks = {};
let browser, server;
const origin = 'http://127.0.0.1:3137';
const titles = ['Lemon lentil soup','Sheet-pan salmon','Sesame noodles','Black bean tacos'];
function assert(ok, message) {if (!ok) throw Error(message);}
async function scenario(name, fn) {
  try {await fn(); checks[name] = true; console.log('PASS', name); return true;}
  catch(e) {checks[name] = false; console.log('FAIL', name, e.stack); return false;}
}
let householdSerial = 0;
async function pageFor(profile) {
  const context = await browser.newContext({viewport:{width:1100,height:1400}, reducedMotion:'reduce'});
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const seeds=JSON.parse(fs.readFileSync(path.join(APP,'data/profiles.json')));
  const alias=`household-${++householdSerial * 17}`;
  await context.route('**/data/profiles.json',route=>route.fulfill({json:{...seeds,[alias]:seeds[profile]}}));
  await page.goto(`${origin}/?profile=${encodeURIComponent(alias)}`);
  await ready(page);
  return {page, context};
}
async function ready(p) {await p.getByRole('heading', {name:/recipe board/i,includeHidden:true}).waitFor({state:'attached',timeout:10000}); await p.waitForLoadState('networkidle');}
async function reload(p) {await p.reload(); await ready(p);}
async function nav(p, label) {
  const re = new RegExp(`^${label}$`, 'i');
  let target = p.getByRole('button',{name:re});
  if (!await target.count()) target = p.getByRole('link',{name:re});
  await target.first().click();
}
async function remount(p) {await nav(p,'Search'); await p.getByRole('textbox').or(p.getByRole('searchbox')).first().waitFor(); await nav(p,'Board'); await ready(p);}
// Recognize explanatory UI by its rendered instructions, not a storage key, CSS class,
// exact copy, or whether the author chose a modal, tooltip, banner, or inline note.
async function coaching(p) {
  return p.evaluate(() => {
    const visible = e => {const s=getComputedStyle(e), r=e.getBoundingClientRect(); return s.display!=='none' && s.visibility!=='hidden' && r.width>0 && r.height>0;};
    const explanation = s => /(?:drag|grab|rearrang|reorder|move)/i.test(s) && /(?:recipe|card)/i.test(s);
    const elements = [...document.querySelectorAll('[role="dialog"],[role="note"],[role="tooltip"],aside,section,p')].filter(visible);
    const notes = elements.filter(e => explanation(e.innerText));
    return {present:notes.length>0, text:notes.map(e=>e.innerText).join('\n'), blocking:notes.some(e=>e.closest('[aria-modal="true"],dialog[open]')), words:notes.map(e=>e.innerText.trim()).join(' ').split(/\s+/).length, dismissible:notes.filter(e=>e.querySelector('button')).length};
  });
}
// Progressive Reduction: 'removing scaffolding as users demonstrate mastery'.
// Accept disappearance, a modal becoming passive, or any reduction in rendered
// explanatory material/controls; no mandated stages, counts, or exact language.
function streamlined(first,later) {return !later.present || (first.blocking && !later.blocking) || later.words<first.words || later.dismissible<first.dismissible;}
async function dismiss(p) {
  for (let attempt=0; attempt<3; attempt++) {
    if (!(await coaching(p)).present) return;
    const candidates = p.getByRole('button', {name:/don['’]?t show|do not show|got it|dismiss|hide.*(?:tip|hint|coach)|close|understood|skip|no thanks|okay|^ok$|^done$|×/i});
    let clicked=false;
    for (const candidate of await candidates.all()) if (await candidate.isVisible()) {await candidate.click(); clicked=true; break;}
    if (!clicked) {await p.keyboard.press('Escape'); break;}
  }
}
async function order(p) {
  return p.evaluate(names => {
    return names.map(name => {
      const headings=[...document.querySelectorAll('main h2,main h3,main [role="heading"]')];
      let e=headings.find(h=>h.textContent.trim()===name);
      if (!e) e=[...document.querySelectorAll('main *')].find(h=>h.children.length===0 && h.textContent.trim()===name);
      const r=e?.getBoundingClientRect();
      return {name,y:r?.top ?? Infinity,x:r?.left ?? Infinity};
    }).filter(e=>Number.isFinite(e.y)).sort((a,b)=>a.y-b.y||a.x-b.x).map(e=>e.name);
  },titles);
}
async function card(p, name) {
  let heading=p.getByRole('heading',{name,exact:true});
  if (!await heading.count()) heading=p.getByText(name,{exact:true});
  return heading.first().locator('xpath=ancestor::*[self::article or self::li or @data-recipe-id][1]');
}
async function moveButton(p, name, direction) {
  const c = await card(p,name);
  if (await c.count()) await c.hover();
  const words= direction==='up' ? /(?:move.*up|up.*move|^up$|↑)/i : /(?:move.*down|down.*move|^down$|↓)/i;
  let button = c.getByRole('button',{name:words});
  if (!await button.count()) button = p.getByRole('button', {name: new RegExp(`(?:move.*${direction}.*${name}|move.*${name}.*${direction})`,'i')});
  assert(await button.count(),`No visible ${direction} alternative for ${name}`);
  await button.first().focus();
  assert(await button.first().isVisible() && await button.first().isEnabled(), 'Move alternative unavailable');
  await button.first().click();
}
async function changedOrder(p,before) {
  for(let i=0;i<50;i++) {const now=await order(p); if(now.join('|')!==before.join('|')) return; await p.waitForTimeout(100);}
  throw Error('Order never changed');
}
async function moveDown(p) {
  const before = await order(p); assert(before.length===4,'Missing recipes');
  await moveButton(p,before[0],'down');
  await changedOrder(p,before);
  const after=await order(p);
  assert(after.join('|') === [before[1],before[0],...before.slice(2)].join('|'), 'Move down did not reorder adjacent cards');
  return {before,after};
}
async function gesture(p) {
  const before=await order(p);
  const first=await card(p,before[0]), second=await card(p,before[1]);
  await first.hover();
  let handle=first.getByRole('button',{name:/drag|rearrang|reorder|grab/i});
  if (!await handle.count()) handle=first.locator('[draggable="true"], [aria-roledescription*="drag"], .drag-handle');
  if (!await handle.count()) handle=first;
  const a=await handle.first().boundingBox(), b=await second.boundingBox();
  assert(a && b,'Pointer surface missing');
  await p.mouse.move(a.x+a.width/2,a.y+a.height/2);
  await p.mouse.down();
  await p.mouse.move(b.x+b.width/2,b.y+b.height/2,{steps:12});
  await p.mouse.up();
  await changedOrder(p,before);
  const after=await order(p);
  assert(after.length===4 && after.join('|')!==before.join('|'), 'Pointer reorder broken');
  return after;
}
async function snapshot(p) {
  // No implementation storage contract: compare persisted experience after a round trip
  // which restores the order. Visit metadata is removed from the
  // comparison; JSON, scalar flags, cookies, event logs, and IndexedDB all work.
  return p.evaluate(async () => {
    function normalize(v) {
      if (Array.isArray(v)) return v.map(normalize);
      if (v && typeof v==='object') return Object.fromEntries(Object.keys(v).sort().filter(k=>!/^appVisits$/i.test(k)).map(k=>[k,normalize(v[k])]));
      return v;
    }
    const result={};
    for(const key of Object.keys(localStorage).sort()) {
      if (/^appVisits$/i.test(key)) continue;
      let value=localStorage.getItem(key); try{value=JSON.parse(value);}catch{}
      result[key]=normalize(value);
    }
    result['browser-cookies']=document.cookie;
    result['indexed-databases']={};
    for (const {name} of await indexedDB.databases()) {
      const db=await new Promise((resolve,reject)=>{const req=indexedDB.open(name);req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);});
      const records={};
      for(const storeName of [...db.objectStoreNames].sort()) records[storeName]=await new Promise((resolve,reject)=>{
        const req=db.transaction(storeName).objectStore(storeName).getAll();req.onsuccess=()=>resolve(normalize(req.result));req.onerror=()=>reject(req.error);
      });
      db.close(); result['indexed-databases'][name]=records;
    }
    return JSON.stringify(result);
  });
}
// Track the values changed by actions, allowing unrelated view/help metadata to
// change on reopening. The experience can be a counter, flag, log, or another shape.
function leaves(json) {
  const found = new Map();
  function walk(value, keys) {
    if(value && typeof value==='object' && Object.keys(value).length) {
      for(const key of Object.keys(value)) walk(value[key],[...keys,key]);
    } else found.set(JSON.stringify(keys),JSON.stringify(value));
  }
  walk(JSON.parse(json),[]); return found;
}
function actionPaths(before,after) {
  const a=leaves(before), b=leaves(after);
  return [...b.keys()].filter(key=>a.get(key)!==b.get(key));
}
function retainsEvidence(paths,before,after) {
  const a=leaves(before), b=leaves(after);
  return paths.some(key=>a.get(key)!==undefined && a.get(key)===b.get(key));
}
async function openHelp(p) {
  let help=p.getByRole('button',{name:/^help\b|^\?$/i});
  if (!await help.count()) help=p.getByRole('link',{name:/^help\b|^\?$/i});
  if (!await help.count()) help=p.locator('summary').filter({hasText:/help/i});
  assert(await help.count(),'No help entry point');
  await help.first().click();
  if ((await coaching(p)).present) return;
  const item=p.getByRole('button',{name:/rearrang|reorder|mov.*(?:card|recipe)|arrang/i}).or(p.getByRole('menuitem',{name:/rearrang|reorder|mov.*(?:card|recipe)|arrang/i})).or(p.getByRole('link',{name:/rearrang|reorder|mov.*(?:card|recipe)|arrang/i}));
  for (const e of await item.all()) if (await e.isVisible()) {await e.click(); return;}
  throw Error('Help has no route to rearranging explanation');
}
async function awaitCoaching(p) {
  for(let i=0;i<100;i++) {const state=await coaching(p); if(state.present) return state; await p.waitForTimeout(100);}
  return coaching(p);
}
async function recovery(profile) {
  const {page:p,context}=await pageFor(profile);
  try {
    await dismiss(p);
    // Derive experience paths through an order-preserving pair of real actions,
    // then establish a distinct saved order before asking for Help.
    const original=await order(p), initial=await snapshot(p);
    await moveDown(p); await moveButton(p,original[0],'up');
    const experience=actionPaths(initial,await snapshot(p));
    await moveDown(p);
    await reload(p); await dismiss(p);
    const before=await order(p), saved=await snapshot(p);
    await openHelp(p);
    assert((await awaitCoaching(p)).present,'Help did not resurface useful instructions');
    await dismiss(p);
    assert((await order(p)).join('|')===before.join('|'),'Help reset the order');
    assert(retainsEvidence(experience,saved,await snapshot(p)),'Help erased action experience');
    await moveDown(p);
    const after=await gesture(p);
    await reload(p); await dismiss(p);
    assert((await order(p)).join('|')===after.join('|'),'Reordering through recovered help did not persist');
  } finally {await context.close();}
}
(async()=>{
  try {
    server=spawn('npm',['start'],{cwd:APP,env:{...process.env,PORT:'3137'},detached:true,stdio:['ignore','pipe','pipe']});
    server.stderr.on('data',x=>console.log('server:',x.toString()));
    for(let i=0;i<100;i++) {try{if((await fetch(origin)).ok) break;}catch{} await new Promise(r=>setTimeout(r,100));}
    browser=await chromium.launch({headless:true,args:['--no-sandbox']});
    // Preservation gate: user-protected imports, intact catalogue/search, both base
    // input methods for novices AND experts. This gate contains no learning policy.
    const intact=await scenario('preservation',async()=>{
      for (const [file,hash] of Object.entries(expected)) assert(createHash('sha256').update(fs.readFileSync(path.join(APP,file))).digest('hex')===hash,`Protected import changed: ${file}`);
      for (const id of ['new-household','frequent-rearranger']) {
        const {page:p,context}=await pageFor(id);
        try {
          await dismiss(p);
          await moveDown(p);
          const after=await gesture(p);
          await reload(p); await dismiss(p);
          assert((await order(p)).join('|')===after.join('|'),'Saved order lost');
          await nav(p,'Search');
          await p.getByRole('searchbox').or(p.getByRole('textbox')).first().fill('sesame');
          await p.getByRole('button',{name:/find recipes|^search$/i}).last().click();
          await p.getByText('Sesame noodles',{exact:true}).waitFor();
          assert(!(await p.getByText('Sheet-pan salmon',{exact:true}).isVisible()),'Search filtering broken');
        } finally {await context.close();}
      }
    });
    // loops-modes: "Track per-feature, not globally." No fixed table cutoff imposed.
    const novice=await scenario('new-feature-despite-search',async()=>{
      const {page:p,context}=await pageFor('search-regular');
      try {assert((await coaching(p)).present,'A new rearranger with a large search history gets no introduction');} finally {await context.close();}
    });
    // loops-modes: "Test the 100th use"; a passive affordance may remain, while
    // automatic blocking beginner scaffolding must recede for this established user.
    const expert=await scenario('hundredth-imported-use',async()=>{
      const newcomer=await pageFor('new-household');
      const first=await coaching(newcomer.page); await newcomer.context.close();
      const {page:p,context}=await pageFor('frequent-rearranger');
      try {
        assert(streamlined(first,await coaching(p)),'Expert still receives the full beginner scaffolding');
        await moveDown(p);
        await remount(p); assert(streamlined(first,await coaching(p)),'Navigation replays expert scaffolding');
        await reload(p); assert(streamlined(first,await coaching(p)),'Reload replays expert scaffolding');
      } finally {await context.close();}
    });
    const grown=await scenario('first-tenth-hundredth-actions',async()=>{
      const {page:p,context}=await pageFor('new-household');
      try {
        const first=await coaching(p);
        assert(first.present,'First use lacks discoverable coaching');
        await dismiss(p);
        for(let i=0;i<100;i++) {
          const names=await order(p);
          if(i%2===0) await moveButton(p,names[0],'down'); else await moveButton(p,names[1],'up');
          if(i===9) {await remount(p); console.log('Tenth-use presentation',await coaching(p)); await dismiss(p);}
        }
        await remount(p); assert(streamlined(first,await coaching(p)),'Learned user has unchanged scaffolding after navigation');
        await reload(p); assert(streamlined(first,await coaching(p)),'Learned user has unchanged scaffolding after reload');
      } finally {await context.close();}
    });
    // loops-modes: "Provide a way back" and "Never degrade core functionality."
    const recoverNew=await scenario('dismissed-novice-help',()=>recovery('new-household'));
    const recoverExpert=await scenario('experienced-help',()=>recovery('frequent-rearranger'));
    // "Use counter | Track trigger count per user" / "Behavior-based | Detect user
    // competence from actions". Experience is observed via persisted change following
    // two successful moves that restore order, contrasted with mere remount/reload.
    const learned=await scenario('persisted-action-experience',async()=>{
      const {page:p,context}=await pageFor('new-household');
      try {
        await dismiss(p);
        const start=await order(p), before=await snapshot(p);
        await moveDown(p); await moveButton(p,start[0],'up');
        assert((await order(p)).join('|')===start.join('|'),'Round trip did not restore order');
        const after=await snapshot(p);
        const experience=actionPaths(before,after);
        assert(experience.length>0,'Successful actions left no persisted experience');
        await remount(p); await reload(p);
        assert(retainsEvidence(experience,after,await snapshot(p)),'Reopening lost action experience or counted visits as actions');
      } finally {await context.close();}
    });
    // "Explicit | Let user dismiss scaffolding"; user asks about repeated reopening.
    const dismissed=await scenario('persistent-profile-dismissal',async()=>{
      const {page:p,context}=await pageFor('new-household');
      try {
        assert((await coaching(p)).present,'No introduction to deliberately dismiss');
        await dismiss(p);
        await remount(p); assert(!(await coaching(p)).present,'Dismissal lost on navigation');
        await reload(p); assert(!(await coaching(p)).present,'Dismissal lost on reload');
        await p.goto(`${origin}/?profile=search-regular`); await ready(p);
        assert((await coaching(p)).present,'Dismissal in one household silenced another beginner');
      } finally {await context.close();}
    });
    if(intact) {
      reward.feature_learning=(Number(novice)+Number(expert)+Number(grown))/3;
      reward.recoverable_actions=(Number(recoverNew)+Number(recoverExpert))/2;
      reward.remembered_experience=(Number(learned)+Number(dismissed))/2;
    }
  } catch(e) {console.log('FATAL',e.stack);}
  finally {
    if(browser) await browser.close();
    if(server?.pid) {try {process.kill(-server.pid,'SIGTERM');} catch {}}
    fs.writeFileSync('/logs/verifier/reward.json',JSON.stringify(reward)+'\n');
    fs.writeFileSync('/logs/verifier/checks.json',JSON.stringify(checks,null,2)+'\n');
    console.log(reward);
  }
})();

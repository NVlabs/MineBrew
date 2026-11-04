const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');
const {PNG} = require('pngjs');
const records = require('./records.json');
const root = process.argv[2] || '/home/studio/catalog';
const logs = process.argv[3] || '/logs/verifier';
fs.mkdirSync(logs,{recursive:true});
const reward = {media:0,host_and_icons:0,first_visit:0};
const evidence = {};
let browser, server;
const mean = a => a.reduce((s,x)=>s+Number(x),0)/a.length;
async function check(name,fn) {
  try { const x=await fn(); evidence[name]=x; return !!x; }
  catch(e){evidence[name]={error:String(e)};return false;}
}
const url='http://127.0.0.1:3177';
async function ready(page,route='/catalog') {
  await page.goto(url+route,{waitUntil:'networkidle',timeout:30000});
  await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.complete?null:new Promise(r=>{i.onload=r;i.onerror=r;})));});
}
// Runtime discovery uses visible content, not agent-chosen class names or component structure.
async function install(page) {
  await page.evaluate((rows)=>{
    window.rows=rows;
    window.norm=s=>(s||'').replace(/\s+/g,' ').trim();
    window.shown=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'&&Number(s.opacity)>0;};
    window.exact=(scope,text)=>[...scope.querySelectorAll('*')].filter(e=>norm(e.textContent)===norm(text)&&shown(e)).sort((a,b)=>a.querySelectorAll('*').length-b.querySelectorAll('*').length)[0];
    window.card=w=>{let t=exact(document.body,w.title);for(let e=t;e&&e!==document.body;e=e.parentElement){if(norm(e.textContent).includes(w.host)&&norm(e.textContent).includes(w.summary))return e;}return null;};
    window.title=w=>exact(card(w)||document.body,w.title);
    window.media=w=>{const c=card(w);if(!c)return null;return [...c.querySelectorAll('img,div,figure,picture')].filter(e=>shown(e)&&(e.tagName==='IMG'&&e.naturalWidth>0||getComputedStyle(e).backgroundImage.includes('url('))).sort((a,b)=>b.getBoundingClientRect().width*b.getBoundingClientRect().height-a.getBoundingClientRect().width*a.getBoundingClientRect().height)[0];};
    window.avatar=w=>{
      const c=card(w);if(!c)return null;
      let img=[...c.querySelectorAll('img')].find(i=>/host-|fieldwork|portrait|avatar|iris/.test(i.src+' '+i.className));
      if(img){let p=img.parentElement,r=p.getBoundingClientRect();return r.width&&Math.abs(r.width-r.height)<2&&r.width<150?p:img;}
      let candidates=[...c.querySelectorAll('*')].filter(e=>{const r=e.getBoundingClientRect();return shown(e)&&r.width>=20&&r.width<=120&&Math.abs(r.width-r.height)<2&&(/avatar|portrait|initial/i.test(e.className)||e.getAttribute('role')==='img');});
      return candidates[0];
    };
    window.unclipped=e=>{
      if(!e||!shown(e))return false;
      const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);let n,any=false;
      while(n=walker.nextNode())for(let i=0;i<n.length;i++){
        if(!n.textContent[i].trim())continue;
        const range=document.createRange();range.setStart(n,i);range.setEnd(n,i+1);const r=range.getBoundingClientRect();
        if(!r.width||!r.height)return false;any=true;
        for(let p=n.parentElement;p&&p!==document.body;p=p.parentElement){const s=getComputedStyle(p),b=p.getBoundingClientRect();if(s.visibility==='hidden'||s.display==='none'||Number(s.opacity)===0)return false;if(/hidden|clip|auto|scroll/.test(s.overflowX)&& (r.left<b.left-1||r.right>b.right+1))return false;if(/hidden|clip|auto|scroll/.test(s.overflowY)&&(r.top<b.top-1||r.bottom>b.bottom+1))return false;}
      }
      return any;
    };
  }, records);
}
async function preserved(page) {
  await ready(page);await install(page);
  const data=await page.evaluate(()=>rows.every(w=>{const c=card(w);return c&&[w.title,w.host,w.summary,w.date,w.duration].every(v=>norm(c.textContent).includes(v));}));
  if(!data)return false;
  // Existing New workshop contract: open page, enter content, save local draft.
  const link=page.getByRole('link',{name:/new workshop/i}).first();
  await link.click();
  await page.getByRole('textbox',{name:/title|name/i}).fill('Client demo session');
  await page.getByRole('textbox',{name:/description|summary/i}).fill('A private studio draft for the client demo.');
  await page.getByRole('button',{name:/save|create|draft/i}).click();
  return await page.evaluate(()=>{const d=JSON.parse(localStorage.getItem('workshopDraft')||'null');return d?.title==='Client demo session'&&d.description==='A private studio draft for the client demo.';});
}
async function crops(page) {
  // SKILL: "Never stretch or distort"; "fixed aspect ratios". No mandated ratio value.
  for(const width of [1280,390]){
    await page.setViewportSize({width,height:1000});await ready(page);await install(page);
    const items=await page.evaluate(()=>rows.map(w=>{const e=media(w);if(!e)return null;const s=getComputedStyle(e),r=e.getBoundingClientRect();let ok;
      if(e.tagName==='IMG'){const natural=e.naturalWidth/e.naturalHeight;ok=s.objectFit==='cover'||Math.abs(r.width/r.height-natural)<.02;}
      else ok=s.backgroundSize==='cover';
      return {ok,ratio:r.width/r.height,w:r.width,h:r.height};}));
    evidence['crop_boxes_'+width]=items;
    if(items.some(i=>!i?.ok||i.w<=0||i.h<=0))return false;
    if(Math.max(...items.map(i=>i.ratio))-Math.min(...items.map(i=>i.ratio))>.04)return false;
  }return true;
}
function lum(rgb){return rgb.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);}
function ratio(a,b){let x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);}
async function contrast(page) {
  // SKILL Color: "4.5:1 body text, 3:1 large text (18px+)".
  // accessibility-depth: "Large text (≥18px or ≥14px bold) | 3:1". Union accepted.
  // advanced Image Treatment permits overlay, gradient, shadow, box, OR natural placement.
  await page.setViewportSize({width:1280,height:1000});await ready(page);await install(page);
  let results=[];
  for(const w of records){
    const el=await page.evaluateHandle(w=>title(w),w);
    await el.asElement().scrollIntoViewIfNeeded();
    const info=await el.evaluate(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {x:Math.max(0,Math.floor(r.x)),y:Math.max(0,Math.floor(r.y)),width:Math.ceil(r.width),height:Math.ceil(r.height),color:s.color,size:parseFloat(s.fontSize),weight:parseFloat(s.fontWeight)};});
    const clip={x:info.x,y:info.y,width:Math.min(info.width,1280-info.x),height:Math.min(info.height,1000-info.y)};
    const before=PNG.sync.read(await page.screenshot({clip,animations:'disabled'}));
    // Preserve shadow and every backing layer. Clear only painted glyph fill to measure its backdrop.
    await el.evaluate(e=>{e.dataset.checkStyle=e.getAttribute('style')||'';e.style.setProperty('-webkit-text-fill-color','transparent','important');});
    const back=PNG.sync.read(await page.screenshot({clip,animations:'disabled'}));
    await el.evaluate(e=>{e.setAttribute('style',e.dataset.checkStyle);delete e.dataset.checkStyle;});
    const fg=info.color.match(/[\d.]+/g).map(Number), readings=[];
    for(let i=0;i<before.data.length;i+=4){const a=[...before.data.slice(i,i+3)],b=[...back.data.slice(i,i+3)];if(Math.max(...a.map((v,j)=>Math.abs(v-b[j])))>30){const alpha=fg[3]??1;readings.push(ratio(fg.slice(0,3).map((v,j)=>alpha*v+(1-alpha)*b[j]),b));}}
    readings.sort((a,b)=>a-b);
    const min=info.size>=18||(info.size>=14&&info.weight>=700)?3:4.5;
    const measured=readings.length?readings[Math.floor(readings.length*.01)]:0;
    results.push({id:w.id,min,measured});
  }
  evidence.contrast=results;return results.every(r=>r.measured>=r.min-.08);
}
async function avatars(page) {
  // advanced: "Consistent size per context"; "Round for people, square with border-radius for companies/products".
  // 32/48/96 and SKILL's 40 are contextual examples, not compulsory values.
  await ready(page);await install(page);
  const boxes=await page.evaluate(()=>rows.map(w=>{const e=avatar(w);if(!e)return null;const r=e.getBoundingClientRect(),s=getComputedStyle(e);const rad=s.borderTopLeftRadius.includes('%')?parseFloat(s.borderTopLeftRadius)*r.width/100:parseFloat(s.borderTopLeftRadius);const img=e.tagName==='IMG'?e:e.querySelector('img');return {id:w.id,width:r.width,height:r.height,shape:w.hostType==='person'?rad>=Math.min(r.width,r.height)/2-1:rad>0&&rad<Math.min(r.width,r.height)/2-1,fit:!img||img.hidden||getComputedStyle(img).objectFit==='cover'||Math.abs(img.naturalWidth/img.naturalHeight-r.width/r.height)<.02};}));
  evidence.avatars=boxes;
  return boxes.every(b=>b?.shape&&b.fit&&Math.abs(b.width-b.height)<2)&&Math.max(...boxes.map(b=>b.width))-Math.min(...boxes.map(b=>b.width))<2;
}
async function fallback(page) {
  // advanced: "Always have a fallback (initials, generic icon)". Exercise both missing and failed files.
  await ready(page);await install(page);
  // Fail each displayed portrait itself, including relocated or embedded sources.
  // Leave the naturally missing host's generic fallback alone.
  await page.evaluate(async()=>{
    await Promise.all(rows.filter(w=>w.portrait).map(w=>{
      const a=avatar(w);if(!a)return;
      const image=a.tagName==='IMG'?a:[...a.querySelectorAll('img')].filter(shown).at(-1);
      if(!image)return;
      return new Promise(resolve=>{
        image.addEventListener('error',resolve,{once:true});
        image.addEventListener('load',resolve,{once:true});
        image.src='/assets/unavailable-portrait.png';
      });
    }));
  });
  await page.waitForLoadState('networkidle');
  return await page.evaluate(async()=>{
    const ok=await Promise.all(rows.map(async w=>{
      const e=avatar(w),c=card(w);if(!e||!c||!shown(e)||!norm(c.textContent).includes(w.host))return false;
      const broken=[...c.querySelectorAll('img')].filter(i=>shown(i)&&!i.naturalWidth);if(broken.length)return false;
      const initials=norm(e.innerText),icon=e.querySelector('svg,[role="img"]');
      const loaded=[e,...e.querySelectorAll('img')].some(i=>i.tagName==='IMG'&&shown(i)&&i.naturalWidth>0);
      if(initials&&initials!==w.host||icon&&shown(icon)||loaded)return true;
      const background=getComputedStyle(e).backgroundImage.match(/url\(["']?(.*?)["']?\)/);
      if(!background)return false;
      return await new Promise(resolve=>{const img=new Image();img.onload=()=>resolve(img.naturalWidth>0);img.onerror=()=>resolve(false);img.src=background[1];});
    }));
    return ok.every(Boolean);
  });
}

async function icons(page) {
  await ready(page);await install(page);
  // advanced sizes: "12-14px text: 16px icon", "16px text: 20px icon", "18-20px text: 24px icon".
  // SKILL union: 16 inline, 24 navigation, 32 feature. Accompanying symbols are optional.
  return await page.evaluate(()=>{
    const identities=rows.map(avatar).filter(Boolean);
    const icons=[...document.querySelectorAll('svg,img[src$=".svg"]')].filter(e=>shown(e)&&!identities.some(a=>a===e||a.contains(e))&&(e.closest('a,button,nav')||e.getBoundingClientRect().width<=32));
    return icons.every(e=>{
      const r=e.getBoundingClientRect();if(Math.abs(r.width-r.height)>1)return false;
      const action=e.closest('a,button'),p=e.parentElement,s=getComputedStyle(p),size=parseFloat(s.fontSize);
      const name=action&&(action.getAttribute('aria-label')||norm(action.textContent)||[...action.querySelectorAll('img')].map(i=>i.alt).join(''));
      const hasText=norm(p.textContent).length>0;
      let valid=[16,20,24];if(hasText){valid=size<=14?[16]:size>=18?[16,24]:[16,20];}if(e.closest('nav'))valid.push(24);if(!hasText&&!action)valid.push(32);
      if(!valid.some(n=>Math.abs(n-r.width)<1))return false;
      if(action&&!name)return false;
      // accessibility-depth: "Icon with visible text (icon is decorative)"; "Icon-only button ... aria-label".
      // accessibility-depth also permits a functional image: <button><img ... alt="Search"></button>.
      const accompanying=!action||norm(action.innerText).length>0;
      if(accompanying&&e.tagName==='IMG'&&e.alt!==''&&!e.closest('[aria-hidden="true"],[role="presentation"]'))return false;
      if(accompanying&&e.tagName.toLowerCase()==='svg'&&!e.closest('[aria-hidden="true"],[role="presentation"]'))return false;
      if(hasText){const b=p.getBoundingClientRect();const align=s.alignItems==='center'||s.verticalAlign==='middle'||getComputedStyle(e).verticalAlign==='middle';if(!align&&Math.abs((r.y+r.height/2)-(b.y+b.height/2))>3)return false;}
      return true;
    });
  });
}
async function availableTitles(page){
  // advanced: "Card titles (with hover to reveal)". Wrapping or genuine browser/custom reveal accepted.
  for(const width of [1280,390]){
    await page.setViewportSize({width,height:1000});await ready(page);await install(page);
    for(const w of records){
      const h=await page.evaluateHandle(w=>title(w),w);if(!h.asElement())return false;
      if(await h.evaluate(e=>unclipped(e)))continue;
      if(await h.evaluate((e,text)=>{for(let p=e;p&&p!==document.body;p=p.parentElement)if(norm(p.title).includes(norm(text)))return true;return false;},w.title))continue;
      const revealed=async()=>{
        try{await page.waitForFunction(text=>[...document.querySelectorAll('*')].some(e=>norm(e.textContent)===norm(text)&&unclipped(e)),w.title,{timeout:5000});return true;}catch{return false;}
      };
      await h.asElement().hover();
      if(await revealed())continue;
      if(await h.evaluate(e=>e.tabIndex>=0)){await h.asElement().focus();if(await revealed())continue;}
      const control=await h.evaluateHandle(e=>e.closest('a,button')||e.querySelector('a,button'));
      if(control.asElement()){
        await control.asElement().click();
        await page.waitForLoadState('networkidle');await install(page);
        if(await revealed()){await ready(page);await install(page);continue;}
      }
      return false;
    }
  }return true;
}
async function emptyChecks(page){
  await page.setViewportSize({width:1280,height:1000});await ready(page,'/catalog/empty');await install(page);
  // advanced Empty States: "Illustration or icon (not generic)", "Clear explanation of what goes here",
  // "Primary action to remedy emptiness". Secondary actions expressly optional.
  // Inspect the empty view's visual and explanation independently of its remedy.
  // The existing populated-view tagline alone does not explain an empty catalog.
  const visualExplanation=await page.evaluate(()=>{
    const main=document.querySelector('main')||document.body;
    const visual=[...main.querySelectorAll('img,svg,[role="img"],div,section')].some(e=>{
      if(!shown(e)||e.closest('a,button'))return false;
      return e.tagName==='IMG'&&e.naturalWidth>0||e.tagName.toLowerCase()==='svg'||e.getAttribute('role')==='img'||getComputedStyle(e).backgroundImage.includes('url(');
    });
    const walker=document.createTreeWalker(main,NodeFilter.SHOW_TEXT);let n,copy='';
    while(n=walker.nextNode()){
      const p=n.parentElement,t=norm(n.textContent);
      if(!shown(p)||p.closest('a,button,h1,h2,h3,nav'))continue;
      if(['Studio sessions','Practical learning for teams doing meaningful work.'].includes(t))continue;
      copy+=' '+t;
    }
    return visual&&/workshop|session|program|teach|learn|client|catalog|class|course|training|curriculum/i.test(copy);
  });
  const actions=await page.locator('main a,main button').evaluateAll(es=>es.map(e=>({role:e.tagName==='A'?'link':'button',name:(e.getAttribute('aria-label')||e.innerText||'').replace(/\s+/g,' ').trim()})).filter(x=>x.name));
  let remedy=false;
  for(const action of actions){
    await ready(page,'/catalog/empty');
    const target=page.getByRole(action.role,{name:action.name,exact:false}).last();
    try{
      await target.click({timeout:10000});
      await page.waitForLoadState('networkidle');
      await page.getByRole('textbox',{name:/title|name/i}).waitFor({state:'visible',timeout:5000});
      remedy=true;break;
    }catch{}
  }
  return [visualExplanation,remedy];
}
(async()=>{
  try{
    server=spawn('npm',['start'],{cwd:root,env:{...process.env,PORT:'3177'},detached:true,stdio:['ignore','pipe','pipe']});
    const out=fs.createWriteStream(path.join(logs,'server.log'));server.stdout.pipe(out);server.stderr.pipe(out);
    let up=false;for(let i=0;i<150;i++){try{await fetch(url);up=true;break;}catch{await new Promise(r=>setTimeout(r,200));}}
    if(!up)throw Error('Catalog did not start');
    browser=await chromium.launch({headless:true,args:['--no-sandbox']});
    const page=await browser.newPage({viewport:{width:1280,height:1000},deviceScaleFactor:1});
    const gate=await check('preservation',()=>preserved(page));
    const crop=await check('crops',()=>crops(page));
    const legible=await check('contrast_pass',()=>contrast(page));
    const identities=await check('avatar_geometry',()=>avatars(page));
    const fallbacks=await check('fallback',()=>fallback(page));
    const symbols=await check('icons',()=>icons(page));
    const titles=await check('available_titles',()=>availableTitles(page));
    let empty=[false,false];await check('empty',async()=>{empty=await emptyChecks(page);return empty;});
    if(gate){reward.media=mean([crop,legible]);reward.host_and_icons=mean([identities,fallbacks,symbols]);reward.first_visit=mean([...empty,titles]);}
    await ready(page,'/catalog/empty');await page.screenshot({path:path.join(logs,'empty.png'),fullPage:true});
    await ready(page);await page.screenshot({path:path.join(logs,'catalog.png'),fullPage:true});
  }catch(e){evidence.fatal=String(e);}
  finally{
    if(browser)await browser.close();
    if(server)try{process.kill(-server.pid,'SIGTERM');}catch{}
    fs.writeFileSync(path.join(logs,'diagnostics.json'),JSON.stringify(evidence,null,2));
    fs.writeFileSync(path.join(logs,'reward.json'),JSON.stringify(reward)+'\n');
    console.log(JSON.stringify({reward,evidence},null,2));
  }
})();

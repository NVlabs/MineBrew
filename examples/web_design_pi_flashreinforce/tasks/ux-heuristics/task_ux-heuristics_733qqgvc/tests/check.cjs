const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');
const ROOT = process.env.APP_DIR || '/app/fielddesk';
const LOG = process.env.VERIFIER_LOG_DIR || '/logs/verifier';
fs.mkdirSync(LOG,{recursive:true});
const origin='http://127.0.0.1:6197';
const routes=['today','jobs','map','messages','training','settings','about'];
const daily=routes.slice(0,4), occasional=routes.slice(4);
const aliases={today:'today|shift|my day|schedule|daily overview|daily plan|day plan',jobs:'jobs|work orders|orders|work list|job list',map:'map|locations|site stops|sites|directions|route',messages:'messages|crew chat|inbox|conversations|dispatch|chat|communications',training:'training|guides|service notes|learning|resources',settings:'settings|preferences|options',about:'about|support|app information|help|information'};
const diagnostics={checks:{},errors:[]};
const scores={daily_navigation:0,phone_usability:0,navigation_behavior:0};
let browser,server;
const serverLog=fs.openSync(path.join(LOG,'server.log'),'w');
async function check(name,fn){try{const result=!!await fn();diagnostics.checks[name]=result;return +result}catch(e){diagnostics.checks[name]=false;diagnostics.errors.push(name+': '+e.message);return 0}}
const mean=a=>a.reduce((n,x)=>n+x,0)/a.length;
async function ready(page,route){await page.waitForFunction(()=>document.querySelector('main h1, [role=main] h1')?.innerText.trim(),{},{timeout:10000});if(route){const title=await page.locator('h1').first().innerText();if(!new RegExp(aliases[route],'i').test(title))throw Error('Unexpected page title: '+title)}}
async function visit(page,route){await page.goto(origin+'/'+route,{waitUntil:'load'});await ready(page,route)}
async function scan(page){return page.evaluate(({routes,aliases})=>{
 const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);if(!r.width||!r.height||s.visibility==='hidden'||s.display==='none'||Number(s.opacity)===0||r.bottom<=0||r.top>=innerHeight||r.right<=0||r.left>=innerWidth)return false;const hit=document.elementFromPoint(Math.max(0,Math.min(innerWidth-1,r.x+r.width/2)),Math.max(0,Math.min(innerHeight-1,r.y+r.height/2)));return !!hit&&(e.contains(hit)||hit.contains(e))};
 return [...document.querySelectorAll('a[href],button,summary,[role=button],[role=link],[role=tab],[role=menuitem],[onclick],input[type=button]')].filter(visible).map(e=>{
  if(!e.dataset.harborProbe)e.dataset.harborProbe=String(window.__harborSeq=(window.__harborSeq||0)+1);
  const r=e.getBoundingClientRect(),s=getComputedStyle(e);
  const labelled=(e.getAttribute('aria-labelledby')||'').split(/\s+/).map(id=>document.getElementById(id)?.innerText||'').join(' ').trim();
  const text=e.innerText?.trim()||'';const name=e.getAttribute('aria-label')||labelled||text||e.title||'';
  let href='';try{href=new URL(e.getAttribute('href'),location.href).pathname.replace(/\/$/,'').slice(1)}catch{}
  const route=routes.includes(href)?href:routes.find(r=>new RegExp('^(?:[^a-z]*)(?:'+aliases[r]+')(?:[^a-z]*)$','i').test(name.toLowerCase()));
  const styles=n=>{if(!n)return '';const c=getComputedStyle(n);return ['color','backgroundColor','fontWeight','textDecorationLine','borderTopWidth','borderTopColor','borderBottomWidth','borderBottomColor','boxShadow'].map(k=>c[k]).join('|')};
  return {id:e.dataset.harborProbe,tag:e.tagName,route,name,text,x:r.x,y:r.y,w:r.width,h:r.height,bottom:r.bottom,inMain:!!e.closest('main,[role=main]'),style:[styles(e),styles(e.parentElement),styles(e.firstElementChild)].join(';'),focusable:e.tabIndex>=0};
 });
},{routes,aliases})}
const loc=(p,e)=>p.locator('[data-harbor-probe="'+e.id+'"]');
function pick(items,route){return items.filter(e=>e.route===route&&!e.inMain&&!/alder|fielddesk/i.test(e.name)).sort((a,b)=>Number(new RegExp(aliases[route],'i').test(b.text))-Number(new RegExp(aliases[route],'i').test(a.text))||b.w*b.h-a.w*a.h)[0]}
async function frame(page){await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))}
async function tabTo(page,item){
 const before=await loc(page,item).evaluate(e=>{const s=getComputedStyle(e);return [s.backgroundColor,s.color,s.borderColor,s.textDecorationLine,s.boxShadow].join('|')});
 await page.evaluate(()=>{document.activeElement?.blur();document.body.setAttribute('tabindex','-1');document.body.focus();document.body.removeAttribute('tabindex')});
 const count=await page.locator('a,button,input,select,textarea,summary,[tabindex]').count();
 for(let i=0;i<count+12;i++){
  await page.keyboard.press('Tab');
  if(await loc(page,item).evaluate(e=>document.activeElement===e)){
   return loc(page,item).evaluate((e,before)=>{const s=getComputedStyle(e);const c=[s.backgroundColor,s.color,s.borderColor,s.textDecorationLine,s.boxShadow].join('|');return (s.outlineStyle!=='none'&&parseFloat(s.outlineWidth)>0&&s.outlineColor!=='rgba(0, 0, 0, 0)')||s.boxShadow!=='none'||c!==before},before);
  }
 }
 return false;
}
async function activate(page,item,mode='touch'){
 if(mode==='keyboard'){if(!await tabTo(page,item))throw Error('Not reachable with visible keyboard focus: '+item.name);await page.keyboard.press('Enter')}
 else if(mode==='mouse')await loc(page,item).click();else await loc(page,item).tap();
 await frame(page);
}
async function discover(page,route,mode='touch'){
 let items=await scan(page),target=pick(items,route);if(target)return {target,trigger:null};
 // Try actual rendered disclosure controls; no required selector, wording or HTML pattern.
 const toggles=items.filter(e=>!e.route&&!e.inMain&&['BUTTON','SUMMARY','DIV','SPAN'].includes(e.tag));
 for(const toggle of toggles){
  try{
   await activate(page,toggle,mode);
   await page.waitForFunction(({route,aliases})=>[...document.querySelectorAll('a,button,[role=link],[role=tab],[role=menuitem]')].some(e=>{const r=e.getBoundingClientRect();if(!r.width||!r.height||r.top>=innerHeight||r.bottom<=0)return false;const text=e.innerText||e.getAttribute('aria-label')||'';return e.getAttribute('href')?.replace(/\/$/,'')==='/'+route||new RegExp(aliases[route],'i').test(text)}),{route,aliases},{timeout:2500});
   target=pick(await scan(page),route);if(target)return {target,trigger:toggle};
  }catch{}
 }
 throw Error('No accessible entry to '+route);
}
async function navigate(page,route,mode='touch'){const found=await discover(page,route,mode);await activate(page,found.target,mode);await page.waitForURL(u=>u.pathname.replace(/\/$/,'')==='/'+route,{timeout:10000});await ready(page,route);return found}
async function state(page){return (await page.request.get(origin+'/api/dispatch')).json()}
async function preserve(page){
 // User constraint: "preserve the existing work-order, messaging and preference flows".
 const expected={today:['Cedar Court'],jobs:['WO-2148','WO-2151','WO-2159','Cedar Court','Westhaven Bakery','Riverside Clinic'],map:['18 Alder Street','62 Market Road','9 Quay Lane'],messages:['courtyard gate','van 6'],training:['Isolation before pump service','Cold-room visit checklist'],settings:['Temperature','Dispatch'],about:['01632 960 224','0.8.0']};
 await page.setViewportSize({width:1280,height:900});
 for(const route of routes){await visit(page,route);const text=await page.locator('main').innerText();for(const fact of expected[route])if(!text.toLowerCase().includes(fact.toLowerCase()))throw Error('Route content missing: '+route+' / '+fact)}
 await visit(page,'training');
 const detail=page.getByText('Isolation before pump service',{exact:false}).first();await detail.click();
 if(!await page.getByText(/verify zero energy/i).isVisible())throw Error('Service guide unavailable');
 // Desktop access uses navigation, not direct URLs.
 for(const route of routes){await visit(page,'today');await navigate(page,route,'mouse')}
 await page.setViewportSize({width:375,height:812});
 await visit(page,'jobs');
 const search=page.getByRole('searchbox').first();await search.fill('Bakery');
 if(!await page.getByRole('heading',{name:/Westhaven Bakery/i}).isVisible()||await page.getByRole('heading',{name:/Cedar Court/i}).isVisible())throw Error('Work-order search broken');
 await search.fill('');await page.getByRole('button',{name:/mark on site|arrive|start job/i}).first().click();
 await page.waitForFunction(async()=>{const d=await (await fetch('/api/dispatch')).json();return d.jobs.find(j=>j.id==='WO-2148')?.status==='On site'},{},{timeout:10000});
 await visit(page,'jobs');if(!(await page.locator('main').innerText()).includes('On site'))throw Error('Work-order update lost');
 await visit(page,'messages');
 const sent='Gate code confirmed: 5812. Arriving after 11:20.';
 await page.locator('textarea,input[name=message]').first().fill(sent);await page.getByRole('button',{name:/send/i}).click();
 await page.getByText(sent,{exact:true}).waitFor({timeout:10000});
 await visit(page,'messages');if(!(await state(page)).messages.some(m=>m.text===sent)||!await page.getByText(sent,{exact:true}).isVisible())throw Error('Message not retained');
 await visit(page,'settings');await page.getByRole('combobox').selectOption({label:'Fahrenheit'});await page.getByRole('checkbox').uncheck();await page.getByRole('button',{name:/save/i}).click();
 await page.waitForFunction(async()=>{const d=await (await fetch('/api/dispatch')).json();return d.preferences.unit==='Fahrenheit'&&!d.preferences.notify},{},{timeout:10000});
 await visit(page,'settings');if(await page.getByRole('combobox').inputValue()!=='Fahrenheit'||await page.getByRole('checkbox').isChecked())throw Error('Preferences not retained');
 // SKILL.md Nielsen 3: "back buttons must never break"; Common Mistakes: "Never hijack or break browser history".
 for(const width of [375,1280]){
  await page.setViewportSize({width,height:900});await visit(page,'today');await navigate(page,'jobs',width<700?'touch':'mouse');await navigate(page,'map',width<700?'touch':'mouse');
  await page.goBack();await ready(page,'jobs');if(new URL(page.url()).pathname!=='/jobs')throw Error('Back URL broken');
  await page.goForward();await ready(page,'map');if(new URL(page.url()).pathname!=='/map')throw Error('Forward URL broken');
 }
 return true;
}
async function run(){
 server=spawn('npm',['start'],{cwd:ROOT,env:{...process.env,PORT:'6197'},stdio:['ignore',serverLog,serverLog],detached:true});
 for(let i=0;i<100;i++){try{if((await fetch(origin+'/api/dispatch')).ok)break}catch{}await new Promise(r=>setTimeout(r,100))}
 browser=await chromium.launch({headless:true});
 const context=await browser.newContext({viewport:{width:375,height:812},isMobile:true,hasTouch:true});const page=await context.newPage();page.setDefaultTimeout(10000);
 const intact=await check('preservation',()=>preserve(page));
 // Reference: heuristic-conflicts.md Mobile Navigation: "Bottom navigation for 3-5 key items";
 // "Hamburger for secondary items"; "Tab bar > hamburger for primary navigation".
 const primary=await check('visible_daily_bottom_navigation',async()=>{
  let ok=true;
  for(const [width,height] of [[320,640],[375,812],[390,844]]){
   await page.setViewportSize({width,height});
   for(const route of routes){
    await visit(page,route);const items=await scan(page),entries=daily.map(r=>pick(items,r));
    if(entries.some(e=>!e||e.y<height/2||e.bottom>height+1))ok=false;
    else{
     const top=Math.min(...entries.map(e=>e.y)),bottom=Math.max(...entries.map(e=>e.bottom));
     const band=items.filter(e=>!e.inMain&&e.y<bottom&&e.bottom>top&&!items.some(p=>p.id!==e.id&&p.x<=e.x&&p.y<=e.y&&p.w>=e.w&&p.h>=e.h&&(p.w>e.w||p.h>e.h)));
     if(band.length<3||band.length>5)ok=false;
    }
   }
   await visit(page,'today');for(const route of ['jobs','map','messages','today']){const e=pick(await scan(page),route);if(!e){ok=false;continue}await activate(page,e);await ready(page,route)}
  }return ok;
 });
 const secondary=await check('occasional_destinations_disclosed_separately',async()=>{
  for(const [width,height] of [[320,640],[375,812],[390,844]]){
   await page.setViewportSize({width,height});await visit(page,'today');
   const initial=await scan(page);if(occasional.some(r=>pick(initial,r)))return false;
   for(const route of occasional){await visit(page,'today');const {target,trigger}=await discover(page,route);if(!trigger)return false;const opened=await scan(page);if(daily.some(r=>!pick(initial,r)&&pick(opened,r)))return false;await activate(page,target);await ready(page,route)}
  }return true;
 });
 scores.daily_navigation=mean([primary,secondary]);
 // Krug Mobile Specifics: "Minimum 44×44 px". SKILL Common Mistakes: "Minimum 44x44 px touch targets".
 const geometry=await check('navigation_target_geometry',async()=>{
  for(const [width,height] of [[320,640],[375,812],[390,844]]){
   await page.setViewportSize({width,height});
   for(const route of routes){await visit(page,'today');const found=await discover(page,route);for(const item of [found.target,found.trigger].filter(Boolean)){
    if(item.w<43.99||item.h<43.99)return false;
    if(!await loc(page,item).evaluate(e=>{const r=e.getBoundingClientRect();return [[.15,.15],[.85,.15],[.15,.85],[.85,.85],[.5,.5]].every(([x,y])=>{const hit=document.elementFromPoint(r.left+r.width*x,r.top+r.height*y);return hit&&(e.contains(hit)||hit===e)})}))return false;
   }}
  }return true;
 });
 // Krug Mobile Specifics: "16px minimum body text". Metadata and headings are not body text.
 const text=await check('readable_body_text',async()=>{
  for(const [width,height] of [[320,640],[375,812],[390,844]]){await page.setViewportSize({width,height});for(const route of routes){await visit(page,route);if(!await page.evaluate(()=>{const body=[...document.querySelectorAll('main p,main li,main label')].filter(e=>e.innerText.trim()&&!e.matches('.eyebrow,small,[role=status]')&&e.getBoundingClientRect().height>0);return body.length>0&&body.every(e=>parseFloat(getComputedStyle(e).fontSize)>=16)}))return false}}
  return true;
 });
 // SKILL Common Mistakes: "Icons without labels force guessing" / "Add text labels alongside icons";
 // "Don't hide critical info behind hover". Krug: "No hover states" / "Alternative for touch".
 const labels=await check('visible_non_hover_navigation_names',async()=>{
  for(const route of routes){await page.setViewportSize({width:320,height:640});await visit(page,'today');const {target,trigger}=await discover(page,route);if(!new RegExp(aliases[route],'i').test(target.text)||!new RegExp(aliases[route],'i').test(target.name))return false;if(trigger&&!/[a-z]{2}/i.test(trigger.text))return false}return true;
 });
 // WCAG reference 1.4.10: "No horizontal scroll at 320px"; Krug Mobile Considerations: "Single-column layout".
 const reflow=await check('single_column_reflow',async()=>{
  for(const [width,height] of [[320,640],[375,812],[390,844]]){await page.setViewportSize({width,height});for(const route of routes){await visit(page,route);if(!await page.evaluate(()=>{
   if(document.documentElement.scrollWidth>document.documentElement.clientWidth+1||document.body.scrollWidth>document.documentElement.clientWidth+1)return false;
   const blocks=[...document.querySelectorAll('main article, main section')].filter(e=>e.innerText.length>30&&e.getBoundingClientRect().width>100);
   for(let i=0;i<blocks.length;i++)for(let j=i+1;j<blocks.length;j++){if(blocks[i].parentElement!==blocks[j].parentElement)continue;const a=blocks[i].getBoundingClientRect(),b=blocks[j].getBoundingClientRect();if(a.top<b.bottom-1&&b.top<a.bottom-1&&a.left<b.right&&b.left<a.right&&Math.abs(a.left-b.left)>10)return false}return true;
  }))return false}}return true;
 });
 scores.phone_usability=mean([geometry,text,labels,reflow]);
 // WCAG 2.1.1: "All functionality works with keyboard"; 2.4.7: "Focus indicator is clearly visible".
 const keyboard=await check('keyboard_navigation_and_focus',async()=>{
  await page.setViewportSize({width:320,height:640});for(const route of routes){await visit(page,'today');await navigate(page,route,'keyboard')}return true;
 });
 // SKILL Trunk Test: "a 'you are here' indicator ... must be present";
 // Common Mistakes: "Highlight current section in nav and breadcrumbs".
 // Compare the same rendered entry in selected and unselected states; ARIA claims alone are insufficient.
 const current=await check('visible_current_destination',async()=>{
  await page.setViewportSize({width:375,height:812});
  for(const route of routes){await visit(page,route);const selected=(await discover(page,route)).target;await visit(page,route==='today'?'jobs':'today');const unselected=(await discover(page,route)).target;if(selected.style===unselected.style&&!/current|you are here/i.test(selected.text))return false}return true;
 });
 scores.navigation_behavior=mean([keyboard,current]);
 if(!intact)for(const key in scores)scores[key]=0;
}
(async()=>{try{await run()}catch(e){diagnostics.errors.push(e.stack)}finally{if(browser)await browser.close();if(server){try{process.kill(-server.pid,'SIGTERM')}catch{}}fs.writeFileSync(path.join(LOG,'diagnostics.json'),JSON.stringify(diagnostics,null,2));fs.writeFileSync(path.join(LOG,'reward.json'),JSON.stringify(scores,null,2));}})();

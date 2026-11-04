const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const { chromium } = require('playwright');
const root = path.resolve(process.argv[2] || '/app/gallery');
const log = process.argv[3] || '/logs/verifier';
fs.mkdirSync(log, {recursive:true});
const assertions = {foundations: [], elevation: [], corners_and_roles: []};
const details = {};
const check = (metric, name, ok) => { assertions[metric].push(Number(!!ok)); details[name] = !!ok; };
const hash = p => crypto.createHash('sha256').update(fs.readFileSync(path.join(root,p))).digest('hex');
const guards = require('./guards.json');
let preserved = true;
let browser, server;

// Browser-side inspection observes resolved CSS, including imports, aliases, calc(), and modern colors.
async function snapshot(page, overrides = {}) {
 return page.evaluate(async overrides => {
  const html = document.documentElement;
  // Measure steady theme values, without sampling an in-progress optional transition.
  const motion = document.createElement('style');
  motion.textContent = '*,*::before,*::after { transition: none !important; animation: none !important; }';
  document.head.append(motion);
  const saved = html.getAttribute('style');
  for (const [k,v] of Object.entries(overrides)) html.style.setProperty(k,v);
  await document.fonts.ready;
  const canvas = document.createElement('canvas'); canvas.width=canvas.height=1;
  const ctx = canvas.getContext('2d', {willReadFrequently:true});
  const color = value => {
   if (!value || !CSS.supports('color',value)) return null;
   ctx.clearRect(0,0,1,1); ctx.fillStyle=value; ctx.fillRect(0,0,1,1);
   return Array.from(ctx.getImageData(0,0,1,1).data).map((x,i)=>i===3?x/255:x);
  };
  const properties = new Set();
  function rules(list) { for(const r of list || []) {
   if(r.style) for(const k of r.style) if(k.startsWith('--')) properties.add(k);
   if(r.styleSheet) rules(r.styleSheet.cssRules);
   if(r.cssRules) rules(r.cssRules);
  }}
  for(const sheet of document.styleSheets) rules(sheet.cssRules);
  const cs = getComputedStyle(html), vars={}, colors={}, lengths={};
  const ruler=document.createElement('div'); ruler.style.cssText='position:fixed;visibility:hidden;';document.body.append(ruler);
  for(const name of properties) {
   const value = cs.getPropertyValue(name).trim(); vars[name]=value;
   const c = color(value); if(c) colors[name]=c;
   if(value && CSS.supports('padding',value) && !/[%]|auto|normal/.test(value)) {
    ruler.style.paddingTop = value;
    const px=parseFloat(getComputedStyle(ruler).paddingTop);
    if(Number.isFinite(px) && px>0) lengths[name]=px;
   }
  }
  ruler.remove();
  const byText = text => [...document.querySelectorAll('button,span,h3,h2')].find(e=>e.textContent.trim()===text);
  const find = (id,text,parent=false) => document.getElementById(id) || (parent?byText(text)?.parentElement:byText(text));
  const nodes = {
   primary:find('primary-button','Create workspace'), secondary:find('secondary-button','View activity'),
   success:find('success-badge','Synced'), danger:find('danger-badge','Payment failed'),
   card:find('low-card','Studio workspace',true), menu:document.getElementById('floating-menu') || document.querySelector('[aria-label="Workspace options"]'),
   dialog:document.getElementById('higher-dialog') || document.querySelector('[role="dialog"]'),
   inset:find('inset-surface','Team storage',true), confirm:find('confirm-button','Delete workspace'),
   invoice:document.getElementById('invoice'), invoiceButton:document.getElementById('invoice-button'), invoiceStatus:document.getElementById('invoice-status')
  };
  nodes.frame=document.getElementById('inset-card') || nodes.inset?.parentElement;
  const read = el => {
   if(!el) return null;
   const s=getComputedStyle(el),rect=el.getBoundingClientRect();
   const shadows=s.boxShadow==='none'?[]:s.boxShadow.split(/,(?![^()]*\))/).map(part=>{
    const c=part.match(/(?:rgba?|hsla?|oklch|oklab|lch|lab|color)\([^)]*\)/)?.[0];
    const nums=(part.replace(c||'','').match(/-?\d*\.?\d+px/g)||[]).map(parseFloat);
    return {color:color(c), extent:Math.abs(nums[1]||0)+(nums[2]||0)+Math.abs(nums[3]||0)};
   });
   const bg=color(s.backgroundColor);
   const gradientColor=s.backgroundImage.match(/(?:rgba?|hsla?|oklch|oklab|lch|lab|color)\([^)]*\)/)?.[0];
   return {bg:bg?.[3]>0?bg:color(gradientColor), fg:color(s.color), shadows,
    radii:[s.borderTopLeftRadius,s.borderTopRightRadius,s.borderBottomRightRadius,s.borderBottomLeftRadius],
    padding:[s.paddingTop,s.paddingRight,s.paddingBottom,s.paddingLeft].map(parseFloat),
    border:[s.borderTopWidth,s.borderRightWidth,s.borderBottomWidth,s.borderLeftWidth].map(parseFloat),
    borderColors:[s.borderTopColor,s.borderBottomColor], gradient:s.backgroundImage,
    visible:rect.width>0 && rect.height>0 && s.visibility!=='hidden' && +s.opacity>0,
    text:el.innerText, width:rect.width,height:rect.height};
  };
  const measured=Object.fromEntries(Object.entries(nodes).map(([k,v])=>[k,read(v)]));
  const spaces=[];
  for(const el of document.querySelectorAll('header,main,footer,section,button,.row,.gallery-grid,article,.badge,.inset,.inset-card,[role="dialog"],nav')) {
   const s=getComputedStyle(el); for(const k of ['paddingTop','paddingRight','paddingBottom','paddingLeft','rowGap','columnGap']) {
    const n=parseFloat(s[k]);if(Number.isFinite(n)&&n>0)spaces.push(n);
   }
  }
  for(const el of document.querySelectorAll('h1,h2,h3,p,.intro,.inset-card,.dialog-actions,hr')) {
   const s=getComputedStyle(el);for(const k of ['marginTop','marginBottom']) {const n=parseFloat(s[k]);if(n>0)spaces.push(n);}
  }
  const bodyText=document.body.innerText;
  if(saved===null)html.removeAttribute('style');else html.setAttribute('style',saved);
  motion.remove();
  return {vars,colors,lengths,nodes:measured,spaces,bodyText};
 }, overrides);
}
function hsl(c) {
 const [r,g,b]=c.map(x=>x/255),max=Math.max(r,g,b),min=Math.min(r,g,b),d=max-min,l=(max+min)/2;
 let h=0;if(d) { if(max===r)h=((g-b)/d)%6;else if(max===g)h=(b-r)/d+2;else h=(r-g)/d+4;h=(h*60+360)%360; }
 return {h,s:d?d/(1-Math.abs(2*l-1)):0,l};
}
const distance=(a,b)=>Math.min(Math.abs(a-b),360-Math.abs(a-b));
function family(c, kind) {
 const x=hsl(c);
 if(kind==='neutral')return x.s<.35;
 if(x.s<.2)return false;
 const center={primary:262.5,success:145,danger:0}[kind];
 return distance(x.h,center)<(kind==='success'?55:45);
}
function palette(data, kind) {
 // SKILL §4: “5-9 shades per color”; theming / Building a Dark Mode Palette: “9-10 shades”.
 // No token spelling is required: consider every exported prefix, plus a color-based fallback.
 const groups=new Map();
 for(const [name,c] of Object.entries(data.colors)) {
  if(c[3]<.99 || !family(c,kind))continue;
  const stem=name.replace(/[-_][^-_]+$/, '');
  if(!groups.has(stem))groups.set(stem,[]);groups.get(stem).push({name,c});
 }
 groups.set('*',Object.entries(data.colors).filter(([,c])=>c[3]>.99 && family(c,kind)).map(([name,c])=>({name,c})));
 return [...groups.values()].some(entries=>{
  const unique=[...new Map(entries.map(e=>[e.c.slice(0,3).join(),e])).values()];
  if(unique.length<5 || unique.length>10)return false;
  const numbered=unique.every(e=>/-\d+$/.test(e.name));
  unique.sort((a,b)=>numbered? +a.name.match(/\d+$/)[0]-b.name.match(/\d+$/)[0]:hsl(b.c).l-hsl(a.c).l);
  const lights=unique.map(e=>hsl(e.c).l);
  // “from near-white to near-black”; deliberately broad bounds operationalize that qualitative span.
  const ordered=lights.every((v,i)=>!i || v<lights[i-1]) || lights.every((v,i)=>!i || v>lights[i-1]);
  const range=Math.max(...lights)>.70 && Math.min(...lights)<.35;
  // §4: “darkest is not pure black” and “Pure grays look lifeless — tint them”.
  const noBlack=unique.every(e=>e.c.slice(0,3).some(v=>v>0));
  const tinted=kind!=='neutral'||unique.some(e=>Math.max(...e.c.slice(0,3))-Math.min(...e.c.slice(0,3))>1);
  return ordered && range && noBlack && tinted;
 });
}
const changed = (a,b) => !!a && !!b && JSON.stringify(a)!==JSON.stringify(b);
const responsive = (before, after, keys, prop) => keys.every(k=>changed(before.nodes[k]?.[prop],after.nodes[k]?.[prop]) || (prop==='bg'&&changed(before.nodes[k]?.gradient,after.nodes[k]?.gradient)));
const exportsRespond = (before,after,names)=>names.every(n=>changed(before.vars[n],after.vars[n]));
const close=(a,b)=>Math.abs(a-b)<.1;

(async()=>{
 try {
  for(const [p,digest] of Object.entries(guards.hashes)) if(hash(p)!==digest)preserved=false;
  server=http.createServer((req,res)=>{
   const file=path.resolve(root,'.'+decodeURIComponent(req.url.split('?')[0]==='/'?'/index.html':req.url.split('?')[0]));
   if(!file.startsWith(root+path.sep)){res.writeHead(403).end();return;}
   fs.readFile(file,(e,b)=>{if(e){res.writeHead(404).end();return;}res.setHeader('Content-Type', {'.css':'text/css','.html':'text/html','.svg':'image/svg+xml','.js':'text/javascript'}[path.extname(file)]||'application/octet-stream');res.end(b);});
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const context=await browser.newContext({viewport:{width:1280,height:1100},colorScheme:'light'});
  const page=await context.newPage();page.setDefaultTimeout(15000);
  const url=`http://127.0.0.1:${server.address().port}`;
  await page.goto(url,{waitUntil:'networkidle',timeout:30000});
  const base=await snapshot(page);
  const legacy=await context.newPage();await legacy.goto(url+'/legacy.html',{waitUntil:'networkidle',timeout:30000});
  const old=await snapshot(legacy);
  const required=['primary','secondary','success','danger','card','menu','dialog','inset','frame','confirm'];
  if(!required.every(k=>base.nodes[k]?.visible) || !['invoice','invoiceButton','invoiceStatus'].every(k=>old.nodes[k]?.visible))preserved=false;
  if(!guards.text.every(t=>base.bodyText.includes(t)))preserved=false;
  if(!guards.exports.every(n=>base.vars[n] && old.vars[n]))preserved=false;

  for(const f of ['neutral','primary','success','danger'])check('foundations',`${f}_range`,palette(base,f));
  // §2: “Use the scale: 4, 8, 16, 24, 32, 48, 64px”. Inspect applied spacing and live reuse.
  const scale=[4,8,16,24,32,48,64];
  const spaceTokens=Object.entries(base.lengths).filter(([,v])=>scale.some(s=>close(s,v)));
  const expanded=await snapshot(page,Object.fromEntries(spaceTokens.map(([k,v])=>[k,`${v*2}px`])));
  const hasReuse=['primary','card','menu','dialog'].some(k=>changed(base.nodes[k]?.padding,expanded.nodes[k]?.padding));
  check('foundations','reused_spacing',spaceTokens.length>1 && base.spaces.length>0 && base.spaces.every(v=>scale.some(s=>close(s,v))) && hasReuse);

  // §5: “shadow color is transparent dark, never opaque gray”. Non-shadow depth is explicitly allowed.
  const surfaces=['card','menu','dialog'].map(k=>base.nodes[k]);
  const cue=n=>n && (n.border.some(v=>v>0)||n.gradient!=='none');
  const shadowQuality=(n,i)=>n && (n.shadows.length?n.shadows.every(s=>s.color&&s.color[3]>0&&s.color[3]<1&&hsl(s.color).l<.5):i===0||cue(n));
  check('elevation','translucent_or_surface_depth',surfaces.every(shadowQuality));
  const height=n=>Math.max(0,...(n?.shadows||[]).map(s=>s.extent));
  const signature=n=>JSON.stringify([n?.border,n?.borderColors,n?.gradient,n?.bg]);
  // §5: “Small shadows = raised slightly (buttons, cards); large = floating (modals, dropdowns)”.
  check('elevation','floating_above_low',surfaces.every(Boolean) && surfaces.slice(1).every(n=>
   height(n)>height(surfaces[0]) || (height(n)===0&&height(surfaces[0])===0&&cue(n)&&signature(n)!==signature(surfaces[0]))));

  // Advanced / Border Radius System: Sharp 0,2,4,6; Soft 0,4,8,12,16; full pills permitted.
  const rounded=required.filter(k=>k!=='inset').map(k=>base.nodes[k]);
  const system=[[0,2,4,6],[0,4,8,12,16]].some(values=>rounded.every(n=>n&&n.radii.every(r=>
   r.endsWith('%') || parseFloat(r)>=999 || values.some(v=>close(v,parseFloat(r))))));
  const maxRadius=n=>Math.max(...(n?.radii||['NaN']).map(parseFloat));
  const badgeSize=['success','danger'].every(k=>maxRadius(base.nodes[k])>=999 || base.nodes[k]?.radii.every(r=>r.endsWith('%')) || (maxRadius(base.nodes.card)===0 ? maxRadius(base.nodes[k])===0 : maxRadius(base.nodes[k])<maxRadius(base.nodes.card)));
  check('corners_and_roles','radius_family',system&&badgeSize);
  // Advanced: “Nested elements: inner radius = outer radius - padding”. CSS clamps negative radii to zero.
  const outer=base.nodes.frame,inner=base.nodes.inset;
  check('corners_and_roles','nested_corners',outer&&inner&&inner.radii.every((r,i)=>close(parseFloat(r),Math.max(0,parseFloat(outer.radii[i])-outer.padding[i]))));

  // Theming / Theme Structure: “Component tokens (reference color tokens)”. Override existing shared roles
  // and inspect both public exports and actual rendered users; declarations alone earn no credit.
  const primary=await snapshot(page,{'--color-primary':'#306ba5'});
  const oldPrimary=await snapshot(legacy,{'--color-primary':'#306ba5'});
  // Advanced / Color Psychology: purple brand remains recognizable; red is reserved for destructive actions.
  const p=base.nodes.primary?.bg,d=base.nodes.confirm?.bg;
  const purpose=p&&d&&distance(hsl(p).h,262.5)<50&&distance(hsl(d).h,0)<50&&distance(hsl(p).h,hsl(d).h)>50;
  check('corners_and_roles','primary_alias_and_brand',purpose&&exportsRespond(base,primary,['--button-bg'])&&responsive(base,primary,['primary'],'bg')&&responsive(old,oldPrimary,['invoiceButton'],'bg'));
  // New semantic surface/state roles are valid too; discover them rather than prescribing their names.
  const componentNames=new Set(guards.exports.filter(n=>/^--(?:button|badge|card|menu|dialog|confirm)-/.test(n)));
  const themeChange=Object.fromEntries(Object.keys(base.colors).filter(n=>!componentNames.has(n)).map((n,i)=>[n,i%2?'#203c64':'#e2dfcf']));
  const surface=await snapshot(page,themeChange);
  const oldSurface=await snapshot(legacy,themeChange);
  check('corners_and_roles','surface_aliases',exportsRespond(base,surface,['--card-bg','--card-fg','--menu-bg','--menu-fg','--dialog-bg','--dialog-fg'])&&responsive(base,surface,['card','menu','dialog'],'bg')&&responsive(base,surface,['card','menu','dialog'],'fg')&&responsive(old,oldSurface,['invoice'],'bg')&&responsive(old,oldSurface,['invoice'],'fg'));
  const states=await snapshot(page,themeChange);
  const oldStates=await snapshot(legacy,themeChange);
  check('corners_and_roles','semantic_aliases',exportsRespond(base,states,['--badge-success-fg','--badge-danger-fg','--confirm-bg'])&&responsive(base,states,['success','danger'],'fg')&&responsive(base,states,['confirm'],'bg')&&responsive(old,oldStates,['invoiceStatus'],'fg'));
  fs.writeFileSync(path.join(log,'observations.json'),JSON.stringify({preserved,details,assertions,base,legacy:old},null,2));
 } catch(e) {fs.writeFileSync(path.join(log,'error.txt'),e.stack);}
 finally {
  if(browser)await browser.close();if(server)await new Promise(r=>server.close(r));
  const totals={foundations:5,elevation:2,corners_and_roles:5};
  const rewards=Object.fromEntries(Object.entries(assertions).map(([k,v])=>[k,preserved?v.reduce((a,b)=>a+b,0)/totals[k]:0]));
  fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(rewards)+'\n');
  console.log(JSON.stringify({preserved,details,rewards}));
 }
})();

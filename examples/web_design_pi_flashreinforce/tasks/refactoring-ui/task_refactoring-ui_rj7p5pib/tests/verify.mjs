import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
const app = process.env.VERIFIER_APP_ROOT || '/app';
const output = process.env.VERIFIER_LOG_DIR || '/logs/verifier';
fs.mkdirSync(output, { recursive: true });
const require = createRequire(path.join(app, 'package.json'));
const { chromium } = require('playwright');
const axePath = require.resolve('axe-core/axe.min.js');
const keys = ['companyName', 'billingEmail', 'phone', 'street', 'city', 'state', 'zip'];
const aliases = {companyName:/company|business/i,billingEmail:/email|e-mail/i,phone:/phone|telephone/i,street:/street|address/i,city:/city|town/i,state:/state|region/i,zip:/zip|postal/i};
const results = {responsive_layout:[],labels_and_actions:[],error_accessibility:[]};
const diagnostics = [];
let browser, server, gate = true;
function record(metric, name, value) { results[metric].push(Boolean(value)); diagnostics.push({name, pass:Boolean(value)}); }
async function attempt(metric, name, fn) { try { record(metric,name,await fn()); } catch(e) {record(metric,name,false);diagnostics.push({name,error:String(e)});} }
const port = 4187;
async function ready() {
  for(let n=0;n<150;n++) {
    try { if((await fetch(`http://127.0.0.1:${port}`)).ok) return; } catch {}
    await new Promise(r=>setTimeout(r,100));
  }
  throw Error('App did not start');
}
async function settle(page) { await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))); }
async function control(page,key) {
  let el = page.locator(`input[name="${key}"],select[name="${key}"],textarea[name="${key}"],input[id="${key}"],select[id="${key}"]`).first();
  if(!await el.count()) el = page.getByLabel(aliases[key]).first();
  await el.waitFor({state:'visible', timeout:15000});
  return el;
}
async function saveButton(page) {
  const explicit=page.locator('button[type=submit],input[type=submit]').first();
  return await explicit.count() ? explicit : page.getByRole('button',{name:/save|update|confirm/i}).first();
}
async function cancelButton(page) { return page.getByRole('button',{name:/cancel|discard|revert|reset/i}).first(); }
async function fill(page,values) {
  const before=page.url();
  for(const [key,value] of Object.entries(values)) {
    const el=await control(page,key);
    if(await el.evaluate(e=>e.tagName==='SELECT')) await el.selectOption(value);
    else {await el.fill(value);await el.press('Tab');}
  }
  if(page.url()!==before) throw Error('Editing caused navigation');
  await settle(page);
}
async function clickSave(page) { const b=await saveButton(page);await b.focus();await b.press('Enter');await settle(page); }
async function stored(page) { return page.evaluate(()=>JSON.parse(localStorage.getItem('fieldnote.company')||'null')); }
function same(actual,expected) {
  return actual && keys.every(k=>k==='phone' ? String(actual[k]).replace(/\D/g,'')===expected[k].replace(/\D/g,'') : String(actual[k]).trim()===expected[k]);
}
async function stateOf(page) {
  const result={};
  for(const key of keys) {
    result[key]=await (await control(page,key)).evaluate(el=>{
      const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom};};
      const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>1&&r.height>1&&s.visibility!=='hidden'&&s.display!=='none'&&s.opacity!=='0';};
      let label=null;
      for(const l of el.labels||[]) {
        const walker=document.createTreeWalker(l,NodeFilter.SHOW_TEXT);
        for(let n=walker.nextNode();n;n=walker.nextNode()) {
          if(!n.textContent.trim()||n.parentElement.closest('input,select,textarea,option,[aria-hidden=true]'))continue;
          const range=document.createRange();range.selectNodeContents(n);const r=range.getBoundingClientRect();
          if(visible(l)&&r.width>1&&r.height>1&&r.width>5&&getComputedStyle(l).clipPath==='none'&&getComputedStyle(l).clip==='auto') { label={x:r.x,y:r.y,w:r.width,h:r.height,bottom:r.bottom};break; }
        }
        if(label)break;
      }
      const form=el.closest('form')||el.parentElement;
      return {box:rect(el),label,form:rect(form)};
    });
  }
  return result;
}
// WCAG contrast, used for rendered colors (not class names or source strings).
const rgb=s=>(s.match(/[\d.]+/g)||[]).map(Number);
function ratio(a,b) {
  const lum=c=>{const v=rgb(c).slice(0,3).map(n=>{n/=255;return n<=.04045?n/12.92:((n+.055)/1.055)**2.4;});return .2126*v[0]+.7152*v[1]+.0722*v[2];};
  const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
}
async function visual(el) { return el.evaluate(e=>{
  const s=getComputedStyle(e);
  const bg=node=>{for(let n=node;n;n=n.parentElement){const b=getComputedStyle(n).backgroundColor;if(b!=='transparent'&&b!=='rgba(0, 0, 0, 0)')return b;}return 'rgb(255,255,255)';};
  return {background:bg(e),outside:bg(e.parentElement),outline:s.outlineStyle,outlineWidth:parseFloat(s.outlineWidth),outlineColor:s.outlineColor,shadow:s.boxShadow,borders:['Top','Right','Bottom','Left'].map(side=>({width:parseFloat(s[`border${side}Width`]),style:s[`border${side}Style`],color:s[`border${side}Color`]}))};
}); }
async function errorInfo(el) {return el.evaluate(input=>{
  const ids=[...(input.getAttribute('aria-describedby')||'').split(/\s+/),...(input.getAttribute('aria-errormessage')||'').split(/\s+/)].filter(Boolean);
  const associated=ids.map(id=>document.getElementById(id)).filter(Boolean);
  const visibleComplete=e=>{
    const r=e.getBoundingClientRect(),s=getComputedStyle(e);
    if(r.width<1||r.height<1||s.visibility==='hidden'||s.display==='none'||s.opacity==='0')return false;
    // Check actual text fragments, including overflow clipped by any ancestor.
    const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);
    for(let n=walker.nextNode();n;n=walker.nextNode()) {
      if(!n.textContent.trim())continue;
      const range=document.createRange();range.selectNodeContents(n);
      for(const t of range.getClientRects())for(let a=n.parentElement;a;a=a.parentElement) {
        const as=getComputedStyle(a),ar=a.getBoundingClientRect();
        if(['hidden','clip','auto','scroll'].includes(as.overflowX)&&(t.left<ar.left-1||t.right>ar.right+1))return false;
        if(['hidden','clip','auto','scroll'].includes(as.overflowY)&&(t.top<ar.top-1||t.bottom>ar.bottom+1))return false;
        if(as.webkitLineClamp!=='none'&&Number(as.webkitLineClamp)>0&&a.scrollHeight>a.clientHeight+1)return false;
      }
    }
    return e.scrollWidth<=e.clientWidth+1&&e.scrollHeight<=e.clientHeight+1;
  };
  // Presence of an actual description distinct from just a label, not a prescribed phrase.
  return {invalid:input.getAttribute('aria-invalid')==='true',description:associated.map(e=>e.textContent.trim()).join(' '),complete:associated.length>0&&associated.every(visibleComplete)};
});}
try {
  server=spawn(process.execPath,[path.join(app,'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port',String(port),'--strictPort'],{cwd:app,stdio:['ignore',fs.openSync(path.join(output,'app.log'),'w'),'pipe']});
  server.stderr.on('data',d=>fs.appendFileSync(path.join(output,'app.log'),d));
  await ready();
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const context=await browser.newContext({viewport:{width:1280,height:1000}});
  const page=await context.newPage();page.setDefaultTimeout(15000);
  const url=`http://127.0.0.1:${port}`;
  await page.goto(url);await (await control(page,'companyName')).waitFor();await page.evaluate(()=>document.fonts.ready);
  // Preservation gate: existing field model, validation and local persistence, on held-out values.
  try {
    const valid={companyName:'Lantern & Loom LLC',billingEmail:'office@lantern-loom.example',phone:'212-555-0188',street:'91 Mercer Street, Floor 3',city:'New York',state:'NY',zip:'10013'};
    const second={companyName:'Mesa Ceramic Studio',billingEmail:'invoices@mesaceramic.example',phone:'602-555-0161',street:'482 North Central Avenue',city:'Phoenix',state:'AZ',zip:'85004-1829'};
    for(const values of [valid,second]) {
      await fill(page,values);await clickSave(page);
      await page.waitForFunction(expected=>{
        const x=JSON.parse(localStorage.getItem('fieldnote.company')||'null');return x&&x.companyName===expected;
      },values.companyName,{timeout:10000});
      if(!same(await stored(page),values))throw Error('Save changed or lost values');
      await page.reload();for(const k of keys)if((await (await control(page,k)).inputValue()).trim()!==values[k])throw Error('Reload lost a value');
    }
    const bad={companyName:'',billingEmail:'invoices at mesa',phone:'123',street:'',city:'',state:'',zip:'85'};
    for(const key of keys) {
      await fill(page,{[key]:bad[key]});await clickSave(page);
      if(!same(await stored(page),second))throw Error(`Invalid ${key} was saved`);
      await fill(page,{[key]:second[key]});
    }
    await fill(page,{companyName:'Unsaved edit'});const cancel=await cancelButton(page);await cancel.focus();await cancel.press('Space');await settle(page);
    if((await (await control(page,'companyName')).inputValue())!==second.companyName||!same(await stored(page),second))throw Error('Cancel changed saved details');
  } catch(e) {gate=false;diagnostics.push({preservation:String(e)});}
  await page.goto(url+'/?example=invalid');await settle(page);
  let desktop;try {desktop=await stateOf(page);}catch{}
  // SKILL §2: "forms to 300-500px". Ordinary page form, not a modal.
  await attempt('responsive_layout','desktop form width',async()=>desktop&&desktop.companyName.form.w>=299.5&&desktop.companyName.form.w<=500.5);
  // Advanced / Input Sizing: "Match input width to expected content". Approximate sizes
  // (~100 ZIP, ~150 state, ~200 phone/city) are examples, so test relative lengths only.
  await attempt('responsive_layout','content-based field widths',async()=>{
    const d=desktop;if(!d)return false;const w=k=>d[k].box.w;
    return w('zip')<Math.min(w('street'),w('billingEmail'))-1 && w('state')<=w('street')+1 && w('phone')<=w('billingEmail')+1 && w('city')<=w('street')+1 && w('zip')<w('phone')-1;
  });
  // Advanced / Form Layout: "Two columns ONLY when inputs are related".
  // Accept contact pairs and any address pairs, as well as an entirely single-column form.
  await attempt('responsive_layout','related desktop rows',async()=>{
    if(!desktop)return false;const family=k=>k==='companyName'?'identity':['billingEmail','phone'].includes(k)?'contact':'address';
    return keys.every((a,i)=>keys.slice(i+1).every(b=>{
      const x=desktop[a].box,y=desktop[b].box;const overlap=Math.min(x.bottom,y.bottom)-Math.max(x.y,y.y);
      return overlap<Math.min(x.h,y.h)/2||family(a)===family(b);
    }));
  });
  // Advanced / Placeholder vs Label: "Always have a visible label." Native explicit
  // and implicit associations are accepted; text must stay visible with filled values.
  await attempt('labels_and_actions','persistent associated labels',async()=>desktop&&keys.every(k=>desktop[k].label));
  // Advanced / Button Hierarchy: "One primary action per view"; secondary "Outlined or muted".
  await attempt('labels_and_actions','one primary save action',async()=>{
    const save=await visual(await saveButton(page)),cancel=await visual(await cancelButton(page));
    return ratio(save.background,save.outside)>=3 && ratio(cancel.background,cancel.outside)<3;
  });
  let stacked=true,touch=true,above=true;
  for(const width of [320,390]) {
    await page.setViewportSize({width,height:900});await settle(page);
    try {
      const d=await stateOf(page),boxes=keys.map(k=>d[k].box),max=Math.max(...boxes.map(b=>b.w));
      // Advanced / Responsive: "Stack on mobile", "Full-width inputs on mobile".
      stacked &&= boxes.every((b,i)=>b.x>=0&&b.right<=width+1&&Math.abs(b.w-max)<=2&&Math.abs(b.x-boxes[0].x)<=2&&boxes.every((c,j)=>i===j||Math.min(b.bottom,c.bottom)<=Math.max(b.y,c.y)+1)) && await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1);
      // Advanced / Responsive: "Larger touch targets on mobile (44px minimum)".
      const buttons=await page.locator('button').evaluateAll(es=>es.filter(e=>e.getBoundingClientRect().width>0).map(e=>{const r=e.getBoundingClientRect();return {w:r.width,h:r.height};}));
      touch &&= [...boxes,...buttons].every(b=>b.w>=43.5&&b.h>=43.5);
      // Advanced / Form Layout: "Labels above inputs on mobile".
      above &&= keys.every(k=>d[k].label&&d[k].label.bottom<=d[k].box.y+1);
    } catch {stacked=false;touch=false;above=false;}
  }
  record('responsive_layout','stacked full-width phone fields',stacked);
  record('responsive_layout','phone touch targets',touch);
  record('labels_and_actions','mobile labels above controls',above);
  // Accessibility / Input Assistance: error identification, aria-invalid and associated
  // error text; Advanced / Truncation: "When NOT to Truncate ... Error messages".
  await clickSave(page);
  await attempt('error_accessibility','complete associated errors',async()=>{
    const infos=await Promise.all(['billingEmail','zip'].map(async k=>errorInfo(await control(page,k))));
    return infos.every(i=>i.description&&i.complete);
  });
  await attempt('error_accessibility','invalid state and descriptions',async()=>{
    await fill(page,{companyName:'',phone:'1',street:'',city:'',state:''});await clickSave(page);
    const infos=await Promise.all(keys.map(async k=>errorInfo(await control(page,k))));
    return infos.every(i=>i.invalid&&i.description);
  });
  // Accessibility / Keyboard Accessible: "All functionality must work with keyboard"
  // and "Focus must be visible". Allow outlines, rings/shadows, or thicker borders.
  await attempt('error_accessibility','keyboard focus on every control',async()=>{
    const controls=[];for(const k of keys)controls.push(await control(page,k));controls.push(await saveButton(page),await cancelButton(page));
    const neutral=[];await page.locator('h1').first().click();for(const c of controls)neutral.push(await visual(c));
    await page.evaluate(()=>{document.activeElement?.blur();const s=getSelection();s?.removeAllRanges();});
    const seen=new Set();let ok=true;
    for(let n=0;n<40&&seen.size<controls.length;n++) {
      await page.keyboard.press('Tab');
      for(let i=0;i<controls.length;i++)if(await controls[i].evaluate(e=>e===document.activeElement)) {
        const v=await visual(controls[i]),b=neutral[i];seen.add(i);
        const outline=v.outline!=='none'&&v.outlineWidth>0&&v.outlineColor!=='rgba(0, 0, 0, 0)';
        const shadow=v.shadow!=='none'&&v.shadow!==b.shadow;
        const border=v.borders.some((x,j)=>x.width>b.borders[j].width);
        ok &&= outline||shadow||border;
      }
    }
    return ok&&seen.size===controls.length;
  });
  // Accessibility / Distinguishable: normal text 4.5:1, large text 3:1,
  // "UI components & graphics | 3:1". Axe applies text-size thresholds itself.
  await attempt('error_accessibility','text and UI contrast',async()=>{
    await page.addScriptTag({path:axePath});
    const audit=await page.evaluate(async()=>await axe.run(document,{runOnly:{type:'rule',values:['color-contrast']}}));
    fs.writeFileSync(path.join(output,'contrast.json'),JSON.stringify(audit.violations,null,2));
    if(audit.violations.length)return false;
    for(const k of keys) {
      const v=await visual(await control(page,k));
      const boundary=ratio(v.background,v.outside)>=3||v.borders.some(b=>b.width>0&&b.style!=='none'&&ratio(b.color,v.outside)>=3);
      if(!boundary)return false;
    }
    // Focus indicators are UI indicators too; border, outline and shadow alternatives.
    for(const el of [await control(page,'billingEmail'),await saveButton(page),await cancelButton(page)]) {
      await el.focus();const v=await visual(el);
      const colors=[...(v.outline!=='none'&&v.outlineWidth>0?[v.outlineColor]:[]),...(v.shadow.match(/rgba?\([^)]*\)/g)||[]),...v.borders.filter(b=>b.width>0&&b.style!=='none').map(b=>b.color)];
      if(!colors.some(c=>ratio(c,v.outside)>=3)&&ratio(v.background,v.outside)<3)return false;
    }
    return true;
  });
  await page.screenshot({path:path.join(output,'phone-errors.png'),fullPage:true});
} catch(e) {gate=false;diagnostics.push({fatal:String(e.stack||e)});}
finally {
  if(browser)await browser.close();if(server)server.kill('SIGTERM');
  const reward=Object.fromEntries(Object.entries(results).map(([k,v])=>[k,gate&&v.length?v.filter(Boolean).length/v.length:0]));
  fs.writeFileSync(path.join(output,'diagnostics.json'),JSON.stringify({preservation:gate,checks:diagnostics,results},null,2));
  fs.writeFileSync(path.join(output,'reward.json'),JSON.stringify(reward)+'\n');
  console.log(JSON.stringify(reward));
}

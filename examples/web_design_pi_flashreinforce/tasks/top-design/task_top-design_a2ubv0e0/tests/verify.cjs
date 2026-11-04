const fs=require('fs'),path=require('path'),{spawn}=require('child_process');
const {chromium}=require('playwright');
const installRoles=require('./browser-roles');
const root=process.env.TASK_WORKSPACE;
const log='/logs/verifier';
const result={identity:0,context_hierarchy:0,system_and_craft:0};
const detail={checks:{},preserved:false};
const mean=a=>a.reduce((s,v)=>s+Number(v),0)/a.length;
const norm=s=>s.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g,'');
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const port=3197;
let server,browser,held;
async function assertion(name,fn) {
  try {const v=await fn(); detail.checks[name]=v;return !!(typeof v==='object'?v.ok:v)}
  catch(e) {detail.checks[name]={error:String(e)};return false}
}
async function contentGroup(anchor,predicate) {return anchor.locator('xpath=ancestor::*['+predicate+'][1]')}
async function measure(loc) {return loc.evaluate(el=>roles.sample(el))}
async function main() {
    held=path.join(root,'app','role-reuse-check');fs.mkdirSync(held,{recursive:true});
    fs.writeFileSync(path.join(held,'page.jsx'),`import {createElement} from 'react';
import {Button} from '@/components/ui/button';
import {Card,CardHeader,CardTitle,CardDescription,CardContent} from '@/components/ui/card';
export default async function Reuse({searchParams}){const wrappers=JSON.parse((await searchParams).contexts||'[]');return <div>{wrappers.map((chain,i)=>chain.reduce((child,frame,j)=>createElement(frame.tag,{...frame.props,...(j===0?{'data-reuse':i}:{}),key:j},child),<Card><CardHeader><CardTitle>Harbour ledger</CardTitle><CardDescription>Collection notes</CardDescription></CardHeader><CardContent><Button>Request a copy</Button><Button variant="outline">More information</Button></CardContent></Card>))}</div>}`);
  fs.rmSync(path.join(root,'.next'),{recursive:true,force:true});
  const stream=fs.openSync(path.join(log,'server.log'),'w');
  server=spawn(process.execPath,[path.join(root,'node_modules/next/dist/bin/next'),'dev','--hostname','127.0.0.1','--port',String(port)],{cwd:root,detached:true,stdio:['ignore',stream,stream],env:{...process.env,NEXT_TELEMETRY_DISABLED:'1'}});
  const url=`http://127.0.0.1:${port}`;
  let ready=false;
  for(let i=0;i<180;i++) {
    try {const r=await fetch(url);if(r.ok){ready=true;break}}catch{}
    await wait(500);
  }
  if(!ready) throw Error('Exhibition did not start');
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1440,height:1100},reducedMotion:'reduce'});
  await page.addInitScript(installRoles);
  const external=[];
  await page.route('**/*',route=>{
    const u=new URL(route.request().url());
    if(['127.0.0.1','localhost'].includes(u.hostname)||['data:','blob:'].includes(u.protocol))return route.continue();
    external.push(u.origin);return route.abort();
  });
  await page.goto(url,{waitUntil:'networkidle',timeout:120000});
  await page.evaluate(()=>document.fonts.ready);
  const hero=await contentGroup(page.getByRole('heading',{includeHidden:true,name:/After the last ferry/i}),'descendant::img[contains(@src,"after-the-last-ferry")]');
  const transcript=await contentGroup(page.getByRole('heading',{includeHidden:true,name:/What the shore remembers/i}),'contains(normalize-space(.),"Transcribed by")');
  const listening=await contentGroup(page.getByRole('heading',{includeHidden:true,name:/Stay with the sound/i}),'contains(normalize-space(.),"The waiting room radio")');
  const quote=transcript.getByText(/The rope makes a little complaint against the bollard/i).first();
  const attribution=transcript.getByText(/Mara Vale, field notebook/i);
  const timestamp=transcript.getByText(/00:41.*01:06/);
  const firstTitle=listening.getByRole('heading',{includeHidden:true,name:/Rope against the bollard/i});
  const firstCard=firstTitle.locator('xpath=ancestor::*[descendant::button][1]');
  const description=firstCard.getByText(/North quay.*1978/i);
  const duration=firstCard.getByText(/04:32.*mono tape/i);
  const transcriptCard=quote.locator('xpath=ancestor::*[contains(normalize-space(.),"Transcribed by")][1]');
  const attrs=await Promise.all([transcript,listening].map(l=>l.evaluate(el=>{const chain=[];for(let node=el;node&&node!==document.body;node=node.parentElement){const props={};for(const a of node.attributes){if(a.name==='style'){props.style=Object.fromEntries([...node.style].map(k=>[k.startsWith('--')?k:k.replace(/-([a-z])/g,(_,c)=>c.toUpperCase()),node.style.getPropertyValue(k)]))}else props[a.name==='class'?'className':a.name]=a.value}chain.push({tag:node.tagName.toLowerCase(),props})}return chain})));
  // One preservation gate: user asks to keep words, artwork and listening controls.
  const body=norm(await page.locator('main').innerText());
  const phrases=[
    'Signal Archive','Exhibition 08','After the last ferry','Voices, machines and small silences from the working waterfront',
    'Field recordings by Mara Vale, 1978–1986','3 November — 20 December 2026','From the exhibition print series',
    'What the shore remembers','Mara Vale carried a portable recorder along the same stretch of waterfront for eight years',
    'These tapes hold the things a photograph leaves out','The rope makes a little complaint against the bollard',
    'Then nothing. Then the engine starts, further away than you thought','You can hear the space where the boat was',
    'Mara Vale, field notebook','00:41 — 01:06','Transcribed by J. Orr','Stay with the sound',
    'Three fragments from a shore that kept working after the passengers went home','Rope against the bollard',
    'Night engine, empty deck','The waiting room radio','SA-078','SA-112','SA-145','04:32','06:18','03:56',
    'Preserved with the permission of the recordist’s estate','An independent home for recordings of ordinary places'
  ];
  const missing=phrases.filter(p=>!body.includes(norm(p)));
  const assets=await page.locator('img').evaluateAll(imgs=>['wordmark.svg','after-the-last-ferry.svg'].every(n=>imgs.some(i=>i.src.endsWith(n)&&i.complete&&i.naturalWidth>0)));
  const crypto=require('crypto');
  const hashes=JSON.parse(fs.readFileSync(path.join(__dirname,'artwork.json'),'utf8'));
  const artwork=Object.entries(hashes).every(([n,h])=>crypto.createHash('sha256').update(fs.readFileSync(path.join(root,'public/artwork',n))).digest('hex')===h);
  const open=firstCard.getByRole('button',{name:/Listen/i});
  await open.click();
  const dialog=page.getByRole('dialog');await dialog.waitFor({state:'visible'});
  const dialogTitle=dialog.getByRole('heading',{includeHidden:true,name:/Rope against the bollard/i});
  const dialogDescription=dialog.getByText(/A short extract from the original reel/i);
  const dialogMeta=dialog.getByText(/Digitised from quarter-inch tape/i);
  const play=dialog.getByRole('button',{name:/Play preview/i});await play.click();
  await dialog.getByText('Playing preview',{exact:true}).waitFor();
  const audio=await dialog.locator('audio').evaluate(a=>!a.paused&&!a.error&&a.currentSrc.includes('/audio/'));
  await dialog.getByRole('button',{name:/Pause preview/i}).click();
  const paused=await dialog.locator('audio').evaluate(a=>a.paused);
  await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
  let reelsOK=true;
  for(const title of ['Night engine, empty deck','The waiting room radio']) {
    const card=listening.getByRole('heading',{includeHidden:true,name:title}).locator('xpath=ancestor::*[descendant::button][1]');
    await card.getByRole('button',{name:/Listen/i}).click();
    reelsOK&&=await dialog.getByRole('heading',{includeHidden:true,name:title}).isVisible();
    await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
  }
  detail.preservation={missing,assets,artwork,audio,paused,reelsOK,external};
  detail.preserved=!missing.length&&assets&&artwork&&audio&&paused&&reelsOK&&!external.length;
  await open.click();await dialog.waitFor({state:'visible'});
  // Pillar 4 "Never use pure black or pure white"; case-studies §9 "Limited
  // palettes (2-3 colors max)". Count color families, not shades/alpha derivatives.
  const identity=[];
  identity.push(await assertion('owned_surfaces',async()=>{
    const ss=await Promise.all([hero,transcript,listening,dialog].map(measure));
    const ok=await page.evaluate(ss=>ss.every(s=>roles.family(s.bg)==='neutral')&&
      ss.every(s=>roles.family(s.fg)==='neutral'),ss);
    const gradients=await Promise.all([hero,transcript,listening,dialog].map(l=>l.evaluate(el=>roles.gradientOK(el))));
    return {ok:ok&&gradients.every(Boolean),ss,gradients};
  }));
  identity.push(await assertion('limited_owned_palette',async()=>{
    const locs=[hero.locator('h1'),transcriptCard,quote,attribution,timestamp,firstCard,firstTitle,description,duration,dialogTitle,dialogDescription,dialogMeta];
    const ss=await Promise.all(locs.map(measure));
    return {ok:await page.evaluate(ss=>ss.every(s=>['neutral','signal'].includes(roles.family(s.fg))&&roles.family(s.bg)==='neutral'),ss),ss};
  }));
  // Pillar 4: "the accent appears only on CTAs, links, and single-detail moments."
  identity.push(await assertion('accent_with_restraint',async()=>{
    const links=await Promise.all([hero.locator('a').first(),transcript.getByRole('link',{includeHidden:true}).first(),play].map(measure));
    const structure=await Promise.all([hero.locator('h1'),quote,firstCard,firstTitle,description,duration,dialogTitle,dialogMeta].map(measure));
    return {ok:await page.evaluate(({links,structure})=>links.some(s=>[s.fg,s.bg,s.border].some(c=>roles.family(c)==='signal'))&&
      structure.every(s=>roles.family(s.fg)==='neutral'&&roles.family(s.bg)==='neutral'),{links,structure}),links,structure};
  }));
  // Pillar 4: "Contextual color shifts between sections create visual chapters";
  // "Design the system for both light and dark contexts, not individual instances."
  const contexts=[];
  for(const [name,locs] of [['reading',[quote,attribution,timestamp,transcriptCard]],['listening',[firstTitle,description,duration,firstCard]],['popup',[dialogTitle,dialogDescription,dialogMeta,dialog]]]) {
    contexts.push(await assertion(name+'_hierarchy',async()=>{
      const handles=await Promise.all(locs.map(l=>l.elementHandle()));
      const h=await page.evaluate(els=>roles.hierarchy(...els),handles);
      const [light,dark]=await Promise.all([transcript,listening].map(measure));
      const shift=await page.evaluate(({light,dark})=>roles.lum(light.bg)>roles.lum(dark.bg),{light,dark});
      return {...h,ok:h.ok&&shift};
    }));
  }
  const system=[];
  system.push(await assertion('focus_across_contexts',async()=>{
    const controls=[transcript.getByRole('link',{includeHidden:true}).first(),open,play];const states=[];
    // Inspect page controls without the modal intercepting keyboard navigation.
    await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
    for(let i=0;i<controls.length;i++) {
      if(i===2){await open.click();await dialog.waitFor({state:'visible'})}
      await controls[i].evaluate(e=>e.blur());
      const before=await controls[i].evaluate(e=>getComputedStyle(e).boxShadow);
      await page.keyboard.press('Tab');
      await controls[i].focus();
      states.push(await controls[i].evaluate((e,before)=>roles.focus(e,before),before));
    }
    return {ok:states.every(Boolean),states};
  }));
  system.push(await assertion('selection_across_contexts',async()=>{
    const states=await Promise.all([quote,firstTitle,dialogTitle].map(l=>l.evaluate(el=>roles.selection(el))));
    return {ok:states.every(Boolean),states};
  }));
  await page.screenshot({path:path.join(log,'exhibition.png'),fullPage:true});
  // Implementation Notes: "extend their design tokens and components as the
  // foundation"; technical-stack §1: "CSS Custom Properties (required)".
  // Exercise the real shared components on an unseen route, in the page's own
  // context wrappers. This accepts added aliases, different variables, CSS
  // Modules, inline theme roles, and all normal shared component implementations.
  system.push(await assertion('shared_role_propagation',async()=>{
    const p=await browser.newPage();await p.addInitScript(installRoles);await p.goto(url+'/role-reuse-check?contexts='+encodeURIComponent(JSON.stringify(attrs)),{waitUntil:'networkidle',timeout:120000});
    await p.addStyleTag({content:'*, *::before, *::after { transition:none !important; animation:none !important }'});
    const checks=await p.evaluate(()=>{
      const colorVars=new Set();
      function scan(rules){for(const rule of rules){if(rule.style)for(const prop of rule.style){if(prop.startsWith('--')&&!prop.startsWith('--tw-'))colorVars.add(prop)}if(rule.cssRules)scan(rule.cssRules)}}
      for(const sheet of document.styleSheets){try{scan(sheet.cssRules)}catch{}}
      return [...document.querySelectorAll('[data-reuse]')].map(w=>{
        const card=w.firstElementChild,button=w.querySelector('button');
        const original=[roles.sample(card),roles.sample(button)];
        const branded=original.every(s=>roles.family(s.bg)!=='other'&&roles.family(s.bg)!=='pure'&&['neutral','signal'].includes(roles.family(s.fg)))&&roles.family(original[0].bg)==='neutral';
        let fg=false,bg=false;
        // Perturb only color-valued custom properties. This proves actual role
        // propagation; token-looking strings or an unrelated stylesheet do not pass.
        for(const prop of colorVars){
          const value=getComputedStyle(w).getPropertyValue(prop).trim();
          if(!value||!CSS.supports('color',value))continue;
          const nodes=[document.documentElement,w];
          const saved=nodes.map(n=>[n.style.getPropertyValue(prop),n.style.getPropertyPriority(prop)]);
          nodes.forEach(n=>n.style.setProperty(prop,'rgb(31 117 79)','important'));
          const changed=[roles.sample(card),roles.sample(button)];
          fg ||= changed.some((s,i)=>roles.different(s.fg,original[i].fg));
          bg ||= changed.some((s,i)=>roles.different(s.bg,original[i].bg));
          nodes.forEach((n,i)=>saved[i][0]?n.style.setProperty(prop,...saved[i]):n.style.removeProperty(prop));
        }
        return {branded,fg,bg,original};
      });
    });
    await p.close();return {ok:checks.length===2&&checks.every(c=>c.branded&&c.fg&&c.bg),checks};
  }));
  result.identity=mean(identity);result.context_hierarchy=mean(contexts);result.system_and_craft=mean(system);
  if(!detail.preserved)for(const key in result)result[key]=0;
}
main().catch(e=>{detail.error=e.stack;for(const k in result)result[k]=0}).finally(async()=>{
  if(browser)await browser.close();
  if(server){try{process.kill(-server.pid,'SIGTERM')}catch{}}
  if(held)fs.rmSync(held,{recursive:true,force:true});
  fs.writeFileSync(path.join(log,'measurements.json'),JSON.stringify(detail,null,2));
  fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(result));
  console.log(JSON.stringify(result));
});

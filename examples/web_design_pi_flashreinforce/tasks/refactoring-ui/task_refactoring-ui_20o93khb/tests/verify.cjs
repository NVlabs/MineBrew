const {chromium} = require('playwright');
const {PNG} = require('pngjs');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const root = path.resolve(process.argv[2] || '/work/support-console');
const out = process.argv[3] || '/logs/verifier';
fs.mkdirSync(out, {recursive:true});
const reward = {dark_palette:0, component_readability:0, theme_preference:0};
const details = {};
let server, browser;
const mean = xs => xs.filter(Boolean).length / xs.length;
const lum = c => c.slice(0,3).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);
const ratio = (a,b) => (Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
const chroma = c => Math.max(...c.slice(0,3))-Math.min(...c.slice(0,3));
const sat = c => {const hi=Math.max(...c.slice(0,3))/255, lo=Math.min(...c.slice(0,3))/255; return hi===lo?0:(hi-lo)/(1-Math.abs(hi+lo-1));};
function anchor(p,key) {
  const map = {
    ticket:p.locator('#ticket').or(p.getByRole('article').filter({has:p.getByRole('heading',{name:'Webhook deliveries paused'})})).first(),
    raised:p.locator('#quick-actions').or(p.getByRole('complementary',{name:'Quick actions'})).first(),
    summary:p.getByText(/^The customer paused the destination/),
    input:p.getByRole('textbox',{name:'Private note'}),
    assign:p.getByRole('button',{name:'Assign to me',exact:true}),
    snooze:p.getByRole('button',{name:'Snooze 1 hour',exact:true}),
    save:p.getByRole('button',{name:'Save note',exact:true}),
    light:p.getByRole('button',{name:/Light/,exact:false}),
    dark:p.getByRole('button',{name:/Dark/,exact:false}),
    code:p.locator('pre,code').filter({hasText:'replay'}).first(),
    image:p.getByRole('img').first(),
    loading:p.getByRole('status',{name:'Loading delivery history'}),
    feedback:p.locator('[aria-live="polite"]').filter({hasNotText:'Loading delivery history'}),
    statuses:p.locator('#waiting, #healthy, #failed')
  };
  // Badges may be restyled or given new classes/IDs; their visible meaning is the contract.
  if(key==='badges') return [p.getByText('Waiting on customer',{exact:false}),p.getByText('Credentials accepted',{exact:false}),p.getByText('Replay failed',{exact:false})];
  return map[key];
}
// Inspect computed, composited colors, not CSS declarations or token names.
function inspect(el, mode='style') {
  const ctx=document.createElement('canvas').getContext('2d');
  const rgba=s=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].map((n,i)=>i===3?n/255:n);};
  const over=(a,b)=>{const alpha=a[3]+b[3]*(1-a[3]);return [...[0,1,2].map(i=>alpha?(a[i]*a[3]+b[i]*b[3]*(1-a[3]))/alpha:0),alpha];};
  const bg=e=>e?over(rgba(getComputedStyle(e).backgroundColor),bg(e.parentElement)):[255,255,255,1];
  // CSS filters also affect rendered colors (including a mistaken page-wide inversion).
  const rendered=(e,c)=>{const filters=[];for(let n=e;n;n=n.parentElement){const f=getComputedStyle(n).filter;if(f!=='none')filters.push(f);}if(!filters.length)return c;ctx.clearRect(0,0,1,1);ctx.filter=filters.join(' ');ctx.fillStyle=`rgba(${c[0]},${c[1]},${c[2]},${c[3]})`;ctx.fillRect(0,0,1,1);const d=[...ctx.getImageData(0,0,1,1).data];ctx.filter='none';return d.map((v,i)=>i===3?v/255:v);};
  const luminance=c=>c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
  const contrast=(a,b)=>(Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
  const visible=e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden'&&getComputedStyle(e).display!=='none'&&Number(getComputedStyle(e).opacity)>0;};
  const style=e=>{const s=getComputedStyle(e), back=bg(e), outside=bg(e.parentElement);return {bg:rendered(e,back),outside:rendered(e.parentElement,outside),color:rendered(e,over(rgba(s.color),back)),border:rendered(e,over(rgba(s.borderTopColor),outside)),borderWidth:parseFloat(s.borderTopWidth),borderStyle:s.borderTopStyle,outline:rendered(e,over(rgba(s.outlineColor),outside)),outlineWidth:parseFloat(s.outlineWidth),outlineStyle:s.outlineStyle,shadow:s.boxShadow,filter:s.filter,opacity:s.opacity,visible:visible(e)};};
  if(mode==='style') return style(el);
  if(mode==='text') {
    const nodes=[];const walk=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
    while(walk.nextNode()) {
      const node=walk.currentNode,e=node.parentElement;
      if(!node.textContent.trim()||!visible(e)||e.closest('script,style'))continue;
      const s=getComputedStyle(e),back=bg(e),fore=over(rgba(s.color),back);
      // accessibility-depth.md 1.4: "Large text (≥18px or ≥14px bold) | 3:1".
      // Union with SKILL.md's 18px+ large-text definition, as required.
      const size=parseFloat(s.fontSize),large=size>=18||(size>=14&&parseInt(s.fontWeight)>=700);
      const minimum=large?3:4.5;
      nodes.push({text:node.textContent.trim(),contrast:contrast(rendered(e,fore),rendered(e,back)),minimum});
    }
    return nodes;
  }
  if(mode==='placeholder') {
    const s=getComputedStyle(el,'::placeholder'),back=bg(el),c=rgba(s.color);c[3]*=Number(s.opacity);
    return contrast(rendered(el,over(c,back)),rendered(el,back));
  }
  if(mode==='focus') {
    const s=style(el),shadowColors=(s.shadow.match(/rgba?\([^)]*\)/g)||[]).map(rgba);
    return {...s,shadowColors:shadowColors.map(c=>over(c,s.outside))};
  }
}
async function info(loc,mode='style'){return loc.evaluate(inspect,mode);}
async function textOK(loc) {
  const rows=await info(loc,'text');
  return rows.length>0 && rows.every(x=>x.contrast+1e-6>=x.minimum);
}
async function settle(p) {
  await p.waitForLoadState('networkidle');
  await p.evaluate(()=>document.fonts.ready);
  await p.evaluate(async()=>{await Promise.all([...document.images].map(im=>im.decode().catch(()=>{})));await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
  // Finish transitions before measuring; there is no time-based pass/fail threshold.
  await p.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{}))));
}
async function choose(p,theme){await anchor(p,theme).click();await settle(p);await p.mouse.move(0,0);}
async function imageLightness(p) {
  const buffer=await anchor(p,'image').screenshot({animations:'disabled'}), png=PNG.sync.read(buffer);
  let sum=0;for(let i=0;i<png.data.length;i+=4)sum+=lum([...png.data.subarray(i,i+3)]);
  return sum/(png.width*png.height);
}
async function focusOK(p,loc) {
  await loc.blur();await p.mouse.move(0,0);const before=await info(loc);
  await p.keyboard.press('Tab');await loc.focus();const after=await info(loc,'focus');
  // theming-dark-mode.md: "Focus states visible" and "UI components: 3:1 minimum".
  const outline=after.outlineStyle!=='none'&&after.outlineWidth>0&&ratio(after.outline,after.outside)>=3;
  const shadow=after.shadow!==before.shadow&&after.shadowColors.some(c=>ratio(c,after.outside)>=3);
  const border=JSON.stringify(after.border)!==JSON.stringify(before.border)&&after.borderWidth>0&&ratio(after.border,after.outside)>=3;
  return outline||shadow||border;
}
async function measure(p) {
  const b=await p.locator('body').evaluate(inspect);
  const primaryInk=await info(anchor(p,'summary'));
  const ticket=await info(anchor(p,'ticket')),raised=await info(anchor(p,'raised')),brand=await info(anchor(p,'assign'));
  const media=await imageLightness(p);
  // Five independent dark-mode component combinations; light is also observed for diagnostics.
  const bodyRows=await p.locator('body').evaluate(el=>{
    const excluded=[...el.querySelectorAll('button,input,pre,[role="status"],.badge')];
    const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT),parents=[];
    while(walker.nextNode()){const n=walker.currentNode;if(n.textContent.trim()&&!n.parentElement.closest('script,style')&&!excluded.some(e=>e.contains(n)))parents.push(n.parentElement);}
    return [...new Set(parents)].map((e,i)=>{e.dataset.probeAnchor='t'+i;return e.dataset.probeAnchor;});
  });
  const prose=[];for(const key of bodyRows)prose.push(await textOK(p.locator(`[data-probe-anchor="${key}"]`)));
  const input=anchor(p,'input'),is=await info(input);
  // Testing Dark Mode: "Forms inputs clearly visible"; UI components 3:1.
  const inputContrast=ratio(is.color,is.bg)>=4.5 && await info(input,'placeholder')>=4.5;
  const inputBoundary=ratio(is.bg,is.outside)>=3||(is.borderWidth>0&&ratio(is.border,is.outside)>=3);
  const inputFocus=await focusOK(p,input);
  const actionResults=[];
  for(const key of ['assign','snooze','save','light','dark']) {
    const loc=anchor(p,key),s=await info(loc);
    let ok=await textOK(loc);
    ok=ok&&(ratio(s.bg,s.outside)>=3||(s.borderWidth>0&&ratio(s.border,s.outside)>=3));
    await loc.hover();await settle(p);ok=ok&&await textOK(loc);
    await p.mouse.move(0,0);await settle(p);
    ok=ok&&await focusOK(p,loc);
    // Any inline action icon must remain legible as well.
    for(const svg of await loc.locator('svg').all()) {const v=await info(svg);ok=ok&&ratio(v.color,v.bg)>=3;}
    actionResults.push(ok);
  }
  const code=await textOK(anchor(p,'code'));
  const stateResults=[];
  for(const badge of anchor(p,'badges'))stateResults.push(await textOK(badge));
  stateResults.push(await textOK(anchor(p,'loading')));
  // A loading indicator may be skeletons, an SVG, a spinner or simply readable loading text.
  const bones=anchor(p,'loading').locator('.skeleton');
  if(await bones.count())for(const bone of await bones.all()){const s=await info(bone);stateResults.push(ratio(s.bg,s.outside)>=3||(s.borderWidth>0&&ratio(s.border,s.outside)>=3));}
  details[p._themeLabel+'Contrast']={prose, inputContrast,inputBoundary,inputFocus,actions:actionResults,code,states:stateResults};
  return {base:b.bg,ink:primaryInk.color,card:ticket.bg,raised:raised.bg,brand:brand.bg,media,readable:[prose.every(Boolean),inputContrast&&inputBoundary&&inputFocus,actionResults.every(Boolean),code,stateResults.every(Boolean)]};
}
async function preservation(p) {
  for(const key of ['ticket','raised','input','assign','snooze','save','code','image','loading','light','dark'])if(!await anchor(p,key).isVisible())return false;
  for(const badge of anchor(p,'badges'))if(!await badge.isVisible())return false;
  if(!await anchor(p,'image').evaluate(e=>e.complete&&e.naturalWidth>0))return false;
  const text=await anchor(p,'ticket').innerText();
  if(!text.includes('SD-1048')||!text.includes('Northline Demo')||!text.includes('rotating credentials'))return false;
  const code=await anchor(p,'code').innerText();
  if(!code.includes('northline-demo')||!code.includes('retries'))return false;
  await anchor(p,'assign').click();if(!/assigned to you/i.test(await anchor(p,'feedback').innerText()))return false;
  await anchor(p,'snooze').click();if(!/snoozed.*1 hour/i.test(await anchor(p,'feedback').innerText()))return false;
  await anchor(p,'input').fill('');await anchor(p,'save').click();
  if(!/enter a note/i.test(await anchor(p,'feedback').innerText()))return false;
  for(const note of ['Shift handoff: endpoint verified.', 'Customer will retry after 21:00.']) {
    await anchor(p,'input').fill(note);await anchor(p,'save').click();
    if(!(await anchor(p,'feedback').innerText()).includes(note))return false;
  }
  return true;
}
async function attempt(name,fn,fallback=false){try{return await fn();}catch(e){details[name+'Error']=String(e);return fallback;}}
(async()=>{
  server=http.createServer((req,res)=>{
    const f=path.resolve(root,'.'+decodeURIComponent(new URL(req.url,'http://local').pathname.replace(/\/$/,'/index.html')));
    if(!f.startsWith(root+path.sep)){res.writeHead(403).end();return;}
    fs.readFile(f,(err,data)=>{if(err){res.writeHead(404).end();return;}res.setHeader('Content-Type',({'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml','.png':'image/png','.webp':'image/webp'})[path.extname(f)]||'application/octet-stream');res.end(data);});
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const url=`http://127.0.0.1:${server.address().port}`;
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const ctx=await browser.newContext({viewport:{width:1280,height:1440},colorScheme:'light',reducedMotion:'reduce'});
  const p=await ctx.newPage();p.setDefaultTimeout(10000);await p.goto(url);await settle(p);
  const measurements={},guards=[];
  for(const theme of ['light','dark']) {
    await choose(p,theme);p._themeLabel=theme;
    guards.push(await attempt(theme+'Preservation',()=>preservation(p)));
    measurements[theme]=await attempt(theme+'Measurement',()=>measure(p),null);
  }
  const {light,dark}=measurements;
  const same=(x,y)=>x&&y&&x.every((v,i)=>Math.abs(v-y[i])<1);
  async function signature(page){return page.locator('body').evaluate(inspect).then(x=>[...x.bg,...x.color]);}
  const expected={};for(const theme of ['light','dark']){await choose(p,theme);expected[theme]=await signature(p);}
  const defaults=[];
  for(const os of ['dark','light']){
    const c=await browser.newContext({colorScheme:os});const q=await c.newPage();q.setDefaultTimeout(10000);await q.goto(url);await settle(q);
    defaults.push(same(await signature(q),expected[os]));await c.close();
  }
  const saved=[];
  // Theme Toggle UI / Persistence: "localStorage.getItem('theme') || ... system fallback".
  // Observe both choices through the control, under both OS preferences, without assuming a storage key.
  for(const os of ['dark','light']){
    const c=await browser.newContext({colorScheme:os});const q=await c.newPage();q.setDefaultTimeout(10000);await q.goto(url);await settle(q);
    const results=[];
    for(const choice of ['dark','light','dark']){
      await choose(q,choice);await q.reload();await settle(q);results.push(same(await signature(q),expected[choice]));
      await q.emulateMedia({colorScheme:choice==='dark'?'light':'dark'});await q.reload();await settle(q);results.push(same(await signature(q),expected[choice]));
    }
    saved.push(results.every(Boolean));await c.close();
  }
  // Dark Mode Color Principles: "Use dark grays, not pure black", "Reduce contrast slightly".
  // No example hex value is mandatory. Relative lightness and non-endpoint colors are the loosest checks.
  if(light&&dark){
    const palette=[
      lum(dark.base)>0&&lum(dark.base)<lum(light.base)&&lum(dark.base)<lum(dark.ink),
      dark.ink.slice(0,3).some(c=>c<255)&&lum(dark.ink)>lum(dark.base),
      // "Elevate with lightness, not shadow".
      lum(dark.card)>lum(dark.base)&&lum(dark.raised)>lum(dark.card),
      // "Desaturate colors" / "Brand colors still recognizable". RGB chroma OR HSL saturation;
      // the reference's own lighter-blue example decreases chroma while increasing HSL saturation.
      dark.brand[2]>dark.brand[0]&&dark.brand[2]>=dark.brand[1]&&
        (chroma(dark.brand)<chroma(light.brand)||sat(dark.brand)<sat(light.brand)),
      // Component Considerations: "Reduce brightness/contrast of images in dark mode";
      // Testing checklist: "Images don't blow out". Allow one 8-bit step for screenshot rasterization noise.
      dark.media + 1/255 < light.media
    ];
    details.palette=palette;reward.dark_palette=mean(palette);
    // Testing Dark Mode: normal 4.5:1, large 3:1, UI 3:1; each component family gets its own credit.
    details.readability=dark.readable;reward.component_readability=mean(details.readability);
  }
  details.defaults=defaults;details.saved=saved;
  // Each preference assertion covers both directions, so a permanently light page earns no credit.
  reward.theme_preference=mean([!same(expected.light,expected.dark)&&defaults.every(Boolean),!same(expected.light,expected.dark)&&saved.every(Boolean)]);
  details.preservation=guards;
  // One content/interaction preservation gate, as requested. Theme styles have no file protection.
  if(!guards.every(Boolean))for(const key in reward)reward[key]=0;
})().catch(e=>{details.fatal=String(e);}).finally(async()=>{
  if(browser)await browser.close();if(server)await new Promise(r=>server.close(r));
  fs.writeFileSync(path.join(out,'diagnostics.json'),JSON.stringify(details,null,2));
  fs.writeFileSync(path.join(out,'reward.json'),JSON.stringify(reward,null,2)+'\n');
});

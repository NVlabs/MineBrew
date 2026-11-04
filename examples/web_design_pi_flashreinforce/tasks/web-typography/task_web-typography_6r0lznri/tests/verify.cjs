const fs=require('fs'),path=require('path'),http=require('http'),{spawnSync}=require('child_process');
let pw; try {pw=require('/opt/browser/node_modules/playwright')} catch {pw=require('playwright')}
const {snapshot}=require('./page-state.cjs');
const root=path.resolve(process.argv[2] || '/home/learner/fieldwork');
const logs=process.argv[3] || '/logs/verifier'; fs.mkdirSync(logs,{recursive:true});
const result={variable_registration:0,role_matching:0,single_family_delivery:0};
const diagnostic={preservation:[],roles:[],registrations:[],delivery:[]};
const approved=JSON.parse(fs.readFileSync(path.join(__dirname,'approved.json')));
const mean=xs=>xs.reduce((s,x)=>s+Number(x),0)/xs.length;
const fontInfo=fonts=>{
 const p=spawnSync('python3',[path.join(__dirname,'font-info.py')],{input:JSON.stringify(fonts),encoding:'utf8',maxBuffer:8e6});
 if(p.status!==0)throw Error(p.stderr);return JSON.parse(p.stdout);
};
const fixtures={};for(const style of ['Regular','Italic'])fixtures[style]=fs.readFileSync(path.join(__dirname,`reference/Inter-${style}.woff2`)).toString('base64');

const roles={
 'index.html':[['#overview-copy',400],['#nav-lesson',450],['.label',600],['#completed',700],['#overview-heading',700]],
 'lesson.html':[['#lesson-copy',400],['#nav-notes',450],['#lesson-section',600],['#lesson-heading',700],['#lesson-strong',700],['#lesson-em',400,'italic'],['#lesson-note',400,'italic'],['#note-strong',700,'italic']],
 'notes.html':[['#notes-copy',400],['#nav-overview',450],['h2',600],['#notes-heading',700],['#instructor-note',400,'italic']]
};
// Resolve real text if an edit has moved markup or changed IDs without changing the product.
const roleTexts={};
for(const file of Object.keys(roles))for(const [selector] of roles[file]){
 roleTexts[`${file}/${selector}`]=require('./role-text.json')[`${file}/${selector}`];
}
async function compareRole(page,file,selector,weight,style='normal'){
 const text=roleTexts[`${file}/${selector}`];
 const state=await page.evaluate(({selector,text})=>{
  const norm=s=>s.replace(/\s+/g,' ').trim();
  let e=document.querySelector(selector);
  if(!e || norm(e.textContent)!==text)e=[...document.querySelectorAll('body *')].reverse().find(x=>norm(x.textContent)===text);
  if(!e)return null;
  const c=getComputedStyle(e); const keys=['fontFamily','fontSize','fontWeight','fontStyle','fontStretch','fontOpticalSizing','fontVariationSettings','fontFeatureSettings','fontKerning','fontVariantCaps','fontVariantNumeric','fontSynthesis','letterSpacing','wordSpacing','textTransform'];
  const r=e.getBoundingClientRect();
  return {css:Object.fromEntries(keys.map(k=>[k,c[k]])),visible:r.width>0&&r.height>0&&c.visibility==='visible'&&c.display!=='none'};
 },{selector,text});
 if(!state)return false;
 async function render(expected){
  await page.evaluate(({state,text,expected,weight,style})=>{
   document.querySelector('#__render_probe')?.remove();
   const e=document.createElement('div');e.id='__render_probe';
   e.style.cssText='all: initial !important; display:block !important; position:fixed !important; left:0 !important; top:0 !important; width:1100px !important; height:180px !important; padding:8px !important; box-sizing:border-box !important; z-index:2147483647 !important; color:#000 !important; background:#fff !important; line-height:1.6 !important; white-space:normal !important; overflow:hidden !important;';
   for(const [k,v] of Object.entries(state.css))e.style.setProperty(k.replace(/[A-Z]/g,x=>'-'+x.toLowerCase()),v,'important');
   if(expected){
    e.style.setProperty('font-family','__Expected','important');
    e.style.setProperty('font-weight',String(weight),'important');
    e.style.setProperty('font-style',style,'important');
    e.style.setProperty('font-synthesis','none','important');
    // Standard weight/style properties control these registered axes. Other supported
    // axes (e.g. opsz) and optical sizing remain the product's choice.
    const axes=state.css.fontVariationSettings.split(',').filter(x=>!/["'](?:wght|ital|slnt)["']/.test(x));
    e.style.setProperty('font-variation-settings',axes.join(',')||'normal','important');
   }
   e.textContent=text;document.body.append(e);
  },{state,text,expected,weight,style});
  await page.evaluate(async()=>{const e=document.querySelector('#__render_probe');e.getBoundingClientRect();const c=getComputedStyle(e);await document.fonts.load(`${c.fontStyle} ${c.fontWeight} ${c.fontSize} ${c.fontFamily}`,e.textContent);await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))});
  return page.locator('#__render_probe').screenshot({animations:'disabled',timeout:30000});
 }
 const actual=await render(false),expected=await render(true);
 await page.evaluate(()=>document.querySelector('#__render_probe')?.remove());
 const pass=state.visible&&Number(state.css.fontWeight)===weight&&state.css.fontStyle===style&&actual.equals(expected);
 diagnostic.roles.push({file,selector,weight,style,pass,computed:state.css});
 return pass;
}
(async()=>{
 const server=http.createServer((q,r)=>{
  try{
   const filename=path.resolve(root,'.'+decodeURIComponent(q.url.split('?')[0]));
   if(!filename.startsWith(root+path.sep))throw Error('path');
   r.setHeader('Content-Type',({'.css':'text/css','.html':'text/html','.woff2':'font/woff2','.ttf':'font/ttf','.js':'text/javascript'})[path.extname(filename)]||'application/octet-stream');
   r.end(fs.readFileSync(filename));
  }catch{r.statusCode=404;r.end('Not found')}
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const origin=`http://127.0.0.1:${server.address().port}`;
 let browser;
 try{
  browser=await pw.chromium.launch({headless:true,args:['--no-sandbox']});
  const context=await browser.newContext({viewport:{width:1280,height:1000}});
  await context.route('**/*',route=>route.request().url().startsWith(origin)||route.request().url().startsWith('data:')?route.continue():route.abort());
  const page=await context.newPage();const downloads={},pending=[];let collecting=false;
  page.on('response',response=>{
   if(!collecting)return;
   pending.push((async()=>{
    try{if(response.ok()){const b=await response.body();if(['wOF2','wOFF','OTTO','\x00\x01\x00\x00'].includes(b.subarray(0,4).toString('latin1')))downloads[response.url()]=b.toString('base64')}}catch{}
   })());
  });
  const normalGroups={450:[],600:[],700:[]},bodyChecks=[],italicChecks=[];
  for(const width of [1280,390]){
   await page.setViewportSize({width,height:1000});
   for(const file of Object.keys(roles)){
    collecting=true;
    await page.goto(`${origin}/${file}`,{waitUntil:'networkidle',timeout:30000});
    await page.evaluate(()=>document.fonts.ready);
    await Promise.all(pending);collecting=false;
    const got=await snapshot(page),want=approved[`${width}/${file}`];
    // The user explicitly keeps approved copy, role tokens, sizes, colors, fallbacks and layout.
    // Text and semantic computed values permit changes to formatting, names and markup.
    const failures=[];
    for(const k of ['text','tokens','links','layout'])if(JSON.stringify(got[k])!==JSON.stringify(want[k]))failures.push(k);
    for(const item of want.items){
     if(!got.items.some(x=>x.text===item.text&&JSON.stringify(x.style)===JSON.stringify(item.style)&&JSON.stringify(x.fallbacks)===JSON.stringify(item.fallbacks)))failures.push(item.text);
    }
    if(failures.length)diagnostic.preservation.push({file,width,failures,text:got.text,expected:want.text});
    if(width!==1280)continue;
    const declarations=await page.evaluate(()=>[...document.fonts].map(f=>({family:f.family.replace(/["']/g,'').toLowerCase(),weight:f.weight,style:f.style})));
    const family=await page.locator('body').evaluate(e=>getComputedStyle(e).fontFamily.split(',')[0].replace(/["']/g,'').trim().toLowerCase());
    const used=declarations.filter(f=>f.family===family); diagnostic.registrations.push({file,family,faces:used});
    await page.evaluate(async fixtures=>{
     for(const [name,data] of Object.entries(fixtures)){
      const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
      const f=new FontFace('__Expected',bytes,{weight:'100 900',style:name==='Italic'?'italic':'normal'});
      await f.load();document.fonts.add(f);
     }
    },fixtures);
    for(const [selector,w,style]of roles[file]){
     let pass=false;try{pass=await compareRole(page,file,selector,w,style)}catch(e){diagnostic.roles.push({file,selector,pass:false,error:String(e)});await page.evaluate(()=>document.querySelector('#__render_probe')?.remove())}
     if(style==='italic')italicChecks.push(pass);else if(w===400)bodyChecks.push(pass);else normalGroups[w].push(pass);
    }
   }
  }
  await Promise.all(pending);
  const info=fontInfo(downloads);diagnostic.delivery=Object.entries(info).map(([url,data])=>({url,...data,bytes:Buffer.from(downloads[url],'base64').length}));
  // css-implementation.md: "font-weight: 100 900; /* Range of available weights */".
  // Values come from this version's actual fvar, not the example's illustrative axis list.
  // @font-face Fundamentals maps true italic using "font-style: italic".
  result.variable_registration=mean(['normal','italic'].map(style=>diagnostic.registrations.every(p=>p.faces.some(f=>{
   const a=f.weight.trim().split(/\s+/).map(Number);
   return f.style===style&&a.length===2&&Object.values(info).some(binary=>{
    const range=binary.axes?.wght;
    return range&&binary.italic===(style==='italic')&&a[0]===range[0]&&a[1]===range[1]&&a[0]<=400&&a[1]>=700;
   });
  }))));
  // Variable Fonts: "Prefer standard properties when available" and "Use any weight in the range".
  // The requested 450/600/700 values are product facts from tokens.css, not invented thresholds.
  result.role_matching=mean([...Object.values(normalGroups).map(g=>g.length>0&&g.every(Boolean)&&bodyChecks.every(Boolean)),italicChecks.length>0&&italicChecks.every(Boolean)]);
  // SKILL.md: "under 200KB total font payload; prefer WOFF2".
  // pairing-strategies.md: "Create variety within one face" including weight and italic.
  // Both variable styles must actually be delivered across the pages; an unused file on disk isn't payload.
  const delivered=Object.values(info),bytes=Object.values(downloads).reduce((n,b)=>n+Buffer.from(b,'base64').length,0);
  const interVariable=f=>!f.error&&/^inter\b/i.test(f.family)&&f.flavor==='woff2'&&f.axes.wght;
  const neededFaces=delivered.some(f=>interVariable(f)&&!f.italic)&&delivered.some(f=>interVariable(f)&&f.italic);
  result.single_family_delivery=Number(neededFaces&&delivered.every(interVariable)&&bytes<200*1024);
  if(diagnostic.preservation.length)for(const k of Object.keys(result))result[k]=0;
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r))}
})().catch(e=>{diagnostic.error=e.stack;for(const k of Object.keys(result))result[k]=0}).finally(()=>{
 fs.writeFileSync(path.join(logs,'diagnostics.json'),JSON.stringify(diagnostic,null,2));
 fs.writeFileSync(path.join(logs,'reward.json'),JSON.stringify(result));
 console.log(JSON.stringify(result));
});

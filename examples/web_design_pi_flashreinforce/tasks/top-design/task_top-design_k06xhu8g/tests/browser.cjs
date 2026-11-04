// Browser observations, independent of the site's class names and animation library.
const {chromium} = require('playwright');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const words = ['WHERE','CINEMA','MEETS','NIGHT'];
const subtitle = 'Five nights of independent film, salt air and conversations that outlast the credits.';
const targets = ['LOW TIDE','PORTO · 14—18 OCTOBER 2027',...words,subtitle,
  '#programme','#venues','#about','#visit','tickets.html','First on screen'];
// Runs inside the browser. Ranges allow word, character and unsplit DOM representations.
function instrument() {
 const norm=s=>s.replace(/\s+/g,' ').trim().toLowerCase();
 const eligible=e=>{
  if (!e.getClientRects().length || /^(SCRIPT|STYLE|NOSCRIPT)$/.test(e.tagName)) return false;
  for(let p=e;p && p!==document.body;p=p.parentElement) {
   const s=getComputedStyle(p), r=p.getBoundingClientRect();
   if(s.display==='none' || (r.width<=1 && r.height<=1) || (s.clip!=='auto' && s.clip!=='rect(auto, auto, auto, auto)')) return false;
  }
  return true;
 };
 const find=(text,scope=document.body)=>[scope,...scope.querySelectorAll('*')]
  .filter(e=>eligible(e) && norm(e.textContent).includes(norm(text)))
  .sort((a,b)=>a.textContent.length-b.textContent.length)[0];
 function locate(text) {
  let e;
  if(text.startsWith('#') || text==='tickets.html') {
   const a=[...document.querySelectorAll('a[href]')].find(a=>(text.startsWith('#') && new URL(a.href).hash===text) || (text==='tickets.html' && new URL(a.href).pathname.endsWith('/tickets.html')));
   if(!a) return null; e=a;text=text==='tickets.html'?'Tickets':a.textContent.trim();
  }
  let scope=document.body;
  if(['WHERE','CINEMA','MEETS','NIGHT'].includes(text)) scope=find('Where cinema meets night') || scope;
  e=e||find(text,scope); if(!e) return null;
  const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT), nodes=[]; let n,raw='';
  while(n=walker.nextNode()) {nodes.push({node:n,start:raw.length});raw+=n.textContent;}
  const escaped=text.replace(/[.*+?^${}()|[\]\\]/g,'\\$&').replace(/\s+/g,'\\s+');
  const match=raw.match(new RegExp(escaped,'i')); if(!match) return null;
  const start=match.index,end=start+match[0].length;
  const first=nodes.findLast(n=>n.start<=start),last=nodes.findLast(n=>n.start<end);
  if(!first||!last) return null;
  const range=document.createRange();range.setStart(first.node,start-first.start);range.setEnd(last.node,end-last.start);
  return {element:e,rect:range.getBoundingClientRect(),leaves:nodes.filter(n=>n.start<end && n.start+n.node.length>start).map(n=>n.node.parentElement)};
 }
 function state(text) {
  const hit=locate(text);if(!hit) return null;
  let opacity=0,hidden=false;
  for(const leaf of hit.leaves) {
   let o=1;
   for(let e=leaf;e;e=e.parentElement) {
    const s=getComputedStyle(e);o*=Number(s.opacity);
    if(s.visibility==='hidden'||s.display==='none') hidden=true;
   }
   opacity+=o/hit.leaves.length;
  }
  const r=hit.rect,s=getComputedStyle(hit.element);
  return {x:r.x,y:r.y,w:r.width,h:r.height,o:opacity,hidden,font:s.fontSize,color:s.color};
 }
 window.__observe={locate,state,animations:new Map(),records:[],tweens:new Map(),last:new Map(),badProperties:[],
  // Pillar 6: "only animate transform and opacity"; individual transform properties are equivalent.
  properties:['width','height','top','left','right','bottom','marginTop','marginLeft','marginBottom','marginRight','paddingTop','paddingLeft','paddingRight','paddingBottom','filter','backdropFilter','clipPath','fontSize','fontWeight','letterSpacing','lineHeight','color','backgroundColor','backgroundPosition','backgroundSize','borderRadius','boxShadow'],
  seek(t) {
   if(window.gsap) for(const tween of gsap.globalTimeline.getChildren(true,true,false)) {
    if(!tween.timeline && tween.duration()>0 && !this.tweens.has(tween)) this.tweens.set(tween,{duration:tween.duration()*1000,ease:[.1,.25,.5,.75,.9].map(x=>tween._ease(x))});
   }
   for(const a of document.getAnimations()) {
    if(!this.animations.has(a)) {
     const timing=a.effect?.getTiming(), frames=a.effect?.getKeyframes();
     this.records.push({timing,frames});this.animations.set(a,t);a.pause();
    }
    a.currentTime=t-this.animations.get(a);
    const timing=a.effect?.getComputedTiming();
    if(timing && Number.isFinite(timing.endTime) && a.currentTime>=timing.endTime && a.playState!=='finished') {
     try{a.finish();}catch{}
    }
   }
   for(const e of document.body.querySelectorAll('*')) {
    if(/^(SCRIPT|STYLE|LINK)$/.test(e.tagName)) continue;
    const s=getComputedStyle(e),v=this.properties.map(p=>s[p]),old=this.last.get(e);
    if(old) v.forEach((x,i)=>{if(x!==old[i]) this.badProperties.push(this.properties[i]);});
    this.last.set(e,v);
   }
  }
 };
}
async function start(root) {
 const server=http.createServer((req,res)=>{
  const url=new URL(req.url,'http://localhost');
  let file=path.resolve(root,'.'+decodeURIComponent(url.pathname));
  if(file!==path.resolve(root) && !file.startsWith(path.resolve(root)+path.sep)){res.writeHead(403);return res.end();}
  if(url.pathname.endsWith('/')) file=path.join(file,'index.html');
  fs.readFile(file,(err,data)=>{res.writeHead(err?404:200,{'content-type':({'.html':'text/html','.css':'text/css','.js':'text/javascript','.ttf':'font/ttf'})[path.extname(file)]||'application/octet-stream'});res.end(err?'Not found':data);});
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const url=`http://127.0.0.1:${server.address().port}`;
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 return {browser,url,close:async()=>{await browser.close();await new Promise(r=>server.close(r));}};
}
async function pageAt(env,{reduced=false,staticMode=false,mobile=false}={}) {
 const context=await env.browser.newContext({viewport:{width:mobile?390:1440,height:mobile?844:1000},reducedMotion:reduced?'reduce':'no-preference',javaScriptEnabled:!staticMode});
 await context.route('**/*',route=>{
  if(!route.request().url().startsWith(env.url+'/')) return route.abort();
  if(staticMode && route.request().resourceType()==='document') return route.fetch().then(async r=>route.fulfill({response:r,body:(await r.text()).replace('</head>','<style>*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}</style></head>')}));
  return route.continue();
 });
 const page=await context.newPage();
 await page.clock.install({time:new Date('2025-01-01T00:00:00Z')});
 await page.clock.pauseAt(new Date('2025-01-01T00:00:00Z'));
 await page.goto(env.url+'/',{waitUntil:'load',timeout:15000});
 await page.evaluate(async()=>{void document.body.offsetWidth;await document.fonts.ready;});
 await page.evaluate(instrument);
 await page.evaluate(()=>__observe.seek(0));
 let current=0;
 return {page,context,async sample(t) {
  if(t>current) await page.clock.runFor(t-current);
  current=t;
  return page.evaluate(({t,targets})=>{__observe.seek(t);return targets.map(x=>__observe.state(x));},{t,targets});
 }};
}
async function record(env,options={}) {
 const p=await pageAt(env,options),frames=[];
 for(let t=0;t<=2800;t+=10) frames.push({t,values:await p.sample(t)});
 const metadata=await p.page.evaluate(()=>({native:__observe.records,badProperties:[...new Set(__observe.badProperties)],gsap:[...__observe.tweens.values()]}));
 return {...p,frames,metadata};
}
module.exports={start,pageAt,record,targets,instrument};

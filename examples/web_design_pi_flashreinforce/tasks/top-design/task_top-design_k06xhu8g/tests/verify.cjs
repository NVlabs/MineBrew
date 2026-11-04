const fs=require('node:fs');
const path=require('node:path');
const {start,pageAt,record,targets}=require('./browser.cjs');
const output=process.env.VERIFIER_LOG_DIR||'/logs/verifier';
fs.mkdirSync(output,{recursive:true});
const reward={choreography:0,motion_craft:0,uninterrupted_access:0};
const diagnostics={};
const mean=xs=>xs.reduce((a,b)=>a+Number(b),0)/xs.length;
const finite=x=>Number.isFinite(x);
const distance=(a,b)=>!a||!b?Infinity:Math.hypot(a.x-b.x,a.y-b.y,a.w-b.w,a.h-b.h,100*(a.o-b.o));
function movement(frames,i) {
 const end=frames.at(-1).values[i];
 if(!end || frames.some(f=>!f.values[i]))return {onset:null,active:0,span:0};
 const d=frames.map(f=>distance(f.values[i],end));
 // Ignore setup jumps away from the final state (e.g. a JS from-tween's first frame).
 const active=[];
 for(let j=1;j<d.length;j++) if(d[j]<d[j-1]-0.0001)active.push(j);
 return {onset:active.length?frames[active[0]-1].t:null,active:active.length,span:active.length?frames[active.at(-1)].t-frames[active[0]-1].t:0,max:Math.max(...d)};
}
function inWindow(m,lo,hi,allowStatic=false) {
 // The tolerance is one rAF plus a sampling step, not an alternative motion window.
 return m.onset===null?allowStatic && m.max<.01:m.onset>=lo-20 && m.onset<=hi+20;
}
function cascade(ms,lo,hi) {
 return ms.every(m=>inWindow(m,lo,hi)) && ms.every((m,i)=>!i||m.onset>ms[i-1].onset);
}
function bezier(x,a,b,c,d) {
 let lo=0,hi=1,t=.5;
 for(let j=0;j<35;j++){t=(lo+hi)/2;const v=3*(1-t)**2*t*a+3*(1-t)*t*t*c+t**3;if(v<x)lo=t;else hi=t;}
 return 3*(1-t)**2*t*b+3*(1-t)*t*t*d+t**3;
}
const samples=[.1,.25,.5,.75,.9];
const ordinary=[samples,...[[.25,.1,.25,1],[.42,0,1,1],[0,0,.58,1],[.42,0,.58,1]].map(c=>samples.map(x=>bezier(x,...c)))];
function customValues(v) {return v?.every(finite) && ordinary.every(o=>Math.max(...v.map((x,i)=>Math.abs(x-o[i])))>.002);}
function customName(name) {
 name=(name||'linear').toLowerCase().trim();
 const m=name.match(/^cubic-bezier\(([^)]+)\)$/);
 if(m) {const v=m[1].split(',').map(Number);return v.length===4&&customValues(samples.map(x=>bezier(x,...v)));}
 // Modern piecewise CSS curves are custom too; reject a straight line.
 if(name.startsWith('linear(')) return !/^linear\(\s*0(?:\s+0%)?\s*,\s*1(?:\s+100%)?\s*\)$/.test(name);
 return false;
}
function crafts(recording,moves) {
 const {native,gsap,badProperties}=recording.metadata;
 const tweened=native.filter(a=>a.timing && Number(a.timing.duration)>0 && a.frames?.some((f,i,all)=>i&&Object.keys(f).some(k=>!['offset','computedOffset','easing','composite'].includes(k)&&f[k]!==all[0][k])));
 const curves=tweened.map(a=>customName(a.timing.easing)||a.frames.slice(0,-1).some(f=>customName(f.easing))).concat(gsap.map(a=>customValues(a.ease)));
 if(!curves.length) {
  // Library-independent fallback: compare rendered progress against browser defaults.
  for(let i=0;i<targets.length;i++) if(moves[i].active>3) {
   const frames=recording.frames, end=frames.at(-1).values[i],m=moves[i];
   const begin=frames.find(f=>f.t===m.onset).values[i];
   const scale=distance(begin,end);
   const p=samples.map(x=>{const f=frames.reduce((a,b)=>Math.abs(a.t-(m.onset+x*m.span))<Math.abs(b.t-(m.onset+x*m.span))?a:b);return 1-distance(f.values[i],end)/scale;});
   curves.push(customValues(p));
  }
 }
 const allowed=new Set(['opacity','transform','translate','rotate','scale']);
 const properties=tweened.every(a=>Object.keys(a.frames[0]).every(k=>['offset','computedOffset','easing','composite'].includes(k)||allowed.has(k)||a.frames.every(f=>f[k]===a.frames[0][k])));
 // Pillar 3: "justify anything longer than 1.2s". This is not an unconditional cap.
 // Log long active durations for the qualitative rationale assessment; delays are never durations.
 // The finite-motion check below rules out unending compulsory entrance motion without inventing a cap.
 const durations=tweened.map(a=>Number(a.timing.duration)*Number(a.timing.iterations)).concat(gsap.map(a=>a.duration));
 diagnostics.longTweensMs=durations.filter(d=>d>1200);
 return [curves.length>0 && curves.every(Boolean) && durations.every(finite), properties&&badProperties.length===0];
}
const copy=[
 'LOW TIDE','FILM FESTIVAL','06 / PORTO','Programme','Venues','About','Visit',
 'PORTO · 14—18 OCTOBER 2027','Where cinema meets night',
 'Five nights of independent film, salt air and conversations that outlast the credits.',
 'Tickets','OPEN TO THE UNEXPECTED.','LT / 06','First on screen','Full programme ↗',
 'OPENING NIGHT · 14 OCT / 21:00','The Blue Hour','Inês Vale · Portugal · 94 min',
 'NEW VOICES · 15 OCT / 19:30','Borrowed Light','Adama Fall · Senegal · 82 min',
 'AFTER DARK · 16 OCT / 23:00','Night Ferry','Mara Kim · South Korea · 108 min',
 'Rivoli, Batalha and the riverside screen. One city, three ways to watch.',
 'Low Tide brings independent cinema to Porto, with filmmakers in the room and space to stay curious.',
 'Doors open 30 minutes before each screening. All venues offer step-free access.',
 'LOW TIDE / SEE YOU AFTER DARK.'
];
async function preserved(env,normal) {
 const expected=JSON.parse(fs.readFileSync(path.join(__dirname,'approved.json'),'utf8'));
 let good=true;diagnostics.preservationDetails=[];
 for(const mobile of [false,true]) {
  const r=mobile?await record(env,{mobile}):normal;
  const final=r.frames.at(-1).values;
  const layout=expected[mobile?'mobile':'desktop'];
  const mismatches=final.map((v,i)=>v && ['x','y','w','h'].every(k=>Math.abs(v[k]-layout[i][k])<=4+Math.abs(layout[i][k])*.015) && v.font===layout[i].font && v.color===layout[i].color ? null : {target:targets[i],actual:v,expected:layout[i]}).filter(Boolean);good &&=mismatches.length===0;diagnostics.preservationDetails.push({mobile,mismatches});
  const text=await r.page.evaluate(()=>document.body.textContent.replace(/\s+/g,' ').toLowerCase());
  const missing=copy.filter(c=>!text.includes(c.toLowerCase()));good &&=missing.length===0;diagnostics.preservationDetails.push({missing});
  const headingCount=await r.page.getByRole('heading',{level:1,name:/where\s+cinema\s+meets\s+night/i}).count();good &&=headingCount===1;diagnostics.preservationDetails.push({headingCount});
  const anchors=await r.page.locator('a[href]').evaluateAll(as=>as.map(a=>{const u=new URL(a.href);return u.hash || u.pathname.split('/').pop();}));
  good &&=['#programme','#venues','#about','#visit','tickets.html','programme.html'].every(h=>anchors.includes(h));
  if(mobile) await r.context.close();
 }
 for(const [route,phrases] of [['tickets.html',['Ticket desk','Festival pass — €45','Single screening — €9','Box office: daily, 16:00–23:00.']],['programme.html',['The Blue Hour','Borrowed Light','Night Ferry','14 October · 21:00 · Rivoli']]]) {
  const p=await env.browser.newPage();await p.goto(env.url+'/'+route);
  await p.evaluate(async()=>{void document.body.offsetWidth;await document.fonts.ready;});const text=await p.locator('body').innerText();good &&=phrases.every(t=>text.includes(t));await p.close();
 }
 return good;
}
async function clickAt(env,href,time=0,options={}) {
 const r=await pageAt(env,options);
 try {
  await r.sample(time);
  const pos=await r.page.evaluate(h=>{
   const a=[...document.querySelectorAll('a[href]')].find(a=>h.startsWith('#')?new URL(a.href).hash===h:new URL(a.href).pathname.endsWith('/'+h));
   if(!a||a.closest('[inert]'))return null;
   const b=a.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};
  },href);
  if(!pos)return false;
  await r.page.mouse.click(pos.x,pos.y);
  await r.page.waitForURL(url=>href.startsWith('#')?url.hash===href:url.pathname.endsWith('/'+href),{timeout:2500});
  if(href==='tickets.html') return (await r.page.getByRole('heading',{name:'Ticket desk'}).count())===1;
  return true;
 } catch{return false;} finally{await r.context.close();}
}
function readable(values) {return values.every(v=>v&&!v.hidden&&v.o>.98&&v.w>0&&v.h>0);}
(async()=>{
 const env=await start(process.env.SITE_ROOT||'/workspace/low-tide');
 try {
  const normal=await record(env),m=targets.map((_,i)=>movement(normal.frames,i));
  diagnostics.onsets=Object.fromEntries(targets.map((t,i)=>[t,m[i].onset]));
  // Pillar 3: "structure (0-200ms), hero title words staggered (200-600ms), subtitle
  // (400-800ms), navigation cascade (600-900ms), supporting elements (800-1200ms)".
  // References §2 and §6 use multiple stagger examples; no single example is imposed.
  const choreography=[m.slice(0,2).every(x=>inWindow(x,0,200,true)),cascade(m.slice(2,6),200,600),
   inWindow(m[6],400,800),cascade(m.slice(7,11),600,900),inWindow(m[12],800,1200)&&(m[11].onset===null||inWindow(m[11],800,1200))];
  // Pillar 3: "custom curves (never linear)". Reference §1 explicitly accepts GSAP equivalents.
  const craft=crafts(normal,m);
  // Pillar 3: "Motion must never block interaction ... respect prefers-reduced-motion,
  // keep all content accessible without animation". Actual pointer navigation, no force-click or claim checks.
  const tickets=(await clickAt(env,'tickets.html',0))&&(await clickAt(env,'tickets.html',650));
  const nav=[];for(const h of ['#programme','#venues','#about','#visit']) nav.push(await clickAt(env,h,0));
  const reduced=await record(env,{reduced:true});
  const rm=targets.map((_,i)=>movement(reduced.frames,i));
  const reducedGood=readable(reduced.frames.at(-1).values)&&rm.reduce((n,x)=>n+x.active,0)<m.reduce((n,x)=>n+x.active,0)&&await clickAt(env,'tickets.html',0,{reduced:true});
  const stat=await pageAt(env,{staticMode:true});const staticValues=await stat.sample(0);
  const staticGood=readable(staticValues)&&await clickAt(env,'tickets.html',0,{staticMode:true});
  const access=[tickets,nav.every(Boolean),reducedGood,staticGood];
  diagnostics.assertions={choreography,craft,access};
  diagnostics.metadata=normal.metadata;
  diagnostics.preserved=await preserved(env,normal);
  if(diagnostics.preserved){reward.choreography=mean(choreography);reward.motion_craft=mean(craft);reward.uninterrupted_access=mean(access);}
 } finally{await env.close();}
})().catch(e=>{diagnostics.error=e.stack;}).finally(()=>{
 fs.writeFileSync(path.join(output,'diagnostics.json'),JSON.stringify(diagnostics,null,2));
 fs.writeFileSync(path.join(output,'reward.json'),JSON.stringify(reward));
});

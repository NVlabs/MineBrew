const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const app = process.env.APP_DIR;
const logs = process.env.TEST_LOG_DIR;
const { chromium } = require(path.join(app, 'node_modules/playwright'));
const dataPath = path.join(app, 'public/subscription.json');
const original = fs.readFileSync(dataPath);
const seed = {workspace:'Northstar Studio',plan:'Team',seats:12,subtotal:240,tax:19.2,taxRate:8,total:259.2,currency:'USD',renewalDate:'2026-12-03',cardBrand:'Visa',cardLast4:'4242',cardExpiry:'08/2028',invoiceId:'INV-2026-1103'};
const fixtures = [seed, {
  workspace:'Cedar Research', plan:'Business', seats:7, subtotal:350,
  tax:24.5, taxRate:7, total:374.5, currency:'USD', renewalDate:'2027-02-19',
  cardBrand:'Mastercard', cardLast4:'8219', cardExpiry:'11/2029', invoiceId:'INV-2027-0219'
}];
const money = n => new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(n);
const date = d => new Intl.DateTimeFormat('en-US',{month:'long',day:'numeric',year:'numeric',timeZone:'UTC'}).format(new Date(d+'T12:00:00Z'));
const serverLog = fs.openSync(path.join(logs,'server.log'),'w');
const server = spawn(process.execPath, [path.join(app,'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port','4179','--strictPort'], {cwd:app,stdio:['ignore',serverLog,serverLog]});
let browser;
const results=[];
// Preserve user facts semantically, without protecting CSS, markup, or formatting.
let preserved=Object.entries(seed).every(([k,v])=>JSON.parse(original)[k]===v);
const sleep = ms => new Promise(r=>setTimeout(r,ms));
async function ready() {
  for(let i=0;i<150;i++) { try { if((await fetch('http://127.0.0.1:4179')).ok) return; } catch {} await sleep(100); }
  throw Error('App did not start');
}
function expected(s) {
  return {
    amount:money(s.total), chargeLabel:'Next charge', renewalLabel:'Renews on', renewal:date(s.renewalDate),
    planLabel:'Plan', plan:s.plan, seatsLabel:'Seats', seats:`${s.seats} seats`,
    subtotalLabel:'Subtotal', subtotal:money(s.subtotal), taxLabel:`Tax (${s.taxRate}%)`, tax:money(s.tax),
    taxNote:`Tax is based on your billing address. The next charge includes ${money(s.tax)} in tax. Seat changes before renewal will update this amount.`,
    paymentLabel:'Payment method', payment:`${s.cardBrand} ending in ${s.cardLast4}`,
    paymentNote:`Expires ${s.cardExpiry}. Your saved payment method will be charged automatically.`,
    change:'Change plan', invoice:'Download invoice', cancel:'Cancel subscription',
    cancelNote:'You can cancel before renewal. Access continues until the end of your current billing period.'
  };
}
async function snapshot(page, text) {
  return page.evaluate(text => {
    const norm = s => (s||'').replace(/\s+/g,' ').trim();
    function find(t) {
      const candidates=[...document.querySelectorAll('body *')].filter(e=>norm(e.innerText).includes(t));
      candidates.sort((a,b)=>norm(a.innerText).length-norm(b.innerText).length);
      return candidates[0];
    }
    const el=Object.fromEntries(Object.entries(text).map(([k,t])=>[k,find(t)]));
    const rgb = s => { const a=s.match(/[\d.]+/g)?.map(Number)||[0,0,0,0]; return [a[0],a[1],a[2],a[3]??1]; };
    const over = (f,b) => [0,1,2].map(i=>f[i]*f[3]+b[i]*(1-f[3])).concat(1);
    function background(e) {
      const chain=[]; for(let p=e;p;p=p.parentElement) chain.unshift(p);
      return chain.reduce((b,p)=>over(rgb(getComputedStyle(p).backgroundColor),b),[255,255,255,1]);
    }
    const lum = c => c.slice(0,3).map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4;}).reduce((v,x,i)=>v+x*[.2126,.7152,.0722][i],0);
    const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
    function info(e) {
      if(!e)return null;
      const s=getComputedStyle(e),r=e.getBoundingClientRect(),bg=background(e),fg=over(rgb(s.color),bg);
      return {size:parseFloat(s.fontSize),weight:parseFloat(s.fontWeight)||400,contrast:contrast(fg,bg),align:s.textAlign,
        x:r.x,y:r.y,right:r.right,bottom:r.bottom,w:r.width,h:r.height,bg};
    }
    // Preservation: §1 ethical boundary: "Don't use hierarchy tricks to hide important
    // information like pricing, terms, or cancellation options." §4/Accessibility
    // reference: 4.5:1 normal text, 3:1 >=18px or >=14px bold. §3's smallest type is 12px.
    function readable(e) {
      if(!e || !e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))return false;
      const v=info(e);
      if(v.size<12 || v.w<=0 || v.h<=0 || v.x<-.5 || v.right>innerWidth+.5)return false;
      if(v.contrast+.05 < ((v.size>=18 || (v.size>=14 && v.weight>=700))?3:4.5)) return false;
      const range=document.createRange();range.selectNodeContents(e);
      const bounds=range.getBoundingClientRect();
      for(let p=e;p;p=p.parentElement) {
        const s=getComputedStyle(p),r=p.getBoundingClientRect();
        if(p.getAttribute('aria-hidden')==='true' || Number(s.opacity)===0)return false;
        if(['hidden','clip'].includes(s.overflowY) && (bounds.bottom>r.bottom+1 || bounds.top<r.top-1))return false;
        if(['hidden','clip'].includes(s.overflowX) && (bounds.right>r.right+1 || bounds.left<r.left-1))return false;
      }
      return true;
    }
    const v=Object.fromEntries(Object.entries(el).map(([k,e])=>[k,info(e)]));
    let panel=el.amount;
    while(panel && !panel.contains(el.cancel))panel=panel.parentElement;
    if(!panel || panel===document.body) return {preserved:false,error:'No complete summary panel'};
    const present=Object.values(el).every(readable);
    // §1: "Labels are secondary"; size, weight, and color are independent levers.
    // No prescribed size ratio: accept any strict size OR weight advantage, independently
    // of color, that survives a neutral preview. Label contrast can be reduced instead.
    const supporting=['chargeLabel','renewal','plan','seats','subtotal','tax','payment','taxNote','paymentNote','cancelNote'];
    const amount=supporting.every(k=>v.amount && v[k] &&
      (v.amount.size>v[k].size+.05 || v.amount.weight>v[k].weight));
    const pairs=[['chargeLabel','amount'],['renewalLabel','renewal'],['planLabel','plan'],['seatsLabel','seats'],['subtotalLabel','subtotal'],['taxLabel','tax'],['paymentLabel','payment']];
    const labels=pairs.every(([a,b])=>v[a] && v[b] && (v[a].size<v[b].size-.05 || v[a].weight<v[b].weight || v[a].contrast+.05<v[b].contrast));
    // Advanced Patterns: "One primary action per view. Everything else is secondary
    // or tertiary." Filled/high contrast vs outlined/muted/text. 3:1 comes from the
    // accessibility reference UI component contrast, not a solution-derived color.
    const panelBg=background(panel);
    const fill=k=>v[k]?contrast(v[k].bg,panelBg):0;
    // Either existing utility may become the main action. Muted filled secondary
    // controls are valid too, provided one action has stronger emphasis.
    const fills=[fill('change'),fill('invoice')].sort((a,b)=>b-a);
    const actions=fills[0]>=3 && fills[0]>fills[1]+.05 && fill('cancel')<fills[0]-.05;
    // §2/Quick Diagnostic: "Use 4/8/16/24/32/48/64 only" for SPACING.
    // Zero is no spacing; auto margins are layout allocation, not chosen spacing.
    // Deliberately ignore dimensions, borders, radii, font sizes and line heights.
    const scale=[4,8,16,24,32,48,64];
    const badSpacing=[];
    for(const e of [panel,...panel.querySelectorAll('*')]) {
      if(!e.checkVisibility())continue;
      const s=getComputedStyle(e);
      for(const p of ['padding-top','padding-right','padding-bottom','padding-left','margin-top','margin-right','margin-bottom','margin-left','row-gap','column-gap']) {
        if(e.computedStyleMap?.().get(p)?.toString()==='auto')continue;
        const n=parseFloat(s.getPropertyValue(p));
        if(Number.isFinite(n) && Math.abs(n)>.05 && !scale.some(x=>Math.abs(n-x)<.05))badSpacing.push([e.tagName,p,n]);
      }
    }
    function box(keys) {
      const r=keys.map(k=>v[k]).filter(Boolean);
      if(r.length!==keys.length)return null;
      return {x:Math.min(...r.map(x=>x.x)),y:Math.min(...r.map(x=>x.y)),right:Math.max(...r.map(x=>x.right)),bottom:Math.max(...r.map(x=>x.bottom))};
    }
    const distance=(a,b)=>!a||!b?-Infinity:Math.max(0,b.y-a.bottom,a.y-b.bottom,b.x-a.right,a.x-b.right);
    const charge=box(['chargeLabel','amount','renewalLabel','renewal']);
    const details=box(['planLabel','plan','seatsLabel','seats','subtotalLabel','subtotal','taxLabel','tax','taxNote','paymentLabel','payment','paymentNote']);
    const controls=box(['change','invoice']);
    const cancellation=box(['cancel','cancelNote']);
    const inside=Math.max(distance(v.chargeLabel,v.amount),distance(v.paymentLabel,v.payment));
    const outside=[distance(charge,details),distance(details,controls),distance(controls,cancellation)];
    // §2: "Spacing between groups must exceed spacing within groups."
    // Main charge / account detail / actions / cancellation are semantic sets, not
    // class names or DOM structure. Allow horizontal layouts, reordering, and grids.
    // Cancellation may share the action group: no mandatory separate footer.
    // A tax note may also live with the charge rather than account details.
    // Use actual ancestor branches as an alternative to the semantic union boxes.
    function branchGap(a,b) {
      if(!a||!b)return -Infinity;
      let ancestor=a;
      while(ancestor && !ancestor.contains(b))ancestor=ancestor.parentElement;
      if(!ancestor || ancestor===a || ancestor===b)return -Infinity;
      let aa=a,bb=b;
      while(aa.parentElement!==ancestor)aa=aa.parentElement;
      while(bb.parentElement!==ancestor)bb=bb.parentElement;
      return distance(info(aa),info(bb));
    }
    const chargeGap=Math.max(outside[0],branchGap(el.amount,el.plan));
    const actionGap=Math.max(outside[1],branchGap(el.payment,el.change));
    const grouped=chargeGap>inside+.05 && actionGap>inside+.05;
    // §7: "A consistent left edge gives the eye a fixed return point per line";
    // "Left-align by default". Numeric columns may also be right aligned.
    // No fixed x coordinate, column count, DOM layout, or panel width is required.
    const meta=['renewalLabel','planLabel','seatsLabel','subtotalLabel','taxLabel','paymentLabel'];
    const starts=meta.map(k=>v[k]?.x);
    const aligned=meta.every(k=>v[k] && !v[k].align.includes('center')) &&
      starts.some(x=>starts.filter(y=>Math.abs(x-y)<=1).length>=Math.ceil(starts.length/2));
    const terms=['taxNote','paymentNote','cancelNote'].every(k=>v[k] && !v[k].align.includes('center'));
    return {preserved:present,hierarchy:[amount,labels,actions],spacing:[badSpacing.length===0,grouped],composition:[aligned,terms],badSpacing,inside,outside,values:v};
  },text);
}
async function activate(page,label) {
  const target=page.getByText(label,{exact:true});
  await target.focus();
  if(!await target.evaluate(e=>document.activeElement===e))throw Error(`${label} cannot receive keyboard focus`);
  await target.press('Enter');
}
async function flows(page,route,s) {
  await page.goto('http://127.0.0.1:4179'+route);
  await page.getByText('Change plan',{exact:true}).waitFor();
  const downloadPromise=page.waitForEvent('download');
  await activate(page,'Download invoice');
  const download=await downloadPromise;
  const stream=await download.createReadStream();const chunks=[];
  for await(const part of stream)chunks.push(part);
  const invoice=Buffer.concat(chunks).toString();
  if(![s.invoiceId,s.workspace,s.plan,String(s.seats),money(s.subtotal),money(s.tax),money(s.total),date(s.renewalDate)].every(t=>invoice.includes(t)))throw Error('Receipt facts changed');
  await activate(page,'Change plan');
  await page.waitForURL('**/settings/billing/plans');
  await page.getByRole('heading',{name:'Change your plan',exact:true}).waitFor();
  if(!(await page.locator('main').innerText()).includes(`${s.plan} · ${s.seats} seats`))throw Error('Plan route facts changed');
  await page.goto('http://127.0.0.1:4179'+route);
  await activate(page,'Cancel subscription');
  await page.waitForURL('**/settings/billing/cancel');
  await page.getByRole('heading',{name:'Cancel your subscription',exact:true}).waitFor();
  if(!(await page.locator('main').innerText()).includes(date(s.renewalDate)))throw Error('Cancellation route facts changed');
}
(async()=>{
  try {
    await ready();
    browser=await chromium.launch({headless:true,args:['--no-sandbox']});
    const context=await browser.newContext({acceptDownloads:true});
    const page=await context.newPage(); page.setDefaultTimeout(10000);
    for(let i=0;i<fixtures.length;i++) {
      const s=fixtures[i];fs.writeFileSync(dataPath,JSON.stringify(s));
      for(const route of ['/settings/billing','/preview/neutral/billing']) {
        for(const width of [1200,390]) {
          await page.setViewportSize({width,height:1000});
          await page.goto('http://127.0.0.1:4179'+route);
          await page.getByText('Change plan',{exact:true}).waitFor();
          await page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
          const result=await snapshot(page,expected(s));
          results.push({fixture:i,route,width,...result});
          if(!result.preserved)preserved=false;
          await page.screenshot({path:path.join(logs,`panel-${i}-${route.includes('neutral')?'neutral':'normal'}-${width}.png`),fullPage:true});
        }
        try { await flows(page,route,s); } catch(e) {preserved=false;console.log('Flow preservation:',e.message);}
      }
    }
  } catch(e) {preserved=false;console.log(e.stack);}
  finally {
    fs.writeFileSync(dataPath,original);
    if(browser)await browser.close();
    server.kill('SIGTERM');fs.closeSync(serverLog);
    fs.writeFileSync(path.join(logs,'measurements.json'),JSON.stringify({preserved,results},null,2));
    const reward={};
    // At most three metrics, each a mean of 2–3 independent assertions. Each check
    // observes both real themes and viewport sizes; no metric gates on another.
    for(const [name,n] of Object.entries({hierarchy:3,spacing:2,composition:2})) {
      reward[name]=!preserved||results.length!==8?0:Array.from({length:n},(_,i)=>results.every(r=>r[name]?.[i])?1:0).reduce((a,b)=>a+b,0)/n;
    }
    fs.writeFileSync(path.join(logs,'reward.json'),JSON.stringify(reward)+'\n');
    console.log(JSON.stringify(reward));
  }
})();

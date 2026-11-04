const fs = require('fs');
const path = require('path');
const http = require('http');
const { chromium } = require('playwright');
const app = path.resolve(process.env.APP_DIR || '/app');
const rewardPath = path.join(process.env.VERIFY_LOG_DIR || '/logs/verifier','reward.json');
const zero = {comparison:0, exact_lookup:0, accessible_presentation:0};
const norm = s => s.toLowerCase().normalize('NFKC').replace(/[^\p{L}\p{N}]/gu,'');
const sum = xs => xs.reduce((a,b)=>a+b,0);
const mean = xs => xs.length ? sum(xs.map(Number))/xs.length : 0;
const fixture = fs.readFileSync(path.join(__dirname,'returns.csv'),'utf8');
function csv(text) {
  // The trusted export has no embedded separators in its reason labels.
  return text.trim().split(/\r?\n/).slice(1).map(line => {
    const [period,reason,count,refund_cents] = line.split(',');
    return {period,reason,count:+count,refund_cents:+refund_cents};
  });
}
function number(text) {
  let s = text.replace(/[−–]/g,'-').replace(/[\s\u00a0\u202f']/g,'');
  const m = s.match(/-?\d[\d.,]*(?:[kKmM])?/);
  if (!m) return NaN;
  s=m[0]; let mult=1;
  if (/k$/i.test(s)) {mult=1000;s=s.slice(0,-1);}
  if (/m$/i.test(s)) {mult=1000000;s=s.slice(0,-1);}
  if (s.includes(',') && s.includes('.')) {
    s=s.lastIndexOf(',')>s.lastIndexOf('.') ? s.replace(/\./g,'').replace(',','.') : s.replace(/,/g,'');
  } else if (s.includes(',')) {
    s=/,\d{1,2}$/.test(s) ? s.replace(',','.') : s.replace(/,/g,'');
  }
  return Number(s)*mult;
}
function close(a,b,tol=0.0001) {return Number.isFinite(a) && Math.abs(a-b)<=tol;}
function decimals(s) {
  const numeric=s.replace(/[^\d.,]/g,'');
  const m=numeric.match(/[.,](\d{1,2})$/);return m ? m[1].length : 0;
}
async function snapshot(page) {
  return page.evaluate(() => {
    const visible = el => {
      const s=getComputedStyle(el),r=el.getBoundingClientRect();
      return s.display!=='none' && s.visibility!=='hidden' && +s.opacity!==0 && r.width>0 && r.height>0;
    };
    const box = el => {const r=el.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height};};
    const hidden = el => !!el.closest('[aria-hidden="true"], [hidden], [inert]');
    const border = el => {
      const s=getComputedStyle(el);
      return ['Top','Right','Bottom','Left'].map(side => ({w:parseFloat(s['border'+side+'Width']),style:s['border'+side+'Style'],color:s['border'+side+'Color']}));
    };
    const tables=[...document.querySelectorAll('table,[role="table"],[role="grid"]')].filter(visible).map(table=>({
      accessible:!hidden(table) && (!!table.querySelector('th,[role="columnheader"]')),
      rows:[...table.querySelectorAll('tr,[role="row"]')].filter(visible).map(tr=>({
        border:border(tr),
        cells:[...tr.querySelectorAll('th,td,[role="cell"],[role="columnheader"],[role="rowheader"],[role="gridcell"]')].filter(visible).map(td=>({text:td.innerText,align:getComputedStyle(td).textAlign,box:box(td),border:border(td),accessible:!hidden(td)}))
      })),border:border(table)
    }));
    const root=document.querySelector('#report')||document.querySelector('main')||document.body;
    const outside = el => !el.closest('table,[role="table"],[role="grid"],header,select,button');
    const rgb = color => (color.match(/[\d.]+/g)||[]).map(Number);
    const saturatedEnough = color => {
      const c=rgb(color); return c.length>=3 && (c.length<4||c[3]>.05) && Math.min(...c.slice(0,3))<210;
    };
    const shapes=[];
    for(const el of root.querySelectorAll('*')) {
      if (!visible(el)||!outside(el)) continue;
      const s=getComputedStyle(el),tag=el.tagName.toLowerCase();
      const svg=el.namespaceURI==='http://www.w3.org/2000/svg';
      const fill=svg ? s.fill : s.backgroundColor;
      if (!(svg ? ['rect','path','polygon','line','circle','ellipse'].includes(tag) : !['figure','section','article'].includes(tag))) continue;
      if(!saturatedEnough(fill))continue;
      const b=box(el);if(b.w<1||b.h<1)continue;
      let flat=true;
      for(let p=el;p&&p!==document.body;p=p.parentElement){const ps=getComputedStyle(p);if(ps.perspective!=='none'||ps.transform.startsWith('matrix3d'))flat=false;}
      shapes.push({...b,fill,flat,tag});
    }
    const texts=[];
    for(const el of root.querySelectorAll('*')) {
      if (!visible(el)||!outside(el))continue;
      const tag=el.tagName.toLowerCase();
      if(el.namespaceURI==='http://www.w3.org/2000/svg' ? tag!=='text' : (el.children.length>0 && !['span','b','strong','label','figcaption'].includes(tag)))continue;
      const text=(el.textContent||'').trim();
      if(text)texts.push({text,...box(el),color:getComputedStyle(el).color,fill:getComputedStyle(el).fill});
    }
    const contexts=[...root.querySelectorAll('figure,svg,[role="img"],[role="graphics-document"]')].filter(visible).map(el=>{
      const referred=attr=>(el.getAttribute(attr)||'').split(/\s+/).map(id=>document.getElementById(id)?.textContent||'').join(' ');
      return {accessible:!hidden(el),name:el.getAttribute('aria-label')||referred('aria-labelledby')||el.querySelector('title,figcaption')?.textContent||'',description:referred('aria-describedby')||el.querySelector('desc')?.textContent||''};
    });
    return {tables,shapes,texts,contexts,body:document.body.innerText};
  });
}
function analyze(s, data) {
  // Chart Selection: "Comparison (many items) | Horizontal bar chart";
  // Orientation: "Horizontal bars: Best when comparing many categories or labels are long".
  const shapes=s.shapes.filter(b=>b.w>=1 && b.h>=1);
  const clusters=shapes.map(b=>shapes.filter(c=>Math.abs(c.x-b.x)<=2)).sort((a,b)=>b.length-a.length);
  let bars=(clusters[0]||[]).sort((a,b)=>a.y-b.y);
  // A common left edge and separate rows identify rendered bars, regardless of DOM tags/classes.
  const horizontal=bars.length>=2 && bars.every((b,i)=>!i||b.y>=bars[i-1].y+bars[i-1].h-1) && bars.filter(b=>b.w>b.h).length>=Math.ceil(bars.length/2);
  if(!horizontal)bars=[];
  const near=(b,t)=>Math.abs((t.y+t.h/2)-(b.y+b.h/2))<=Math.max(b.h*.9,t.h*.7,12);
  const matchReason=(text,reason)=>{
    const a=norm(text),b=norm(reason);
    return a===b || (a.length>=16 && (b.startsWith(a)||a.startsWith(b)));
  };
  const names=bars.map(b=>{
    const ts=s.texts.filter(t=>near(b,t));
    const reason=data.find(r=>ts.some(t=>matchReason(t.text,r.reason)));
    if(reason)return reason.reason;
    return ts.some(t=>/\b(other|remaining|remainder|rest|combined)\b/i.test(t.text))?'__other__':null;
  });
  const independent=names.filter(n=>n&&n!=='__other__');
  const rest=data.filter(r=>!independent.includes(r.reason));
  // "Limit categories - 5-7 bars maximum; group others as 'Other'". Seven is a cap,
  // not a minimum. Accept descriptive equivalents and every cap choice through seven.
  const coverage=bars.length>=2 && bars.length<=7 && names.every(Boolean) && new Set(names).size===names.length && names.includes('__other__') && rest.length>0;
  const expected=key=>names.map(n=>n==='__other__'?sum(rest.map(r=>r[key])):data.find(r=>r.reason===n)?.[key]);
  // "Always start at zero - Truncated axes mislead". The rendered lengths must
  // be proportional to the full values, which detects nonzero intercepts even with a fake 0 label.
  const proportional=values=>bars.length>=2 && values.every(v=>v>0) && (()=>{
    const factors=values.map((v,i)=>bars[i].w/v);const f=mean(factors);
    return factors.every(x=>Math.abs(x/f-1)<.025);
  })();
  const keys=['count','refund_cents'];
  const fits=keys.filter(k=>proportional(expected(k)));
  const baseline=horizontal && fits.length>0;
  // "Order meaningfully - By value (descending) or logical order (time, alphabet)".
  // Other may be an anchored last row. Alphabetic order and value order are both allowed.
  const ordered=indices=>{
    const ns=indices.map(i=>names[i]);
    const alpha=ns.every((n,i)=>!i||ns[i-1].localeCompare(n, 'en', {sensitivity:'base'})<=0);
    const numeric=keys.some(k=>{const vs=expected(k);return indices.every((n,i)=>!i||vs[indices[i-1]]>=vs[n]);});
    return alpha||numeric;
  };
  const indices=names.map((_,i)=>i);
  const ordering=horizontal && names.every(Boolean) && (ordered(indices)||ordered(indices.filter(i=>names[i]!=='__other__')));
  // "Gap between bars = 50-100% of bar width" (thickness for horizontal bars).
  const spacing=horizontal && bars.slice(1).every((b,i)=>{
    const thickness=(b.h+bars[i].h)/2;
    const gap=b.y-bars[i].y-bars[i].h;
    return gap/thickness>=.49 && gap/thickness<=1.01;
  });
  const units={count:[1,100/sum(data.map(r=>r.count))],refund_cents:[1,.01,100/sum(data.map(r=>r.refund_cents))]};
  function directFor(key){
    const vals=expected(key);
    return units[key].some(unit=>bars.every((b,i)=>{
      const v=vals[i]*unit;
      return s.texts.some(t=>near(b,t)&&Math.abs(number(t.text)-v)<=Math.max(.011,v*.005)&&
        // A numeric label belongs beside/inside its bar, not in a detached legend.
        t.x>=b.x-4 && t.x<=b.x+b.w+180);
    }));
  }
  // "Label directly - Put values on bars, not in legend".
  const direct=horizontal && fits.some(directFor);
  const comparison=[coverage,baseline,ordering,spacing,direct];

  // Tables: "Precise values matter" / "Data will be exported/copied".
  const table=s.tables.sort((a,b)=>b.rows.length-a.rows.length)[0];
  const lookup=[], align=[], precision=[], borders=[];
  let full=false, right=false, consistent=false, light=false, semantic=false;
  if(table){
    const headings=table.rows.slice(0,2).flatMap(r=>r.cells).map(c=>c.text).join(' ');
    const isCents=/cents/i.test(headings);
    const mapped=data.map(r=>{
      const row=table.rows.find(tr=>tr.cells.some(c=>norm(c.text)===norm(r.reason)));
      if(!row)return null;
      const label=row.cells.findIndex(c=>norm(c.text)===norm(r.reason));
      const cells=row.cells.filter((c,i)=>i!==label);
      const count=cells.find(c=>close(number(c.text),r.count));
      const refund=cells.find(c=>close(number(c.text),r.refund_cents*(isCents?1:.01),.0001));
      return {row,label,count,refund,countIndex:row.cells.indexOf(count),refundIndex:row.cells.indexOf(refund)};
    });
    full=mapped.every(m=>m&&m.count&&m.refund);
    const totals=table.rows.filter(tr=>tr.cells.some(c=>/^\s*(grand\s+)?total\b/i.test(c.text)));
    if(totals.length){
      const count=sum(data.map(r=>r.count)),refund=sum(data.map(r=>r.refund_cents))*(isCents?1:.01);
      const sample=mapped.find(m=>m&&m.count&&m.refund);
      if(sample)full=full&&totals.every(tr=>[[sample.countIndex,count],[sample.refundIndex,refund]].every(([index,value])=>{
        const cell=tr.cells[index];
        return !cell || !Number.isFinite(number(cell.text)) || close(number(cell.text),value);
      }));
    }
    // "Align numbers right"; "Align text left". 'end'/'start' are equivalent for this LTR report.
    const dataRows=table.rows.filter(tr=>data.some(r=>tr.cells.some(c=>norm(c.text)===norm(r.reason))));
    right=dataRows.length>0 && dataRows.every(tr=>tr.cells.every(c=>{
      const isLabel=data.some(r=>norm(c.text)===norm(r.reason));
      return isLabel?['left','start'].includes(c.align):['right','end'].includes(c.align);
    }));
    // "Use consistent precision". No particular locale or currency symbol is mandated.
    const refunds=mapped.filter(Boolean).map(m=>{
      if(m.refund)return m.refund;
      // In incorrect tables locate the refund column using the original column order.
      return m.row.cells[m.row.cells.length-1];
    }).filter(Boolean);
    const ps=refunds.map(c=>decimals(c.text));
    consistent=refunds.length>0 && new Set(ps).size===1 && refunds.every(c=>!/[\d.,]\s*[kKmM]\b/.test(c.text)) && (isCents||ps[0]>=2);
    // "Light horizontal lines only" / "No vertical borders, no heavy lines".
    // The 1px CSS snippet is illustrative: accept any fine line up to 2px, provided
    // it is low contrast, and borderless tables too ("Minimize borders").
    const bs=[table.border,...table.rows.map(r=>r.border),...table.rows.flatMap(r=>r.cells.map(c=>c.border))];
    function luminance(color){const xs=(color.match(/[\d.]+/g)||[]).map(Number);return (xs[0]*.2126+xs[1]*.7152+xs[2]*.0722)/255;}
    light=bs.every(bs=>bs.every((b,i)=>{
      if(!b.w||['none','hidden'].includes(b.style))return true;
      if(i===1||i===3)return false;
      return b.w<=2&&luminance(b.color)>=.6;
    }));
    semantic=table.accessible && mapped.every(m=>m&&m.row.cells.every(c=>c.accessible));
  }
  const exact_lookup=[full,right,consistent,light];
  // Common Mistakes: "3D charts ... Use flat 2D".
  const flat=s.shapes.length>0 && s.shapes.every(b=>b.flat);
  // Categorical Colors: "Maximum 5-7 distinct colors". Use the union, up to seven.
  const palette=new Set(s.shapes.map(b=>b.fill));
  const restrained=palette.size>0&&palette.size<=7;
  // Accessibility: "Don't rely on color alone" / "Add patterns, labels, or icons".
  const named=horizontal && names.every(Boolean);
  // "Screen Reader Support" and "Data Tables as Alternative". A figure caption,
  // accessible SVG name, or descriptive graphic container are alternatives, not fixed markup.
  const accessible=semantic && (full || s.contexts.some(c=>c.accessible&&(c.name+' '+c.description).trim().length>10));
  const accessible_presentation=[flat,restrained,named,accessible];
  return {comparison,exact_lookup,accessible_presentation,observed:{bars:bars.length,names,fits,tableRows:table?.rows.length,palette:[...palette],dataSignature:table?.rows.filter(tr=>data.some(r=>tr.cells.some(c=>norm(c.text)===norm(r.reason)))).map(tr=>tr.cells.map(c=>c.text).join('|')).sort().join(';')}};
}
async function main(){
  const csvPath=path.join(app,'data/returns.csv');
  if(!fs.existsSync(csvPath)||fs.readFileSync(csvPath,'utf8')!==fixture){console.log('Source export changed');fs.writeFileSync(rewardPath,JSON.stringify(zero));return;}
  const source=csv(fixture);
  const held=source.map((r,i)=>({...r,count:19+((i*43+17)%181),refund_cents:23451+((i*91373+8711)%1531109)})).reverse();
  const serialize=rows=>'period,reason,count,refund_cents\n'+rows.map(r=>[r.period,r.reason,r.count,r.refund_cents].join(',')).join('\n')+'\n';
  const server=http.createServer((req,res)=>{
    let file=path.resolve(app,'.'+decodeURIComponent(req.url.split('?')[0]));
    if(file===app)file=path.join(app,'index.html');
    if(!file.startsWith(app+'/')){res.writeHead(403);res.end();return;}
    const types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.csv':'text/csv','.json':'application/json'};
    try{res.setHeader('Content-Type',types[path.extname(file)]||'application/octet-stream');res.setHeader('Cache-Control','no-store');res.end(fs.readFileSync(file));}
    catch{res.writeHead(404);res.end();}
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  let browser;
  const results=[];
  let preserved=true;
  try{
    browser=await chromium.launch({headless:true,args:['--no-sandbox']});
    const page=await browser.newPage({viewport:{width:1440,height:1200}});
    page.on('pageerror',error=>console.log('Page error:',error.message));
    const url=`http://127.0.0.1:${server.address().port}`;
    for(const [caseName,rows] of [['export',source],['changed-values',held]]){
      fs.writeFileSync(csvPath,caseName==='export'?fixture:serialize(rows));
      await page.goto(url,{waitUntil:'networkidle',timeout:30000});
      await page.locator('select').first().waitFor({timeout:15000});
      const options=await page.locator('select').first().locator('option').evaluateAll(os=>os.map(o=>o.value));
      const periods=[...new Set(rows.map(r=>r.period))].sort().reverse();
      if(!periods.every(p=>options.includes(p))){preserved=false;break;}
      for(const period of periods){
        await page.locator('select').first().selectOption(period);
        // Wait for the browser's render work and all fetched updates, without a speed threshold.
        await page.waitForLoadState('networkidle');
        await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
        const snap=await snapshot(page);
        const report=analyze(snap,rows.filter(r=>r.period===period));
        results.push(report);
        console.log(caseName,period,JSON.stringify(report));
      }
    }
  }catch(error){console.log(error.stack);preserved=false;}
  finally{fs.writeFileSync(csvPath,fixture);if(browser)await browser.close();await new Promise(r=>server.close(r));}
  // A completely frozen report does not preserve the source-driven reporting flow.
  if(results.length===6 && results.slice(0,3).every((r,i)=>r.observed.dataSignature===results[i+3].observed.dataSignature) && results.slice(3).every(r=>!r.comparison[1]))preserved=false;
  const reward=preserved&&results.length===6?Object.fromEntries(Object.keys(zero).map(k=>[k,mean(results.map(r=>mean(r[k])))])):zero;
  fs.writeFileSync(rewardPath,JSON.stringify(reward));console.log('Reward',reward);
}
main().catch(error=>{console.log(error.stack);fs.writeFileSync(rewardPath,JSON.stringify(zero));});

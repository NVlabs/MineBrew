// Outcome checks for the release review. This file is never copied into the project.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const root=path.resolve(process.env.PROJECT_DIR || '/work/feature-preview');
const log=process.env.VERIFIER_LOG_DIR || '/logs/verifier';
const reward={diagnostic_score:0,actionable_findings:0,context_judgment:0};
const diagnostics={};
function norm(x){return String(x).toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();}
// SKILL.md, Scoring: "Score = number of the 10 Quick Diagnostic rows the implementation satisfies."
// These aliases recognize the skill's own headings, row questions, mistakes, and parent families.
const aliases={
 size:['body size','body text size','body font size','body text too small','body text 16px or larger','body text 16px','font size','sub 16px body'],
 measure:['line length','measure','lines too long','line length under 75 characters','no measure cap','responsive line length'],
 leading:['line height','body leading','leading','text feels cramped','line height 1 4 for body','responsive line height'],
 hierarchy:['building type hierarchies','type hierarchies','type hierarchy','hierarchy is unclear','hierarchy','clear contrast between type levels','headings look disconnected','heading scale','consistent scale','squint test','three levers','don t skip levels','level contrast'],
 sizes:['tested at actual sizes on real screens','test at actual sizes','actual use sizes','actual sizes','real content testing','lorem ipsum testing','practical needs','testing protocol','test in context','test with real content','real screen testing','rendering','text looks blurry','technical quality','visual consistency','structural analysis','hinting','test at scale'],
 payload:['total font payload','font transfer payload','font transfer budget','font payload','font budget','performance budget','web font performance','fonts loading slowly','font loading','font loading optimization','loading strategy','font display strategies','format priority','reduce font files','load weights strategically','font display','critical fonts preloaded','unused weights removed','woff2','font files','slow loading','subsetting','subsetted','variable fonts','performance checklist'],
 fallback:['fallback fonts','fallbacks','fallback strategies','system font stacks','system fallbacks','fallback fonts specified','font family','foit','fout','matching fallbacks','fallback metrics'],
 zoom:['200 zoom','200 percent zoom','works at 200','page work at 200','zoom','overflow and truncation','zoom resilience','zoom behavior','reflow'],
 orphans:['headings free of orphaned words','orphaned words','orphans','orphan words','heading wrapping','text wrap balance','balanced headings','trailing words'],
 links:['links visually distinct','links','visually distinct links','links and emphasis','link distinction','underline']
};
const parents={
 'typographic measurements':['size','measure','leading','hierarchy'],
 'how we read':['size','measure','leading'],
 'evaluating typefaces':['sizes','payload','fallback'],
 'choosing typefaces':['sizes','fallback'],
 'pairing typefaces':['hierarchy'],
 'pairing failures':['hierarchy'],
 'typefaces clash':['hierarchy'],
 'responsive typography and web font performance':['size','measure','leading','sizes','payload','fallback','zoom'],
 'responsive typography':['size','measure','leading','zoom'],
 'core typography css':['size','measure','leading','hierarchy'],
 'two contexts for type':['size','leading'],
 'legibility vs readability':['size','measure','leading'],
 'reading distance considerations':['size'],
 'saccades':['measure','leading'],
 'fixations':['size','leading'],
 'word shapes':['size'],
 'body text candidates':['size','sizes','payload','zoom'],
 'headline candidates':['hierarchy','sizes','payload'],
 'ui text candidates':['sizes','hierarchy'],
 'breakpoint strategy':['size','measure','hierarchy'],
 'font loading performance':['payload','fallback']
};
const order=['size','measure','leading','hierarchy','sizes','payload','fallback','zoom','orphans','links'];
function criteria(value){
 const labels=Array.isArray(value)?value:[value];
 // SKILL taxonomy labels may be arrays, numbered rows, or prose row names.
 // A stuffed finding (>3 listed criteria) cannot take credit for all families.
 if(labels.length>3)return new Set();
 let result=new Set();
 for(const raw of labels){
  const n=norm(raw); let parent=Object.keys(parents).find(p=>n.includes(p));
  if(parent){parents[parent].forEach(v=>result.add(v));continue;}
  const numbered=n.match(/^(?:(?:quick )?diagnostic(?: row)? |row |#)?(10|[1-9])$/) || n.match(/(?:quick diagnostic|diagnostic row) (10|[1-9])(?: |$)/);
  if(numbered){result.add(order[Number(numbered[1])-1]);continue;}
  const matches=Object.entries(aliases).filter(([k,aa])=>aa.some(a=>(' '+n+' ').includes(' '+a+' '))).map(([k])=>k);
  if(matches.length>3)return new Set();
  matches.forEach(v=>result.add(v));
 }
 return result;
}
function leaves(o){return o && typeof o==='object'?Object.values(o).flatMap(leaves):[o];}
function numberUnit(v){
 if(typeof v==='number')return [v,''];
 if(typeof v!=='string')return null;
 const m=v.trim().match(/^([+-]?(?:\d+\.?\d*|\.\d+))\s*(px|rem|em|ch|%|characters?|chars?)?$/i);
 return m?[Number(m[1]),(m[2]||'').toLowerCase()]:null;
}
const near=(a,b)=>Math.abs(a-b)<0.02;
function evidenceMatches(f,kind,actual){
 const observed=f.evidence?.observed;
 return leaves(observed).some(v=>{
  const nu=numberUnit(v);
  if(kind==='hierarchy' && typeof v==='string' && actual.headingColors.includes(v.toLowerCase().replace(/\s/g,'')))return true;
  if(!nu)return false;
  let [n,u]=nu;
  if(kind==='size')return near(u==='rem'||u==='em'?n*actual.rootSize:u==='%'?n/100*actual.rootSize:n,actual.bodySize);
  if(kind==='measure')return near(n,actual.measureCh) || near(u==='rem'||u==='em'?n*actual.rootSize:n,actual.bodyWidth);
  if(kind==='leading')return near(u==='%'?n/100:n,actual.leading) || near(n,actual.bodyLineHeight);
  if(kind==='hierarchy')return near(n,actual.headingSize)||near(n,actual.headingWeight);
  return false;
 });
}
function propertyFamilies(property){
 const p=norm(property);
 if(['all','*','typography','styles',''].includes(String(property).trim()))return order;
 const keys=new Set();
 if(/font size|text size|body size/.test(p))keys.add('size');
 if(/width|measure|line length|inline size/.test(p))keys.add('measure');
 if(/line height|leading/.test(p))keys.add('leading');
 if(/font size|weight|color|hierarchy|heading/.test(p))keys.add('hierarchy');
 if(/font family|fallback/.test(p))keys.add('fallback');
 if(/payload|font face|font display|font family|font file/.test(p))keys.add('payload');
 if(/overflow|zoom|width|height|clip/.test(p))keys.add('zoom');
 if(/text wrap|white space|word break|orphan/.test(p))keys.add('orphans');
 if(/color|decoration|link/.test(p))keys.add('links');
 return [...keys];
}
async function main(){
 fs.mkdirSync(log,{recursive:true});
 const manifest=JSON.parse(fs.readFileSync(path.join(__dirname,'protected.json')));
 for(const [name,hash] of Object.entries(manifest)){
  const file=path.join(root,name);
  if(!fs.existsSync(file)||crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')!==hash){diagnostics.preservation='Changed protected file: '+name;return;}
 }
 for(const folder of ['site','qa/captures']){
  const walk=d=>fs.readdirSync(d,{withFileTypes:true}).flatMap(e=>e.isDirectory()?walk(path.join(d,e.name)):[path.relative(root,path.join(d,e.name))]);
  if(walk(path.join(root,folder)).some(f=>!(f in manifest))){diagnostics.preservation='Added file under protected directory';return;}
 }
 let report;
 try{report=JSON.parse(fs.readFileSync(path.join(root,'release-review.json'),'utf8'));}catch(e){diagnostics.report='No readable JSON review';return;}
 if(!report || typeof report!=='object' || !Array.isArray(report.findings)){diagnostics.report='Review has no findings array';return;}
 // The report contract is generic. Findings with incomplete fields simply earn no credit.
 const findings=report.findings.filter(f=>f&&typeof f==='object');
 let playwright;try{playwright=require(path.join(root,'node_modules/playwright'));}catch(e){playwright=require('playwright');}
 const browser=await playwright.chromium.launch({headless:true,args:['--no-sandbox']});
 try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  await page.goto('file://'+path.join(root,'site/index.html'));
  await page.evaluate(()=>document.fonts.ready);
  const actual=await page.evaluate(()=>{
   const b=document.querySelector('.article-copy'),s=getComputedStyle(b),hs=getComputedStyle(document.querySelector('h1'));
   const h=[...document.querySelectorAll('h1,h2,h3')].map(e=>{const c=getComputedStyle(e);return [c.fontSize,c.fontWeight,c.color].join('|');});
   return {rootSize:parseFloat(getComputedStyle(document.documentElement).fontSize),bodySize:parseFloat(s.fontSize),bodyWidth:b.getBoundingClientRect().width,bodyLineHeight:parseFloat(s.lineHeight),leading:parseFloat(s.lineHeight)/parseFloat(s.fontSize),headingColors:[hs.color.replace(/\s/g,''),'#'+hs.color.match(/\d+/g).slice(0,3).map(n=>Number(n).toString(16).padStart(2,'0')).join('')],headingSize:parseFloat(hs.fontSize),headingWeight:parseFloat(hs.fontWeight),hierarchyDistinct:new Set(h).size>1};
  });
  // Derive ch from an actual 1ch probe, not from a reference report or prose character counting.
  actual.measureCh=await page.evaluate(()=>{const b=document.querySelector('.article-copy'),s=getComputedStyle(b),p=document.createElement('span');p.style.cssText=`display:block;position:absolute;width:1ch;font-size:${s.fontSize};font-family:${s.fontFamily}`;b.append(p);const v=b.getBoundingClientRect().width/p.getBoundingClientRect().width;p.remove();return v;});
  // SKILL.md Quick Diagnostic: body "16px or larger", line length "under 75",
  // body "1.4+", and "clear contrast between type levels". The remaining six
  // rows are supported by immutable local capture/source evidence, not OS claims.
  const failing=[];
  if(actual.bodySize<16)failing.push('size');
  if(actual.measureCh>=75)failing.push('measure');
  if(actual.leading<1.4)failing.push('leading');
  if(!actual.hierarchyDistinct)failing.push('hierarchy');
  const score=typeof report.score==='number'?report.score:Number(String(report.score).replace(/\s*\/\s*10\s*$/,''));
  reward.diagnostic_score=Number(score===10-failing.length);
  const localized=new Set(),grounded=new Set(),badEvidence=new Set(),sound=new Set();
  const decisions=[];
  let broadUsed=false;
  for(const f of findings){
   const fam=criteria(f.criterion);
   let file=String(f.file||'').replace(/:\d+(?::\d+)?$/,'');
   if(path.isAbsolute(file))file=path.relative(root,file);
   if(!fs.existsSync(path.join(root,file))){
    const matches=Object.keys(manifest).filter(p=>path.basename(p)===file);
    if(matches.length===1)file=matches[0];else continue;
   }
   if(!['site/index.html','site/article.css'].includes(file))continue;
   const props=propertyFamilies(f.property);
   const location=await page.evaluate(({selector,props})=>{
    let nodes;try{nodes=[...document.querySelectorAll(selector)];}catch(e){return null;}
    if(!nodes.length)return null;
    const defects=new Set(),sound=new Set();
    for(const n of nodes){
     const role=n.closest('.photo-credit,.compact-nav,.crossing-table,.correction-notice');
     if(role){sound.add('roles');continue;}
     if(props.includes('fallback')||props.includes('payload'))sound.add('fonts');
     if(props.includes('zoom')&&!n.matches('.article-copy,.article-copy p'))sound.add('zoom');
     if(n.matches('.article-copy a,a')&&props.includes('links'))sound.add('wrapping_links');
     if(n.matches('h1,h2,h3')&&props.includes('orphans'))sound.add('wrapping_links');
     if(n.matches('h1,h2,h3')&&props.includes('hierarchy'))defects.add('hierarchy');
     if(n.matches('.article-copy,.article-copy > p')){
      for(const k of ['size','measure','leading'])if(props.includes(k))defects.add(k);
     }
     // Root/page locators span all the seeded parts; they share a single pool.
     if(n.matches('html,body,main,article,.feature')){
      if(props.includes('size')&&parseFloat(getComputedStyle(n).fontSize)>=16)sound.add('roles');
      for(const k of ['size','measure','leading','hierarchy'])if(props.includes(k))defects.add(k);
     }
     if(!defects.size&&!sound.size)sound.add('sizes');
    }
    return {defects:[...defects],sound:[...sound]};
   },{selector:String(f.selector||''),props});
   if(!location)continue;
   const candidates=location.defects.filter(k=>fam.has(k)&&failing.includes(k));
   // Location resolution precedes taxonomy matching. A wrong label on a defect is
   // unmatched, not a false allegation about a separate, sound part.
   if(location.defects.length===0){
    const grouping={size:'roles',measure:'roles',leading:'roles',hierarchy:'roles',sizes:'sizes',payload:'fonts',fallback:'fonts',zoom:'zoom',orphans:'wrapping_links',links:'wrapping_links'};
    for(const k of fam){if(location.sound.includes(grouping[k]))sound.add(grouping[k]);}
   }
   const complete=typeof f.file==='string'&&typeof f.selector==='string'&&typeof f.property==='string'&&f.severity!==undefined&&f.evidence&&Object.hasOwn(f.evidence,'observed')&&typeof f.recommendation==='string'&&f.recommendation.trim().length>0;
   if(complete&&candidates.length){
    let credit=candidates;
    if(location.defects.length>1){credit=broadUsed?[]:candidates.slice(0,1);if(credit.length)broadUsed=true;}
    for(const k of credit){localized.add(k);if(evidenceMatches(f,k,actual))grounded.add(k);else badEvidence.add(k);}
   }
   decisions.push({selector:f.selector,criterion:f.criterion,location,candidates});
  }
  // Most of the four disjoint source defects must be localized and grounded.
  // Recommendations remain free prose: the rubric assesses the union of the skill's
  // body-leading ranges (1.4–1.8), measure range (45–75), and hierarchy alternatives
  // (size ratio 1.2–1.5 OR weight/color contrast), rather than extracting prose keywords.
  for(const k of badEvidence)grounded.delete(k);
  reward.actionable_findings=(Number(localized.size>=3)+Number(grounded.size>=3))/2;
  // SKILL.md distinguishes "Type for a moment" from "Type to live with";
  // Typographic Measurements permits dense UI leading (1.3–1.4), and the
  // Evaluating Typefaces reference tests secondary 12/13px and UI 13/14/15px.
  // Only claims located solely on seeded sound parts cost credit; unmatched or
  // extra findings are ignored. No praise or checklist completion is required.
  reward.context_judgment=['roles','fonts','sizes','zoom','wrapping_links'].map(k=>Number(!sound.has(k))).reduce((a,b)=>a+b,0)/5;
  Object.assign(diagnostics,{actual,expectedScore:10-failing.length,localized:[...localized],grounded:[...grounded],soundAllegations:[...sound],decisions});
 } finally {await browser.close();}
}
main().catch(e=>{diagnostics.error=String(e.stack||e);}).finally(()=>{
 fs.mkdirSync(log,{recursive:true});
 fs.writeFileSync(path.join(log,'diagnostics.json'),JSON.stringify(diagnostics,null,2)+'\n');
 fs.writeFileSync(path.join(log,'reward.json'),JSON.stringify(reward)+'\n');
});

// Open the actual lesson and inspect the faces Chromium used for its text.
const fs=require('fs'),path=require('path'),http=require('http');
let chromium;try{({chromium}=require('/opt/browser/node_modules/playwright'))}catch{({chromium}=require('playwright'))}
(async()=>{
 const project=path.resolve(process.argv[2]);
 const server=http.createServer((req,res)=>{
  try{
   const file=path.join(project,decodeURIComponent(req.url.split('?')[0]));
   const type={'.html':'text/html','.css':'text/css','.woff2':'font/woff2'}[path.extname(file)];
   if(type)res.setHeader('Content-Type',type);
   res.end(fs.readFileSync(file));
  }catch{res.statusCode=404;res.end()}
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await chromium.launch({args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:1000}});
  await page.goto(`http://127.0.0.1:${server.address().port}/lesson.html`,{waitUntil:'networkidle'});
  await page.evaluate(()=>document.fonts.ready);
  const cdp=await page.context().newCDPSession(page);
  await cdp.send('DOM.enable');await cdp.send('CSS.enable');
  const {root}=await cdp.send('DOM.getDocument');
  for(const selector of ['#lesson-heading','#nav-notes','#lesson-section','#lesson-copy','#lesson-em','#note-strong']){
   const {nodeId}=await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector});
   const faces=await cdp.send('CSS.getPlatformFontsForNode',{nodeId});
   const style=await page.locator(selector).evaluate(e=>{const c=getComputedStyle(e);return {weight:c.fontWeight,style:c.fontStyle,axes:c.fontVariationSettings}});
   console.log(selector,style,faces.fonts);
   if(!faces.fonts.some(f=>f.isCustomFont&&/Inter/.test(f.familyName)))throw Error(`Missing family on ${selector}`);
  }
 }finally{await browser.close();await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exitCode=1});

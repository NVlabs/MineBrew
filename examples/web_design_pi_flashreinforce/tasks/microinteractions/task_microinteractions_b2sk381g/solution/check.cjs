const {spawn}=require('node:child_process');
const {createRequire}=require('node:module');
const path=require('node:path');
const assert=require('node:assert/strict');
const app=process.argv[2];const {chromium}=createRequire(path.join(app,'package.json'))('playwright');
(async()=>{
 const server=spawn(process.execPath,['server.mjs'],{cwd:app,env:{...process.env,PORT:'4190'},stdio:'ignore'});
 let browser;
 try {
  for(let tries=0;tries<200;tries++){try{await fetch('http://localhost:4190');break;}catch{await new Promise(r=>setTimeout(r,25));}}
  browser=await chromium.launch();
  for(const reducedMotion of ['no-preference','reduce']){
   const page=await browser.newPage({reducedMotion});await page.clock.install({time:1000});await page.clock.pauseAt(100000);
   await page.goto('http://localhost:4190');
   assert.equal(await page.locator('article h2').first().textContent(),'Reading the tide');
   assert.equal(await page.locator('.placeholder').count(),0);
   await page.getByRole('button',{name:'Discover',exact:true}).evaluate(b=>b.click());
   assert.equal(await page.locator('article').count(),3);
   const start=await page.locator('article').first().boundingBox();
   if(reducedMotion==='reduce')assert.equal(await page.locator('.placeholder').first().evaluate(e=>getComputedStyle(e).animationName),'none');
   await page.clock.runFor(1400);
   assert.equal(await page.locator('article h2').first().textContent(),'Letters in the wild');
   assert.equal(await page.locator('.cover-slot .placeholder').count(),3);
   for(let i=0;i<5;i++){await page.clock.runFor(1000);await page.evaluate(async()=>Promise.all([...document.images].map(i=>i.decode().catch(()=>{}))));}
   const end=await page.locator('article').first().boundingBox();assert.equal(start.height,end.height);
   await page.getByRole('button',{name:'Saved',exact:true}).evaluate(b=>b.click());
   await page.getByRole('button',{name:'Discover',exact:true}).evaluate(b=>b.click());
   assert.equal(await page.locator('.placeholder').count(),0);await page.close();
  }
 }finally{if(browser)await browser.close();server.kill();}
})().catch(e=>{console.error(e);process.exitCode=1;});

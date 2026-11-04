import path from 'node:path';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
const require=createRequire(path.join(process.cwd(),'package.json'));
const {chromium}=require('playwright');
const server=spawn(process.execPath,['node_modules/vite/bin/vite.js','preview','--host','127.0.0.1','--port','4173','--strictPort'],{stdio:['ignore','pipe','pipe']});
await new Promise((resolve,reject)=>{server.stdout.on('data',x=>{if(x.toString().includes('4173'))resolve()});server.on('error',reject);server.on('exit',c=>{if(c)reject(new Error('Preview failed'))})});
const browser=await chromium.launch({args:['--no-sandbox']});
try {
 const page=await browser.newPage();
 for(const width of [320,390,768,1024,1440]) {
  await page.setViewportSize({width,height:1000});
  await page.goto('http://127.0.0.1:4173',{waitUntil:'networkidle'});
  await page.evaluate(async()=>{await document.fonts.ready;await Promise.all(document.getAnimations().map(a=>a.finished));});
  const info=await page.evaluate(()=>{
   const h=document.querySelector('h1'),p=document.querySelector('.hero-intro'),s=getComputedStyle(p);
   return {width:innerWidth,title:getComputedStyle(h).fontSize,copy:s.fontSize,leading:s.lineHeight,overflow:document.documentElement.scrollWidth>innerWidth};
  });
  if(info.overflow)throw new Error(`Unexpected overflow at ${width}`);
  const link=page.getByRole('link',{name:'Explore the collection'});
  await link.focus();await page.keyboard.press('Enter');
  if(await page.locator('#collection').isVisible()===false)throw new Error('Collection is unavailable');
  console.log(JSON.stringify(info));
 }
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.goto('http://127.0.0.1:4173',{waitUntil:'networkidle'});
 if(await page.locator('h1').isVisible()===false)throw new Error('Reduced motion hides heading');
} finally {await browser.close();server.kill();}

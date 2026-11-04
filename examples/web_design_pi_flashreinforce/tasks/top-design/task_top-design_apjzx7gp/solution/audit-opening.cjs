const path = require('node:path');
const {createRequire} = require('node:module');
const {pathToFileURL} = require('node:url');
const project = process.argv[2];
const local = createRequire(path.join(project,'package.json'));
(async () => {
 const vite=await import(pathToFileURL(path.join(path.dirname(local.resolve('vite/package.json')),'dist/node/index.js')));
 const lighthouse=(await import(pathToFileURL(local.resolve('lighthouse')))).default;
 const {chromium}=local('playwright');
 const net=require('node:net');
 let site,chrome;
 try {
  site=await vite.preview({root:project,logLevel:'error',preview:{host:'127.0.0.1',port:4188,strictPort:false}});
  const port=site.httpServer.address().port;
  const reservation=net.createServer();
  await new Promise(resolve=>reservation.listen(0,'127.0.0.1',resolve));
  const debugPort=reservation.address().port;
  await new Promise(resolve=>reservation.close(resolve));
  chrome=await chromium.launch({headless:true,args:['--no-sandbox',`--remote-debugging-port=${debugPort}`]});
  const result=await lighthouse(`http://127.0.0.1:${port}`,{port:debugPort,onlyCategories:['performance'],logLevel:'error',throttlingMethod:'provided'});
  const report=result.lhr;
  console.log(`Local Lighthouse performance: ${Math.round(report.categories.performance.score*100)}/100; LCP: ${report.audits['largest-contentful-paint'].displayValue}; CLS: ${report.audits['cumulative-layout-shift'].displayValue}.`);
  console.log('These are local lab observations; verify the press release host and representative phones before publication.');
 } catch(error) {
  console.log('Local Lighthouse audit could not complete: '+error.message);
 } finally {
  if(chrome)await chrome.close();
  if(site)await new Promise(resolve=>site.httpServer.close(resolve));
 }
})().catch(error=>{console.error(error);process.exitCode=1;});

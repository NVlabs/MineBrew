const fs = require('fs');
const path = require('path');
const { createRequire } = require('module');
const { pathToFileURL } = require('url');
(async () => {
  const [root, input, output] = process.argv.slice(2);
  const req = createRequire(path.join(root, 'package.json'));
  const {chromium} = req('@playwright/test');
  const {createServer} = await import(pathToFileURL(path.join(root,'node_modules/vite/dist/node/index.js')));
  const server = await createServer({root,logLevel:'silent',server:{host:'127.0.0.1',port:0}});
  let browser;
  try {
    await server.listen();
    browser = await chromium.launch({headless:true,args:['--no-sandbox']});
    const {queries, anchors} = JSON.parse(fs.readFileSync(input,'utf8'));
    const result = {};
    for (const state of [...new Set(queries.map(q=>q.state))]) {
      const page = await browser.newPage();
      await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/?signup=${state === 'initial' ? 'success' : state}`,{waitUntil:'networkidle'});
      if (state !== 'initial') {
        await page.locator('#email').fill('review@relay.example');
        await page.locator('#signup-submit').click();
        await page.locator('#signup-'+state).waitFor({state:'attached',timeout:15000});
      }
      for (const q of queries.filter(q=>q.state===state)) {
        result[q.key] = await page.evaluate(({selector,anchors}) => {
          let nodes;
          try { nodes=[...document.querySelectorAll(selector)]; } catch { return []; }
          return Object.entries(anchors).filter(([id,selectors])=>selectors.some(s=>[...document.querySelectorAll(s)].some(a=>nodes.some(n=>n===a || n.contains(a) || a.contains(n))))).map(([id])=>id);
        },{selector:q.selector,anchors});
      }
      await page.close();
    }
    fs.writeFileSync(output,JSON.stringify(result));
  } finally { await browser?.close(); await server.close(); }
})().catch(e=>{console.error(e); process.exitCode=1;});

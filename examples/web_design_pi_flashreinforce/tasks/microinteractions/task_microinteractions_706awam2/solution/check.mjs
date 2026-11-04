import {spawn} from 'node:child_process';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
import {join} from 'node:path';
const app=process.argv[2];
const require=createRequire(join(app,'package.json'));
const {chromium}=require(process.env.BROWSER_MODULE || 'playwright');
const port='3222', base=`http://127.0.0.1:${port}`;
const server=spawn('npm',['start'],{cwd:app,env:{...process.env,PORT:port},detached:true,stdio:'ignore'});
let browser;
try {
  for(let attempt=0;attempt<100;attempt++) {
    try {if((await fetch(base)).ok) break;} catch {}
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const open=async profile=>{
    const context=await browser.newContext();
    const page=await context.newPage();
    await page.goto(`${base}/?profile=${profile}`);
    await page.locator('#cards article').first().waitFor();
    return {context,page};
  };
  const readOrder=page=>page.locator('#cards h2').allTextContents();
  const moves=page=>page.evaluate(()=>JSON.parse(localStorage.getItem('pantry-board.profiles.v1'))['new-household'].activity.rearrange.completed);
  const beginner=await open('new-household');
  assert.equal(await beginner.page.locator('.rearrange-coaching').count(),1);
  for(let use=1;use<=100;use++) {
    const cards=beginner.page.locator('#cards article');
    if(use%2) await cards.first().getByRole('button',{name:/ down$/i}).click();
    else await cards.nth(1).getByRole('button',{name:/ up$/i}).click();
    if(use===10 || use===100) {
      assert.equal(await moves(beginner.page),use);
      await beginner.page.reload(); await beginner.page.locator('#cards article').first().waitFor();
      assert.equal(await moves(beginner.page),use);
      assert.equal(await beginner.page.locator('.rearrange-coaching').count(),0);
    }
  }
  const expertOrder=await readOrder(beginner.page);
  await beginner.page.getByRole('button',{name:'Help',exact:true}).click();
  await beginner.page.getByRole('button',{name:'Rearranging recipes',exact:true}).click();
  await beginner.page.getByRole('dialog').waitFor();
  await beginner.page.getByRole('button',{name:'Close',exact:true}).click();
  assert.deepEqual(await readOrder(beginner.page),expertOrder);
  assert.equal(await moves(beginner.page),100);
  // The pointer path shares completion accounting with the visible buttons.
  const a=await beginner.page.locator('.drag-handle').first().boundingBox();
  const b=await beginner.page.locator('#cards article').nth(1).boundingBox();
  await beginner.page.mouse.move(a.x+a.width/2,a.y+a.height/2);
  await beginner.page.mouse.down();
  await beginner.page.mouse.move(b.x+b.width/2,b.y+b.height/2,{steps:10});
  await beginner.page.mouse.up();
  assert.equal(await moves(beginner.page),101);
  await beginner.context.close();
  const searcher=await open('search-regular');
  assert.equal(await searcher.page.locator('.rearrange-coaching').count(),1);
  await searcher.page.getByRole('button',{name:/show this tip again/i}).click();
  await searcher.page.getByRole('button',{name:'Search',exact:true}).click();
  await searcher.page.getByRole('button',{name:'Board',exact:true}).click();
  assert.equal(await searcher.page.locator('.rearrange-coaching').count(),0);
  await searcher.page.reload(); await searcher.page.locator('#cards article').first().waitFor();
  assert.equal(await searcher.page.locator('.rearrange-coaching').count(),0);
  await searcher.context.close();
  const imported=await open('frequent-rearranger');
  assert.equal(await imported.page.locator('.rearrange-coaching').count(),0);
  await imported.context.close();
  console.log('Checked first, tenth and hundredth moves; persisted action counts, pointer moves, search-history isolation, dismissal after navigation/reload, and Help recovery.');
} finally {
  if(browser) await browser.close();
  try {process.kill(-server.pid,'SIGTERM');} catch {}
}

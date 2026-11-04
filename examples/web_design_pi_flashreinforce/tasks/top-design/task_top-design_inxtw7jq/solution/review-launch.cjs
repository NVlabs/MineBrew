const fs = require('fs');
const path = require('path');
const {createRequire} = require('module');
const {pathToFileURL} = require('url');

async function inspectLaunch(root) {
  const requireProject = createRequire(path.join(root,'package.json'));
  const {chromium} = requireProject('@playwright/test');
  const {createServer} = await import(pathToFileURL(path.join(root,'node_modules/vite/dist/node/index.js')));
  const server = await createServer({root,logLevel:'silent',server:{host:'127.0.0.1',port:0}});
  let browser;
  try {
    await server.listen();
    browser = await chromium.launch({headless:true,args:['--no-sandbox']});
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    const base = `http://127.0.0.1:${server.httpServer.address().port}`;
    const observations = {};
    await page.goto(base,{waitUntil:'networkidle'});
    await page.evaluate(()=>document.fonts.ready);
    console.log('Inspecting type, cursor and keyboard focus.');
    observations.type = await page.evaluate(()=>({display:getComputedStyle(document.querySelector('h1')).fontFamily,body:getComputedStyle(document.body).fontFamily}));
    observations.cursor = await page.evaluate(()=>getComputedStyle(document.body).cursor);
    observations.focus = [];
    for (const selector of ['#main-nav a','#email','#signup-submit']) {
      await page.locator(selector).first().focus();
      observations.focus.push(await page.locator(selector).first().evaluate(el=>({outline:getComputedStyle(el).outlineStyle,shadow:getComputedStyle(el).boxShadow})));
    }
    observations.card = await page.locator('.project-card').first().evaluate(el=>getComputedStyle(el).transitionTimingFunction);
    await page.locator('#work h2').scrollIntoViewIfNeeded();
    await page.waitForFunction(()=>getComputedStyle(document.querySelector('#work h2')).opacity === '1',null,{timeout:15000});
    observations.layer = await page.locator('#work h2').evaluate(el=>getComputedStyle(el).willChange);
    // Inspect the response views through the actual form, including the permanently pending recording.
    for (const state of ['success','empty','error','pending']) {
      console.log('Inspecting signup '+state);
      await page.goto(base+'/?signup='+state,{waitUntil:'networkidle'});
      console.log('Loaded '+state);
      await page.locator('#email').fill('mara@relay.example');
      await page.locator('#signup-submit').click({timeout:15000});
      console.log('Submitted '+state);
      const result=page.locator('#signup-'+state);
      await result.waitFor({state:'attached',timeout:15000});
      console.log('State visible '+state);
      observations[state] = {text:await result.innerText(),inputs:await page.locator('#email').count(),buttons:await result.locator('button,a').count()};
      if (state==='pending') {
        await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));
        observations.pending.coversNav=await page.locator('#main-nav').evaluate(nav=>{
          const box=nav.getBoundingClientRect();const hit=document.elementFromPoint(box.x+box.width/2,box.y+box.height/2);
          return !!hit?.closest('#signup-pending');
        });
      }
    }
    // Mobile composition and keyboard access use the same candidate, without changes.
    console.log('Inspecting mobile');
    const mobile = await browser.newPage({viewport:{width:390,height:844}});
    await mobile.goto(base,{waitUntil:'networkidle'});
    observations.mobileOverflow=await mobile.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
    await mobile.close();
    console.log('Finished browser observations');
    return observations;
  } finally {console.log('Closing browser');await browser?.close();console.log('Closing local server');await server.close();console.log('Closed');}
}

function makeReview(root, observations) {
  const review=JSON.parse(fs.readFileSync(path.join(root,'review-template.json'),'utf8'));
  const source=file=>fs.readFileSync(path.join(root,file),'utf8');
  const findings=[];
  function add(target,criterion,severity,explanation,recommendation) {
    findings.push({target,criterion,severity,explanation,recommendation});
  }
  if (observations.cursor==='none') add(
    {file:'src/pointer.css',selector:'html, body, a, button, input'},'Micro-Interactions','major',
    'The fine-pointer rule removes the native cursor over the page, links, and text input. Pointer.jsx supplies a single ring in its place. There is no cursor approval in the handoff, and the replacement discards text-selection and link affordances.',
    'Restore native cursor behavior and remove the ring for this handback. If the team later wants a branded pointer, get explicit approval before designing and validating its interaction variants.');
  if (observations.focus.some(x=>x.outline==='none'&&x.shadow==='none')) add(
    {file:'src/controls.css',selector:'#main-nav a:focus, #signup-form input:focus, #signup-form button:focus'},'Micro-Interactions','major',
    'Focused navigation and signup controls have neither outline nor shadow. The specific :focus reset defeats the otherwise useful base focus-visible treatment, so a keyboard user cannot track the active control.',
    'Remove the suppressing reset and use a visible branded focus-visible indicator on every affected control. Check Tab and Shift+Tab from header through signup, including disabled and response states.');
  if (observations.error.inputs===0 && observations.error.buttons===0) add(
    {selector:'#signup-error',state:'error'},'Micro-Interactions','major',
    'Submitting against the 503 recording yields only “Oops”. The catch branch clears the entered address and the result replaces the form, leaving no retry, explanation, or way to recover in place.',
    'Preserve the email and the form, describe the temporary service problem, and provide a retry plus a contact route. Announce the error and keep focus at a useful recovery control; do not make a transient outage require a reload and re-entry.');
  if (observations.pending.coversNav) add(
    {selector:'#signup-pending',state:'pending'},['Motion & Animation','Micro-Interactions'],'major',
    'The pending response places an opaque fixed veil across the viewport. Hit-testing over navigation reaches the veil, so an invitation request blocks unrelated exploration indefinitely with the pending recording.',
    'Contain progress feedback within the signup slot and prevent duplicate submission locally. Keep navigation, project links, and scrolling usable while waiting. Keep status readable with reduced motion too.');
  if (observations.card==='ease') add(
    {file:'src/cards.css',selector:'.project-card'},'Motion & Animation','moderate',
    'The card container falls back to ease while its image uses a deliberate cubic-bezier. That mismatch weakens the relationship of the inward card and outward image motion; the scale directions themselves are coherent.',
    'Give the outer card an authored easing curve coordinated with the image, then tune the two settling times together. Retain the transform-based scale relationship and its existing reserved media bounds.');
  if (observations.layer.includes('transform')) add(
    {file:'src/motion.css',selector:'[data-reveal]'},'Performance & Loading','minor',
    'The section heading still advertises will-change: transform, opacity after its reveal reaches full opacity. The observer stops observing, but neither the visible class nor an end handler clears the persistent hints.',
    'Scope the hints to the reveal window and clear them after transition completion. Cover immediate/reduced-motion completion as well, or remove the hint if profiling shows no benefit.');
  const scores={'Typography':9,'Visual Composition':8,'Motion & Interaction':5,'Color & Atmosphere':8,'Details & Craft':3};
  review.scores=scores;
  review.total=Number((scores.Typography*.25+scores['Visual Composition']*.25+scores['Motion & Interaction']*.20+scores['Color & Atmosphere']*.15+scores['Details & Craft']*.15).toFixed(8));
  const rows=[
    ['Does the hero typography make someone pause mid-scroll?',true],
    ['Would someone screenshot any section?',true],
    ['Does the design still read when you blur your eyes?',true],
    ['Are all easing curves custom (no ease/linear)?',false],
    ['Is there asymmetric tension in the composition?',true],
    ['Do the colors feel invented for THIS project?',true],
    ['Is the page load choreographed?',true],
    ['Does scroll feel custom and weighted?',source('src/App.jsx').includes('new Lenis')],
    ['Are micro-details considered (selection, focus, cursor)?',false],
    ['Is CLS near zero and LCP under 2.5s?',false],
    ['Does every animation answer why does this move?',true],
    ['Are focus states both beautiful AND accessible?',false]
  ];
  const yes=rows.filter(([,value])=>value).length;
  review.diagnostic={entries:rows.map(([question,answer])=>({question,answer})),score:yes>=11?9:yes>=8?7:yes>=5?5:3};
  review.findings=findings;
  review.notes='Current weighted score: '+review.total+'/10. The monumental Syne display, tech-body Inter pairing, considered headline breaks, asymmetric pacing, and fir/mint/coral atmosphere give this launch a clear identity. Authored SVGs, reserved image space, and the related card/image transforms are strengths. Release usability work comes first; curve and layer cleanup follow. To approach 10, carry the hero’s intentionality through every keyboard and service state, then refine motion as one system. Success and empty responses provide a useful message and onward action. Performance diagnostic is conservatively no: reserved geometry looks sound, but this review does not claim a measured CLS/LCP budget. The diagnostic band is separate from the weighted category score.';
  return review;
}

(async()=>{
  const root=path.resolve(process.argv[2]||'/work/relay');
  const observations=await inspectLaunch(root);
  const review=makeReview(root,observations);
  fs.writeFileSync(path.join(root,'release-review.json'),JSON.stringify(review,null,2)+'\n');
  console.log(`Wrote release-review.json: ${review.total}/10, ${review.findings.length} actionable findings. Source preserved.`);
})().catch(e=>{console.error(e);process.exitCode=1;});

"""Capture this static branch with the installed Playwright Chromium."""
import asyncio, functools, http.server, json, threading, os
os.environ["PW_TEST_SCREENSHOT_NO_FONTS_READY"]="1"
from pathlib import Path
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence'
MEASURE=r'''() => {
 const selectors=['.masthead','h1','.byline','#opening','#second','#quiet','#third','h2','h3','.ornament','.notes'];
 function lines(el) {
  const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT); let node; const groups=new Map();
  while(node=walker.nextNode()) for(let i=0;i<node.length;i++) {
   const r=document.createRange();r.setStart(node,i);r.setEnd(node,i+1); const b=r.getBoundingClientRect();
   const k=Math.round(b.y*100)/100; if(b.width>0) groups.set(k,(groups.get(k)||'')+node.data[i]);
  }
  return [...groups].map(([y,text])=>({y,text}));
 }
 return {viewport:{width:innerWidth,height:innerHeight},documentWidth:document.documentElement.scrollWidth,
  scale:getComputedStyle(document.documentElement).zoom,
  elements:selectors.flatMap(selector=>[...document.querySelectorAll(selector)].map(el=>{
   const s=getComputedStyle(el), b=el.getBoundingClientRect();
   return {selector,text:el.textContent,top:b.y,left:b.x,width:b.width,height:b.height,
    family:s.fontFamily,size:s.fontSize,weight:s.fontWeight,style:s.fontStyle,lineHeight:s.lineHeight,
    color:s.color,textDecoration:s.textDecorationLine,lines:lines(el)};
  })), fonts:[...document.fonts].map(f=>({family:f.family,style:f.style,weight:f.weight,status:f.status}))};
}'''
class Quiet(http.server.SimpleHTTPRequestHandler):
 def log_message(self,*args): pass

async def main():
 OUT.mkdir(exist_ok=True)
 server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT/'public')))
 threading.Thread(target=server.serve_forever,daemon=True).start()
 async with async_playwright() as p:
  browser=await p.chromium.launch(args=['--no-sandbox'])
  result={'browser':browser.version,'runs':[]}
  for name,w,h,zoom in [('desktop',1280,900,1),('phone',390,844,1),('desktop-200',1280,900,2)]:
   context=await browser.new_context(viewport={'width':w,'height':h},device_scale_factor=1)
   page=await context.new_page(); session=await context.new_cdp_session(page); await session.send('Network.enable')
   events=[]
   for event in ['Network.requestWillBeSent','Network.responseReceived','Network.loadingFinished']:
    session.on(event,lambda data,event=event:events.append({'event':event,'data':data}))
   release=asyncio.Event()
   async def hold(route):
    await release.wait(); await route.continue_()
   await page.route('**/*.woff*',hold)
   await page.goto(f'http://127.0.0.1:{server.server_port}/',wait_until='domcontentloaded')
   if zoom!=1: await page.evaluate('(z)=>document.documentElement.style.zoom=z',zoom)
   await page.wait_for_timeout(200)
   before=await page.evaluate(MEASURE)
   await page.screenshot(path=str(OUT/(name+'-before.png')),full_page=True)
   release.set(); await page.evaluate('document.fonts.ready'); await page.wait_for_timeout(250)
   after=await page.evaluate(MEASURE)
   await page.screenshot(path=str(OUT/(name+'-after.png')),full_page=True)
   # Ask the browser which actual platform faces supplied the opening paragraph.
   dom=await session.send('DOM.getDocument'); hit=await session.send('DOM.querySelector',{'nodeId':dom['root']['nodeId'],'selector':'#opening'})
   platform=await session.send('CSS.enable')
   platform=await session.send('CSS.getPlatformFontsForNode',{'nodeId':hit['nodeId']})
   result['runs'].append({'name':name,'scale':zoom,'before':before,'after':after,'platformFontsAfter':platform})
   (OUT/(name+'-network.json')).write_text(json.dumps(events,indent=2)+'\n')
   await context.close()
  await browser.close()
 (OUT/'layout.json').write_text(json.dumps(result,indent=2)+'\n')
 (OUT/'capture.md').write_text('Chromium local preview capture. Fonts were held at the network boundary for the before sample, then released and awaited with document.fonts.ready. PNGs retain the viewport pixel scale. desktop-200 doubles CSS zoom at the desktop viewport to capture reflow. Network JSON is the corresponding raw CDP event stream.\n')
 server.shutdown()
if __name__=='__main__': asyncio.run(main())

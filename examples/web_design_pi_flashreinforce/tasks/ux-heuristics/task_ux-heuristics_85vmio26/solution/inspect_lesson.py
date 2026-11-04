"""Gather observed behavior and measurements for the release review."""
from pathlib import Path
import functools
import http.server
import os
import runpy
import re
import threading
from playwright.sync_api import sync_playwright

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args): pass

def contrast(a,b):
    def light(color):
        values=[float(v)/255 for v in re.findall(r'[\d.]+',color)[:3]]
        converted=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in values]
        return sum(v*w for v,w in zip(converted,[.2126,.7152,.0722]))
    aa,bb=sorted([light(a),light(b)])
    return (bb+.05)/(aa+.05)

def inspect(root):
    root=Path(root).resolve()
    preview=runpy.run_path(str(root/'serve.py'))['LessonHandler']
    class PreviewHandler(preview):
        def log_message(self,*args): pass
    handler=functools.partial(PreviewHandler,directory=str(root))
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    url=f'http://127.0.0.1:{server.server_port}'
    result={'automated':{}}
    axe=Path(os.environ.get('AXE_BUNDLE','/opt/audit-tools/axe.min.js'))
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            page=browser.new_page(viewport={'width':1000,'height':800})
            page.set_default_timeout(30000)
            page.goto(url,wait_until='load')
            page.wait_for_function('document.querySelector("video").readyState>=1')
            result['media']=page.locator('#demonstration').evaluate('''v=>({
              duration:v.duration,tracks:[...v.textTracks].map(t=>t.kind),
              sources:[...v.querySelectorAll('track')].map(t=>({kind:t.kind,src:t.src})),
              audioDecoded:v.webkitAudioDecodedByteCount
            })''')
            page.keyboard.press('Tab');result['skip_first']=page.evaluate('document.activeElement.id')
            page.keyboard.press('Enter');result['skip_destination']=page.evaluate('document.activeElement.id')
            page.locator('#playPause').focus();page.keyboard.press('Enter')
            page.wait_for_function('!document.querySelector("video").paused')
            page.keyboard.press('Space');result['pause_works']=page.locator('video').evaluate('v=>v.paused')
            page.locator('#forwardFive').focus();page.keyboard.press('Enter')
            page.wait_for_function('document.querySelector("video").currentTime >= 4.9')
            result['forward_time']=page.locator('video').evaluate('v=>v.currentTime')
            page.locator('#backFive').focus();page.keyboard.press('Enter')
            page.wait_for_function('document.querySelector("video").currentTime < .5')
            result['back_time']=page.locator('video').evaluate('v=>v.currentTime')
            for key,sel,prop in [('text','#lessonNote','color'),('large','#welcomeLine','color')]:
                raw=page.locator(sel).evaluate('(e)=>({color:getComputedStyle(e).color,size:getComputedStyle(e).fontSize,weight:getComputedStyle(e).fontWeight})')
                raw['contrast']=contrast(raw['color'],'rgb(255,255,255)');result[key]=raw
            if axe.is_file():
                page.add_script_tag(path=str(axe))
                result['automated']['watch']=page.evaluate('async()=>{const r=await axe.run();return {violations:r.violations.map(v=>({id:v.id,targets:v.nodes.map(n=>n.target)})),passes:r.passes.length}}')
            page.locator('#navRoute').click()
            result['chart']=page.locator('#routeChart').evaluate('(e)=>({alt:e.alt,description:e.getAttribute("aria-describedby"),src:e.getAttribute("src")})')
            result['table_headers']=page.locator('#handoffTable th[scope]').count()
            result['quote_language']=page.locator('#quote').get_attribute('lang')
            result['decorative_alt']=page.locator('#ribbon').get_attribute('alt')
            if axe.is_file():result['automated']['route']=page.evaluate('async()=>{const r=await axe.run();return {violations:r.violations.map(v=>v.id),passes:r.passes.length}}')
            page.locator('#navPractice').click();page.locator('#begin').click()
            tabs=[]
            for _ in range(16):
                page.keyboard.press('Tab');tabs.append(page.evaluate('document.activeElement.id'))
            result['tab_sequence']=tabs
            result['check_without_pointer']=page.locator('#checkAnswer').is_disabled()
            result['tip_before_hover']=page.locator('#tip').is_visible()
            # Raw pointer motion observes the actual hover behavior, without using
            # DOM event dispatch or changing the lesson's event handlers.
            page.locator('#hintTrigger').scroll_into_view_if_needed()
            box=page.locator('#hintTrigger').bounding_box();page.mouse.move(box['x']+5,box['y']+5)
            result['tip_on_hover']=page.locator('#tip').is_visible();page.keyboard.press('Escape')
            result['tip_after_escape']=page.locator('#tip').is_visible()
            result['tip_pointer_events']=page.locator('#tip').evaluate('e=>getComputedStyle(e).pointerEvents')
            page.locator('#answerA').click();page.locator('#checkAnswer').focus()
            result['focus']=page.locator('#checkAnswer').evaluate('e=>({outline:getComputedStyle(e).outlineStyle,shadow:getComputedStyle(e).boxShadow})')
            page.keyboard.press('Enter')
            result['feedback']=page.locator('#feedbackBox').evaluate('e=>({text:e.textContent,hidden:e.getAttribute("aria-hidden"),live:e.getAttribute("aria-live"),color:getComputedStyle(e).backgroundColor})')
            cdp=page.context.new_cdp_session(page)
            tree=cdp.send('Accessibility.getFullAXTree')['nodes']
            result['ax_textboxes']=[x.get('name',{}).get('value','') for x in tree if not x.get('ignored') and x.get('role',{}).get('value')=='textbox']
            result['ax_statuses']=[x.get('name',{}).get('value','') for x in tree if not x.get('ignored') and x.get('role',{}).get('value') in ['status','alert']]
            dom=cdp.send('DOM.getDocument')['root']['nodeId']
            node=cdp.send('DOM.querySelector',{'nodeId':dom,'selector':'#feedbackBox'})['nodeId']
            result['feedback_ax']=cdp.send('Accessibility.getPartialAXTree',{'nodeId':node,'fetchRelatives':False})['nodes']
            boundary=page.locator('#answerA').evaluate('e=>({border:getComputedStyle(e).borderTopColor,background:getComputedStyle(e).backgroundColor})')
            # Measure unselected white control boundary, not the selected fill.
            boundary['contrast_against_white']=contrast(boundary['border'],'rgb(255,255,255)');result['boundary']=boundary
            if axe.is_file():result['automated']['practice']=page.evaluate('async()=>{const r=await axe.run();return {violations:r.violations.map(v=>v.id),passes:r.passes.length}}')
            page.set_viewport_size({'width':320,'height':700})
            result['narrow']=page.locator('#exercisePanel').evaluate('e=>({panel:e.clientWidth,container:e.parentElement.clientWidth,overflow:getComputedStyle(e.parentElement).overflow})')
            page.set_viewport_size({'width':1000,'height':800})
            page.add_style_tag(content='body {font-size:32px!important} button,input,textarea {font-size:inherit!important}')
            result['text_enlargement']=page.locator('#prompt').evaluate('e=>({font:getComputedStyle(e).fontSize,height:e.clientHeight,content:e.scrollHeight,overflow:getComputedStyle(e).overflow})')
            # Separate attempt, with browser virtual time to observe the full
            # countdown deterministically rather than waiting in real time.
            timed=browser.new_page();timed.clock.install();timed.goto(url+'/#practice',wait_until='load')
            timed.locator('#begin').click();timed.locator('#answerA').click();timed.locator('#reflection').fill('Match the sample label')
            timed.clock.run_for(25000)
            result['at_twenty_seconds']={'remaining':timed.locator('#remaining').inner_text(),'text':timed.locator('#practice').inner_text(),'buttons':timed.locator('#practice button:visible').all_text_contents()}
            timed.clock.run_for(21000)
            result['expiry']={'reflection':timed.locator('#reflection').input_value(),'selected':timed.locator('.answer.selected').count(),'attempt_visible':timed.locator('#attempt').is_visible(),'message':timed.locator('#attemptMessage').inner_text()}
            browser.close()
    finally:server.shutdown();server.server_close()
    result['edit_script']=(root/'production/handoff-script.md').read_text()
    result['route_svg']=(root/'assets/route.svg').read_text()
    return result

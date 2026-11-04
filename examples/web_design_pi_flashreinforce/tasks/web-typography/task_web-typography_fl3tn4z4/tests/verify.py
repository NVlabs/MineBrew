"""Render the release, hold font responses, and inspect the bytes Chromium receives."""
import asyncio, base64, io, json, os, re, threading
from functools import partial, lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, urljoin
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.areaPen import AreaPen
from PIL import Image, ImageChops
from playwright.async_api import async_playwright

ROOT = Path(os.environ.get('CATALOG_ROOT', '/home/shop/catalog'))
LOG = Path(os.environ.get('VERIFIER_LOG', '/logs/verifier'))
EXPECTED = json.loads(Path(__file__).with_name('expected.json').read_text())
ROLES = {'#welcome': (400,'normal'), '.eyebrow': (600,'normal'), 'h1': (700,'normal'), 'italic-note': (400,'italic')}
METRICS = dict(immediate_text=0, efficient_fonts=0, selective_preloads=0)
INFO = {}

class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address): pass

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass

# CSSOM makes imports, inline CSS, filenames, and rule organization immaterial.
INSPECT = r'''() => {
 const faces=[];
 const visit=sheet=>{for(const r of sheet.cssRules || []) {
   if(r.type===CSSRule.FONT_FACE_RULE) { const s=r.style;
     faces.push({family:s.getPropertyValue('font-family').replace(/^["']|["']$/g,''),
       weight:s.getPropertyValue('font-weight')||'normal', style:s.getPropertyValue('font-style')||'normal',
       display:s.getPropertyValue('font-display')||'auto', src:s.getPropertyValue('src'), base:sheet.href||location.href});
   } else if(r.styleSheet) visit(r.styleSheet);
   else if(r.cssRules) visit(r);
 }};
 for(const sheet of document.styleSheets) visit(sheet);
 const texts=[]; const walk=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 while(walk.nextNode()) {const n=walk.currentNode,e=n.parentElement;
   if(!n.textContent.trim()||['SCRIPT','STYLE','NOSCRIPT'].includes(e.tagName)) continue;
   const s=getComputedStyle(e),r=e.getBoundingClientRect();
   if(s.display==='none'||s.visibility!=='visible'||+s.opacity===0||!r.width||!r.height) continue;
   texts.push({body:!!e.closest('p,button,li'),text:n.textContent,family:s.fontFamily,weight:s.fontWeight,style:s.fontStyle,
     above:r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth});
 }
 const links=[...document.querySelectorAll('link[rel~="preload"]')].map(e=>({href:e.href,as:e.as,type:e.type,crossorigin:e.getAttribute('crossorigin')}));
 return {faces,texts,links};
}'''

def norm(s): return ' '.join(s.split())
def families(s): return [v.strip().strip('\'"').lower() for v in s.split(',')]
def weight_range(s):
    s=s.replace('normal','400').replace('bold','700')
    nums=[float(x) for x in re.findall(r'\d+(?:\.\d+)?',s)]
    return (min(nums),max(nums)) if nums else (400,400)
def matches(face,text):
    lo,hi=weight_range(face['weight'])
    return face['family'].lower() in families(text['family']) and lo<=float(text['weight'])<=hi and face['style'].split()[0]==text['style'].split()[0]
def urls(face):
    return [urljoin(face['base'],s.strip()) for s in re.findall(r'url\(\s*[\'\"]?([^\'\"\)]+)',face['src'])]

def face_bytes(face,assets):
    return [(u,assets[u]) for u in urls(face) if u in assets]

@lru_cache(maxsize=128)
def authentic(data,weight,style):
    """Check actual outlines, weight, true italic, and required glyph coverage."""
    try:
        f=TTFont(io.BytesIO(data))
        if 'fvar' in f:
            axes={a.axisTag:a for a in f['fvar'].axes}
            if 'wght' in axes:
                a=axes['wght']
                if not a.minValue<=weight<=a.maxValue: return frozenset()
                f=instantiateVariableFont(f,{'wght':weight},inplace=True)
        # The handoff has distinct real italic outlines; metadata alone cannot fake them.
        cmap=f.getBestCmap()
        gs=f.getGlyphSet(); scale=1000/f['head'].unitsPerEm
        for c,ref in EXPECTED['shapes'][f'{weight}:{style}'].items():
            if ord(c) not in cmap:
                # A text-specific subset may omit unused probe letters.
                continue
            glyph=gs[cmap[ord(c)]]; bp=BoundsPen(gs); ap=AreaPen(gs)
            glyph.draw(bp); glyph.draw(ap)
            if bp.bounds is None: return frozenset()
            if any(abs(a*scale-b)>3 for a,b in zip(bp.bounds,ref['bounds'])): return frozenset()
            if abs(glyph.width*scale-ref['advance'])>3: return frozenset()
            if abs(ap.value*scale*scale-ref['area'])>max(100,abs(ref['area'])*.025): return frozenset()
        return set(cmap)
    except Exception: return set()

async def platform(page,selector):
    cdp=await page.context.new_cdp_session(page)
    await cdp.send('DOM.enable'); await cdp.send('CSS.enable')
    doc=await cdp.send('DOM.getDocument')
    node=await cdp.send('DOM.querySelector',{'nodeId':doc['root']['nodeId'],'selector':selector})
    answer=await cdp.send('CSS.getPlatformFontsForNode',{'nodeId':node['nodeId']})
    await cdp.detach()
    return answer['fonts']

async def capture_text(page):
    # CDP captures a pending-font frame without waiting for document.fonts.ready.
    # No loading-duration score: requests remain unresolved until measurement ends.
    box=await page.locator('#welcome').bounding_box()
    cdp=await page.context.new_cdp_session(page)
    shot=await cdp.send('Page.captureScreenshot',{'format':'png','clip':{**box,'scale':1}})
    await cdp.detach()
    return Image.open(io.BytesIO(base64.b64decode(shot['data']))).convert('RGB')

async def delayed(browser,url,abort=False):
    context=await browser.new_context(viewport={'width':1280,'height':900})
    page=await context.new_page(); held=[]
    async def route(r):
        if r.request.resource_type=='font':
            if abort: await r.abort()
            else: held.append(r)  # No fulfillment while text is inspected.
        elif r.request.url.startswith(url): await r.continue_()
        else: await r.abort()
    await page.route('**/*',route)
    await page.goto(url,wait_until='domcontentloaded')
    # A layout read triggers font requests; frame barriers allow painting without timers.
    await page.locator('#welcome').bounding_box()
    await page.evaluate('() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
    shot=await capture_text(page)
    stack=await page.locator('#welcome').evaluate('(e)=>getComputedStyle(e).fontFamily')
    for request in held:
        try: await request.abort()
        except Exception: pass
    await page.unroute_all(behavior='wait')
    await context.close()
    return shot,stack,len(held)

async def run():
    server=Server(('127.0.0.1',0),partial(Quiet,directory=str(ROOT/'dist')))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}/'
    try:
      async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True,args=['--no-sandbox'])
        context=await browser.new_context(viewport={'width':1280,'height':900})
        page=await context.new_page(); assets={}; pending=[]
        async def collect(response):
            if response.request.resource_type=='font':
                try: assets[response.url]=await response.body()
                except Exception: pass
        page.on('response',lambda r: pending.append(asyncio.create_task(collect(r))))
        await page.route('**/*',lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
        await page.goto(url,wait_until='load',timeout=60000)
        await page.evaluate('document.fonts.ready')
        snapshot=await page.evaluate(INSPECT)
        # Ask the browser to render every actual text/style combination, including offscreen products.
        await page.evaluate('''async texts => {await Promise.all(texts.map(t=>document.fonts.load(`${t.style} ${t.weight} 18px ${t.family}`,t.text))); await document.fonts.ready;}''',snapshot['texts'])
        await asyncio.gather(*pending)
        for f in snapshot['faces']:
            for u in urls(f):
                if u.startswith('data:'):
                    header,body=u.split(',',1)
                    assets[u]=base64.b64decode(body) if ';base64' in header else unquote(body).encode('latin1')
        INFO['fonts']={u.split('/')[-1][:120]:len(b) for u,b in assets.items()}
        INFO['font_payload_bytes']=sum(map(len,assets.values()))
        body=norm(await page.locator('body').inner_text())
        preserved=all(norm(t) in body for t in EXPECTED['text'])
        actual_links=await page.locator('body a').evaluate_all('(es)=>es.map(e=>e.getAttribute("href"))')
        preserved &= all(link in actual_links for link in EXPECTED['links'])
        emphasis=await page.evaluate('''() => {const a=[],w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT); while(w.nextNode()) {let n=w.currentNode; if(getComputedStyle(n.parentElement).fontStyle==='italic') a.push(n.textContent.trim());} return a;}''')
        # Preservation gate is explicitly requested by instruction.md, not a new font budget.
        preserved &= all(any(norm(t) in norm(e) for e in emphasis) for t in EXPECTED['emphasis'])
        await page.locator('[data-product="Tide mug"]').click()
        await page.locator('[data-product="Linen tea towel"]').click()
        preserved &= norm(await page.locator('#cart-count').inner_text())=='2'
        preserved &= norm(await page.locator('#cart-total').inner_text())=='$58.00'
        await page.locator('#checkout').click()
        preserved &= '2 items' in await page.locator('#confirmation').inner_text()
        INFO['preserved']=bool(preserved)
        # A single coherent assertion per requested success criterion. No metric depends on another.
        # css-implementation.md: "Body fonts: always swap - content must be readable".
        body_role=next(t for t in snapshot['texts'] if 'Useful, lasting pieces' in t['text'])
        body_faces=[f for f in snapshot['faces'] if any(t['body'] and matches(f,t) for t in snapshot['texts'])]
        swap=bool(body_faces) and all(f['display']=='swap' for f in body_faces)
        try:
            slow,stack,held=await delayed(browser,url)
            fallback,_,_=await delayed(browser,url,abort=True)
            slow.save(LOG/'pending-fonts.png'); fallback.save(LOG/'fallback.png')
            # Same fallback pixels while fonts are held: loosest visual check of readable text.
            # Tolerate metric-adjusted fallbacks and small rasterization differences.
            def ink(im):
                bg=Image.new('RGB',im.size,im.getpixel((0,0)))
                return sum(1 for p in ImageChops.difference(im,bg).convert('L').getdata() if p>25)
            painted=ink(slow)>0 and ink(slow)>=.6*ink(fallback)
            specified=len(families(stack))>=2
            METRICS['immediate_text']=int(swap and specified and painted)
            INFO['fallback']={'swap':swap,'specified':specified,'painted':painted,'held_requests':held,'ink_pending':ink(slow),'ink_fallback':ink(fallback)}
        except Exception as exc: INFO['fallback_error']=str(exc)
        roles_ok=True; details={}
        for selector,(weight,style) in ROLES.items():
            e=page.get_by_text(EXPECTED['emphasis'][0],exact=True) if selector=='italic-note' else page.locator(selector).first
            t=await e.evaluate('(e)=>({text:e.textContent,family:getComputedStyle(e).fontFamily,weight:getComputedStyle(e).fontWeight,style:getComputedStyle(e).fontStyle})')
            candidates=[f for f in snapshot['faces'] if matches(f,t)]
            data=[b for f in candidates for _,b in face_bytes(f,assets)]
            await e.evaluate('(e)=>e.setAttribute("data-verifier-font-probe","true")')
            actual=await platform(page,'[data-verifier-font-probe]')
            await e.evaluate('(e)=>e.removeAttribute("data-verifier-font-probe")')
            valid=float(t['weight'])==weight and t['style']==style and any(f['isCustomFont'] and f['glyphCount']>0 for f in actual)
            # Check all text of this role, so accented names/punctuation cannot silently fall back.
            chars=''.join(x['text'] for x in snapshot['texts'] if x['weight']==str(weight) and x['style']==style)
            # Unicode split fonts are allowed: each covered character must have a matching source.
            valid &= bool(data) and all(any(ord(c) in authentic(b,weight,style) for b in data) for c in set(chars) if not c.isspace())
            roles_ok &= valid; details[selector]=bool(valid)
        INFO['roles']=details
        # SKILL.md §7: "under 200KB total font payload; prefer WOFF2".
        # css-implementation Performance Checklist: "Fonts in WOFF2 format".
        # Count delivered responses together, not a single chosen asset or the source archive.
        METRICS['efficient_fonts']=int(bool(assets) and all(b[:4]==b'wOF2' for b in assets.values()) and sum(map(len,assets.values()))<200_000 and roles_ok)
        # css-implementation Font Loading Optimization: "Fonts visible above the fold",
        # "2-3 maximum (more blocks other resources)", "Load only what you use".
        # A variable range covering used weights is allowed; extra available axes are not extra requests.
        fontlinks=[l for l in snapshot['links'] if l['as']=='font' or re.search(r'\.(?:woff2?|ttf|otf)(?:\?|$)',l['href'])]
        critical=True
        for link in fontlinks:
            matching=[f for f in snapshot['faces'] if link['href'] in urls(f)]
            critical &= (link['as']=='font' and link['type']=={b'wOF2':'font/woff2',b'wOFF':'font/woff'}.get(assets.get(link['href'],b'')[:4]) and link['crossorigin'] in ['', 'anonymous'] and link['href'] in assets and any(matches(f,t) and t['above'] and next((u for u in urls(f) if u in assets),None)==link['href'] for f in matching for t in snapshot['texts']))
        # Local metric-adjustment faces have no remote payload, so they are outside this check.
        used=all(any(matches(f,t) for t in snapshot['texts']) for f in snapshot['faces'] if urls(f))
        METRICS['selective_preloads']=int(len(fontlinks)<=3 and critical and used)
        INFO['preloads']={'count':len(fontlinks),'critical_and_valid':bool(critical),'declared_faces_used':used}
        if not preserved: METRICS.update({k:0 for k in METRICS})
        await browser.close()
    finally: server.shutdown(); server.server_close()

if __name__=='__main__':
    LOG.mkdir(parents=True,exist_ok=True)
    try: asyncio.run(run())
    except Exception as exc:
        INFO['error']=repr(exc)
        # Missing artifacts and broken flows cannot masquerade as a font repair.
        METRICS.update({k:0 for k in METRICS})
    (LOG/'reward.json').write_text(json.dumps(METRICS)+'\n')
    print(json.dumps({'metrics':METRICS,'details':INFO},ensure_ascii=False,indent=2))

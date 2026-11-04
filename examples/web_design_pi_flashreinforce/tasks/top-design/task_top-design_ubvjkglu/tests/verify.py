#!/usr/bin/env python3
"""Grade the served catalogue with cold, held-font and warmed browser visits."""
import asyncio, functools, hashlib, io, json, re, sys, threading, traceback
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from fontTools.ttLib import TTFont
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from playwright.async_api import async_playwright

HERE=Path(__file__).resolve().parent
ROOT=Path(sys.argv[1] if len(sys.argv)>1 else '/home/publisher/catalogue').resolve()
LOG=Path(sys.argv[2] if len(sys.argv)>2 else '/logs/verifier')
LOG.mkdir(parents=True,exist_ok=True)
APPROVED=json.loads((HERE/'approved.json').read_text())
OBS=(HERE/'browser.js').read_text()
REQUIRED={'Syne':(620,760),'DMSans':(400,720)} # These are actual approved CSS uses, including hover, not Skill ranges.
DIAG={}
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*a): pass

def font_kind(f):
    names=' '.join(n.toUnicode() for n in f['name'].names if n.nameID in (1,4,6,16)).lower().replace(' ','').replace('-','')
    return 'DMSans' if 'dmsans' in names else 'Syne' if 'syne' in names else None

def sane_outlines(f, original, chars):
    # Typeface identity is an outcome: compare representative glyph shapes/advances
    # to the supplied originals. The tolerance permits variable-axis rounding and
    # a pinned optical size; no exact glyph names or subset program are required.
    try:
        have=f.getBestCmap(); want=original.getBestCmap()
        def metrics(font,cp):
            g=font.getGlyphSet(location={'wght':620,'opsz':14}); name=font.getBestCmap()[cp]
            pen=BoundsPen(g); g[name].draw(pen)
            return [g[name].width/ font['head'].unitsPerEm]+[v/font['head'].unitsPerEm for v in (pen.bounds or (0,0,0,0))]
        sample=[ord(c) for c in 'AaeoéŒ€' if ord(c) in chars and ord(c) in have and ord(c) in want]
        return bool(sample) and all(max(abs(a-b) for a,b in zip(metrics(f,c),metrics(original,c)))<.06 for c in sample)
    except Exception:
        return False

def decode(records):
    result={k:[] for k in REQUIRED}
    for url,data in records.items():
        try:
            f=TTFont(io.BytesIO(data)); k=font_kind(f)
            if k: result[k].append((url,data,f))
        except Exception: pass
    return result

def spans(ranges, lo, hi):
    end=lo
    for a,b in sorted(ranges):
        if a<=end: end=max(end,b)
    return end>=hi

def changes_weight(f):
    try:
        bounds=next(a for a in f['fvar'].axes if a.axisTag=='wght')
        cp=next(c for c in (97,65,101) if c in f.getBestCmap())
        recordings=[]
        for weight in (bounds.minValue,bounds.maxValue):
            gs=f.getGlyphSet(location={'wght':weight})
            pen=DecomposingRecordingPen(gs);gs[f.getBestCmap()[cp]].draw(pen)
            recordings.append(pen.value)
        return recordings[0]!=recordings[1]
    except Exception: return False

def asset_checks(fonts, chars, rendered, faces, primary):
    usable=[]; variable=[]
    for k,(lo,hi) in REQUIRED.items():
        original=TTFont(ROOT/f'assets/upstream/{k}.ttf')
        fs=fonts[k]; needed={ord(c) for c in chars[k] if not c.isspace()}
        covered=set()
        # SKILL Pillar 6: "Subset and preload fonts -- only needed glyphs";
        # typography §5 emits real WOFF2. A declaration alone is not subsetting.
        genuine=bool(fs)
        for _,data,f in fs:
            cm=f.getBestCmap() or {}; covered.update(cm)
            genuine &= data[:4]==b'wOF2' and f['maxp'].numGlyphs<original['maxp'].numGlyphs and set(cm)<set(original.getBestCmap()) and sane_outlines(f,original,needed & set(cm))
        usable.append(bool(genuine and needed<=covered and rendered[k]))
        # typography §4: "Single file, multiple weights/widths" and the
        # variable @font-face example's interval. Accept any interval covering use,
        # cropped or full upstream ranges; no example value is imposed.
        ranges=[]
        for _,_,f in fs:
            if 'fvar' in f and changes_weight(f):
                ranges += [(a.minValue,a.maxValue) for a in f['fvar'].axes if a.axisTag=='wght']
        declarations=[f for f in faces if f['family']==primary[k]]
        declared=[]
        for f in declarations:
            nums=[float(n) for n in re.findall(r'\d+(?:\.\d+)?',f['weight'])]
            if len(nums)==2: declared.append(nums)
        variable.append(bool(spans(ranges,lo,hi) and spans(declared,lo,hi)))
    return usable+variable

async def frames(page):
    await page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')

async def platform_fonts(page):
    session=await page.context.new_cdp_session(page)
    await session.send('DOM.enable'); await session.send('CSS.enable')
    root=(await session.send('DOM.getDocument'))['root']['nodeId']
    used={k:True for k in REQUIRED}; approved={k:False for k in REQUIRED}
    for k,selector in [('Syne','.wordmark,h1,h2'),('DMSans','.eyebrow,nav a,.price,.category,.author,.description,.about p')]:
        ids=(await session.send('DOM.querySelectorAll',{'nodeId':root,'selector':selector}))['nodeIds']
        used[k]=bool(ids)
        for node in ids:
            fs=(await session.send('CSS.getPlatformFontsForNode',{'nodeId':node}))['fonts']
            active=[f for f in fs if f['glyphCount']>0]
            # No system-glyph substitution on warm visits. Missing French cmap
            # entries otherwise silently fall back and can look superficially fine.
            used[k] &= bool(active) and all(f['isCustomFont'] for f in active)
            approved[k] |= any(f['isCustomFont'] and k.lower() in f['familyName'].lower().replace(' ','').replace('-','') for f in active)
    await session.detach()
    return used,approved

async def styles(page):
    return await page.evaluate('''({sels,props})=>Object.fromEntries(sels.map(s=>[s,[...document.querySelectorAll(s)].map(e=>{let c=getComputedStyle(e);let v=Object.fromEntries(props.map(p=>[p,c[p]])); let w=c.fontVariationSettings.match(/[\"']wght[\"']\\s+([\\d.]+)/); if(w)v.fontWeight=w[1];return v})]))''',{'sels':APPROVED['selectors'],'props':APPROVED['props']})

def preserved(obs, styling, width):
    # User: "approved the typefaces, wording and layout ... keep those intact".
    # Compare approved type sizes, colors, weights and tracking; permit line-height,
    # fallback metrics, reservation and markup changes needed for font geometry.
    if obs['copy']!=APPROVED['copy'] or sorted(obs['links'],key=str)!=sorted(APPROVED['links'],key=str):return False
    if [i['alt'] for i in obs['images']]!=APPROVED['alts'] or not all(i['ok'] for i in obs['images']):return False
    if not obs['visible'] or not all(obs['semantics'].values()):return False
    expected=APPROVED['styles'][str(width)]
    if styling!=expected:return False
    cards=obs['grid']
    cols=3 if width>1000 else 2 if width>600 else 1
    # Preserve grid composition and actual reserved image geometry. These values
    # are from the user's original responsive grid, not new design thresholds.
    xs={round(c[0],1) for c in cards}
    if len(xs)!=cols:return False
    for i in obs['images']:
        w,h=i['box']
        if w<=0 or abs(w/h-600/760)>.002:return False
    return True

async def main():
    protected=all((ROOT/p).is_file() and hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==sha for p,sha in APPROVED['protected'].items())
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    origin=f'http://127.0.0.1:{server.server_port}'
    records={}; warm_used={k:True for k in REQUIRED}; preservation=protected
    stable={k:True for k in ('title','cards','navigation')}; display_ok={k:True for k in REQUIRED}; preload_ok=True
    last=None
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=['--no-sandbox'])
        for width in [1280,960,390]:
            context=await browser.new_context(viewport={'width':width,'height':1000},reduced_motion='reduce')
            page=await context.new_page(); pending=[]; held=True
            async def route(r):
                nonlocal held
                if not r.request.url.startswith(origin):await r.abort();return
                if r.request.resource_type=='font':
                    if held: pending.append(r);return
                    response=await r.fetch(); records[r.request.url]=await response.body(); await r.fulfill(response=response);return
                await r.continue_()
            await page.route('**/*',route)
            await page.goto(origin,wait_until='domcontentloaded',timeout=30000)
            await frames(page)
            # A deterministic renderer clock lets optional fonts' short display
            # period expire while responses remain held. This is a controlled
            # loading phase, not a wall-clock speed test or a new latency budget.
            cdp=await context.new_cdp_session(page)
            expired=asyncio.Event(); cdp.on('Emulation.virtualTimeBudgetExpired',lambda _:expired.set())
            await cdp.send('Emulation.setVirtualTimePolicy',{'policy':'advance','budget':1000})
            await asyncio.wait_for(expired.wait(),10)
            await cdp.send('Emulation.setVirtualTimePolicy',{'policy':'pause'})
            cold=await page.evaluate(OBS)
            # Screenshot pixels also expose text hidden behind ancestors or font
            # loading classes. The declaration check separately catches FOIT even
            # if Chromium has already exhausted a blocking face's timeout.
            normal=(await cdp.send('Page.captureScreenshot',{'format':'png'}))['data']
            transparent_style=await page.add_style_tag(content='body * { color: transparent !important; -webkit-text-fill-color: transparent !important; text-shadow: none !important; }')
            blank=(await cdp.send('Page.captureScreenshot',{'format':'png'}))['data']
            await transparent_style.evaluate("e=>e.remove()")
            painted=normal!=blank
            held=False
            for r in pending:
                response=await r.fetch();records[r.request.url]=await response.body();await r.fulfill(response=response)
            await cdp.send('Emulation.setVirtualTimePolicy',{'policy':'advance'})
            # Remove the virtual clock override by returning to real renderer time.
            await cdp.detach()
            await page.evaluate('document.fonts.ready')
            await frames(page)
            after=await page.evaluate(OBS)
            for k in stable:
                a=cold['boxes'][k]; b=after['boxes'][k]
                # SKILL Pillar 6: "CLS near zero". One CSS pixel is only a
                # subpixel-rasterization allowance, not a newly invented CLS target.
                delta=max((abs(x-y) for aa,bb in zip(a,b) for x,y in zip(aa,bb)),default=999)
                stable[k] &= bool(a) and len(a)==len(b) and delta<=1
                DIAG.setdefault('deltas',{}).setdefault(str(width),{})[k]=delta
            # A separate warmed visit checks optional and swap on equal terms.
            # Load all faces into this context's HTTP cache before navigating.
            await page.unroute('**/*',route)
            await page.goto(origin,wait_until='load',timeout=30000)
            await page.evaluate('Promise.all([...document.fonts].map(f=>f.load().catch(()=>null)))')
            await page.reload(wait_until='load'); await page.evaluate('document.fonts.ready'); await frames(page)
            await page.locator('img').evaluate_all("es=>Promise.all(es.map(e=>{e.loading='eager';return e.decode().catch(()=>{})}))")
            warm=await page.evaluate(OBS); last=warm
            styling=await styles(page)
            used,approved=await platform_fonts(page)
            preservation &= preserved(warm,styling,width) and all(approved.values())
            for k in REQUIRED:
                warm_used[k] &= used[k]
                active=[f for f in warm['faces'] if f['family']==warm['primary'][k]]
                # Pillar 6: "font-display: swap or optional"; typography §5:
                # "Show fallback immediately, swap when loaded" / optional.
                display_ok[k] &= bool(active) and all(f['display'] in ('swap','optional') for f in active) and cold['visible'] and painted
            fs=decode(records)
            for k in REQUIRED:
                urls={url for url,_,_ in fs[k]}
                # typography §5 critical display/body example:
                # <link rel="preload" ... as="font" type="font/woff2" crossorigin>
                preload_ok &= any(p['href'] in urls and p['as']=='font' and p['type'].lower()=='font/woff2' and p['cors'] for p in cold['preloads'])
            DIAG.setdefault('visits',{})[str(width)]={'preserved':preserved(warm,styling,width),'rendered':used,'approved':approved,'visible':cold['visible'],'painted':painted,'faces':warm['faces']}
            await context.close()
        await browser.close()
    server.shutdown()
    checks=asset_checks(decode(records),last['groups'],warm_used,last['faces'],last['primary']) if last else [False]*4
    DIAG.update(preservation=preservation,asset_checks=checks,display_checks=display_ok,preloads=preload_ok,stable=stable)
    score=lambda xs:sum(map(bool,xs))/len(xs) if preservation else 0
    return {'font_assets':score(checks),'visible_loading':score(list(display_ok.values())+[preload_ok]),'stable_geometry':score(list(stable.values()))}

if __name__=='__main__':
    reward=dict.fromkeys(['font_assets','visible_loading','stable_geometry'],0)
    try: reward=asyncio.run(main())
    except Exception: DIAG['error']=traceback.format_exc()
    (LOG/'diagnostics.json').write_text(json.dumps(DIAG,indent=2,default=str))
    (LOG/'reward.json').write_text(json.dumps(reward)+'\n')
    print(json.dumps(reward))

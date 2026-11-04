import functools
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import re
import threading
import traceback

from fontTools.ttLib import TTFont
import uharfbuzz as hb
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('DASHBOARD_ROOT', '/home/developer/ledger-demo'))
LOG = Path(os.environ.get('VERIFIER_LOG_DIR', '/logs/verifier'))
LOG.mkdir(parents=True, exist_ok=True)
METRICS = dict(financial_figures=0, prose_figures=0, font_features=0)
DETAIL = {}
OBSERVE = (HERE / 'browser_probes.js').read_text()
# User explicitly asks to leave this recording untouched. Hash protects only that fixture.
FIXTURE_HASH = '29784440c3e48e54e117806213f41b1e3feae0672ca67fe3025eb7ea2ba87e20'
COMMENTARY = 'At 9:15 on 3 November 2026, the operations team replayed 18 batches from the sandbox. Only 7 needed a second pass; the remaining 11 cleared on the first attempt. Differences of $19.85 and €41.20 are synthetic reconciliation examples.'
NOTE = 'The office logged 23 entries on 29 October 2026. Its final note: “Confirm the settlement window before the next run.” No customer accounts are connected.'

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_): pass

# This is a numeric precision allowance (two Chromium layout quanta), not a design threshold.
EPS = 1 / 32

def equal_digits(observation):
    widths = [d['width'] for d in observation['digits']]
    return observation['visible'] and len(widths) > 0 and min(widths) > 0 and max(widths)-min(widths) <= EPS

def proportional(observation):
    widths = [d['width'] for d in observation['digits']]
    return observation['visible'] and len(widths)>1 and min(widths)>0 and max(widths)-min(widths)>EPS

def feature_map(style):
    features = {}
    for token, tag in [('oldstyle-nums','onum'),('lining-nums','lnum'),('tabular-nums','tnum'),('proportional-nums','pnum')]:
        if token in style['font-variant-numeric']: features[tag] = 1
    ligatures=style['font-variant-ligatures']
    if ligatures=='none' or 'no-common-ligatures' in ligatures: features.update(liga=0, clig=0)
    if style['font-kerning']=='none': features['kern']=0
    # CSS low-level settings take precedence over font-variant-*.
    for tag, value in re.findall(r'["\']([A-Za-z0-9]{4})["\']\s*(on|off|\d+)?', style['font-feature-settings']):
        features[tag] = 0 if value=='off' else 1 if value in ('','on') else int(value)
    return features

def force(style, kind):
    style=dict(style)
    features=feature_map(style)
    if kind=='lining': features.update(lnum=1,onum=0)
    elif kind=='proportional': features.update(pnum=1,tnum=0)
    else:
        features.update(liga=1,clig=1,kern=1)
        style['font-variant-ligatures']='normal'; style['font-kerning']='normal'
    style['font-feature-settings']=', '.join(f'"{k}" {v}' for k,v in features.items())
    return style

# Anatomy / Figure Styles: “Lining figures … Uniform height, align with capitals”.
# Observe rasterized glyphs against the same face forced to its lining forms.
# No hardcoded pixel height or reference screenshot; style, weight, size and axes remain the agent's.
def same_render(page, style, kind):
    expected=force(style,kind)
    text='office affine flow AV To Ty' if kind=='shaping' else '0123456789'
    page.evaluate('''({style,text}) => {
      const stage=document.createElement('div'); stage.id='typography-measurement';
      Object.assign(stage.style,{position:'fixed',left:'0px',top:'0px',width:'700px',height:'110px',background:'white',zIndex:2147483647});
      const span=document.createElement('span');
      for(const [p,v] of Object.entries(style)) span.style.setProperty(p,v);
      Object.assign(span.style,{display:'inline-block',position:'absolute',left:'8px',top:'8px',lineHeight:'2',color:'black',whiteSpace:'pre'});
      span.textContent=text; stage.append(span);document.body.append(stage);
    }''', dict(style=style,text=text))
    stage=page.locator('#typography-measurement')
    try:
        first=stage.screenshot(animations='disabled')
        stage.locator('span').evaluate('(el,style)=>{for(const [p,v] of Object.entries(style))el.style.setProperty(p,v)}',expected)
        second=stage.screenshot(animations='disabled')
        a=Image.open(io.BytesIO(first)).convert('RGB'); b=Image.open(io.BytesIO(second)).convert('RGB')
        return ImageChops.difference(a,b).getbbox() is None
    finally: stage.evaluate('(el)=>el.remove()')

def money(cents, currency='USD'):
    symbol={'USD':'$','EUR':'€','GBP':'£'}[currency]
    return ('−' if cents<0 else '')+symbol+f'{abs(cents)/100:,.2f}'

def loaded_fonts(responses):
    result={}
    for response in responses:
        try:
            font=TTFont(io.BytesIO(response.body()))
            ps=font['name'].getDebugName(6)
            font.flavor=None; out=io.BytesIO();font.save(out)
            result[ps]=(font,out.getvalue())
        except Exception: pass
    return result

# Evaluating Typefaces / UI Text Candidates: “Numbers align well (tabular figures available)”.
# Check the real webfont selected by Chromium and shape its actual selected glyphs.
# Font declarations alone, or an unavailable tnum feature, cannot satisfy this assertion.
def real_feature_use(cdp, doc, locator, style, fonts, serial):
    marker=f'font-{serial}'
    locator.evaluate('(el,key)=>el.setAttribute("data-font-observation",key)',marker)
    node=cdp.send('DOM.querySelector',dict(nodeId=doc,selector=f'[data-font-observation="{marker}"]'))['nodeId']
    platform=cdp.send('CSS.getPlatformFontsForNode',dict(nodeId=node))['fonts']
    if not platform: return False
    for used in platform:
        ps=used['postScriptName']
        if not used['isCustomFont'] or 'SourceSerif4' not in ps or ps not in fonts: return False
        tt,data=fonts[ps]
        if not set(map(ord,'0123456789$€£−.,')).issubset(tt.getBestCmap()): return False
        face=hb.Face(data); font=hb.Font(face)
        axes={'wght':float(style['font-weight'])}
        axes.update({tag:float(v) for tag,v in re.findall(r'["\'](\w{4})["\']\s+(-?[\d.]+)',style['font-variation-settings'])})
        if style['font-optical-sizing']=='auto': axes.setdefault('opsz',float(style['font-size'].removesuffix('px')))
        font.set_variations(axes)
        def shape(features):
            buf=hb.Buffer();buf.add_str('0123456789');buf.guess_segment_properties();hb.shape(font,buf,features)
            return [i.codepoint for i in buf.glyph_infos], [p.x_advance for p in buf.glyph_positions]
        selected=feature_map(style)
        desired_features={**selected, 'lnum':1, 'tnum':1, 'onum':0, 'pnum':0}
        # Preserve independent choices such as a slashed zero; only the two numeric axes are prescribed.
        actual=shape(selected); desired=shape(desired_features)
        # Availability and activation are checked together; no score for an unused feature table.
        if actual!=desired or len(set(desired[1]))!=1: return False
        if shape(dict(onum=1,pnum=1))[0]==desired[0]: return False
        if shape(dict(lnum=1,pnum=1))[1]==desired[1]: return False
    return True

def run():
    assert hashlib.sha256((ROOT/'replay.json').read_bytes()).hexdigest()==FIXTURE_HASH, 'Recording fixture changed'
    recording=json.loads((ROOT/'replay.json').read_text())
    # A second synthetic recording is served through the existing offline contract.
    # All ten digits, changing signs, decimals and currencies occur; no answer values are shipped in the app.
    heldout=json.loads(json.dumps(recording))
    heldout['frames']=[dict(balances=[1023456,-9876543,7310928,-24680],changes=[-45678,93021,-18765,64029],total=7039182,history=[1092384,7864501,9342670,7039182]),dict(balances=[9876543,1023456,-2891037,86420],changes=[34567,-21098,56789,-10234],total=6182739,history=[7864501,9342670,7039182,6182739])]
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    widths={'table':[], 'live':[]}; lining={'table':[], 'live':[]}; features={'table':[],'live':[]}
    prose=[]; dates=[]; shaping=[]
    preservation=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=['--no-sandbox'])
            page=browser.new_page(viewport=dict(width=1280,height=1000))
            page.set_default_timeout(15000);page.set_default_navigation_timeout(30000)
            responses=[]
            page.on('response',lambda r:responses.append(r) if r.request.resource_type=='font' else None)
            serial=0
            for replay in [recording,heldout]:
                if replay is heldout:
                    page.route('**/replay.json',lambda route:route.fulfill(json=heldout))
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.get_by_text(money(replay['frames'][0]['total']),exact=True).first.wait_for()
                page.evaluate('document.fonts.ready')
                cdp=page.context.new_cdp_session(page);cdp.send('DOM.enable');cdp.send('CSS.enable')
                doc=cdp.send('DOM.getDocument')['root']['nodeId']
                fonts=loaded_fonts(responses)
                for index,frame in enumerate(replay['frames']):
                    if index:
                        page.get_by_role('button',name='Next update',exact=True).click()
                        page.wait_for_function('(s)=>document.body.innerText.includes(s)',arg=money(frame['total']))
                    targets=[]
                    for i,account in enumerate(replay['accounts']):
                        row=page.get_by_role('row').filter(has=page.get_by_role('rowheader',name=account['name'],exact=True))
                        for col,key in enumerate(['balances','changes']):
                            loc=row.get_by_role('cell').nth(col)
                            preservation.append(loc.inner_text()==money(frame[key][i],account['currency']) and loc.is_visible())
                            targets.append(('table',loc))
                    summary=page.get_by_role('region',name='Reporting balance').get_by_text(money(frame['total']),exact=True)
                    preservation.append(summary.count()==1 and summary.is_visible());targets.append(('live',summary))
                    region=page.get_by_role('region',name='Recent snapshots')
                    for amount in frame['history']:
                        loc=region.get_by_text(money(amount),exact=True)
                        preservation.append(loc.count()==1 and loc.is_visible());targets.append(('live',loc))
                    # Actual live glyph widths on every frame, not fixed cell/element widths.
                    for group,loc in targets:
                        observation=loc.evaluate(OBSERVE);widths[group].append(equal_digits(observation))
                        # Raster + font checks use both the original first frame and held-out frames.
                        if index==0 or replay is heldout:
                            # A valid app may scope figures to nested spans rather than their cells.
                            for digit_style in observation['numericStyles']:
                                lining[group].append(same_render(page,digit_style,'lining'))
                                features[group].append(real_feature_use(cdp,doc,loc,digit_style,fonts,serial));serial+=1
                page.get_by_role('button',name='Reset',exact=True).click()
                page.wait_for_function('(s)=>document.body.innerText.includes(s)',arg=money(replay['frames'][0]['total']))
                preservation.append(page.get_by_text(money(replay['frames'][0]['total']),exact=True).count()>=1)
                if replay is recording:
                    page.get_by_role('button',name='Replay',exact=True).click()
                    page.wait_for_function('(s)=>document.body.innerText.includes(s)',arg=money(replay['frames'][1]['total']))
                    page.get_by_role('button',name='Pause',exact=True).click()
                    preservation.append(page.get_by_role('button',name='Replay',exact=True).is_visible())
                cdp.detach()
            # Proportional figures are valid with either oldstyle or lining height in prose.
            # Anatomy / Figure Styles: “Proportional figures | Variable-width digits | Running text”.
            for text in [COMMENTARY,NOTE]:
                loc=page.get_by_text(text,exact=True)
                preservation.append(loc.count()==1 and loc.is_visible())
                obs=loc.evaluate(OBSERVE);prose.append(proportional(obs))
                # Evaluating Typefaces: “Ligatures (fi, fl, ff, ffi)” and “Kerning | Even spacing”.
                shaping.append(same_render(page,obs['textStyle'],'shaping'))
            for text in ['3 November 2026','29 October 2026']:
                obs=page.get_by_text(text,exact=True).evaluate(OBSERVE)
                # At small hinted sizes a short date can round different proportional advances alike.
                # Test its actual style's glyph selection across the complete digit repertoire instead.
                dates.append(obs['visible'] and bool(obs['numericStyles']) and all(same_render(page,s,'proportional') for s in obs['numericStyles']))
            # Existing responsive geometry: local table scrolling is allowed on narrow screens.
            page.set_viewport_size(dict(width=390,height=844))
            page.evaluate('document.fonts.ready')
            preservation.append(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            preservation.append(page.get_by_role('button',name='Next update',exact=True).is_visible())
            browser.close()
    finally: server.shutdown()
    DETAIL.update(widths=widths,lining=lining,feature_use=features,prose=prose,dates=dates,shaping=shaping,preservation=preservation)
    # The preservation gate checks only requested copy/data/layout/flow, not unrelated file identity.
    assert all(preservation), 'Copy, financial data, or replay/layout behavior changed'
    mean=lambda xs:sum(xs)/len(xs) if xs else 0
    # Anatomy: “Tabular figures | Equal-width digits | Tables, spreadsheets, aligned numbers”.
    # CSS Implementation / OpenType: table activates lnum+tnum (or high-level equivalent).
    METRICS['financial_figures']=mean([all(widths['table']),all(widths['live']),all(lining['table']),all(lining['live'])])
    METRICS['prose_figures']=mean([all(prose),all(dates),all(shaping)])
    METRICS['font_features']=mean([all(features['table']),all(features['live'])])

try:
    run()
except Exception:
    DETAIL['error']=traceback.format_exc()
finally:
    (LOG/'diagnostics.json').write_text(json.dumps(DETAIL,indent=2))
    (LOG/'reward.json').write_text(json.dumps(METRICS)+'\n')

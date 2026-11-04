"""Inspect the built guide, its font binaries, and Chromium's actual text runs."""
import base64
import functools
import hashlib
import http.server
import io
import json
import re
import subprocess
import sys
import threading
import traceback
import urllib.parse
import urllib.request
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from fontTools.ttLib import TTFont
from playwright.sync_api import sync_playwright

LANGS = ('en', 'pl', 'el')
HERE = Path(__file__).resolve().parent
ZERO = dict(repertoire=0, delivery=0, real_faces=0)

# SKILL: "complete character set, multiple weights (minimum: regular, bold, italic)"
# Character Set Completeness: "Em dash (—), en dash (–), minus (−)" and
# "Euro (€), pound (£), other needed currency". Test actual copy, not a canned range.
# SKILL ethical boundary: "Don't optimize users out" by dropping audience characters
# "or removing italic/bold weights needed for emphasis".

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def norm(s):
    return ' '.join(unescape(s).split())


def plain(s):
    return norm(re.sub('<[^>]*>', '', s))


class Emphasis(HTMLParser):
    def __init__(self):
        super().__init__(); self.stack = []; self.hits = []
    def handle_starttag(self, tag, attrs):
        self.stack.append([tag, ''])
    def handle_data(self, data):
        for x in self.stack:
            x[1] += data
    def handle_endtag(self, tag):
        if self.stack:
            name, text = self.stack.pop()
            if name in ('strong', 'em'):
                self.hits.append((name, norm(text)))


# Inspect CSS through the browser, including imports, media queries and inline rules.
CSS_FACES = r'''() => {
 const out=[];
 function walk(rules,base) {
   for(const r of rules) {
     if(r.type===CSSRule.FONT_FACE_RULE) {
       const s=r.style;
       out.push({family:s.getPropertyValue('font-family').replace(/^["']|["']$/g,''),
         weight:s.getPropertyValue('font-weight')||'400', style:s.getPropertyValue('font-style')||'normal',
         range:s.getPropertyValue('unicode-range')||'U+0-10FFFF',
         display:s.getPropertyValue('font-display')||'auto',src:s.getPropertyValue('src'),base});
     } else if(r.type===CSSRule.IMPORT_RULE) walk(r.styleSheet.cssRules,r.styleSheet.href||base);
     else if(r.cssRules && (!r.media || matchMedia(r.conditionText).matches)) walk(r.cssRules,base);
   }
 }
 for(const s of document.styleSheets) walk(s.cssRules,s.href||location.href);
 return out;
}'''

# Wrap individual rendered text nodes. No specimen strings are injected: these are
# the reader's own runs, including punctuation and all strong/em passages.
RUNS = r'''() => {
 const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 const nodes=[]; while(walker.nextNode()) {
   const n=walker.currentNode;
   if(n.textContent.trim() && !n.parentElement.closest('script,style,noscript')) nodes.push(n);
 }
 return nodes.map((n,i)=> {
   const span=document.createElement('span'); span.id='font-observation-'+i;
   n.replaceWith(span); span.append(n);
   const c=getComputedStyle(span), r=span.getBoundingClientRect();
   return {id:span.id,text:span.textContent,family:c.fontFamily,weight:parseFloat(c.fontWeight),
           style:c.fontStyle,visible:!!(r.width&&r.height)&&c.visibility!=='hidden'&&parseFloat(c.opacity)>0};
 });
}'''


def family_key(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def source_family(s):
    return 'sourcesans3' in family_key(s)


def interval(s):
    if s == 'normal': return (400, 400)
    if s == 'bold': return (700, 700)
    nums = re.findall(r'\d+(?:\.\d+)?', s)
    return (float(nums[0]), float(nums[-1])) if nums else (400, 400)


def in_range(cp, ranges):
    for item in ranges.upper().split(','):
        item = item.strip().removeprefix('U+')
        if '?' in item:
            lo, hi = item.replace('?', '0'), item.replace('?', 'F')
        else:
            parts = item.split('-'); lo, hi = parts[0], parts[-1]
        if int(lo, 16) <= cp <= int(hi, 16): return True
    return False


def rank_weight(weight, limits):
    lo, hi = limits
    if lo <= weight <= hi: return (0, 0)
    # CSS Fonts weight matching, including its special 400..500 ordering.
    if 400 <= weight <= 500:
        if weight < lo <= 500: return (1, lo-weight)
        if hi < weight: return (2, weight-hi)
        return (3, lo-weight)
    if weight < 400:
        return (1, weight-hi) if hi < weight else (2, lo-weight)
    return (1, lo-weight) if lo > weight else (2, weight-hi)


def candidates(run, faces):
    # A family alias is valid; its binaries must still be the house typeface.
    for family in run['family'].split(','):
        group = [f for f in faces if family_key(f['family']) == family_key(family)]
        if not group: continue
        exact = [f for f in group if f['style'].split()[0] == run['style'].split()[0]]
        group = exact or group
        best = min(rank_weight(run['weight'], interval(f['weight'])) for f in group)
        return [f for f in group if rank_weight(run['weight'], interval(f['weight'])) == best]
    return []


def binary(data):
    f = TTFont(io.BytesIO(data))
    names = [n.toUnicode() for n in f['name'].names if n.nameID in (1, 4, 16)]
    axes = {a.axisTag:(a.minValue,a.maxValue) for a in f['fvar'].axes} if 'fvar' in f else {}
    return dict(cmap=set(f.getBestCmap()), house=any(source_family(n) for n in names),
                axes=axes, weight=f['OS/2'].usWeightClass,
                italic=bool(f['head'].macStyle & 2 or f['OS/2'].fsSelection & 1 or f['post'].italicAngle))


def true_style(info, run):
    italic = run['style'].startswith(('italic','oblique'))
    axes = info['axes']
    variable_italic = ('ital' in axes and axes['ital'][1] >= 1) or ('slnt' in axes and axes['slnt'][0] < 0)
    if italic != info['italic'] and not variable_italic: return False
    # An actual bold weight, including semibold, may be used for semantic strong.
    if 'wght' in axes:
        return axes['wght'][0] <= run['weight'] <= axes['wght'][1]
    return info['weight'] >= 600 if run['weight'] >= 600 else 300 <= info['weight'] < 600


def grade(root, log):
    expected = {lang:json.loads((HERE/'fixtures'/f'{lang}.json').read_text()) for lang in LANGS}
    for lang in LANGS:
        if json.loads((root/'locales'/f'{lang}.json').read_text()) != expected[lang]:
            raise ValueError('Approved translation changed: '+lang)
    # The instruction explicitly protects licensing notices, not their pathname.
    license_hash = 'ed86f375d70bd39238d13b2ba5bd3bed20b3fe4847fa1356a63f380d2b26a8a5'
    if not any(hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest() == license_hash
               for p in root.rglob('*') if p.is_file() and p.suffix.lower() in ('.txt','.md') and p.stat().st_size < 50000):
        raise ValueError('Original license notice missing')
    subprocess.run([sys.executable, 'tools/build.py'],cwd=root,check=True,timeout=90,
                   stdout=sys.stdout,stderr=sys.stderr)
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(root/'public')))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    assets = {}; infos = {}; report = {}; coverage = []; real = []; fallback = []; formats = []
    preserved = True
    def fetch(url):
        if url not in assets:
            if url.startswith('data:'):
                header, body = url.split(',',1)
                assets[url] = base64.b64decode(body) if ';base64' in header else urllib.parse.unquote_to_bytes(body)
            else:
                if not url.startswith(base+'/'): raise ValueError('Font requires external service')
                assets[url] = urllib.request.urlopen(url,timeout=15).read()
        return assets[url]
    def info(url):
        if url not in infos: infos[url] = binary(fetch(url))
        return infos[url]
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=['--no-sandbox'])
            for lang in LANGS:
                page = browser.new_page(viewport={'width':1280,'height':900})
                responses = []
                page.on('response',lambda r: responses.append(r) if r.request.resource_type=='font' else None)
                errors = []
                try:
                    page.goto(base+'/'+lang+'/',wait_until='networkidle',timeout=30000)
                    page.evaluate('document.fonts.ready')
                    d = expected[lang]
                    needed = [d['title'],d['intro'],d['back']]
                    needed += [v['name'] for v in expected.values()]
                    emph = []
                    for stop in d['stops']:
                        needed += [stop['title'],stop['caption']]+[plain(x) for x in stop['paragraphs']]
                        for para in stop['paragraphs']:
                            parser = Emphasis(); parser.feed(para); emph.extend(parser.hits)
                    body = norm(page.locator('body').inner_text())
                    if not all(norm(s) in body for s in needed):
                        preserved=False; errors.append('Approved visible text missing')
                    semantics = page.evaluate('''items => items.every(([kind,text]) =>
                      [...document.querySelectorAll('body *')].some(e => {
                        const c=getComputedStyle(e),r=e.getBoundingClientRect();
                        return e.textContent.trim().replace(/\\s+/g,' ')===text && r.width>0 && r.height>0 &&
                        (kind==='strong'?parseFloat(c.fontWeight)>=600:c.fontStyle!=='normal');
                      }))''',emph)
                    preserved &= semantics
                    # Sound reading layout is a preservation guard. SKILL Quick Diagnostic:
                    # "body text 16px or larger", "line height 1.4+", "work at 200% zoom".
                    for width, zoom in ((1280,1),(320,1),(640,2)):
                        page.set_viewport_size({'width':width,'height':900})
                        page.evaluate('(z)=>document.body.style.zoom=z',zoom)
                        sound=page.evaluate('''() => {
                          const e=document.querySelector('.stop p')||document.querySelector('main p');
                          const c=getComputedStyle(e);
                          return parseFloat(c.fontSize)>=16 && parseFloat(c.lineHeight)/parseFloat(c.fontSize)>=1.399 &&
                            document.documentElement.scrollWidth<=window.innerWidth+2;
                        }''')
                        preserved &= sound
                    page.evaluate('document.body.style.zoom=1'); page.set_viewport_size({'width':1280,'height':900})
                    faces = page.evaluate(CSS_FACES)
                    for f in faces:
                        f['urls'] = [urllib.parse.urljoin(f['base'],x[1]) for x in
                                     re.findall(r'url\(\s*([\"\']?)(.*?)\1\s*\)',f['src'])]
                    runs = page.evaluate(RUNS)
                    cdp = page.context.new_cdp_session(page); cdp.send('DOM.enable'); cdp.send('CSS.enable')
                    doc = cdp.send('DOM.getDocument')['root']['nodeId']
                    cov = bool(runs); physical = bool(runs); ready_fallback = bool(runs)
                    for run in runs:
                        cps={ord(c) for c in run['text'] if not c.isspace()}
                        choices = [f for f in candidates(run,faces) if any(in_range(cp,f['range']) for cp in cps)]
                        resolved=[]
                        for f in choices:
                            for url in f['urls']:
                                try:
                                    f_info=info(url)
                                    if f_info['house']: resolved.append((f,f_info))
                                    break # Browser's first usable src, not every optional legacy format.
                                except Exception as e: errors.append(str(e))
                        covered=all(any(cp in fi['cmap'] and in_range(cp,ff['range']) for ff,fi in resolved) for cp in cps)
                        cov &= covered
                        physical &= run['visible'] and all(any(cp in fi['cmap'] and in_range(cp,ff['range']) and true_style(fi,run)
                                            for ff,fi in resolved) for cp in cps)
                        node=cdp.send('DOM.querySelector',{'nodeId':doc,'selector':'#'+run['id']})['nodeId']
                        fonts=cdp.send('CSS.getPlatformFontsForNode',{'nodeId':node})['fonts']
                        physical &= bool(fonts) and all(f['isCustomFont'] and source_family(f['familyName']) for f in fonts if f['glyphCount'])
                        # CSS reference offers swap/fallback/optional loading strategies.
                        # Fallback stack must remain readable when downloadable fonts fail.
                        stack=[x.strip(' \"\'').lower() for x in run['family'].split(',')]
                        generic=any(x in ('sans-serif','serif','system-ui','arial','helvetica','segoe ui','roboto') for x in stack)
                        ready_fallback &= generic and bool(choices) and all(f['display'] in ('swap','fallback','optional') for f in choices)
                    # Collect only fonts the reader actually downloads, including preloads.
                    page.wait_for_load_state('networkidle')
                    for response in responses:
                        if response.ok: assets[response.url]=response.body()
                    used=[r for r in responses if r.ok]
                    formats.append(bool(used) and all(r.body()[:4]==b'wOF2' for r in used))
                    # Also render with fonts disabled; statements alone are insufficient.
                    blocked = browser.new_page()
                    blocked.route('**/*',lambda route: route.abort() if route.request.resource_type=='font' else route.continue_())
                    blocked.goto(base+'/'+lang+'/',wait_until='networkidle')
                    ready_fallback &= all(norm(s) in norm(blocked.locator('body').inner_text()) for s in needed)
                    blocked.close()
                    coverage.append(float(cov)); real.append(float(physical)); fallback.append(bool(ready_fallback))
                    report[lang]={'repertoire':cov,'real_faces':physical,'fallback':ready_fallback,'runs':len(runs),'errors':errors[:12]}
                except Exception:
                    coverage.append(0); real.append(0); fallback.append(False); formats.append(False)
                    report[lang]={'exception':traceback.format_exc()}
                    preserved=False
                finally:
                    page.close()
            browser.close()
    finally:
        server.shutdown(); server.server_close()
    # SKILL: "under 200KB total font payload". Use the permissive 1024-byte KB.
    # Count the union across all editions, not only the normal face or English page.
    total=sum(len(b) for b in assets.values())
    budget=0 < total < 200*1024
    report['delivery']={'bytes':total,'under_budget':budget,'woff2':all(formats)}
    report['preserved']=bool(preserved)
    (log/'inspection.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    if not preserved: return ZERO
    return dict(repertoire=sum(coverage)/3,delivery=(float(budget)+float(all(formats) and all(fallback)))/2,
                real_faces=sum(real)/3)


if __name__ == '__main__':
    root=Path(sys.argv[1]); log=Path(sys.argv[2]); log.mkdir(parents=True,exist_ok=True)
    try:
        reward=grade(root,log)
    except Exception:
        (log/'error.log').write_text(traceback.format_exc()); reward=ZERO
    (log/'reward.json').write_text(json.dumps(reward)+'\n')
    print(json.dumps(reward))

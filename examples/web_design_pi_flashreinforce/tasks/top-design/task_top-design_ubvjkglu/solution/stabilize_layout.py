"""Keep the approved text geometry during the fallback-to-font transition."""
import asyncio
import functools
import math
import threading
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from fontTools.ttLib import TTFont
from playwright.async_api import async_playwright

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

async def measure():
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(Path.cwd())))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    sizes={}
    async with async_playwright() as p:
        browser=await p.chromium.launch(args=['--no-sandbox'])
        page=await browser.new_page()
        for width in [1280,390]:
            await page.set_viewport_size({'width':width,'height':1000})
            await page.goto(f'http://127.0.0.1:{server.server_port}')
            await page.evaluate('document.fonts.ready')
            await page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
            sizes[width]=await page.evaluate('''()=>({
              nav:[...document.querySelectorAll('nav a')].map(e=>e.getBoundingClientRect().width),
              mark:document.querySelector('.wordmark').getBoundingClientRect().width,
              measure:parseFloat(getComputedStyle(document.querySelector('.description')).maxWidth)/parseFloat(getComputedStyle(document.querySelector('.description')).fontSize)
            })''')
        await browser.close()
    server.shutdown()
    return sizes

def normal_height(master):
    f=TTFont(f'assets/upstream/{master}.ttf');t=f['hhea']
    return (t.ascent-t.descent+t.lineGap)/f['head'].unitsPerEm

def slots(sizes):
    # Round outward so neither fallback nor the final font wraps short labels.
    declarations=f".wordmark {{ flex: 0 0 {math.ceil(sizes['mark'])+1}px; }}\n"
    for i,w in enumerate(sizes['nav'],1):
        declarations+=f"nav a:nth-child({i}) {{ width: {math.ceil(w)+1}px; }}\n"
    return declarations

sizes=asyncio.run(measure())
css=Path('catalogue.css').read_text()
for primary,master in [('Rive Display','Syne'),('Rive Text','DMSans')]:
    font=TTFont(f'assets/upstream/{master}.ttf')
    metrics=font['hhea']; units=font['head'].unitsPerEm
    buffer=primary+' Buffer'
    css=css.replace(f"'{primary}', Georgia, serif",f"'{primary}', '{buffer}', Arial, sans-serif")
    css+=f"\n@font-face {{ font-family: '{buffer}'; src: local('Arial'), local('Liberation Sans'); font-weight: 100 1000; font-display: swap; ascent-override: {metrics.ascent/units*100}%; descent-override: {-metrics.descent/units*100}%; line-gap-override: {metrics.lineGap/units*100}%; }}\n"
css+=f'''
/* Match the masters' vertical metrics before either font is available. */
body {{ line-height: {normal_height('DMSans')}; }}
.wordmark, h1, h2 {{ line-height: {normal_height('Syne')}; }}
/* Keep the reading measure independent of the fallback's zero glyph. */
.description {{ max-width: {sizes[1280]['measure']:.7f}em; }}
nav a {{ display: block; flex-shrink: 0; white-space: nowrap; }}
{slots(sizes[1280])}
@media (max-width: 600px) {{
 {slots(sizes[390])}
 nav {{ flex-wrap: nowrap; }}
}}
'''
Path('catalogue.css').write_text(css)

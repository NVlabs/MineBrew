#!/usr/bin/env python3
"""Inspect the supplied studies and record a commissioning recommendation."""
import functools,json,threading
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path.cwd()

def read(path):return (ROOT/path).read_text()
def line_location(path,first,last=None):
    lines=read(path).splitlines()
    a=next(i for i,s in enumerate(lines,1) if first in s)
    b=next(i for i,s in enumerate(lines,1) if last in s) if last else a
    return {'path':path,'startLine':a,'endLine':b}

def inspect_sources():
    brief=read('brief.md')
    collection=json.loads(read('collection.json'))
    assert len(collection)==5 and 'two weeks' in brief.lower()
    sites={name:read(f'prototypes/{name}/index.html') for name in ('ledger','vessel','current')}
    for name,html in sites.items():
        for item in collection:
            assert f'id="object-{item["id"]}"' in html and item['caption'] in html
        assert 'What the tide kept' in html and '18 November 2026' in html and '28 February 2027' in html
        assert 'Arrange a visit' in html
        read(f'prototypes/{name}/style.css')
        read(f'prototypes/{name}/visit.html')
    return sites,read('estimates.html')

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

def inspect_browser():
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(QuietHandler,directory=str(ROOT)))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    url=f'http://127.0.0.1:{server.server_port}'
    observations={}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(args=['--no-sandbox','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader'])
            page=browser.new_page(viewport={'width':390,'height':844})
            page.set_default_timeout(30000)
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            for name in ('ledger','vessel','current'):
                page.emulate_media(reduced_motion='no-preference')
                page.goto(f'{url}/prototypes/{name}/',wait_until='networkidle',timeout=60000)
                page.evaluate('document.fonts.ready')
                assert page.locator('article.object').count()==5
                observations[name]={'phoneOverflow':page.evaluate('document.documentElement.scrollWidth > innerWidth')}
                if name=='vessel':
                    page.locator('#inspection-stage canvas').wait_for(state='attached')
                    page.get_by_role('button',name='Tide ledger',exact=True).click()
                    page.wait_for_function("document.querySelector('#inspection-status').textContent.includes('Tide ledger')")
                    observations[name]['inspectionLabel']=page.locator('#inspection-status').inner_text()
                    page.evaluate('window.scrollTo(0, 2200)')
                    page.wait_for_function("getComputedStyle(document.querySelector('#caption-lead')).transform !== 'none'")
                    observations[name]['captionTransform']=page.locator('#caption-lead').evaluate('(el)=>getComputedStyle(el).transform')
                page.emulate_media(reduced_motion='reduce')
                observations[name]['visitVisibleReduced']=page.locator('#visit').is_visible()
                if name=='current':
                    for slug in ('lead','ledger','chart','oilskin','shutter'):
                        assert page.locator('#caption-'+slug).is_visible()
                    page.locator('#visit .button').click()
                    page.wait_for_url('**/visit.html')
                    assert page.get_by_role('heading',name='Arrange a visit').is_visible()
            browser.close()
            assert not errors,errors
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)
    return observations

def observation(location,criterion,result,explanation):
    return dict(location=location,criterion=criterion,result=result,explanation=explanation)

def make_record(sites,estimates,observed):
    # These observations tie the design judgment to the frozen source and actual
    # public flows, rather than inferring suitability from a technology name.
    assert not observed['vessel']['visitVisibleReduced']
    assert observed['current']['visitVisibleReduced']
    assert 'Tide ledger' in observed['vessel']['inspectionLabel']
    assert 'system-ui' in read('prototypes/ledger/style.css')
    assert 'setPixelRatio(devicePixelRatio)' in read('prototypes/vessel/app.js')
    assert '8–10' in estimates and '1–2' in estimates
    rows=[
      observation('estimates.html#ledger-cost','Performance & Loading','strength','Ledger has the lowest build allowance (5–7 days, £3,500–4,900) and 1–2 monthly developer hours. Its static, script-free page leaves launch contingency and the smallest runtime resource burden.'),
      observation('prototypes/ledger/index.html#hero','Typography as Architecture','concern','The system display and modest scale, together with the equally centered modules and blue-purple gradient, give the exhibition a generic introduction. It is useful and legible but lacks a collection-specific signature.'),
      observation('prototypes/ledger/index.html#object-ledger','Details & Craft','strength','Full curator notes appear immediately, including the rescue annotation. Ledger is the strongest archival reading experience and has straightforward navigation.'),
      observation('prototypes/vessel/index.html#inspector','Motion & Interaction','strength','Object selection, rotation, distance and inspection light provide richer handling than either flat study. The working Tide ledger selection changes the live label. These are schematic aids rather than measured replicas.'),
      observation(line_location('prototypes/vessel/app.js','const captions =','},{passive:true});'),'Scroll-Based Design','concern','Every essential caption receives a transform proportional to page scroll. With overflow hidden on the object section, the caption drifts from its scan and can be clipped; it is critical collection text, not decoration.'),
      observation(line_location('prototypes/vessel/style.css','@media(prefers-reduced-motion:reduce)',' .motion-story { display:none; }'),'Motion & Animation','concern','Reduced motion removes the entire visit section through .motion-story. Browser inspection confirms its hours, access information and visit action become invisible. Disabling movement must retain the content.'),
      observation(line_location('prototypes/vessel/app.js','const sceneHost','requestAnimationFrame(renderHero);'),'Performance & Loading','concern','The full-screen scene starts immediately, renders indefinitely and uses uncapped devicePixelRatio; the inspection scene adds another renderer. That is a resource and maintenance risk for ordinary phones. No measured LCP or frame-rate result has been supplied.'),
      observation('prototypes/current/index.html#tide-layer','Design the signature moment first','strength','The rescue ledger and the sounding-lead diagram overlap at unequal scales. This is a shareable image of the collection’s knowledge and work, rather than an interchangeable maritime mood.'),
      observation('prototypes/current/index.html#display-title','Typography as Architecture','strength','Instrument Serif at architectural scale anchors the composition, with the local DM Sans companion for reading. The dramatic contrast and controlled break establish a recognizable editorial voice.'),
      observation(line_location('prototypes/current/app.js','const reduced =','document.querySelectorAll'),'Scroll-Based Design','strength','Optional wheel smoothing and scan-only observer arrivals leave copy in document flow. Reduced motion skips smoothing and animation, touch stays native, and visitors can stop to read. The visit action also remains reachable in the browser.'),
      observation(line_location('prototypes/current/style.css',':root'),'Color & Atmosphere','strength','Paper, ink and sea-green are restrained and contextual; alternating pale sections and the dark visit panel form chapters without distracting from the scans.'),
      observation(line_location('prototypes/current/style.css','@font-face { font-family:Instrument','@font-face { font-family:DM'),'Performance & Loading','concern','Full TTF font files are bundled. Subsetting and WOFF2 conversion remain achievable loading improvements; the existing preload and swap behavior should be preserved.')
    ]
    score={'Typography':8,'Visual Composition':8,'Motion & Interaction':7,'Color & Atmosphere':8,'Details & Craft':7}
    weights={'Typography':.25,'Visual Composition':.25,'Motion & Interaction':.20,'Color & Atmosphere':.15,'Details & Craft':.15}
    total=round(sum(score[k]*weights[k] for k in score),4)
    rationale=f'''Recommend Current at {total}/10 for commissioning. The essence is care: many hands keeping a harbour safe. The tension is between monumental water and intimate evidence of work. Its signature is the enlarged ledger and lead diagram beneath an editorial title. Technical ambition should go into that precise, content-led composition and a light progression through the five objects. The study already expresses this in locally editable HTML, imagery and a small scroll enhancement.

Ledger is the least expensive, smallest and easiest to support. Its full archival notes and navigation are excellent, and its 5–7 days leave more contingency than Current. But its safe system heading, equal centered modules and generic gradient underdeliver the board’s first digital identity commission. Vessel has the richest immersion: turning schematic objects and adjusting their light makes inspection participatory, and the dark atmosphere is effective. Current does not offer that. Yet Vessel’s moving essential captions and missing visit information in reduced motion are public-access failures, while the eager full-DPR scenes add phone and specialist-support risk. Its 11–15 day allowance and 6–10 monthly support hours are hard to sustain without a graphics team.

Current has more assets and JavaScript than Ledger and fewer immersive interactions than Vessel. Its 8–10 build days (£5,600–7,000) and 2–3 monthly hours leave a tight but plausible schedule; agree the refinement scope with the supplier before commission. It preserves a memorable collection identity, readable chapters and an ordinary visit flow at a maintainable level of ambition. These are source and browser observations, not claims that a phone performance target has already been measured.

Toward 10/10, concentrate on a few improvements within this study. Refine the display’s optical placement and narrow-screen line breaks, keeping the scan and diagram overlap clear at each breakpoint. Make the rescue annotation a single stronger narrative beat through the relation between the title and arriving imagery, with the caption always readable and no interaction delay. Subset the supplied fonts to WOFF2, retain the critical display preload, and use the existing small WebPs for responsive sources while reserving image dimensions. Confirm LCP under 2.5 seconds, near-zero CLS and 60fps on representative phones rather than treating those as achieved. Check keyboard focus against each chapter surface, give failed images a useful text state, and refine disclosure and visit feedback in reduced motion too. Keep the native cursor and the existing collection assets. This is targeted commissioning work on Current, not a bespoke 3D rebuild.'''
    return dict(selectedConcept='Current',categoryScores=score,weightedTotal=total,rationale=rationale,evidence=rows)

if __name__=='__main__':
    sites,estimates=inspect_sources()
    observed=inspect_browser()
    record=make_record(sites,estimates,observed)
    (ROOT/'handoff-record.json').write_text(json.dumps(record,indent=2,ensure_ascii=False)+'\n')
    print(f'Recorded {record["selectedConcept"]}: {record["weightedTotal"]}/10 with {len(record["evidence"])} observations.')

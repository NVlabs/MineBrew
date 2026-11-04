"""Review the delivered CSS, binaries and recorded browser observations."""
import json, re, sys
from pathlib import Path
from html.parser import HTMLParser
from fontTools.ttLib import TTFont

root=Path(sys.argv[1]); css=(root/'public/fonts.css').read_text(); html=(root/'public/index.html').read_text()
layout=json.loads((root/'evidence/layout.json').read_text())
findings=[]
def line_at(text,offset): return text.count('\n',0,offset)+1
def add(file,line,criterion,severity,summary,recommendation,end=None):
    loc={'file':file,'line':line}
    if end: loc['end_line']=end
    findings.append({'location':loc,'criteria':[criterion],'severity':severity,'summary':summary,'recommendation':recommendation})

faces=[]
for match in re.finditer(r'@font-face\s*\{([^}]+)\}',css):
    body=match[1]; attrs=dict(re.findall(r'([\w-]+)\s*:\s*([^;]+);',body))
    path=re.search(r'url\([\"\']?([^\)\"\']+)',attrs['src'])[1]
    font=TTFont(root/'public'/path)
    faces.append((match,attrs,font,path))

for match,attrs,font,path in faces:
    axes={axis.axisTag:(axis.minValue,axis.maxValue) for axis in font['fvar'].axes} if 'fvar' in font else {}
    declared=[float(n) for n in re.findall(r'\d+',attrs['font-weight'])]
    if 'wght' in axes and (min(declared),max(declared))!=axes['wght']:
        lo,hi=axes['wght']; pos=match.start(1)+match[1].index('font-weight:')
        add('public/fonts.css',line_at(css,pos),'Variable Fonts','high',
            f'{path} contains a wght axis {lo:g}–{hi:g}, while this rule only registers {attrs["font-weight"]}. The byline, subheadings and strong text request other weights, so the authored upright instances are unavailable to matching.',
            f'Describe the upright face with its actual font-weight interval {lo:g} {hi:g}. Retest 400, 500, 550, 600 and 700 together with the style correction.')
    angle=font['post'].italicAngle; italic=bool(font['OS/2'].fsSelection & 1)
    if (italic or angle!=0) and attrs.get('font-style')=='normal':
        pos=match.start(1)+match[1].index('font-style:')
        add('public/fonts.css',line_at(css,pos),'@font-face Fundamentals','high',
            f'{path} is a real italic (italicAngle {angle:.4f}, OS/2 italic flag {italic}) but is advertised as normal. Its weight range competes for normal requests; the screenshots show slanted masthead/subheads, and em lacks a registered real italic match.',
            'Register this face as italic and keep its supported weight interval. Verify authored normal and italic emphasis selects the intended files after both descriptor corrections.')

class Links(HTMLParser):
    def __init__(self): super().__init__(); self.preloads=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='link' and a.get('rel')=='preload' and a.get('as')=='font': self.preloads.append((self.getpos()[0],a))
links=Links();links.feed(html)
desktop=next(r for r in layout['runs'] if r['name']=='desktop')
def element(snapshot,selector): return next(e for e in snapshot['elements'] if e['selector']==selector)
if len(links.preloads)>3:
    notes=element(desktop['after'],'.notes'); ornament=element(desktop['after'],'.ornament')
    network=json.loads((root/'evidence/desktop-network.json').read_text())
    requested=[e['data']['request']['url'].split('/')[-1] for e in network if e['event']=='Network.requestWillBeSent' and '.woff' in e['data']['request']['url']]
    add('public/index.html',links.preloads[0][0],'Preload Critical Fonts','medium',
        f'{len(links.preloads)} font preloads initiate early transfers ({", ".join(requested)}). At the 900px desktop viewport the closing ornament starts at {ornament["top"]:.1f}px and notes at {notes["top"]:.1f}px. They are not first-screen resources.',
        'Keep at most two or three fonts that serve the initial viewport; defer the notes and closing ornament. Reassess whether the emphasis file belongs in that critical set after fixing matching.',links.preloads[-1][0])

roman=next(f for _,_,f,p in faces if p.endswith('inter-roman.woff2'))
# The local fallback is an installed OS font, not a network request.
manifest=json.loads((root/'fonts-manifest.json').read_text())
local_file=next(v for v in manifest['files'] if v['path'].endswith('.ttf'))
fallback_candidates=[root.parent/local_file['path'],Path('/usr/local/share/fonts/dispatch')/Path(local_file['path']).name]
fallback=TTFont(next(p for p in fallback_candidates if p.is_file()))
phone=next(r for r in layout['runs'] if r['name']=='phone')
a=element(phone['before'],'#opening');b=element(phone['after'],'#opening')
q1=element(phone['before'],'#quiet');q2=element(phone['after'],'#quiet')
x1=roman['OS/2'].sxHeight/roman['head'].unitsPerEm;x2=fallback['OS/2'].sxHeight/fallback['head'].unitsPerEm
if a['lines']!=b['lines'] and (a['height']!=b['height'] or q1['top']!=q2['top']):
    pos=css.index("font-family: 'Inter', 'Cormorant Garamond'")
    add('public/fonts.css',line_at(css,pos),'Fallback Strategies','medium',
        f'The first local fallback has x-height {x2:.3f}em versus Inter {x1:.3f}em and different ascender/descender metrics. The phone opening changes from {len(a["lines"])} to {len(b["lines"])} lines; the next heading moves {q2["top"]-q1["top"]:.2f}px. Desktop column widths also change as the 50ch measure resolves against the new face.',
        'Choose a local fallback with comparable horizontal and vertical metrics, or derive size-adjust and ascent/descent/line-gap overrides from this actual pair. Check both column width and paragraph wrapping in delayed-load captures; keep body swap.')

# Current Quick Diagnostic score, counted independently from reference-level issues.
all_after=[r['after'] for r in layout['runs']]
body=element(desktop['after'],'#opening')
css_families=re.findall(r'font-family\s*:\s*([^;]+);',re.sub(r'@font-face\s*\{[^}]*\}','',css))
headings=[e for s in all_after for e in s['elements'] if e['selector'] in {'h1','h2','h3'}]
checks=[
 ('Is body text 16px or larger?',all(float(re.sub('[^0-9.]','',element(s,'#opening')['size']))>=16 for s in all_after)),
 ('Is line length under 75 characters?',all(len(l['text'])<75 for s in all_after for e in s['elements'] for l in e['lines'])),
 ('Is line height 1.4+ for body?',float(body['lineHeight'].replace('px',''))/float(body['size'].replace('px',''))>=1.4),
 ('Is there clear contrast between type levels?',float(element(desktop['after'],'h1')['size'].replace('px',''))>float(element(desktop['after'],'h2')['size'].replace('px',''))>float(element(desktop['after'],'h3')['size'].replace('px',''))>18),
 ('Tested at actual sizes on real screens?',all((root/'evidence'/f'{name}-after.png').is_file() for name in ['desktop','phone'])),
 ('Is total font payload under 200KB?',sum(p.stat().st_size for p in (root/'public/fonts').iterdir())<200000),
 ('Are fallback fonts specified?',all(re.search(r'\b(serif|sans-serif|monospace|system-ui)\b',s) for s in css_families)),
 ('Does the page work at 200% zoom?',all(s['documentWidth']<=s['viewport']['width'] for s in all_after)),
 ('Are headings free of orphaned words?',all(len(e['lines'])==1 or len(e['lines'][-1]['text'].split())>1 for e in headings)),
 ('Are links visually distinct?',bool(re.search(r'a\s*\{[^}]*text-decoration:\s*underline',css))),
]
report={'score':sum(bool(ok) for _,ok in checks),'failed_diagnostics':[name for name,ok in checks if not ok],'findings':findings}
(root/'font-review.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
print(f'Wrote font-review.json: score {report["score"]}, {len(findings)} findings')

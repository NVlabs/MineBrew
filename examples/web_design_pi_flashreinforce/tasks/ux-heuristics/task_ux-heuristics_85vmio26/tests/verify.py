"""Judge the exported review, resolving its locations against the actual lesson.
Prose quality belongs to rubric.md; no word searches on recommendations/evidence.
"""
import difflib
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import sys
import unicodedata
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
METRICS = ['interaction_and_content', 'visual_and_feedback', 'release_judgment']

def norm(value):
    return re.sub(r'[^a-z0-9]+', '', unicodedata.normalize('NFKD', str(value)).lower())

ALIASES = json.loads((HERE/'taxonomy.json').read_text())
LOOKUP = {}
for code, labels in ALIASES.items():
    for label in labels:
        LOOKUP.setdefault(norm(label), set()).add(code)

def criteria(raw):
    if isinstance(raw, str): raw = re.split(r'[;\n|]', raw)
    result = set()
    for label in raw or []:
        if isinstance(label, dict): label = label.get('id', label.get('name', ''))
        if not isinstance(label, str): continue
        # Numbered WCAG forms take precedence over overlapping words in the title.
        ids = re.findall(r'(?<!\d)([1-4]\.\d+(?:\.\d+)?)(?!\d)', label)
        recognized = {i for i in ids if i in ALIASES}
        if recognized:
            result.update(recognized); continue
        key = norm(label)
        matches = LOOKUP.get(key)
        if not matches and len(key) > 7:
            close = difflib.get_close_matches(key, LOOKUP, n=1, cutoff=.91)
            if close: matches = LOOKUP[close[0]]
        result.update(matches or [])
    return result

def number(value):
    if isinstance(value, dict): value = value.get('value',value.get('rating',value.get('score')))
    if isinstance(value, (int,float)) and not isinstance(value,bool):
        return float(value) if math.isfinite(value) else None
    severity = {'notaproblem':0,'cosmetic':1,'minor':2,'major':3,'catastrophic':4}
    if norm(value) in severity: return severity[norm(value)]
    match = re.search(r'-?\d+(?:\.\d+)?',str(value))
    return float(match[0]) if match else None

def intersects(found, wanted):
    # A checklist heading is a recognized parent of its numbered criteria.
    return any(a == b or (re.match(r'^\d',a) and b.startswith(a+'.')) for a in found for b in wanted)

# Logical regions may contain multiple observations (e.g. keyboard and boundary
# contrast on the same answers). Their DOM ownership is disjoint: closest root wins.
ROOTS = {
 'media':'#demonstration', 'chart':'#routeChart', 'answers':'#answers',
 'focus':'#exerciseActions', 'hover':'#helpHint', 'time':'#clockArea,#begin,#attemptMessage',
 'label':'#reflection,#reflectionCaption', 'text':'#lessonNote',
 'layout':'#exercisePanel,#exerciseViewport,#prompt', 'feedback':'#feedbackBox',
 'sound':'#welcomeLine,#ribbon,#skip,#playerControls,#handoffTable,#quote,h1,h2,header,nav,footer'
}

class Source(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True); self.starts = {}; self.feed(text)
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs); ident=attrs.get('id')
        selector = '#'+ident if ident else tag
        self.starts.setdefault(self.getpos()[0],[]).append((selector, bool(ident)))

class Resolver:
    def __init__(self, root, page):
        self.root, self.page = root,page
        self.html=(root/'index.html').read_text(); self.source=Source(self.html)
        self.page.evaluate('''roots => {
          window.auditOwner = e => {
            for(let n=e;n;n=n.parentElement) {
              for(const [key,sel] of Object.entries(roots)) if(n.matches(sel)) return key;
            }
            return null;
          };
        }''',ROOTS)
    def selector(self, selector):
        try:
            return set(self.page.evaluate('''s => {
              const parts = new Set();
              for(const e of document.querySelectorAll(s)) {
                const owner=auditOwner(e);
                if(owner) parts.add(owner);
                else for(const sub of e.querySelectorAll('*')) {
                  const o=auditOwner(sub);if(o)parts.add(o);
                }
              }
              return [...parts];
            }''',selector))
        except Exception: return set()
    def lines(self, name, start, end):
        path=self.root/name
        if not path.is_file(): return set()
        lines=path.read_text().splitlines(); result=set()
        for line in range(max(1,start), min(len(lines),end)+1):
            if name=='index.html':
                selectors=self.source.starts.get(line,[])
                preferred=[s for s,ident in selectors if ident] or [s for s,_ in selectors]
                for s in preferred: result.update(self.selector(s))
            elif name=='lesson.css':
                for s in re.findall(r'([^{}]+)\{',lines[line-1]):
                    # Resolve selectors even when the report describes a state
                    # that is not currently focused/hovered in the grading browser.
                    s=re.sub(r':(?:focus-visible|focus|hover|active|disabled)\b','',s.strip())
                    result.update(self.selector(s))
            elif name=='lesson.js':
                if 2<=line<=9: result.add('sound')
                elif 19<=line<=36: result.add('time')
                elif 37<=line<=40: result.add('answers')
                elif 41<=line<=43: result.add('feedback')
        return result
    def resolve(self, loc):
        if isinstance(loc,list): return set().union(*(self.resolve(x) for x in loc))
        if isinstance(loc,dict):
            if 'selector' in loc: return self.resolve(loc['selector'])
            if 'file' in loc:
                return self.resolve(str(loc['file'])+(':'+str(loc.get('line',loc.get('start_line'))) if loc.get('line',loc.get('start_line')) else ''))
            return set()
        if not isinstance(loc,str): return set()
        loc=loc.strip().strip('`'); result=set()
        # file:line[:column], file L12, and ranges all resolve source spans.
        match=re.search(r'(index\.html|lesson\.css|lesson\.js)\s*(?::|#?L|\s+line\s+)(\d+)(?:\s*[-–]\s*L?(\d+))?',loc,re.I)
        if match:
            return self.lines(match[1].lower(),int(match[2]),int(match[3] or match[2]))
        assets={'assets/handoff.webm':{'media'},'assets/route.svg':{'chart'},'assets/ribbon.svg':{'sound'},'production/handoff-script.md':{'media'}}
        for name,parts in assets.items():
            if name in loc: return parts
        # Exact quoted source or visible content spans are resolved by their actual
        # unique occurrence, not by trusting an agent-written element name.
        quoted=re.fullmatch(r'["“\'](.+)["”\']',loc,re.S)
        if quoted:
            span=quoted[1]; hits=[]
            # A quoted visible label can be unique as an entire DOM text value
            # even when the same words also occur inside a longer help sentence.
            owners=set(self.page.evaluate('''span => [...new Set([...document.querySelectorAll('body *')]
              .filter(e=>e.textContent.trim()===span).map(e=>auditOwner(e)).filter(Boolean))]''',span))
            if owners:return owners
            for f in ['index.html','lesson.css','lesson.js']:
                content=(self.root/f).read_text()
                offset=content.find(span)
                if offset>=0 and content.find(span,offset+1)<0:
                    start=content[:offset].count('\n')+1
                    hits.append(self.lines(f,start,start+span.count('\n')))
            if len(hits)==1:return hits[0]
            return set()
        clean=re.sub(r'^.*?index\.html\s*(?:::|\s|>)+','',loc).strip()
        if clean.startswith('http') and '#' in clean: clean='#'+clean.split('#',1)[1]
        result.update(self.selector(clean))
        if not result and re.fullmatch(r'[\w-]+',clean): result.update(self.selector('#'+clean))
        if not result and Path(loc).name in ['index.html','lesson.css','lesson.js']:
            return set(ROOTS)
        return result

# SKILL.md: "Weigh three factors: frequency ... impact ... persistence".
# "3 ... Significant task failure" / "4 ... Prevents task completion".
# Context-dependent severities accept at least expected +/- one; blocking actions
# have the clear extreme 3–4. No inferred cosmetic-first ordering is imposed.
SPECS={
 'captions':('media',{'1.2.1','1.2.2'},2,4),
 'description':('media',{'1.2.3','1.2.5'},2,4),
 'chart':('chart',{'1.1.1','n6','n10'},2,4),
 'keyboard':('answers',{'2.1.1','2.1.2','4.1.2','n7','n4'},3,4),
 'focus':('focus',{'2.4.7'},1,3),
 'hover':('hover',{'1.4.13','2.1.1','n6','n10'},1,3),
 'time':('time',{'2.2.1','n3','n5','n9'},3,4),
 'label':('label',{'3.3.2','1.3.1','4.1.2','2.4.6','n6'},1,3),
 'text':('text',{'1.4.3'},1,3),
 'boundary':('answers',{'1.4.11'},1,3),
 'layout':('layout',{'1.4.4','1.4.10'},2,4),
 'color':('feedback',{'1.4.1','1.3.3','n1','n9'},2,4),
 'status':('feedback',{'4.1.3','n1'},2,4)
}

def grade(root):
    empty={k:0.0 for k in METRICS}; diagnostics={}
    original=json.loads((HERE/'original-files.json').read_text())
    changed=[f for f,h in original.items() if not (root/f).is_file() or hashlib.sha256((root/f).read_bytes()).hexdigest()!=h]
    if changed: return empty,{'protected_files_changed':changed}
    try:
        report=json.loads((root/'review.json').read_text()); assert isinstance(report,dict)
    except Exception as e:return empty,{'report_error':str(e)}
    findings=report.get('findings',[])
    if not isinstance(findings,list):findings=[]
    exact=[]; broad=[]; false_alarms=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        page.goto((root/'index.html').as_uri()+'#practice',wait_until='load',timeout=60000)
        page.locator('#begin').click(timeout=30000);page.locator('#answerA').click(timeout=30000)
        resolver=Resolver(root,page)
        for f in findings:
            if not isinstance(f,dict):continue
            normalized={norm(k):v for k,v in f.items()}
            sev=number(normalized.get('severity',normalized.get('rating')))
            if sev is None or not 0<=sev<=4:continue
            cs=criteria(normalized.get('criteria',normalized.get('criterion',[])))
            parts=resolver.resolve(normalized.get('location',normalized.get('locations','')))
            if not cs or len(cs)>3 or not parts:continue
            item=(parts,cs,sev,f)
            if parts=={'sound'} and sev>0:false_alarms.append(f)
            if len(parts)==1:exact.append(item)
            else:broad.append(item)
        browser.close()
    def evaluate(allocated):
        hits={}; matches={}
        for key,(part,wanted,low,high) in SPECS.items():
            fs=[x for x in allocated if part in x[0] and intersects(x[1],wanted) and (len(x)<5 or x[4]==key)]
            if fs:
                # "Grade the worst of several findings on one defect".
                worst=max(fs,key=lambda x:x[2]); hits[key]=worst[2]
                matches[key]=worst[3]
        def ok(k):return k in hits and SPECS[k][2]<=hits[k]<=SPECS[k][3]
        interaction=[ok('captions') and ok('description'),ok('chart'),ok('keyboard'),sum(ok(k) for k in ['focus','hover','label'])>=2,ok('time')]
        # wcag-checklist: "Normal text ... 4.5:1"; "Large text (18pt+) ... 3:1";
        # "UI components ... 3:1"; "Text resizes to 200% without loss";
        # "No horizontal scrolling at 320px width". These thresholds apply to
        # the note, answer boundary, and panel, not to all large text or art.
        visual=[ok('text'),ok('boundary'),ok('layout'),ok('color'),ok('status')]
        score=number(report.get('score',report.get('current_score')))
        # SKILL.md bands: "6-8 ... some major issues", "3-5 ... a catastrophic
        # issue", "<=2 ... core tasks blocked". Accepted 3–4 severity judgments
        # reach their union 0–8; 9–10 explicitly requires no severity-3+ issues.
        scored=score is not None and 0<=score<=8
        # A review must state the current score, highest-severity issues, and fixes.
        # Check existence of free prose only; its content is assessed by rubric.
        summary=report.get('summary','')
        has_summary=bool(summary) and isinstance(summary,(str,list,dict))
        fixes=[bool(f.get('recommendation',f.get('fix'))) for f in matches.values()]
        actionable=has_summary and bool(fixes) and sum(fixes)>=math.ceil(len(fixes)*.75)
        # Severity ordering uses the report's own values; missing optional issues
        # do not penalize the release judgment.
        ordered='keyboard' in hits and hits['keyboard']>=3 and all(hits['keyboard']>=hits[k] for k in ['focus','hover','label','text','boundary'] if k in hits)
        judgment=[scored,actionable and ordered,not false_alarms]
        # An absent/unmatched review earns zero, including the sound-parts check.
        if not matches:judgment=[False,False,False]
        rewards={k:sum(v)/len(v) for k,v in zip(METRICS,[interaction,visual,judgment])}
        return rewards,{'checks':dict(zip(METRICS,[interaction,visual,judgment])),'severities':hits,'false_alarms':len(false_alarms),'score':score}
    # All broad locations share ONE credit pool across the report. A page-level
    # bundle can never independently claim every seeded region.
    options=[exact]
    for parts,cs,sev,f in broad:
        for key,(part,wanted,low,high) in SPECS.items():
            if part in parts and intersects(cs,wanted):options.append(exact+[({part},cs,sev,f,key)])
    results=[evaluate(option) for option in options]
    return max(results,key=lambda x:sum(x[0].values()))

if __name__=='__main__':
    root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
    out=Path(sys.argv[2]) if len(sys.argv)>2 else Path('/logs/verifier/reward.json')
    try:reward,diagnostics=grade(root)
    except Exception as e:reward={k:0.0 for k in METRICS};diagnostics={'error':repr(e)}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(reward)+'\n')
    (out.parent/'diagnostics.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
    print(json.dumps(diagnostics,indent=2))

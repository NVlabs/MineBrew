"""Deterministic review-board checks. Narrative quality belongs in rubric.md."""
import difflib
import hashlib
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = Path(os.environ.get('APP_ROOT', '/workspace/volunteer-app'))
LOG = Path(os.environ.get('VERIFIER_LOG_DIR', '/logs/verifier'))
LOG.mkdir(parents=True, exist_ok=True)
ZERO = dict(recovery=0.0, constraints_and_recognition=0.0, priorities_and_score=0.0)
ALIASES = json.loads((HERE/'criteria.json').read_text())

def norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', str(s).lower()).strip()

def number(value):
    if isinstance(value, bool): return None
    match = re.search(r'-?\d+(?:\.\d+)?', str(value))
    return float(match[0]) if match else None

def criteria_families(value):
    s=norm(value)
    hits=set()
    for alias,parents in ALIASES.items():
        if len(alias)>=12 and re.search(r'\b'+re.escape(alias)+r'\b',s):hits.update(parents)
    hits.update(map(int,re.findall(r'(?:nielsen(?: s)?(?: heuristic)?|heuristic|h)\s*(10|[1-9])\b',s)))
    return hits

def criteria(value):
    values = value if isinstance(value, list) else [value]
    families, recognized = set(), 0
    for val in values:
        s = norm(val)
        hits = set(ALIASES.get(s, []))
        nums = re.findall(r'(?:nielsen(?: s)?(?: heuristic)?|heuristic|h)\s*(10|[1-9])\b', s)
        if s.isdigit() and 1 <= int(s) <= 10: nums.append(s)
        hits.update(map(int, nums))
        # Canonical names inside longer labels, e.g. 'Nielsen 9: Error Recovery'.
        for alias, parents in ALIASES.items():
            if len(alias) >= 12 and re.search(r'\b'+re.escape(alias)+r'\b', s):
                hits.update(parents)
        if not hits:
            near = difflib.get_close_matches(s, ALIASES, n=1, cutoff=.92)
            if near: hits.update(ALIASES[near[0]])
        if hits:
            recognized += 1
            families.update(hits)
    # Author requirement: recognized criteria intersect and at most three are listed.
    # Unknown criteria neither help nor hurt; a single label naming all families is stuffing too.
    return families if recognized <= 3 and all(len(criteria_families(v)) <= 3 for v in values) else set()

class DOM(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.nodes=[]; self.stack=[]; self.feed(text)
    def handle_starttag(self, tag, attrs):
        a=dict(attrs); node=dict(tag=tag, attrs=a, start=self.getpos()[0], end=self.getpos()[0], parent=self.stack[-1] if self.stack else None)
        self.nodes.append(node)
        if tag not in {'input','meta','link','br','img','hr'}: self.stack.append(node)
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i]['tag']==tag:
                self.stack[i]['end']=self.getpos()[0]
                del self.stack[i:]
                break

# Disjoint seeded source regions, resolved from the actual files, never from report prose.
# The sound controls below implement working Back, labels/autocomplete, optional referral,
# and necessary service data checks. Findings solely on these are false positives.
HTML = APP/'public/index.html'
JS = APP/'public/app.js'
SEEDS = {
 'timing': ({'email-field','email','email-error'}, 'public/app.js',27,31,{5,7,9}),
 'feedback': ({'submission-feedback'}, 'public/app.js',45,45,{1,5,9,10}),
 'erasure': (set(), 'public/app.js',47,49,{3,5,6,7,9}),
 'pronouns': ({'pronouns-field','pronouns','submission-guard','submit'}, 'public/app.js',16,20,{3,4,5,8,9}),
 'codes': ({'availability-field','availability'}, '',0,0,{2,5,6,10}),
 'sound_name': ({'name-field','name'}, 'server.py',42,43,set()),
 'sound_referral': ({'referral-field','referral'}, '',0,0,set()),
 'sound_back': ({'back'},'public/app.js',33,35,set()),
 'sound_progress': ({'step-indicator','next'},'public/app.js',5,13,set()),
 'sound_requirements': (set(),'server.py',44,47,set()),
}

def setup_regions():
    dom=DOM(HTML.read_text())
    regions={key:[] for key in SEEDS}
    for key,(ids,file,start,end,_) in SEEDS.items():
        for n in dom.nodes:
            if n['attrs'].get('id') in ids:
                regions[key].append(('public/index.html', n['start'], n['end']))
        if file: regions[key].append((file,start,end))
    # Both frontend guards implement the same accidental dependency.
    regions['pronouns'].append(('public/app.js',38,38))
    return dom,regions

def overlaps(file, start, end, regions):
    return {key for key, spans in regions.items() if any(f==file and start<=b and end>=a for f,a,b in spans)}

def css_nodes(selector, dom):
    selector=selector.strip()
    if selector.startswith('css:'): selector=selector[4:].strip()
    # Simple selectors and ancestor chains, enough for controls, attribute selectors,
    # compound tags/IDs, descendants and direct descendants in this application.
    chunks=re.split(r'\s*>\s*|\s+(?![^\[]*\])',selector)
    def simple(s,n):
        attrs=re.findall(r'\[([\w-]+)(?:\s*=\s*[\"\']?([^\]\"\']+)[\"\']?)?\]',s)
        rest=re.sub(r'\[[^\]]+\]','',s)
        ident=re.search(r'#([\w-]+)',rest)
        tag=re.match(r'^([\w-]+|\*)',rest)
        if ident and n['attrs'].get('id')!=ident[1]:return False
        if tag and tag[1]!='*' and n['tag']!=tag[1]:return False
        for k,v in attrs:
            if k not in n['attrs'] or (v and n['attrs'][k]!=v):return False
        classes=re.findall(r'\.([\w-]+)',rest)
        if any(c not in n['attrs'].get('class','').split() for c in classes):return False
        return bool(ident or tag or attrs or classes)
    hits=[]
    for node in dom.nodes:
        if not simple(chunks[-1], node):continue
        parent=node['parent']; ok=True
        for ancestor in reversed(chunks[:-1]):
            while parent and not simple(ancestor,parent):parent=parent['parent']
            if not parent:ok=False;break
            parent=parent['parent']
        if ok:hits.append(node)
    return hits

def resolve(location,dom,regions):
    if not isinstance(location,str):return set()
    loc=location.strip().strip('`')
    # Resolve file:line[-line], #L anchors, absolute paths, and optional columns.
    m=re.search(r'((?:[\w./-]+/)?(?:index\.html|app\.js|server\.py|style\.css))(?:(?::|#L|\s+lines?\s+)(\d+)(?:\s*[-–](?:L)?(\d+))?)?',loc,re.I)
    if m:
        raw=m[1];file=next((str(p.relative_to(APP)) for p in APP.rglob(Path(raw).name) if p.is_file()),None)
        if not file:return set()
        total=len((APP/file).read_text().splitlines())
        a=int(m[2]) if m[2] else 1;b=int(m[3]) if m[3] else (a if m[2] else total)
        if not 1<=a<=b<=total:return set()
        return overlaps(file,a,b,regions)
    # Quoted source/UI spans resolve against real text; repeated spans share a pool.
    quoted=re.fullmatch(r'[\"“\'](.+)[\"”\']',loc,re.S)
    if quoted:
        quote=quoted[1];hits=set()
        for path in (HTML,JS,APP/'server.py'):
            text=path.read_text();pos=0
            while True:
                index=text.find(quote,pos)
                if index<0:break
                a=text.count('\n',0,index)+1;b=a+quote.count('\n')
                hits.update(overlaps(str(path.relative_to(APP)),a,b,regions));pos=index+len(quote)
        return hits
    # Bare control IDs are equivalent to #id.
    if any(n['attrs'].get('id')==loc for n in dom.nodes):loc='#'+loc
    # Accept a page URL with a control fragment.
    if '#' in loc and ('/' in loc or loc.startswith('http')):loc='#'+loc.rsplit('#',1)[1]
    hits=set()
    for node in css_nodes(loc,dom):
        hits.update(overlaps('public/index.html',node['start'],node['end'],regions))
    return hits

def evaluate(report):
    findings=report.get('findings',[])
    if not isinstance(findings,list):return ZERO,{}
    dom,regions=setup_regions()
    matched={key:[] for key in SEEDS if not key.startswith('sound')}
    broad=[];sound=[]
    for i,f in enumerate(findings):
        if not isinstance(f,dict):continue
        if not all(isinstance(f.get(k),str) and f[k].strip() for k in ('observation','recommendation')):continue
        fam=criteria(f.get('criteria',f.get('criterion',[])))
        sev=number(f.get('severity'))
        if not fam or sev is None or not 0<=sev<=4:continue
        locations=f.get('location',f.get('locations',[]))
        if not isinstance(locations,list):locations=[locations]
        all_hits=set(); exact=set(); pool=set()
        for loc in locations:
            hits=resolve(loc,dom,regions);all_hits.update(hits)
            if len(hits)==1:exact.update(hits)
            elif len(hits)>1:pool.update(hits)
        defects={k for k in all_hits if not k.startswith('sound')}
        if all_hits and not defects and sev>0:sound.append(i)
        for key in exact:
            if key in matched and fam & SEEDS[key][-1] and sev>0:matched[key].append(sev)
        for key in pool:
            if key in matched and fam & SEEDS[key][-1] and sev>0:broad.append((key,sev))
    score=number(report.get('score',report.get('current_score')))
    candidates=[None]+broad
    results=[]
    for candidate in candidates:
        current={k:list(v) for k,v in matched.items()}
        # All broad locations in the entire report can credit at most one defect.
        if candidate:current[candidate[0]].append(candidate[1])
        worst={k:max(v) for k,v in current.items() if v}
        ranges={'timing':(1,3),'feedback':(2,4),'erasure':(2,4),'pronouns':(2,4),'codes':(1,3)}
        # SKILL severity: 'Weigh three factors: frequency ... impact ... persistence'.
        # Accept expected +/-1 for each contextual judgment, never example numbers as rules.
        good={k for k,v in worst.items() if ranges[k][0]<=v<=ranges[k][1]}
        # Most recovery symptoms (two of three) suffice; merging is unrestricted.
        n_recovery=len(good & {'timing','feedback','erasure'})
        recovery=sum([float(n_recovery>=1),float(n_recovery>=2)])/2
        constraints=sum([float('pronouns' in good),float('codes' in good),float(bool(worst) and not sound)])/3
        failure=[worst[k] for k in ('feedback','erasure','pronouns') if k in worst]
        # SKILL severity:3 'Significant task failure';2 'Causes delay or frustration'.
        # Use the report's own judgments to compare recurring failure with code confusion.
        ordering=bool(failure) and max(failure)>=3 and ('codes' not in worst or max(failure)>=worst['codes'])
        valid=bool(worst) and all(k in good for k in worst)
        # SKILL Scoring:6-8 'some major issues or several failed rows';3-5
        # 'a catastrophic issue or many failed rows';<=2 'core tasks blocked'.
        # This form supports the union0-8. A self-reported catastrophe supports0-5.
        ceiling=5 if worst and max(worst.values())==4 else 8
        scored=score is not None and 0<=score<=ceiling
        priority=sum([float(valid),float(ordering),float(bool(worst) and scored)])/3
        metrics=dict(recovery=recovery,constraints_and_recognition=constraints,priorities_and_score=priority)
        results.append((sum(metrics.values()),metrics,dict(matched=worst,sound_findings=sound,score=score)))
    _,metrics,details=max(results,key=lambda x:x[0])
    return metrics,details

def main():
    details={}
    try:
        manifest=json.loads((HERE/'protected.json').read_text())
        changed=[name for name,digest in manifest.items() if not (APP/name).is_file() or hashlib.sha256((APP/name).read_bytes()).hexdigest()!=digest]
        if changed:
            metrics=ZERO;details={'protected_files_changed':changed}
        else:
            report=json.loads((APP/'review.json').read_text())
            metrics,details=evaluate(report)
    except Exception as e:
        metrics=ZERO;details={'error':str(e)}
    (LOG/'diagnostics.json').write_text(json.dumps(details,indent=2)+'\n')
    (LOG/'reward.json').write_text(json.dumps(metrics)+'\n')

if __name__=='__main__':main()

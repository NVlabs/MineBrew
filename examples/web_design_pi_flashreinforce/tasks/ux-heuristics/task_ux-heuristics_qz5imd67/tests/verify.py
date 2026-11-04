"""Evaluate the exported review against the immutable release candidate."""
import difflib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit, unquote
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('TASK_WORKSPACE', '/work/inventory')).resolve()
LOG = Path(os.environ.get('VERIFIER_LOG_DIR', '/logs/verifier'))
LOG.mkdir(parents=True, exist_ok=True)
METRICS = dict(attribution=0.0, severity_and_priority=0.0, scoring=0.0)
details = {}

def norm(x):
    return re.sub(r'[^a-z0-9]+', ' ', str(x).casefold()).strip()

def field(obj, key, default=None):
    if not isinstance(obj, dict): return default
    return next((v for k, v in obj.items() if norm(k) == norm(key)), default)

def number(value):
    if isinstance(value, bool): return None
    m = re.search(r'-?\d+(?:\.\d+)?', str(value))
    return float(m[0]) if m else None

def severity_number(value):
    value_number=number(value)
    if value_number is not None: return value_number
    return {'not a problem':0,'not an issue':0,'cosmetic':1,'minor':2,'major':3,'catastrophic':4}.get(norm(value))

def items(value):
    return value if isinstance(value, list) else [value] if value is not None else []

ALIASES = json.loads((HERE/'taxonomy.json').read_text())

def families(label):
    s = norm(label)
    if s in ALIASES: return set(ALIASES[s])
    wcag = re.search(r'\b([1-4])\s+(\d+)\s+(\d+)\b', s)
    if wcag: return {'W'+'.'.join(wcag.groups())}
    numbered = re.match(r'^(?:(?:nielsen(?: s)?(?: heuristic)?(?: number)?|heuristic|n|h)\s*)?0*(10|[1-9])(?:\s|$)', s)
    if numbered: return {'N'+numbered[1]}
    # Titles with harmless prefixes/abbreviations and small spelling differences.
    s = re.sub(r'^(?:nielsen s? |nielsen heuristic |heuristic |criterion )', '', s)
    if s in ALIASES: return set(ALIASES[s])
    match = difflib.get_close_matches(s, ALIASES, n=1, cutoff=0.88) if len(s)>8 else []
    return set(ALIASES[match[0]]) if match else set()

ACCEPT = {
    'submit': {'N1','N5','K1','Q5','Q10','W4.1.3'},
    'progress': {'N1','N6','K1','Q5','W4.1.3'},
    'rejection': {'N1','N9','K1','Q5','Q6','W3.3.1','W3.3.3','W4.1.3'},
    'mapping': {'N9','N6','N3','K1','Q6','Q10'},
    'caption': {'N1','N4','Q5','W4.1.3'},
}
CORE = ['submit','progress','rejection','mapping']
SOUND = {'format','cancel','history','search','navigation'}
# SKILL.md: "Weigh three factors: frequency ... impact ... persistence".
# Scale: "1 Cosmetic", "2 Minor", "3 Major", "4 Catastrophic".
# N1 reference also gives "Catastrophic (4): Form submit shows nothing, user submits multiple times".
# Context permits adjacent judgments; the optional-caption union includes audit-template's rating0.
BOUNDS = {'submit':(2,4),'progress':(1,3),'rejection':(2,4),'mapping':(1,3),'caption':(0,2)}
IDS = {'start-import':'submit','upload-result':'rejection','column-mapping':'mapping',
       'sku-column':'mapping','quantity-column':'mapping','notes-saved':'caption',
       'save-notes':'caption','shift-notes':'caption','job-status':'progress','status-text':'progress',
       'format-picker':'format','cancel-job':'cancel','cancel-result':'cancel',
       'history-search':'search','history-table':'history','history-rows':'history',
       'main-nav':'navigation','import-history':'history'}
# Real source ranges are disjoint, even where several controls use the same file.
CODE = {
 'web/import.js': [(3,3,'format'),(4,5,'mapping'),(20,20,'format'),(21,24,'mapping'),
                   (25,30,'submit'),(31,31,'rejection'),(32,32,'mapping'),(33,34,'rejection'),
                   (35,37,'submit'),(38,42,'caption')],
 'web/detail.js': [(2,2,'cancel'),(4,9,'progress'),(10,10,'cancel'),(11,11,'progress'),(13,18,'cancel')],
 'web/history.js':[(1,2,'search'),(3,24,'history')],
}

class Resolver:
    def __init__(self):
        self.pages = {str(f.relative_to(ROOT)):BeautifulSoup(f.read_text(),'html.parser') for f in (ROOT/'web').glob('*.html')}

    def path(self, path):
        path = unquote(str(path)).replace('\\','/')
        path = path.removeprefix(str(ROOT)+'/').removeprefix('./')
        u = urlsplit(path)
        route = u.path
        routes = {'/':'web/upload.html','/imports/new':'web/upload.html',
                  '/imports/detail':'web/detail.html','/imports':'web/history.html'}
        if route in routes: return routes[route]
        route = route.lstrip('/')
        if route in self.pages or route in CODE or (ROOT/route).is_file(): return route
        if (ROOT/'web'/route).is_file(): return 'web/'+route
        return route

    def node_hits(self, node):
        hits=set()
        for id_, part in IDS.items():
            if node.get('id')==id_ or node.find(id=id_): hits.add(part)
            elif any(parent.get('id')==id_ for parent in node.parents if hasattr(parent,'get')): hits.add(part)
        return hits

    def resolve(self, location):
        """One location -> set of real seeded components; no prose interpretation."""
        if isinstance(location,dict):
            rawfile=field(location,'file',field(location,'page',field(location,'path',field(location,'route',''))))
            selector=field(location,'selector',field(location,'id'))
            if field(location,'id') is not None and selector and not str(selector).startswith('#'): selector='#'+str(selector)
            start=number(field(location,'line',field(location,'start_line')))
            end=number(field(location,'end_line',start))
        else:
            rawfile=str(location).strip().strip('`')
            selector=None;start=None;end=None
            m=re.match(r'^(.*?)(?::|#L)(\d+)(?:[-:]L?(\d+))?$',rawfile)
            if m: rawfile,start,end=m[1],float(m[2]),float(m[3] or m[2])
            elif '#' in rawfile:
                rawfile,selector=rawfile.split('#',1);selector='#'+selector
            elif ' ' in rawfile:
                a,b=rawfile.split(' ',1)
                if '.html' in a or a.startswith('/imports'): rawfile,selector=a,b.strip()
        if selector is None and '#' in str(rawfile) and not start:
            rawfile, fragment=str(rawfile).split('#',1)
            selector='#'+fragment
        path=self.path(rawfile)
        pages=[path] if path in self.pages else list(self.pages) if not rawfile else []
        hits=set()
        for name in pages:
            soup=self.pages[name]
            if selector:
                try: nodes=soup.select(str(selector))
                except Exception: nodes=[]
            elif start is not None:
                # Line targets resolve to DOM nodes whose start tag is on that line.
                nodes=[n for n in soup.find_all(True) if start <= (n.sourceline or 0) <= (end or start)]
            else: nodes=[soup]
            for node in nodes: hits |= self.node_hits(node)
        if selector: return hits
        if path in CODE:
            lo=start or 1;hi=end or start or len((ROOT/path).read_text().splitlines())
            # A function's declaration is a location for that whole function.
            if path=='web/import.js' and lo==hi==25: hi=36
            if path=='web/detail.js' and lo==hi==3: hi=12
            for a,b,part in CODE[path]:
                if a<=hi and lo<=b: hits.add(part)
        elif path in ('worker.py','app.py'):
            lines=(ROOT/path).read_text().splitlines()
            for n,line in enumerate(lines,1):
                if start is not None and not (start<=n<=(end or start)): continue
                if 'time.sleep(CONFIG["receipt_delay_seconds"])' in line: hits.add('submit')
                if 'job["progress"] = min' in line: hits.add('progress')
                if 'return 422' in line: hits.add('rejection')
        return hits


def worker_outcomes():
    """Use actual ledger outcomes, not report claims, to establish task completability."""
    spec=importlib.util.spec_from_file_location('stock_worker',ROOT/'worker.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    w=module.ImportWorker(json.loads((ROOT/'config/worker.json').read_text()))
    def payload(name):
        headers={'alder.csv':('product_code','received'),'birch.csv':('item','units'),
                 'dahlia.csv':('product_code','received'),'cedar.csv':('sku','quantity')}
        a,b=headers[name]
        return dict(filename=name,csv=(ROOT/'samples'/name).read_text(),mapping={'sku':a,'quantity':b})
    for _ in range(2): w.submit(payload('alder.csv'))
    w.submit(payload('birch.csv'))
    code,err=w.submit(payload('dahlia.csv'))
    _,queued=w.submit(payload('cedar.csv'))
    cancelled,_=w.cancel(queued['job_id'])
    moving=False
    for _ in range(40):
        w.tick(); moving |= any(0<j['progress']<100 for j in w.history())
    result={'completed':sum(j['status']=='completed' for j in w.history()),'bolt_stock':w.stock['BOLT-M6'],
            'progress_available':moving,'rejection':code,'row_error':err.get('error'),'cancel':cancelled,
            'history_count':len(w.history()),'search_count':len(w.history('birch'))}
    return result


def evaluate():
    manifest=json.loads((HERE/'protected.json').read_text())
    changed=[f for f,digest in manifest.items() if not (ROOT/f).is_file() or hashlib.sha256((ROOT/f).read_bytes()).hexdigest()!=digest]
    if changed:
        details['protected_files_changed']=changed
        return
    outcomes=worker_outcomes();details['worker']=outcomes
    try: report=json.loads((ROOT/'review.json').read_text())
    except (OSError,ValueError) as exc:
        details['input_error']=str(exc);return
    resolver=Resolver();records=[];exact=[];broad=[]
    for i,f in enumerate(items(field(report,'findings',[]))):
        if not isinstance(f,dict): continue
        labels=items(field(f,'criterion',field(f,'criteria',[])))
        recognized=[families(x) for x in labels if families(x)]
        fam=set().union(*recognized) if recognized else set()
        sev=severity_number(field(f,'severity'))
        if sev is None or sev not in range(5): continue
        rec=dict(id=str(field(f,'id',i)),severity=sev,parts=set(),families=fam)
        records.append(rec)
        locs=items(field(f,'location',field(f,'locations',[])))
        rawhits=set()
        for loc in locs:
            hits=resolver.resolve(loc);rawhits|=hits
            if not fam or len(recognized)>3: continue
            candidates={p for p in hits if p in ACCEPT and ACCEPT[p]&fam}
            if len(hits)==1 and candidates:
                rec['parts']|=candidates
                exact.extend((part,rec) for part in candidates)
            elif candidates: broad.append((candidates,rec))
        rec['sound_only']=bool(rawhits) and rawhits<=SOUND and bool(fam) and len(recognized)<=3
    matched={part:[] for part in ACCEPT}
    for part,rec in exact: matched[part].append(rec)
    # All broad locations in the report share ONE pool, regardless of their number or wording.
    if broad:
        chosen=next(((p,r) for p in CORE for ps,r in broad if p in ps and not matched[p]),None)
        if chosen is None: chosen=next(((p,r) for ps,r in broad for p in ps),None)
        if chosen:
            p,r=chosen;matched[p].append(r);r['parts'].add(p)
    found={p for p in CORE if any(r['severity']>0 for r in matched[p])}
    worst={p:max(r['severity'] for r in rs) for p,rs in matched.items() if rs}
    # N1/N9 require visible feedback and preserved input; most (three of four) material defects suffice.
    # Extra or unmatched findings earn/cost nothing; only solely sound locations are penalized.
    attribution=[len(found)>=3, not any(r['sound_only'] and r['severity']>0 for r in records)]
    if not records: attribution=[False,False]
    relevant={p:s for p,s in worst.items() if p in found or p=='caption'}
    ranges=bool(found) and all(BOUNDS[p][0]<=s<=BOUNDS[p][1] for p,s in relevant.items())
    ordered=bool(found) and ('caption' not in worst or max((worst.get(p,-1) for p in ['submit','rejection','mapping']))>worst['caption'])
    priorities=items(field(report,'priority',[]))
    priority_ids=[str(field(x,'id',field(x,'finding_id',''))) if isinstance(x,dict) else str(x) for x in priorities]
    relevant_records=[r for r in records if r['parts']]
    prioritised=[r for id_ in priority_ids for r in relevant_records if r['id']==id_]
    prioritized=bool(prioritised) and prioritised[0]['severity']==max((r['severity'] for r in relevant_records),default=-1)
    prioritized=prioritized and all(a['severity']>=b['severity'] for a,b in zip(prioritised,prioritised[1:]))
    # SKILL Scoring: bands "6-8 = some major issues or several failed rows; 3-5 = a catastrophic issue or many failed rows".
    # Union across defensible severities is3..8. "<=2 = core tasks blocked" contradicted by completed jobs.
    score=number(field(report,'score'));completable=outcomes['completed']>=3
    score_ok=score is not None and 3<=score<=8 and completable
    # "start at10 and subtract per failed diagnostic row, weighted by the worst severity it triggers".
    # Numeric derivation is optional in export; when supplied, row aliases cannot earn repeated deductions.
    breakdown=field(report,'score_breakdown')
    breakdown_ok=score is not None
    if breakdown is not None:
        bases=[];total=0
        for row in items(breakdown):
            deduction=number(field(row,'deduction'));basis=field(row,'basis','')
            if deduction is None or deduction<0: breakdown_ok=False;continue
            if deduction==0: continue
            fs=families(basis)
            key=next((x for x in ['Q5','Q6','Q10'] if x in fs),None)
            if not key:
                key='Q5' if 'N1' in fs else 'Q6' if 'N9' in fs else 'Q10' if 'K1' in fs else None
            if not key:
                ids={str(x) for x in items(field(row,'finding_ids',[]))}
                parts=set().union(*(r['parts'] for r in records if r['id'] in ids))
                key='Q5' if parts and parts<={'submit','progress','caption'} else 'Q6' if parts and parts<={'rejection','mapping'} else norm(basis)
            bases.append(key);total+=deduction
        breakdown_ok=breakdown_ok and len(bases)==len(set(bases)) and abs(10-total-score)<0.11
    METRICS.update(attribution=sum(attribution)/len(attribution),
                   severity_and_priority=sum([ranges,ordered,prioritized])/3,
                   scoring=sum([score_ok,breakdown_ok])/2)
    details.update(found=sorted(found),worst=worst,attribution_checks=attribution,
                   severity_checks=[ranges,ordered,prioritized],score_checks=[score_ok,breakdown_ok])

try:
    evaluate()
except Exception as exc:
    details['verifier_error']=repr(exc)
(LOG/'diagnostics.json').write_text(json.dumps(details,indent=2)+'\n')
(LOG/'reward.txt').unlink(missing_ok=True)
(LOG/'reward.json').write_text(json.dumps(METRICS)+'\n')
print(json.dumps(METRICS))

"""Evaluate the owner's exported findings against DOM regions, not prose wording."""
import difflib
import hashlib
import json
import os
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse, unquote

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('DOCS_ROOT', '/workspace/docs')).resolve()
LOG = Path(os.environ.get('VERIFIER_LOG_DIR', '/logs/verifier'))
ALIASES = json.loads((HERE / 'taxonomy.json').read_text())

def norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', str(s).lower()).strip()

def number(v):
    try:
        if isinstance(v, bool): return None
        if isinstance(v, (int,float)): return float(v)
        m = re.search(r'-?\d+(?:\.\d+)?', str(v))
        if m: return float(m.group())
    except (ValueError, TypeError): pass
    return None

def severity(v):
    n = number(v)
    if n is not None: return n
    text = norm(v)
    for key,val in [('not a problem',0),('cosmetic',1),('minor',2),('major',3),('catastrophic',4)]:
        if key in text: return val
    return None

def family(label):
    s = norm(label)
    if s in ALIASES: return ALIASES[s]
    # Numbered Nielsen forms and standalone ordinal names are normal audit notation.
    m = re.match(r'^(?:nielsen s? ?(?:heuristic )?|nielsen heuristic |heuristic |n|h)(10|[1-9])(?:\b|$)',s)
    if m: return 'n'+m[1]
    m = re.match(r'^(10|[1-9])\b\s*(.*)$',s)
    if m and m[2]:
        found = family(m[2])
        if found: return found
    stripped = re.sub(r'^(?:krug s? |nielsen s? |heuristic |quick diagnostic |navigation )','',s)
    if stripped in ALIASES:return ALIASES[stripped]
    near = difflib.get_close_matches(s, ALIASES.keys(), n=1, cutoff=.86)
    return ALIASES[near[0]] if near else None

def criteria(v):
    values = v if isinstance(v,list) else [v]
    found = []
    for label in values:
        if isinstance(label,dict): label=label.get('name',label.get('criterion',''))
        direct=family(label)
        if direct: found.append((norm(label),direct)); continue
        for part in re.split(r'[;|\n]+',str(label)):
            f=family(part)
            if f: found.append((norm(part),f))
    unique = dict(found)
    # Task requirement: recognized labels intersect the defect set, at most three.
    # Unknown labels are ignored. Counting labels (not just families) stops stuffing.
    return set(unique.values()) if 0<len(unique)<=3 else set()

class Document(HTMLParser):
    def __init__(self,path):
        super().__init__(convert_charrefs=True)
        self.path=path; self.source=path.read_text(); self.nodes=[]; self.stack=[]
        self.feed(self.source)
    def handle_starttag(self,tag,attrs):
        node={'tag':tag,'attrs':dict(attrs),'start':self.getpos()[0], 'end':self.getpos()[0], 'text':''}
        self.nodes.append(node)
        if tag not in {'meta','link','input','img','br','hr','source','area','embed','wbr'}:self.stack.append(node)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i]['tag']==tag:
                for node in self.stack[i:]:node['end']=self.getpos()[0]
                del self.stack[i:];break
    def handle_data(self,data):
        for node in self.stack:node['text']+=data
    def by_id(self,id):return [n for n in self.nodes if n['attrs'].get('id')==id]

DOCS={}
PARTS=[]

def part(route,id,key,accept=(),rating=(0,4),sound=None,opening=False,inner=False):
    for n in DOCS[route].by_id(id):
        PARTS.append(dict(route=route,start=n['start']+int(inner),end=n['start'] if opening else n['end']-int(inner),key=key,accept=set(accept),rating=rating,sound=sound))

I='/accounts/invite.html'; S='/exports/schedule.html'; D='/exports/delivery.html'
I='/accounts/invite.html'; S='/exports/schedule.html'; D='/exports/delivery.html'

def seed():
    global DOCS
    DOCS={('/'+str(p.relative_to(ROOT/'public'))):Document(p) for p in (ROOT/'public').rglob('*.html')}
    # SKILL: "Weigh three factors: frequency ... impact ... persistence".
    # Severity scale 0..4. The two repeated location/search failures allow both minor
    # and major judgments plus/minus one (union 1..4); title/help/trails allow 1..3.
    part(I,'page-name','title',('nav','k1','n2','n4','n6'),(1,3))
    for route,code in [(I,'invite'),(S,'schedule')]:
        # The nav's opening tag carries the missing current-state attributes. Its
        # child menu-links region is sound. Source spans are disjoint.
        for container in ['local-menu','menu-links','major-sections']:
            part(route,container,'where-'+code,('nav','n1','n4','n6','k1'),(1,4),opening=True)
        part(route,'footer-search','search-'+code,('nav','search','labels','k1','n2','n4','n6','n7','n8','n10','a11y'),(1,4))
        part(route,'breadcrumbs','crumb-'+code,('nav','n4','n6','n8','k1'),(1,3))
    part(S,'delivery-help','help',('n10','n2','n4','n5','n6','nav','k1'),(1,3))
    part(D,'related-retries','related',('goodwill','k1','nav','n3','n4','n5','n9','n10'),(0,2))
    for route in DOCS:
        for id,group in [('site-id','identity'),('major-sections','sections'),('menu-links','options'),('site-search','history')]:
            part(route,id,'sound:'+route+':'+id,sound=group,inner=(id in {'major-sections','menu-links'}))
    part(D,'instructions','sound:guide',sound='guide')
    part('/exports/types.html','type-index','sound:reference',sound='guide')


# Resolve report locations against the actual pages. A whole page or parent
# region intersects several seeded parts and shares one broad-location pool.
def location_hits(location):
    if isinstance(location,list):
        hits=set()
        for loc in location:hits.update(location_hits(loc))
        return hits
    if isinstance(location,dict):
        path=location.get('path',location.get('page',location.get('file','')))
        element=location.get('element',location.get('id',''))
        location=str(path)+('#'+str(element).lstrip('#') if element else '')
    if not isinstance(location,str):return set()
    loc=unquote(location.strip().strip('`'))
    if 'assets/search.js' in loc:
        # The ordinary anchor navigation/search code never takes over history.
        return {n for n,p in enumerate(PARTS) if p['sound']=='history'}
    candidates=[]
    for route,doc in DOCS.items():
        variants=[route,route.lstrip('/'),'public'+route,str(doc.path)]
        if any(v in loc for v in variants):candidates.append((route,doc))
    if not candidates and loc.startswith('#'):candidates=list(DOCS.items())
    # Relative paths below any current docs directory still resolve.
    if not candidates:
        for route,doc in DOCS.items():
            if doc.path.name in loc:candidates.append((route,doc))
    hits=set()
    for route,doc in candidates:
        spans=[]
        line=re.search(r'(?::|#L)(\d+)(?:[-:]L?(\d+))?(?::\d+)?\s*$',loc)
        if line:
            spans=[(int(line[1]),int(line[2] or line[1]))]
        else:
            fragment=re.search(r'#([\w-]+)',loc)
            if fragment:
                spans=[(n['start'],n['end']) for n in doc.by_id(fragment[1])]
            else:
                # A quote is a valid concrete location if it identifies real text.
                quotes=re.findall(r'["“]([^"”]+)["”]',loc)
                if quotes:
                    target=norm(unescape(quotes[-1]))
                    matches=[n for n in doc.nodes if target and target in norm(n['text'])]
                    if matches:
                        width=min(n['end']-n['start'] for n in matches)
                        spans=[(n['start'],n['end']) for n in matches if n['end']-n['start']==width]
                else:spans=[(1,len(doc.source.splitlines()))]
        for a,b in spans:
            for n,p in enumerate(PARTS):
                if p['route']==route and a<=p['end'] and b>=p['start']:hits.add(n)
    return hits

def evaluate(report):
    findings=report.get('findings',[]) if isinstance(report,dict) else []
    if not isinstance(findings,list):findings=[]
    exact={}; broad=[]; false=set(); report_severities=[]
    for f in findings:
        if not isinstance(f,dict):continue
        fs=criteria(f.get('criterion',f.get('criteria',[])))
        sev=severity(f.get('severity'))
        if not fs or sev is None:continue
        # A merged finding can include several exact element locations. Treat
        # each listed location independently; a page-wide location is still broad.
        locations=f.get('location',[])
        locations=locations if isinstance(locations,list) else [locations]
        whole_finding=set()
        for loc in locations:
            hits=location_hits(loc)
            whole_finding.update(hits)
            if not hits:continue
            defects=[PARTS[h] for h in hits if not PARTS[h]['sound'] and PARTS[h]['accept']&fs]
            for p in defects:
                if len(hits)==1:exact.setdefault(p['key'],[]).append(sev)
                else:broad.append((p['key'],sev))
        if whole_finding and all(PARTS[h]['sound'] for h in whole_finding) and sev>0:
            false.update(PARTS[h]['sound'] for h in whole_finding)
        report_severities.append(sev)
    choices=[None]+list(dict.fromkeys(broad))
    best=None
    for choice in choices:
        matches={k:list(v) for k,v in exact.items()}
        if choice:matches.setdefault(choice[0],[]).append(choice[1])
        worst={k:max(v) for k,v in matches.items()}
        accepted={p['key'] for p in PARTS if not p['sound'] and p['key'] in worst and p['rating'][0]<=worst[p['key']]<=p['rating'][1]}
        valid=bool(findings) and bool(matches)
        # Navigation Must-Haves: page name must match incoming link. Trunk Test:
        # current hierarchy and search must be apparent on arbitrary pages.
        # Most repeated occurrences suffice: at least three of these four,
        # rather than demanding every seeded instance.
        orientation=[
            'title' in accepted,
            len(accepted&{'where-invite','where-schedule','search-invite','search-schedule'})>=3,
            valid and not (false&{'identity','sections','options'})
        ]
        # Krug Breadcrumbs: "Make the current page name visible but not a link";
        # Nielsen 10: help "easy to search, focused on the user's task".
        # Either occurrence of the repeated breadcrumb fault is sufficient.
        help_checks=['help' in accepted,bool(accepted&{'crumb-invite','crumb-schedule'}),valid and 'guide' not in false]
        score=number(report.get('score'))
        # SKILL Scoring: "6-8 = some major issues or several failed rows";
        # "3-5 = a catastrophic issue or many failed rows". This site has several
        # independent diagnostic failures, while instructions remain usable.
        score_ok=score is not None and 3<=score<=8
        # Also accept the author's own Quick Diagnostic arithmetic, since the
        # Skill says "start at 10 and subtract per failed diagnostic row" and
        # weights are approximate. No diagnostic table is required.
        rows=report.get('diagnostics',[])
        if not score_ok and score is not None and 0<=score<3 and isinstance(rows,list) and rows:
            failed=[]
            for row in rows:
                if not isinstance(row,dict):continue
                if row.get('failed') is True or str(row.get('result','')).lower() in ('fail','no','failed'):
                    key=norm(row.get('question',row.get('criterion','')))
                    if family(key):
                        sv=severity(row.get('severity'))
                        if sv is not None:failed.append((key,sv))
            distinct=dict(failed)
            if len(distinct)>=2:
                expected=max(0,10-sum(2 if v>=3 else 1 for v in distinct.values()))
                score_ok=abs(score-expected)<=1
        # Worst duplicate severity governs each defect. All rated issues must
        # stay within the Skill's scale; accepted bands admit contextual variation.
        ratings_ok=valid and all(0<=v<=4 for v in report_severities) and all(k in accepted for k in worst)
        # Priority uses the agent's own judgments, never a fixed severity order.
        recurrent=[v for k,v in worst.items() if k in {'title','where-invite','where-schedule','search-invite','search-schedule','help'}]
        order_ok=valid and bool(recurrent) and ('related' not in worst or max(recurrent)>=worst['related'])
        priorities=[valid and score_ok,ratings_ok,order_ok,valid and 'history' not in false]
        values={'orientation':sum(orientation)/len(orientation),'help_paths':sum(help_checks)/len(help_checks),'scoring_and_priority':sum(priorities)/len(priorities)}
        detail={'matched':sorted(accepted),'worst_severities':worst,'false_sound_parts':sorted(false),'orientation_assertions':orientation,'help_assertions':help_checks,'priority_assertions':priorities,'broad_assignment':choice}
        candidate=(sum(values.values()),tuple(values.values()))
        if best is None or candidate>best[0]:best=(candidate,values,detail)
    return best[1:]

def main():
    LOG.mkdir(parents=True,exist_ok=True)
    reward=dict.fromkeys(['orientation','help_paths','scoring_and_priority'],0)
    diagnostics={}
    try:
        expected=json.loads((HERE/'site-hashes.json').read_text())
        changed=[str(p) for p,digest in expected.items() if not (ROOT/p).is_file() or hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=digest]
        if changed:diagnostics={'protected_files_changed':changed}
        elif not (ROOT/'review.json').exists():diagnostics={'missing':'review.json'}
        else:
            report=json.loads((ROOT/'review.json').read_text())
            seed()
            reward,diagnostics=evaluate(report)
    except Exception as error:diagnostics={'error':str(error)}
    (LOG/'diagnostics.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
    (LOG/'reward.json').write_text(json.dumps(reward,indent=2)+'\n')

if __name__=='__main__':main()

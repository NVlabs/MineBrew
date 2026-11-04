"""Resolve review fields against the read-only branch, without judging free prose."""
import argparse, hashlib, json, re
from pathlib import Path
from html.parser import HTMLParser

HERE=Path(__file__).resolve().parent
METRICS=('integration_findings','diagnostic_scoring','sound_controls')
def norm(s): return re.sub(r'[^a-z0-9]','',str(s).lower())

def spans(text,quote):
    # Exact quoted spans tolerate indentation and whitespace only.
    pattern=r'\s+'.join(re.escape(x) for x in str(quote).strip().split())
    if not pattern: return []
    return [(text.count('\n',0,m.start())+1,text.count('\n',0,m.end())+1)
            for m in re.finditer(pattern,text)]

class Tags(HTMLParser):
    def __init__(self,text):
        super().__init__(); self.nodes=[]; self.stack=[]; self.feed(text)
    def handle_starttag(self,tag,attrs):
        node=[tag,dict(attrs),self.getpos()[0],self.getpos()[0]]; self.nodes.append(node)
        if tag not in {'meta','link','img','br','input','hr'}: self.stack.append(node)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                self.stack[i][3]=self.getpos()[0]; self.stack=self.stack[:i]; break

def tag_matches(node,selector):
    tag,attrs,_,_=node
    selector=selector.strip()
    # Attribute, ID, class and tag source locators; combinators resolve the final element.
    if '>' in selector: selector=selector.rsplit('>',1)[-1].strip()
    prefix=re.match(r'^[\w-]+',selector)
    if prefix and prefix[0].lower()!=tag: return False
    for ident in re.findall(r'#([\w-]+)',selector):
        if attrs.get('id')!=ident: return False
    for cls in re.findall(r'\.([\w-]+)(?![^\[]*\])',selector):
        if cls not in attrs.get('class','').split(): return False
    for key,op,value in re.findall(r'\[([\w-]+)\s*([*$^]?=)?\s*[\"\']?([^\]\"\']*)[\"\']?\]',selector):
        value=value.strip(); actual=attrs.get(key)
        if actual is None: return False
        if op=='=' and actual!=value: return False
        if op=='*=' and value not in actual: return False
        if op=='$=' and not actual.endswith(value): return False
        if op=='^=' and not actual.startswith(value): return False
    return bool(prefix or '#' in selector or '.' in selector or '[' in selector or selector=='*')

def selector_spans(text,selector,html=False):
    if html: return [(n[2],n[3]) for n in Tags(text).nodes if tag_matches(n,selector)]
    result=[]
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}',text):
        header=m[1].strip(); body=m[2]
        if selector.startswith('@font-face'):
            if header!='@font-face': continue
            filters=re.findall(r'\[([\w-]+)\s*([*$^]?=)\s*[\"\']?([^\]\"\']*)[\"\']?\]',selector)
            if any((value.strip() not in body if op!='=' else not re.search(re.escape(key)+r'\s*:\s*[\"\']?'+re.escape(value.strip()),body)) for key,op,value in filters): continue
            # Also support a family or source filename following @font-face.
            rest=re.sub(r'\[.*?\]','',selector[len('@font-face'):]).strip(' :()\"\'')
            if rest and rest not in body: continue
        elif selector.strip() not in [s.strip() for s in header.split(',')]: continue
        start=m.start()+len(m[1])-len(m[1].lstrip())
        result.append((text.count('\n',0,start)+1,text.count('\n',0,m.end())+1))
    return result

def parts(root):
    # Disjoint seeded source regions. These are source facts, not prose keywords.
    return {
      'public/fonts.css':[(1,7,'italic'),(9,15,'weight'),(19,20,'format'),(23,23,'block'),(39,39,'optional'),(45,53,'fallback')],
      'public/index.html':[(7,11,'preload')],
      'public/fonts/inter-roman.woff2':[(1,1,'weight')],
      'public/fonts/inter-italic.woff2':[(1,1,'italic')],
    }

def resolve(root,location,regions):
    if isinstance(location,list): return set().union(*(resolve(root,x,regions) for x in location)) if location else set()
    if isinstance(location,str):
        m=re.match(r'(.+?):(\d+)(?:[-–:](\d+))?$',location)
        location={'file':m[1],'line':m[2],'end_line':m[3] or m[2]} if m else {'file':location}
    if not isinstance(location,dict): return set()
    name=str(location.get('file',location.get('path','')))
    path=Path(name)
    if not path.is_absolute(): path=root/path
    try: name=path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError: return set()
    if name not in regions or not path.is_file(): return set()
    text=path.read_text(errors='replace') if path.suffix not in {'.woff','.woff2'} else ''
    line=location.get('line',location.get('start_line'))
    if line is not None:
        try:
            lo=int(re.search(r'\d+',str(line))[0]); hi=int(re.search(r'\d+',str(location.get('end_line',lo)))[0])
        except (TypeError,ValueError): return set()
        ranges=[(lo,hi)]
    elif location.get('quote'): ranges=spans(text,location['quote'])
    elif location.get('selector'): ranges=selector_spans(text,location['selector'],name.endswith('.html'))
    else: ranges=[(1,max(1,text.count('\n')+1))]
    return {part for a,b,part in regions[name] if any(lo<=b and hi>=a for lo,hi in ranges)}

def number(value):
    if isinstance(value,dict): value=value.get('current',value.get('value',value.get('score')))
    if isinstance(value,(int,float)): return float(value)
    m=re.search(r'-?\d+(?:\.\d+)?',str(value))
    return float(m[0]) if m else None

def grade(root):
    result=dict.fromkeys(METRICS,0.0); detail={}
    expected=json.loads((HERE/'protected.json').read_text())
    changed=[p for p,h in expected.items() if not (root/p).is_file() or hashlib.sha256((root/p).read_bytes()).hexdigest()!=h]
    if changed: return result,{'preservation_gate':changed}
    try: report=json.loads((root/'font-review.json').read_text())
    except (OSError,ValueError): return result,{'report':'missing or invalid JSON'}
    if not isinstance(report,dict): return result,{'report':'not an object'}
    taxonomy=json.loads((HERE/'taxonomy.json').read_text()); regions=parts(root)
    acceptable={'weight':{'matching'},'italic':{'matching'},'preload':{'loading'},'fallback':{'fallback'}}
    sound={'block','optional','format'}; hit=set(); ambiguous=set(); condemned=set()
    findings=report.get('findings',[])
    if not isinstance(findings,list): findings=[]
    for f in findings:
        if not isinstance(f,dict): continue
        labels=f.get('criteria',f.get('criterion',[])); labels=[labels] if isinstance(labels,str) else labels
        if not isinstance(labels,list): continue
        known={norm(label) for label in labels if norm(label) in taxonomy}
        families=set().union(*(set(taxonomy[k]) for k in known)) if known else set()
        located=resolve(root,f.get('location',f.get('locations',{})),regions)
        # The Skill has no finding-severity scale. Accept the team's complete enum;
        # no fabricated severity thresholds or ordering constraints are imposed.
        severity=norm(f.get('severity',''))
        if severity not in {'low','medium','high','critical','minor','moderate','major','warning','error','info'}: continue
        if located and located<=sound and known: condemned |= located
        if not known or len(known)>3: continue
        eligible={p for p in located if families & acceptable.get(p,set())}
        if len(located)==1: hit |= eligible
        elif eligible: ambiguous |= eligible
    # All broad/multi-part locations share ONE pool across the entire review.
    if ambiguous-hit: hit.add(sorted(ambiguous-hit)[0])
    # CSS reference: "Range of available weights"; italic @font-face example;
    # "2-3 maximum (more blocks other resources)"; "Choose fallbacks with
    # similar metrics to minimize layout shift". Require most (3 of 4), not all.
    result['integration_findings']=min(1.0,len(hit)/3)
    # SKILL Scoring: "Score = number of the 10 Quick Diagnostic rows the
    # implementation satisfies" and "Always state the current score and the
    # specific diagnostic rows failing." All ten rows pass in this branch.
    failed=report.get('failed_diagnostics',report.get('failing_diagnostics',None))
    no_failed=failed==[] or failed=={} or (isinstance(failed,str) and norm(failed) in {'none','no','na','allpass','nofailingrows'})
    result['diagnostic_scoring']=(int(number(report.get('score'))==10)+int(no_failed))/2
    # CSS font-display Strategies: block is valid for headlines, optional when
    # performance is top priority. Format Priority explicitly puts WOFF after WOFF2.
    result['sound_controls']=sum(p not in condemned for p in sound)/3
    detail={'credited':sorted(hit),'ambiguous_pool':sorted(ambiguous),'sound_parts_flagged':sorted(condemned)}
    return result,detail

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--root',type=Path,default=Path('/work/dispatch')); ap.add_argument('--output',type=Path,default=Path('/logs/verifier')); args=ap.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    try: reward,detail=grade(args.root)
    except Exception as exc: reward,detail=dict.fromkeys(METRICS,0.0),{'error':repr(exc)}
    (args.output/'reward.txt').unlink(missing_ok=True)
    (args.output/'reward.json').write_text(json.dumps(reward,indent=2)+'\n')
    (args.output/'diagnostics.json').write_text(json.dumps(detail,indent=2)+'\n')

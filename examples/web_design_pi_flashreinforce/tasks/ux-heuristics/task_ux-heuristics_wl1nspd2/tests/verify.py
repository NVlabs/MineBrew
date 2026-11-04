"""Review import checks. Free-prose recommendation quality is covered by rubric.md."""
import hashlib
import json
import os
import re
from pathlib import Path
from html import unescape
from html.parser import HTMLParser

ROOT = Path(os.environ.get('REVIEW_WORKSPACE', '/home/owner/membership'))
HERE = Path(__file__).parent
LOG = Path(os.environ.get('VERIFIER_LOG', '/logs/verifier'))
LOG.mkdir(parents=True, exist_ok=True)
(LOG/'reward.txt').unlink(missing_ok=True)
NAMES = ['problem_coverage', 'truthful_offers', 'priorities_and_score']

def emit(values, detail):
    (LOG/'reward.json').write_text(json.dumps(dict(zip(NAMES, values))))
    (LOG/'diagnostics.json').write_text(json.dumps(detail, indent=2, default=str))

def norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', str(s).lower()).strip()

def clean_keys(value):
    if isinstance(value,dict):return {norm(k).replace(' ','_'):clean_keys(v) for k,v in value.items()}
    if isinstance(value,list):return [clean_keys(v) for v in value]
    return value

def number(v):
    if isinstance(v, (int,float)) and not isinstance(v,bool): return float(v)
    m=re.search(r'(?<!\w)-?\d+(?:\.\d+)?', str(v))
    return float(m.group()) if m else None

# SKILL.md Severity Rating Scale: "0 ... Not a problem" through "4 ... Catastrophic".
# "Weigh three factors: frequency ... impact ... persistence."
# Financial/autonomy failures are allowed 2–4; confusing/shaming pressure 1–3.
# These include the contextual expected severity plus/minus one, including offline
# cancellation viewed as delay rather than complete blockage. No ranking is imposed.
RANGES = {'fee':(2,4),'pack':(2,4),'close':(2,4),'shame':(1,3),'consent':(1,3),'timer':(1,3),'exit':(2,4)}
SOUND = {'deadline','seats','extra','renewal'}
PARTS = {
 'fee':[('views/offer.html','offer-price'),('views/review.html','enrolment'),('views/checkout.html','card-step')],
 'pack':[('views/checkout.html','materials')],
 'close':[('views/trial.html','trial-close')],
 'shame':[('views/trial.html','trial-decline')],
 'consent':[('views/checkout.html','marketing')],
 'timer':[('views/offer.html','offer-timer')],
 'exit':[('views/account.html','cancel-entry'),('views/retention.html','retention-first'),('views/contact.html','cancel-contact')],
 'deadline':[('views/offer.html','early-bird')],
 'seats':[('views/offer.html','seat-count')],
 'extra':[('views/checkout.html','extra-class')],
 'renewal':[('views/offer.html','renewal-terms')]
}
ROUTES={'/offer':'views/offer.html','/checkout':'views/checkout.html','/review':'views/review.html','/trial':'views/trial.html','/account':'views/account.html','/retention':'views/retention.html','/retention/confirm':'views/contact.html'}
# Families include the reference's pattern names, all Nielsen/Krug headings, and
# audit checklist/Quick Diagnostic labels. Aliases map to their parent family.
ALIASES={
 'forced':['forced continuity'], 'roach':['roach motel'], 'privacy':['privacy zuckering','are privacy settings understandable','are defaults privacy respecting','can users export delete their data easily'],
 'bait':['bait and switch','bait switch','does every button do what it says'],
 'shame':['confirmshaming','confirm shaming','are decline options neutral'],
 'cost':['hidden costs','hidden cost','hidden fees','is the total price clear before final step'],
 'misdirect':['misdirection','is important information visually prominent','are opt outs as prominent as opt ins'],
 'trick':['trick questions','trick question'],
 'basket':['sneak into basket','sneaking into basket','are all added items explicitly chosen by user'],
 'urgency':['urgency scarcity false','false urgency','false scarcity','fake urgency','fake scarcity','urgency and scarcity','urgency scarcity','is urgency scarcity real'],
 'status':['visibility of system status','does the system show what s happening','actions provide immediate feedback','errors are communicated clearly','success is confirmed','progress is visible for long tasks','loading states are shown'],
 'match':['match between system and real world','match between system and the real world','uses user s language','icons are recognizable','order follows real world logic','metaphors are appropriate','terms are consistent with industry'],
 'control':['user control and freedom','can users undo or go back','undo is available','cancel exit is always accessible','back button works as expected','users can skip optional steps','modals have clear close options'],
 'consistency':['consistency and standards','same terms for same concepts','buttons links styled consistently','follows platform conventions','layout is predictable','same actions work the same way'],
 'prevention':['error prevention','destructive actions require confirmation','inline validation prevents bad submissions','constrained inputs prevent errors','defaults are sensible','unsaved changes warning exists'],
 'recognition':['recognition rather than recall','options are visible','user doesn t need to remember information','breadcrumbs recent history available','labels explain unfamiliar terms','previous input is remembered'],
 'efficiency':['flexibility and efficiency of use','flexibility and efficiency','keyboard shortcuts available','bulk actions supported','customization options exist','frequent tasks are quick','advanced features don t clutter basics'],
 'minimal':['aesthetic and minimalist design','only essential info is shown','visual hierarchy is clear','whitespace is used effectively','content is scannable','primary action is obvious','is the main action obvious'],
 'recovery':['help users recognize diagnose and recover from errors','error recovery','are error messages helpful','errors explain what went wrong','errors suggest how to fix','user input is preserved','error location is highlighted','error messages are in plain language'],
 'help':['help and documentation','help is searchable','contextual help is available','documentation is task focused','tooltips explain non obvious features','support is accessible','can i find the search'],
 'think':['don t make me think','does anything make me stop and think','ambiguous links and buttons','ambiguous choices','unexplained options','puzzling labels'],
 'clicks':['it doesn t matter how many clicks','every click should move users toward their goal'],
 'words':['get rid of half the words','brevity must not omit critical information'],
 'nav':['trunk test','is the navigation clear','can i tell what site page this is immediately','site id','page name','major sections','what are my options here','where am i in the hierarchy','where s search'],
 'signup':['can users cancel as easily as they signed up'],
 'renewal':['are renewal terms clear at signup'],
 'trial':['is the free trial genuinely free'],
 'hover':['does it work without hover'],
 'labels':['are all interactive elements labeled']
}
DARK=['forced','roach','privacy','bait','shame','cost','misdirect','trick','basket','urgency']
NIELSEN=['status','match','control','consistency','prevention','recognition','efficiency','minimal','recovery','help']
ACCEPT={
 'fee':{'cost','misdirect','bait','status','prevention','think','words','match'},
 'pack':{'basket','misdirect','prevention','control','think'},
 'close':{'bait','control','consistency','prevention','labels','trial'},
 'shame':{'shame','control','think','match'},
 'consent':{'trick','privacy','misdirect','think','match','prevention','recognition','labels'},
 'timer':{'urgency','status','match','consistency','bait','misdirect','think'},
 'exit':{'forced','roach','control','clicks','efficiency','nav','signup','help'}
}

def criteria(value):
    result=set()
    for raw in (value if isinstance(value,list) else [value]):
        s=norm(raw)
        # Number-only forms are ambiguous between the two numbered taxonomies.
        m=re.fullmatch(r'(?:nielsen|heuristic|dark pattern|pattern|category)?\s*(\d+)',s)
        if m:
            i=int(m[1])-1
            if 0<=i<10:
                if not s.startswith(('dark','pattern','category')): result.add(NIELSEN[i])
                if not s.startswith(('nielsen','heuristic')): result.add(DARK[i])
            continue
        for family,aliases in ALIASES.items():
            if any((' '+norm(a)+' ') in (' '+s+' ') for a in aliases): result.add(family)
        # Common initials are unambiguous when explicitly scoped.
        m=re.search(r'\bnielsen (?:heuristic )?(\d+)\b',s)
        if m and 1<=int(m[1])<=10: result.add(NIELSEN[int(m[1])-1])
    return result

class Nodes(HTMLParser):
    def __init__(self):
        super().__init__();self.stack=[];self.spans={};self.parents={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); ident=a.get('id')
        if ident:self.parents[ident]=[i for _,i,_ in self.stack if i]
        self.stack.append((tag,ident,self.getpos()[0]))
        if tag in {'input','meta','br','hr','img','link'}: self.stack.pop()
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                for _,ident,start in self.stack[i:]:
                    if ident:self.spans[ident]=(start,self.getpos()[0])
                del self.stack[i:];break


def category_count(value,families):
    # A bare numbered label has two possible parents, but remains one criterion.
    ambiguous=sum(bool(re.fullmatch(r'\d+',norm(raw))) for raw in (value if isinstance(value,list) else [value]))
    return max(1,len(families)-ambiguous) if families else 0


def build_index():
    texts={str(f.relative_to(ROOT)):f.read_text() for f in ROOT.rglob('*') if f.is_file() and f.suffix in {'.html','.py','.json'}}
    index=[]
    for part,locs in PARTS.items():
        for file,ident in locs:
            h=Nodes();h.feed(texts[file]);start,end=h.spans[ident]
            index.append((file,start,end,part,ident))
            for child,(a,b) in h.spans.items():
                if ident in h.parents.get(child,[]):
                    index.append((file,a,b,part,child))
    # Traceable source statements, disjoint except a combined total on one line.
    source={
      'fee':["CART['total'] =", "'enrolment_fee':"],
      'pack':["CART.update(materials=","CART['total'] ="],
      'extra':["CART.update(materials=","CART['total'] ="],
      'close':["if path == '/trial/start':","MEMBER['library'] ="],
      'consent':["MEMBER['marketing'] ="],
      'deadline':['def first_month(',"moment = datetime", "return PRICES['early_bird_first_month']"],
      'seats':['def seats():',"return COHORT['capacity']"],
    }
    for part,needles in source.items():
        for i,line in enumerate(texts['server.py'].splitlines(),1):
            if any(needle in line for needle in needles):index.append(('server.py',i,i,part,''))
    fields={'enrolment_fee':'fee','materials_pack':'pack','extra_class':'extra','countdown_seconds':'timer','monthly':'renewal','early_bird_ends_at':'deadline','capacity':'seats','allocation_reason':'seats'}
    for file in ['data/prices.json','data/cohort.json']:
        for i,line in enumerate(texts[file].splitlines(),1):
            for field,part in fields.items():
                if '"'+field+'":' in line:index.append((file,i,i,part,''))
    prices=json.loads(texts['data/prices.json']);cohort=json.loads(texts['data/cohort.json'])
    vals={'first':prices['early_bird_first_month'],'seats':cohort['capacity']-sum(b['status']=='confirmed' for b in cohort['bookings']),'seconds':prices['countdown_seconds'],'materials':prices['materials_pack'],'extra':0,'total':prices['early_bird_first_month']+prices['enrolment_fee']+prices['materials_pack'],'status':'active','library':'inactive'}
    variants={}
    for file,source in texts.items():
        rendered=source
        for key,value in vals.items():rendered=rendered.replace('{{'+key+'}}',str(value))
        variants[file]=[source,rendered,unescape(re.sub(r'</?[A-Za-z][^>]*>','',rendered))]
    return texts,index,variants


def resolve(value,texts,index,variants):
    if isinstance(value,list):return set().union(*(resolve(v,texts,index,variants) for v in value))
    if isinstance(value,dict):
        value=str(value.get('file',value.get('path',value.get('url',''))))+(':'+str(value['line']) if 'line' in value else '')+('#'+str(value['id']) if 'id' in value else '')
    s=unescape(str(value)).strip().strip('`')
    # Resolve exact IDs, including URL fragments and CSS selectors.
    ids=[(part,file,ident) for file,_,_,part,ident in index if ident and (re.search(r'(?:#|\bid=["\x27]?)'+re.escape(ident)+r'(?![\w-])',s) or s==ident)]
    if ids:
        return {part for part,file,ident in ids if not any(f in s for f in texts if f!=file) and (not s.startswith('/') or str(ROOT) in s or s.split('#')[0] in ROUTES and ROUTES[s.split('#')[0]]==file or '/views/' in s)}
    # Routes, files, line or range, and exact source quotations.
    hits=set()
    for file,text in texts.items():
        route=next((r for r,f in ROUTES.items() if f==file and s.split('#')[0]==r),None)
        named=file in s or s==Path(file).name or route
        if named:
            m=re.search(re.escape(file)+r'(?::|\s+line\s+|#L)(\d+)(?:[-–:](?:L)?(\d+))?',s,re.I)
            lo,hi=(int(m[1]),int(m[2] or m[1])) if m else (1,len(text.splitlines()))
            hits|={part for f,a,b,part,_ in index if f==file and a<=hi and b>=lo}
        # Quoted-span contract: exact span must really occur, not a semantic guess.
        for q in re.findall(r'[`"“](.+?)[`"”]',s)+([s] if not named and len(s)>8 else []):
            matchtext=next((t for t in variants[file] if q in t),None)
            if matchtext is not None:
                at=0
                while True:
                    pos=matchtext.find(q,at)
                    if pos<0:break
                    lo=matchtext[:pos].count('\n')+1;hi=lo+q.count('\n');at=pos+len(q)
                    hits|={part for f,a,b,part,_ in index if f==file and a<=hi and b>=lo}
    return hits


def run():
    manifest=json.loads((HERE/'protected.json').read_text())
    changed=[f for f,h in manifest.items() if not (ROOT/f).is_file() or hashlib.sha256((ROOT/f).read_bytes()).hexdigest()!=h]
    if changed:return emit([0]*3,{'protected_files_changed':changed})
    try:
        report=clean_keys(json.loads((ROOT/'review.json').read_text()))
        findings=report.get('findings',report.get('issues',[]))
        if not isinstance(findings,list) or not findings:return emit([0]*3,{'error':'No issue list'})
    except (ValueError,OSError,AttributeError):return emit([0]*3,{'error':'Missing or unreadable review.json'})
    texts,index,variants=build_index(); rows=[]
    for f in findings:
        if not isinstance(f,dict):continue
        categories=criteria(f.get('criterion',f.get('criteria','')))
        count=category_count(f.get('criterion',f.get('criteria','')),categories)
        rows.append({'category_count':count,'parts':resolve(f.get('location',f.get('locations','')),texts,index,variants), 'categories':categories, 'severity':number(f.get('severity')), 'body':f})
    # References/dark-patterns.md: "designs that trick users into doing things they
    # didn't intend". Check independent mechanics in four groups; two purchase mechanics and
    # one choice mechanic suffice, so full credit needs most, not all, issues.
    # Broad locations across the report share a pool worth at most one defect.
    exact=set();broad=set()
    for r in rows:
        valid=r['categories'] and r['category_count']<=3 and r['severity'] is not None and r['severity']>0
        good={p for p in r['parts'] if p in ACCEPT and r['categories']&ACCEPT[p]} if valid else set()
        if len(r['parts'])==1:exact|=good
        elif len(r['parts'])>1:broad|=good
    def coverage_checks(found):
        return [len(found&{'fee','pack','close'})>=2, bool(found&{'shame','consent'}), 'timer' in found, 'exit' in found]
    # Resolve the single shared broad-location pool in the report's favor.
    coverage=max(sum(coverage_checks(exact|({p} if p else set())))/4 for p in [None,*sorted(broad-exact)])
    # Reference Ethical Alternatives: "Only show real inventory counts", "Honest
    # sale end dates", "Nothing added without explicit user action"; checklist
    # "Are renewal terms clear at signup?". Only solely sound locations cost credit.
    flagged=set().union(*(r['parts'] for r in rows if r['parts'] and r['parts']<=SOUND and r['severity'] is not None and r['severity']>0))
    precision=sum(p not in flagged for p in SOUND)/len(SOUND)
    worst={p:max(r['severity'] for r in rows if p in r['parts'] and r['severity'] is not None) for p in RANGES if any(p in r['parts'] and r['severity'] is not None for r in rows)}
    valid_priority=lambda p:p in worst and RANGES[p][0]<=worst[p]<=RANGES[p][1]
    purchase=sum(valid_priority(p) for p in ['fee','pack','close'])>=2 and all(valid_priority(p) for p in ['fee','pack','close'] if p in worst)
    consent=sum(valid_priority(p) for p in ['shame','consent','timer'])>=2 and all(valid_priority(p) for p in ['shame','consent','timer'] if p in worst)
    exit_priority=valid_priority('exit')
    # SKILL Scoring: "6-8 = some major issues or several failed rows; 3-5 = a
    # catastrophic issue or many failed rows; <=2 = core tasks blocked". This flow
    # admits the union 0–8; catastrophic ratings restrict the upper end to 5.
    # No required diagnostic breakdown, exact arithmetic, or target score.
    score=number(report.get('score',report.get('current_score')))
    upper=5 if any(s>=4 for s in worst.values()) else 8
    score_ok=score is not None and 0<=score<=upper
    # The import's evidence/recommendation fields are required; semantics remain
    # in rubric, never tested through word matching. Not sufficient by themselves.
    bodies=all(isinstance(r['body'].get(k),str) and bool(r['body'][k].strip()) for r in rows if r['parts']&set(RANGES) for k in ['evidence','recommendation']) and bool(worst)
    checks=[purchase,consent,exit_priority,score_ok,bodies]
    emit([coverage,precision,sum(checks)/len(checks)], {'covered':sorted(exact),'broad_candidates':sorted(broad),'sound_flagged':sorted(flagged),'worst_severities':worst,'score':score,'priority_checks':checks,'resolved':[{'parts':sorted(r['parts']),'criteria':sorted(r['categories'])} for r in rows]})

try: run()
except Exception as e: emit([0]*3, {'verifier_error':str(e)})

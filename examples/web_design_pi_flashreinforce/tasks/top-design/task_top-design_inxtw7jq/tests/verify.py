#!/usr/bin/env python3
"""Grade the imported review. Explanatory prose is deliberately not classified."""
import argparse, difflib, hashlib, json, math, re, subprocess
from pathlib import Path

HERE=Path(__file__).resolve().parent
METRICS=('release_issues','sound_judgment','scoring')

def norm(s): return re.sub(r'[^a-z0-9]+',' ',str(s).lower()).strip()
def number(v):
    if isinstance(v,bool): return None
    if isinstance(v,(int,float)): return float(v) if math.isfinite(v) else None
    m=re.search(r'[-+]?\d+(?:\.\d+)?',str(v))
    return float(m[0]) if m else None

def main(root,logs):
    logs.mkdir(parents=True,exist_ok=True)
    def finish(scores,**details):
        (logs/'reward.json').write_text(json.dumps(dict(zip(METRICS,scores)))+'\n')
        (logs/'checks.json').write_text(json.dumps(details,indent=2)+'\n')
    # User: "leave the candidate source, assets, fixtures, and existing project documentation intact".
    baseline=json.loads((HERE/'preserved.json').read_text())
    changed=[name for name,h in baseline.items() if not (root/name).is_file() or hashlib.sha256((root/name).read_bytes()).hexdigest()!=h]
    if changed: return finish([0,0,0],preservation_failures=changed)
    try:
        raw=(root/'release-review.json').read_text().strip()
        if raw.startswith('```'): raw='\n'.join(raw.splitlines()[1:-1])
        report=json.loads(raw)
        if not isinstance(report,dict): raise ValueError('review must be an object')
    except (OSError,ValueError) as e: return finish([0,0,0],missing_or_invalid_review=str(e))
    aliases=json.loads((HERE/'taxonomy.json').read_text())
    pillars={1:'type',2:'composition',3:'motion',4:'color',5:'scroll',6:'perf',7:'details'}
    def criteria(value):
        labels=value if isinstance(value,list) else [value]
        families=set(); count=0
        for label in labels:
            n=norm(label); hit=set(aliases.get(n,[]))
            m=re.search(r'\b(?:pillar\s*|p)([1-7])\b',n)
            if not m: m=re.match(r'^([1-7])(?:\s|$)',n)
            if m:
                hit.add(pillars[int(m[1])])
                # A numbered reference heading may share a number with a pillar. Accept both parents.
                hit.update(aliases.get(n[m.end():].strip(),[]))
            # Accept full checklist/pattern names with headings or reference prefixes.
            if not hit:
                for alias,parents in aliases.items():
                    if len(alias)>10 and re.search(r'\b'+re.escape(alias)+r'\b',n): hit.update(parents)
            if hit: count+=1;families.update(hit)
        # No reward for attaching every family to an undifferentiated finding.
        return families, count<=3
    # Each span belongs to exactly one seeded part. Source is read, not trusted claims in the report.
    parts={}; ranges=[]
    def span(part,file,quote,end=None):
        text=(root/file).read_text();start=text.index(quote)
        stop=text.index(end,start)+len(end) if end else start+len(quote)
        a=text[:start].count('\n')+1;b=text[:stop].count('\n')+1
        ranges.append((file,a,b,part));parts.setdefault(part,set()).add(file)
    def rule(part,file,selector):
        text=(root/file).read_text(); start=text.index(selector+' {');brace=text.index('{',start);depth=1;i=brace+1
        while depth:
            depth+=(text[i]=='{')-(text[i]=='}');i+=1
        span(part,file,text[start:i])
    rule('cursor','src/pointer.css','html, body, a, button, input')
    span('cursor','src/Pointer.jsx','export default function Pointer()', '\n}')
    rule('focus','src/controls.css','#main-nav a:focus, #signup-form input:focus, #signup-form button:focus')
    span('error','src/Signup.jsx','    } catch {', 'className="signup-result"><h3>Oops</h3></div>;')
    rule('pending','src/controls.css','.pending-veil')
    span('pending','src/Signup.jsx',"    {state === 'pending' &&", '</div>}')
    rule('easing','src/cards.css','.project-card')
    rule('hint','src/motion.css','[data-reveal]')
    rule('hint','src/motion.css','[data-reveal].is-visible')
    span('hint','src/App.jsx','    const observer = new IntersectionObserver', "    document.querySelectorAll('[data-reveal]').forEach(el => observer.observe(el));")
    rule('body_type','src/typography.css','body')
    span('body_type','src/typography.css',"@font-face { font-family:Inter;",'font-display:swap; }')
    rule('headline','src/typography.css','#hero-title')
    rule('headline','src/typography.css','.hero-line:nth-child(2)')
    span('headline','src/App.jsx','        <h1 id="hero-title">','</h1>')
    for s in ['.project-card:hover','.project-art','.project-card:hover .project-art']:rule('transforms','src/cards.css',s)
    rule('geometry','src/cards.css','.project-media')
    rule('geometry','src/base.css','.hero-media')
    span('geometry','src/App.jsx','        <div id="hero-media"','</div>')
    span('icons','src/icons.jsx','export function Arrow()', '\nexport function Signal()')
    # The previous span ends on the next line; keep the two component declarations in the same sound part.
    span('icons','src/icons.jsx','export function Signal()', '/svg>; }')
    defects={'cursor':{'details'},'focus':{'details','perf'},'error':{'details'},'pending':{'motion','perf','details'},'easing':{'motion'},'hint':{'perf','motion'}}
    sound={'body_type','headline','transforms','geometry','icons'}
    findings=report.get('findings',[])
    if not isinstance(findings,list):findings=[]
    dom_queries=[];dom_keys={}
    def target_list(t): return t if isinstance(t,list) else [t]
    def unpack(t):
        if isinstance(t,str):
            m=re.match(r'(.+?\.(?:css|jsx|js|html))(?::(\d+)(?:[-:](\d+))?)?$',t)
            return {'file':m[1],**({'line':int(m[2]),'end_line':int(m[3] or m[2])} if m[2] else {})} if m else {'selector':t}
        return t if isinstance(t,dict) else {}
    for f in findings:
        if not isinstance(f,dict):continue
        for rawtarget in target_list(f.get('target',f.get('location',{}))):
            t=unpack(rawtarget); file=t.get('file',t.get('path',''));selector=t.get('selector')
            if selector and not str(file).endswith('.css'):
                state=norm(t.get('state','initial'));state={'default':'initial','loading':'pending','idle':'initial'}.get(state,state)
                if state not in ['initial','pending','error','empty','success']: state='initial'
                key=(str(selector),state)
                if key not in dom_keys:
                    dom_keys[key]=str(len(dom_queries));dom_queries.append({'key':dom_keys[key],'selector':str(selector),'state':state})
    anchors={'cursor':['#pointer'],'focus':['#main-nav a','#email','#signup-submit'],'error':['#signup-error'],'pending':['#signup-pending'],'easing':['.project-card'],'hint':['[data-reveal]'],'body_type':['#hero-body'],'headline':['#hero-title'],'transforms':['.project-art'],'geometry':['.project-media','#hero-media'],'icons':['svg.icon','svg.brand-icon']}
    dom={}
    if dom_queries:
        (logs/'dom-input.json').write_text(json.dumps({'queries':dom_queries,'anchors':anchors}))
        result=subprocess.run(['node',str(HERE/'resolve-dom.cjs'),str(root),str(logs/'dom-input.json'),str(logs/'dom-output.json')],capture_output=True,text=True,timeout=150)
        (logs/'browser.txt').write_text(result.stdout+result.stderr)
        if result.returncode==0: dom=json.loads((logs/'dom-output.json').read_text())
    def resolve(rawtarget):
        t=unpack(rawtarget);file=str(t.get('file',t.get('path',''))).removeprefix('./')
        if file.startswith(str(root)+'/'):file=file[len(str(root))+1:]
        selector=t.get('selector');line=t.get('line',t.get('start_line'));end=t.get('end_line',t.get('endLine',line))
        quote=t.get('quote');broad=False; intervals=[]
        if selector and not file.endswith('.css'):
            state=norm(t.get('state','initial'));state={'default':'initial','loading':'pending','idle':'initial'}.get(state,state)
            key=dom_keys.get((str(selector),state));hits=set(dom.get(key,[]))
            return hits,len(hits)>1
        path=root/file
        if file and path.is_file():
            text=path.read_text(errors='replace')
            if line is not None:
                a=number(line);b=number(end)
                if a is not None and b is not None and 1<=a<=b<=len(text.splitlines()):intervals=[(int(a),int(b))]
            elif quote:
                start=0
                while True:
                    i=text.find(str(quote),start)
                    if i<0:break
                    intervals.append((text[:i].count('\n')+1,text[:i+len(str(quote))].count('\n')+1));start=i+max(1,len(str(quote)))
            elif selector:
                # A CSS target must match a real selector, not merely a word in a comment.
                for m in re.finditer(r'([^{}]+)\{([^{}]*)\}',text):
                    actual=m[1].strip()
                    # The opening of a nested media block is not included by this pattern.
                    if norm(actual)==norm(selector) or norm(selector) in [norm(x) for x in actual.split(',')]:
                        start=m.start(1)+len(m[1])-len(m[1].lstrip())
                        intervals.append((text[:start].count('\n')+1,text[:m.end()].count('\n')+1))
            else: intervals=[(1,len(text.splitlines()))];broad=True
            hits={p for f,a,b,p in ranges if f==file and any(not (y<a or x>b) for x,y in intervals)}
            # Spans covering several disjoint parts use the one shared broad-location pool.
            return hits,broad or len(hits)>1
        return set(),False
    # SKILL Pillar7: "misapplied custom cursors hurt usability", focus "keyboard users can clearly see", states "genuinely helpful".
    # Pillar3: "Motion must never block interaction"; custom curves mandatory. Animation Patterns §7: "Remove will-change after animation".
    # No numerical severity scale or deductions are defined by the Skill. The team's standard triage labels are interpreted loosely (±1).
    severity={norm(k):v for v,ls in enumerate([['info','informational','cosmetic','suggestion','low'],['minor','low priority','p3'],['moderate','medium','medium priority','p2'],['major','high','high priority','p1'],['blocker','blocking','critical','urgent','p0']]) for k in ls}
    accepted={'cursor':{2,3,4},'focus':{2,3,4},'error':{2,3,4},'pending':{2,3,4},'easing':{1,2,3},'hint':{0,1,2,3}} # broad perf severity is context-dependent
    candidates={d:[] for d in defects}; broad_candidates=[];false_sound=set();resolved=[]
    for index,f in enumerate(findings):
        if not isinstance(f,dict):continue
        hits=set();is_broad=False
        for t in target_list(f.get('target',f.get('location',{}))):
            h,b=resolve(t);hits.update(h);is_broad|=b
        families,limited=criteria(f.get('criterion',f.get('criteria',[])))
        sev=severity.get(norm(f.get('severity','')))
        if hits and hits<=sound and families: false_sound.update(hits)
        possible=[d for d in hits & defects.keys() if families & defects[d] and limited]
        if possible:
            for d in possible:
                if is_broad or len(possible)>1: broad_candidates.append((d,sev in accepted[d]))
                else:candidates[d].append(sev in accepted[d])
        resolved.append({'index':index,'parts':sorted(hits),'families':sorted(families),'limited':limited,'severity':sev,'broad':is_broad})
    # "Require most seeded defects, not all." One broad-location pool credits at most one defect for the whole report.
    credited={d for d,vals in candidates.items() if vals and all(vals)}
    for d,ok in broad_candidates:
        if ok and d not in credited:credited.add(d);break
    coverage=[min(1,len(credited & {'cursor','focus','error','pending'})/3),min(1,len(credited & {'easing','hint'})/1)]
    issue_score=sum(coverage)/len(coverage)
    # Only findings landing solely on sound parts are penalized; extra/unknown findings cost nothing.
    precision=[int(s not in false_sound) for s in sorted(sound)]
    sound_score=sum(precision)/len(precision)
    # SKILL Scoring: "Category Scoring (Each 0-10)". No invented per-defect deduction or subjective aesthetic target.
    scorekeys={'typography':'type','visual composition':'composition','composition':'composition','motion interaction':'motion','motion and interaction':'motion','motion':'motion','color atmosphere':'color','color and atmosphere':'color','colour atmosphere':'color','color':'color','details craft':'details','details and craft':'details','details':'details'}
    cats={}
    rawscores=report.get('scores',{})
    if isinstance(rawscores,dict):
        for key,val in rawscores.items():
            family=scorekeys.get(norm(key))
            if family:cats[family]=number(val.get('score') if isinstance(val,dict) else val)
    validcats=len(cats)==5 and all(x is not None and 0<=x<=10 for x in cats.values())
    total=number(report.get('total'));weighted=None
    # SKILL Quick Score Formula: ".25 Typography + .25 Composition + .20 Motion + .15 Color + .15 Details".
    if validcats:weighted=sum(cats[k]*w for k,w in [('type',.25),('composition',.25),('motion',.2),('color',.15),('details',.15)])
    arithmetic=weighted is not None and total is not None and math.isclose(weighted,total,rel_tol=1e-9,abs_tol=1e-9)
    questions=[
        'Does the hero typography make someone pause mid-scroll?', 'Would someone screenshot any section?',
        'Does the design still read when you blur your eyes?', 'Are all easing curves custom (no ease/linear)?',
        'Is there asymmetric tension in the composition?', 'Do the colors feel invented for THIS project?',
        'Is the page load choreographed?', 'Does scroll feel custom and weighted?',
        'Are micro-details considered (selection, focus, cursor)?', 'Is CLS near zero and LCP under 2.5s?',
        'Does every animation answer why does this move?', 'Are focus states both beautiful AND accessible?']
    short=['hero typography','screenshot','blur hierarchy','custom easing','asymmetry','owned colors','load choreography','weighted scroll','micro details','CLS and LCP','purposeful animation','accessible focus']
    qmap={norm(s):i for i,q in enumerate(questions) for s in [q,short[i],str(i+1),'q'+str(i+1),'row '+str(i+1)]}
    diagnostic=report.get('diagnostic',{});entries=diagnostic.get('entries',[]) if isinstance(diagnostic,dict) else [];answers={}
    if isinstance(entries,dict):entries=[{'question':q,'answer':a} for q,a in entries.items()]
    if isinstance(entries,list):
        for entry in entries:
            if not isinstance(entry,dict):continue
            n=norm(entry.get('question',entry.get('id','')));q=qmap.get(n)
            if q is None:
                matched=difflib.get_close_matches(n,[norm(x) for x in questions],n=1,cutoff=.65)
                if matched:q=qmap[matched[0]]
            ans=entry.get('answer',entry.get('yes'))
            if isinstance(ans,bool):value=ans
            elif norm(ans) in ['yes','true','1','no','false','0']:value=norm(ans) in ['yes','true','1']
            else:continue
            if q is not None:answers[q]=value
    count=sum(answers.values());dscore=number(diagnostic.get('score')) if isinstance(diagnostic,dict) else None
    # SKILL Quick Diagnostic: "11-12 -> 9-10, 8-10 -> 7-8, 5-7 -> 5-6, below 5 -> 0-4. State that score."
    band=(9,10) if count>=11 else (7,8) if count>=8 else (5,6) if count>=5 else (0,4)
    diag_ok=len(answers)==12 and dscore is not None and band[0]<=dscore<=band[1]
    checks=[bool(validcats),bool(arithmetic),bool(diag_ok)]
    finish([issue_score,sound_score,sum(checks)/len(checks)],credited=sorted(credited),coverage=coverage,false_sound=sorted(false_sound),score_checks=checks,weighted=weighted,diagnostic_count=count,diagnostic_band=band,findings=resolved)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--logs',type=Path,required=True)
    args=parser.parse_args();main(args.root.resolve(),args.logs.resolve())

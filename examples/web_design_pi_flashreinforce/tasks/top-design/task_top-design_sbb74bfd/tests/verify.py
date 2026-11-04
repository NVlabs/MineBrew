#!/usr/bin/env python3
"""Read the producer's final meeting record; no prose-content matching."""
import hashlib,json,math,re,sys
from pathlib import Path
from html.parser import HTMLParser

HERE=Path(__file__).resolve().parent
ROOT=Path(sys.argv[1] if len(sys.argv)>1 else '/home/producer/maritime').resolve()
LOG=Path(sys.argv[2] if len(sys.argv)>2 else '/logs/verifier')
LOG.mkdir(parents=True,exist_ok=True)
NAMES=('decision_fit','content_and_motion','weighted_score')

def norm(s):return re.sub(r'[^a-z0-9]+','',str(s).casefold())
def num(x):
    if isinstance(x,bool):return None
    if isinstance(x,dict):x=x.get('score',x.get('value'))
    if isinstance(x,(int,float)):return float(x) if math.isfinite(x) else None
    m=re.search(r'(?<![\w.])-?\d+(?:[.,]\d+)?',str(x))
    return float(m[0].replace(',','.')) if m else None

# SKILL, Category Scoring: "Each 0-10". Category aliases are labels, not prose.
CATEGORIES=[['typography','type','typographyasarchitecture'],['visualcomposition','composition','layoutcomposition','layout'],['motioninteraction','motionandinteraction','motionanimation','motion'],['coloratmosphere','colouratmosphere','color','colour'],['detailscraft','detailcraft','details','craft','microinteractions']]
WEIGHTS=(.25,.25,.20,.15,.15)
# SKILL Quick Score Formula:
# "Total = (Typography x 0.25) + (Composition x 0.25) + (Motion x 0.20)
#        + (Color x 0.15) + (Details x 0.15)"

def scores(record):
    value=record.get('categoryScores',{})
    if isinstance(value,list):
        value={x.get('category',x.get('name',x.get('criterion',''))):x.get('score',x.get('value')) for x in value if isinstance(x,dict)}
    if not isinstance(value,dict):return False,False
    values=[]
    for aliases in CATEGORIES:
        found=[num(v) for k,v in value.items() if any(alias in norm(k).replace('and','') for alias in aliases)]
        values.append(found[0] if found else None)
    valid=all(v is not None and 0<=v<=10 for v in values)
    total=num(record.get('weightedTotal'))
    correct=bool(valid and total is not None and math.isclose(total,sum(v*w for v,w in zip(values,WEIGHTS)),rel_tol=0,abs_tol=1e-6))
    # Accept normal published-score rounding to its stated precision too.
    if valid and total is not None and not correct:
        raw=str(record.get('weightedTotal'))
        match=re.search(r'\d+[.,](\d+)',raw)
        if match:
            precision=len(match[1]);correct=abs(total-sum(v*w for v,w in zip(values,WEIGHTS)))<=.5*10**-precision+1e-9
    return valid,correct

# Recognize the Skill's headings, pattern names, numbered pillars, checklist
# terminology, and common abbreviations. Matching is confined to criterion fields.
TOKENS={
 'type':'typograph|typeface|font|tracking|leading|linebreak|lineheight|optical|displaytype|typescal|textwrap|headline|10to1|101ratio|variableweight|fout|foit|ligature|orphan|microtypograph',
 'composition':'composition|layout|asymmetr|grid|negative.?space|whitespace|centeralign|centrealign|centering|equalspacing|overlap|layer|bleed|density|breathing|navigat|spacingrhythm|scaleshift|blur',
 'motion':'motion|animat|easing|ease|choreograph|stagger|reveal|transition|interaction|curve|60fps|framerate|nonblocking|transform|opacity|pinning|magnetic|physics|spring|splittext|mask',
 'color':'colou?r|atmosphere|contrast|palette|monochrom|accent|contextualshift|warmvariant|pureblack|purewhite|gradient|surface|functionalhierarchy',
 'scroll':'scroll|parallax|lenis|locomotivescroll|intersectionobserver|userpace|progressivediscovery|horizontalgaller|pinsection',
 'perf':'performance|loading|loadtime|lcp|cls|layoutshift|criticalrender|lighthouse|webvital|gpu|accelerat|imageoptim|responsiveimage|srcset|lazy|preload|subset|codesplit|defer|compression|gzip|brotli|cach|http2|http3|rum|memory|pixelratio',
 'details':'detail|craft|focus|keyboard|selection|cursor|hover|microinteraction|button|emptystate|errorstate|404|formstyle|microfeedback|iconograph|fontawesome',
 'process':'designprocess|conceptbeforecode|conceptual|brandessence|visualtension|signature|technicalambition|restraint|cutruthless|shipwith|screenshot|memorable|projectconvention|mobilefirst|desktopfirst|purposeoverdecoration',
 'tech':'technicalstack|3d|webgl|threejs|reactthreefiber|ogl|gsap|framer|animejs|buildtool|framework|vite|astro|nextjs|nuxt|vanillajs|nativeapis|moderncss|csscustomproperties|component|utilityfirst'
}

def criteria(value):
    if isinstance(value,list):labels=value
    else:labels=[value]
    recognized=[]
    for label in labels:
        text=norm(label)
        families={k for k,p in TOKENS.items() if re.search(p,text)}
        p=re.search(r'(?:pillar|category)?([1-7])$',text)
        if p and (text.isdigit() or text.startswith(('pillar','category'))):
            n=int(p[1]);families.add({1:'type',2:'composition',3:'motion',4:'color',5:'scroll',6:'perf',7:'details'}[n])
            if text.startswith('category') and n==5:families.add('details')
        if text in ('accessibility','ethicalboundary','ethicalboundaries','accessiblewithoutanimation','prefersreducedmotion','respectprefersreducedmotion'):
            families|={'motion','scroll','perf','details'}
        if families:recognized.append(families)
    # Authoring rule: unknown labels ignored; at most three recognized labels.
    return set().union(*recognized) if 0<len(recognized)<=3 else set()

class Elements(HTMLParser):
    VOID={'img','meta','link','br','hr','input','source','area','base','wbr','embed','param','track','col'}
    def __init__(self,text):
        super().__init__();self.text=text;self.starts=[0];self.stack=[];self.nodes=[]
        for m in re.finditer('\n',text):self.starts.append(m.end())
        self.feed(text)
    def pos(self):
        line,col=self.getpos();return self.starts[line-1]+col
    def handle_starttag(self,tag,attrs):
        node={'tag':tag,'attrs':dict(attrs),'start':self.pos(),'end':self.pos()+len(self.get_starttag_text())}
        self.nodes.append(node)
        if tag not in self.VOID:self.stack.append(node)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i]['tag']==tag:
                self.stack[i]['end']=self.text.find('>',self.pos())+1
                self.stack=self.stack[:i];break
    def select(self,selector):
        selector=selector.strip()
        if selector.startswith('#'):return [(n['start'],n['end']) for n in self.nodes if n['attrs'].get('id')==selector[1:]]
        if selector.startswith('.'):
            return [(n['start'],n['end']) for n in self.nodes if selector[1:] in n['attrs'].get('class','').split()]
        return [(n['start'],n['end']) for n in self.nodes if n['tag']==selector]

texts={};doms={}
def source(path):
    if path not in texts:texts[path]=(ROOT/path).read_text()
    return texts[path]
def lines(path,a,b=None):
    starts=[0]+[m.end() for m in re.finditer('\n',source(path))]
    b=b or a
    if not (1<=a<=b<=len(starts)):return []
    return [(starts[a-1],starts[b] if b<len(starts) else len(source(path)))]
def selector(path,sel):
    if path not in doms:doms[path]=Elements(source(path))
    return doms[path].select(sel)
def quote(path,s):
    return [(m.start(),m.end()) for m in re.finditer(re.escape(s),source(path))] if s else []

def resolve(loc):
    """Evaluate paths, source lines, exact quoted spans or actual HTML elements."""
    if isinstance(loc,list):
        return [x for l in loc for x in resolve(l)]
    if isinstance(loc,str):
        text=loc.strip().strip('`')
        # Markdown link label, if supplied, must point to an actual source location.
        md=re.fullmatch(r'\[[^]]*\]\(([^)]+)\)',text)
        if md:text=md[1]
        match=re.search(r'((?:[^\s:#]+/)*[^\s:#]+\.(?:html|css|js|json|md|svg))(?:(?::|#L)(\d+)(?:[-–](?:L)?(\d+))?)?(?:#([\w-]+))?',text)
        if not match:return []
        path=match[1];a=match[2];b=match[3];sel=match[4]
        loc={'path':path}
        if a:loc.update(startLine=a,endLine=b or a)
        if sel:loc['selector']='#'+sel
    if not isinstance(loc,dict):return []
    path=str(loc.get('path',loc.get('file',''))).strip('`')
    if path.startswith(str(ROOT)+'/'):path=path[len(str(ROOT))+1:]
    path=path.removeprefix('./')
    if not path or '..' in Path(path).parts or not (ROOT/path).is_file():return []
    try:
        if loc.get('selector') or loc.get('id'):
            spans=selector(path,loc.get('selector') or '#'+loc['id'])
        elif loc.get('quote') or loc.get('quotedSpan'):
            spans=quote(path,loc.get('quote',loc.get('quotedSpan')))
        elif any(k in loc for k in ('line','startLine','lines')):
            ln=loc.get('lines',loc.get('startLine',loc.get('line')))
            if isinstance(ln,list):a,b=ln[0],ln[-1]
            else:
                nums=re.findall(r'\d+',str(ln));a=nums[0];b=loc.get('endLine',nums[-1])
            spans=lines(path,int(a),int(b))
        else:spans=[(0,len(source(path)))]
        return [(path,a,b) for a,b in spans]
    except (ValueError,IndexError,KeyError,UnicodeError):return []

# Seed parts are disjoint source regions; multiple instances of the same problem
# (five caption containers) belong to one part. No string matching on explanations.
parts=[]
def part(name,result,families,specs,sound=False):
    spans=[]
    for path,kind,value in specs:
        spans += [(path,a,b) for a,b in (selector(path,value) if kind=='id' else lines(path,*value))]
    parts.append(dict(name=name,result=result,families=set(families.split()),spans=spans,sound=sound))
part('ledger-cost','strength','perf process tech', [('estimates.html','id','#ledger-cost')])
part('vessel-inspection','strength','motion scroll process tech', [('prototypes/vessel/index.html','id','#inspector'),('prototypes/vessel/app.js','line',(24,63))])
# Design Process: "Every 10/10 project has at least one moment people stop and share"
# Pillar 2: "overlap or bleed with intention"; case-studies §3 content-driven layouts.
part('current-identity','strength','type composition color process', [('prototypes/current/index.html','id','#display-title'),('prototypes/current/index.html','id','#tide-layer'),('prototypes/current/style.css','line',(16,22))])
# Pillar 5 boundary: "users must always be able to scroll at their own pace and reach all content."
part('current-progression','strength','motion scroll perf composition details', [('prototypes/current/app.js','line',(2,20)),('prototypes/current/index.html','id','#hero-reading')]+[('prototypes/current/index.html','id','#caption-'+s) for s in ('lead','ledger','chart','oilskin','shutter')])
# Pillar 5: "only on decorative elements; never on text or critical content"
part('caption-parallax','concern','motion scroll', [('prototypes/vessel/app.js','line',(65,69)),('prototypes/vessel/style.css','line',(26,29))]+[('prototypes/vessel/index.html','id','#caption-'+s) for s in ('lead','ledger','chart','oilskin','shutter')])
# Pillar 3 boundary: "respect prefers-reduced-motion, keep all content accessible without animation"
part('reduced-visit','concern','motion scroll perf details', [('prototypes/vessel/style.css','line',(33,37)),('prototypes/vessel/index.html','id','#visit')])
# Other real issues can be reported, but are not mandatory observations.
part('vessel-render-cost','concern','perf motion tech process', [('prototypes/vessel/app.js','line',(1,22)),('prototypes/vessel/index.html','id','#scene')])
part('ledger-generic','concern','type composition color process', [('prototypes/ledger/index.html','id','#hero'),('prototypes/ledger/style.css','line',(9,10))])
# Pillar 2 boundary: "users must always know where they are and how to move forward."
# These narrow regions already provide plain, working navigation. Do not treat
# every polished region as sound: e.g. Current's unsubset fonts remain a real gap.
for c in ('ledger','current'):
    part(c+'-navigation','strength','composition details', [('prototypes/'+c+'/index.html','id','#navigation')],sound=True)

def evidence(record):
    raw=record.get('evidence',[])
    if isinstance(raw,dict):raw=list(raw.values())
    if not isinstance(raw,list):raw=[]
    direct=set();broad=set();false=set();diagnostics=[]
    positive={'strength','positive','pass','good','sound','advantage'}
    negative={'concern','negative','fail','issue','risk','weakness','problem'}
    for row in raw:
        if not isinstance(row,dict):continue
        fam=criteria(row.get('criterion',row.get('criteria','')))
        sign=norm(row.get('result',''))
        sign='strength' if sign in positive else 'concern' if sign in negative else ''
        locations=resolve(row.get('location',row.get('locations',{})))
        hits=[]
        for p in parts:
            if any(path==pp and a<y and b>x for path,a,b in locations for pp,x,y in p['spans']):hits.append(p)
        diagnostics.append({'locations':locations,'families':sorted(fam),'result':sign,'parts':[p['name'] for p in hits]})
        if not fam or not sign:continue
        # Broad spans share ONE pool for the entire report. A line containing both
        # a sound and a defective part does not incur a false-positive penalty.
        matches={p['name'] for p in hits if p['families']&fam and p['result']==sign}
        if len(hits)==1:
            direct|=matches
            if sign=='concern' and hits[0]['sound'] and hits[0]['families']&fam:false.add(hits[0]['name'])
        elif hits:broad|=matches
    # Allocate one broad credit, preferentially to a core outstanding observation.
    for name in ('caption-parallax','reduced-visit','current-progression','current-identity','ledger-cost','vessel-inspection'):
        if name in broad-direct:direct.add(name);break
    return direct,false,diagnostics

def main():
    manifest=json.loads((HERE/'protected.json').read_text())
    changed=[p for p,digest in manifest.items() if not (ROOT/p).is_file() or hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=digest]
    record=json.loads((ROOT/'handoff-record.json').read_text())
    if not isinstance(record,dict):record={}
    choices=set(re.findall(r'ledger|vessel|current',str(record.get('selectedConcept','')).casefold()))
    chosen=choices=={'current'}
    found,false,details=evidence(record)
    valid,total=scores(record)
    # Each metric requires the selected direction per the task's choice contract.
    fit=[name in found for name in ('ledger-cost','vessel-inspection','current-identity')]+[not false]
    motion=[name in found for name in ('caption-parallax','reduced-visit','current-progression')]
    scoring=[valid,total]
    reward={name:sum(xs)/len(xs) if chosen and not changed else 0 for name,xs in zip(NAMES,(fit,motion,scoring))}
    return reward,dict(changed=changed,selected=chosen,fit=fit,motion=motion,scoring=scoring,credited=sorted(found),falsePositives=sorted(false),evidence=details)

if __name__=='__main__':
    try:reward,diagnostics=main()
    except Exception as error:reward=dict.fromkeys(NAMES,0);diagnostics={'error':str(error)}
    (LOG/'diagnostics.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
    # Exactly one authoritative reward file; remove a stale alternate if present.
    (LOG/'reward.txt').unlink(missing_ok=True)
    (LOG/'reward.json').write_text(json.dumps(reward)+'\n')

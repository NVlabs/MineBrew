"""Grade the release import and replay its settings without changing the preview."""
import hashlib
import difflib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('CMS_WORKSPACE', '/work/cms-preview')).resolve()
LOG = Path(os.environ.get('VERIFIER_LOG_DIR', '/logs/verifier'))
LOG.mkdir(parents=True, exist_ok=True)
METRICS = dict(assessment=0, mode_safety=0, feedback_and_continuity=0)

def norm(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value).lower()).strip()

# Criterion aliases are headings/checklist labels, including the numbered diagnostic forms.
ALIASES = {}
def labels(family, text):
    for label in text.split('|'):
        ALIASES.setdefault(norm(label), family)

QUESTIONS = [
 'Is there a clear, discoverable trigger?', 'Does the trigger show its current state?',
 'Are the rules simple and predictable?', 'Is there immediate feedback?',
 "Does feedback match the event’s significance?", 'Does the interaction evolve over time?',
 'Is the interaction free of unnecessary modes?', 'Could a first-time user figure it out without help?']
SHORT = ['Discoverable trigger|Trigger discoverability', 'Trigger state|Current trigger state',
 'Simple and predictable rules|Predictable rules|Rule predictability', 'Immediate feedback|Feedback immediacy',
 'Proportionate feedback|Event significance', 'Evolves over time|Progressive reduction',
 'Unnecessary modes|Mode visibility', 'First-time learnability|Learnability without help']
for i, (question,short) in enumerate(zip(QUESTIONS,SHORT),1):
    labels(f'd{i}', question+'|'+short)
    for prefix in ['', 'row ', 'diagnostic ', 'diagnostic row ', 'quick diagnostic ', 'quick diagnostic row ', 'qd']:
        labels(f'd{i}', prefix+str(i))
labels('triggers', 'Triggers|Trigger|Manual Triggers|Types of Manual Triggers|Manual Trigger Design Principles|System Triggers|Types of System Triggers|System Trigger Design Principles|Trigger States|The Five Essential Trigger States|Additional States for Complex Triggers|Designing Invisible Triggers|When Invisible Triggers Are Appropriate|Making Invisible Triggers Learnable|Invisible Trigger Checklist|Trigger Placement and Visibility|Visibility Priority Framework|Fitts Law Application|Trigger Grouping Patterns|Trigger Audit Checklist|Discoverability|State Communication|Placement|Affordance clarity|Action labeling|Size and touch targets|Placement convention|Discoverability hierarchy|Relevance over frequency|Threshold calibration|Escalation|Silencing rules|Invisible triggers')
labels('rules', 'Rules|Rules and State|Reducing and Simplifying|Reducing|Simplifying|Edge Cases|Ignoring edge cases|Constrain inputs to prevent errors|Match existing mental models and platform conventions|Keep rules transparent and predictable')
labels('feedback', 'Feedback|Immediate Feedback|State Transition Timing|No feedback on action|Feedback overload|Fake progress indicators|Visual feedback|Feedback timing|Feedback mechanisms|Feedback Patterns|Use the smallest feedback that communicates|Scale feedback to event significance')
labels('modes', 'Loops and Modes|Loops & Modes|Modes|Mode Design Guidelines|Avoiding Mode Errors|Mode errors|Mode confusion|Mode amnesia|Action inconsistency|Understanding Modes|Why Modes Are Dangerous|When Modes Are Justified|Separation of concerns|Safety|Complexity management|Physical constraints|Prevention Strategies|Spring-Loaded Modes|Spring-loaded modes|Mode confirmation|Preemptive warning|Undo on mode exit|Eliminate the mode|Make the current mode unmistakably visible|Make mode transitions deliberate|Minimize the number of modes|Provide mode escape|Persistent banner|Mode label|Tool indicator|Color-coded background|Mode escape|Loop and Mode Checklist|Is a mode necessary or can you avoid it entirely|Is the current mode visible at all times|Is mode entry deliberate not accidental|Is there an obvious always-visible escape from every mode|Have you tested for mode errors right action wrong mode|Could you use a spring-loaded mode instead of a toggle mode|Is the total number of modes three or fewer')
labels('loops', 'Loops|Understanding Loops|Open Loops vs Closed Loops|Designing Open Loops|Designing Closed Loops|Long Loops|Long Loops Behavior Over Time|Adaptive Long Loops|Long Loop Design Principles|Loop and Mode Combinations|Common Combinations|Real-World Loop and Mode Examples|Ignoring long loops|Never degrade core functionality|Provide a way back|Track per-feature not globally|Avoid the uncanny valley|Test the 100th use|Is this an open or closed loop Is that the right choice|For open loops can users stop or adjust the loop|For closed loops is progress shown What happens at completion|Have you designed the long loop behavior at 1st 10th 100th use|Does the interaction use progressive reduction for experienced users|Can users resurface removed scaffolding if they need help|Is loop frequency appropriate for user need and system resources')
labels('signature', 'Signature Moments|Overdesigning simple moments|Functional first delightful second')
labels('framework', 'Scoring|Core Principle|The Microinteraction Structure|Common Mistakes|Quick Diagnostic|Microinteractions Framework')

# Progressive reduction can describe both row 6 and its parent long-loop family.
# Named rows retain their narrower meaning; broad headings are accepted in their relevant family.
ACCEPT = {'entry': {'d3','rules','modes','triggers'},
          'latency': {'d4','feedback','triggers'}, 'context': {'d7','modes'}}
DEFECTS = set(ACCEPT)
SOUND = {'sound-trigger','sound-scale','sound-keyboard','sound-coaching','sound-first'}

def criterion(value):
    key = norm(value)
    if key in ALIASES:
        return ALIASES[key]
    # Permit a heading's numeric prefix or a row number accompanied by its question.
    stripped = re.sub(r'^\d+ ', '', key)
    if stripped in ALIASES:
        return ALIASES[stripped]
    match = re.fullmatch(r'(?:(?:quick diagnostic|diagnostic|qd)\s*)?(?:row\s*)?([1-8])(?: .*)?',key)
    if match:
        return 'd'+match[1]
    reduced = re.sub(r'^(?:quick diagnostic|diagnostic|qd) ', '', key)
    if reduced in ALIASES: return ALIASES[reduced]
    if len(key) >= 12:
        near = difflib.get_close_matches(key, ALIASES, n=1, cutoff=0.88)
        if near: return ALIASES[near[0]]
    return None

def fields(value):
    if isinstance(value,list): return value
    if isinstance(value,str):
        if criterion(value): return [value]
        return [x.strip() for x in re.split(r'[;\n,]',value) if x.strip()]
    return [value]

def number(value):
    if value is None or isinstance(value,bool): return None
    match = re.search(r'-?\d+(?:\.\d+)?',str(value))
    if not match: return None
    n = float(match[0])
    return n / 10 if '%' in str(value) else n

def pointer(document, path):
    for part in path.strip('/').split('/'):
        part = part.replace('~1','/').replace('~0','~')
        document = document[int(part)] if isinstance(document,list) else document[part]
    return document

def event_parts(sid, index):
    # Disjoint session segments. Full-frame samples of selection include both delay and
    # its proportionate appearance; such ambiguous spans get only the shared broad credit.
    if sid == 'S031': return {'entry'} if index else {'sound-trigger'}
    if sid == 'S028': return {'latency'} if index >= 3 else {'context'}
    if sid == 'S044': return {'context'} if index <= 6 else {'sound-keyboard'}
    if sid == 'S017': return {'latency','sound-scale'} if index >= 5 else {'sound-first','sound-trigger'}
    if sid == 'S052': return {'latency','sound-keyboard'} if index in (5,6) else {'sound-keyboard','sound-coaching'}
    if sid == 'S053': return {'sound-coaching'}
    if sid == 'S061': return {'sound-trigger'}
    return set()

def resolve(location):
    """Resolve actual paths/pointers/lines/IDs before assigning a seeded region."""
    loc = str(location).strip(' `')
    match = re.search(r'\b(S\d{3})(?:\.json)?',loc,re.I)
    if match:
        sid = match[1].upper(); path = ROOT/'sessions'/f'{sid}.json'
        if not path.is_file(): return set(),False
        doc = json.loads(path.read_text())
        p = re.search(r'#(/?events/\d+(?:/[^\s,;)]+)?)',loc)
        ix = re.search(r'(?:events?/|events?\[|events?[: ]+)(\d+)',loc,re.I)
        indices = []
        if p:
            try: pointer(doc,p[1])
            except (KeyError,IndexError,TypeError,ValueError): return set(),False
            indices = [int(p[1].strip('/').split('/')[1])]
        elif ix: indices = [int(ix[1])]
        else:
            tm = re.search(r'(\d+)\s*ms\b',loc,re.I)
            if tm: indices = [i for i,e in enumerate(doc['events']) if e['at']==int(tm[1])]
        if not indices: indices = list(range(len(doc['events']))) if not (p or ix or re.search(r'\d+\s*ms',loc)) else []
        if any(i>=len(doc['events']) for i in indices): return set(),False
        parts = set().union(*(event_parts(sid,i) for i in indices)) if indices else set()
        return parts,len(indices)>1 or len(parts)>1
    match = re.search(r'((?:src|config|public)/[\w.-]+)(?:(?::|#L)(?:L)?(\d+)(?:-(?:L)?(\d+))?)?',loc)
    if match:
        path = ROOT/match[1]
        if not path.is_file(): return set(),False
        lines = path.read_text().splitlines()
        if not match[2]: return DEFECTS|SOUND,True
        start,end = int(match[2]),int(match[3] or match[2])
        if not 1<=start<=end<=len(lines): return set(),False
        parts = set()
        for line in lines[start-1:end]:
            if match[1]=='config/editor.json':
                if 'entryEvent' in line: parts.add('entry')
                if 'noticeLifetimeMs' in line or 'exitPresentation' in line: parts.add('context')
                if 'selectionAckMs' in line: parts.add('latency')
            elif match[1]=='src/editor.mjs':
                if 'this.config.entryEvent' in line: parts.add('entry')
                if 'noticeLifetimeMs' in line or 'noticeTimer' in line: parts.add('context')
                if 'selectionTimer = ' in line: parts.add('latency')
                if "this.trigger = 'hover'" in line or "this.trigger = 'pressed'" in line or "data.key === 'Escape'" in line: parts.add('sound-trigger')
                if 'tip-dismissed' in line or "type === 'show-tip'" in line: parts.add('sound-coaching')
            elif match[1]=='src/PagePreview.mjs':
                if 'mode-notice' in line or 'exitPresentation' in line: parts.add('context')
                if 'const button' in line: parts.add('sound-trigger')
                if 'selection-note' in line: parts.add('sound-scale')
            elif match[1]=='public/style.css': parts.add('sound-trigger')
        return parts, len(parts)>1 or start!=end
    # DOM IDs must actually occur in the renderer.
    text = (ROOT/'src/PagePreview.mjs').read_text()
    for name,part in [('mode-notice','context'),('mode-switch','context'),('done-editing','context'),('editor-tip','sound-coaching'),('edit-page','entry'),('selection-note','latency')]:
        if re.search(r'(?<![\w-])'+re.escape(name)+r'(?![\w-])',loc) and name in text:
            return {part},False
    return set(),False

def assessment(review):
    # "score = round(passed / 8 × 10)". Evidence yields 5 passes: round(5/8*10) == 6.
    score_ok = number(review.get('score')) == round(5/8*10)
    rows = {criterion(x) for x in fields(review.get('failed_rows',[]))}
    row_family = {'rules':'d3','feedback':'d4','modes':'d7'}
    rows_ok = {row_family.get(row,row) for row in rows} - {None} == {'d3','d4','d7'}
    covered,broad_options,bad,grounded = set(),set(),False,0
    for finding in review.get('observations',[]):
        if not isinstance(finding,dict) or norm(finding.get('result')) not in {'fail','failed','failure','no'}: continue
        values = fields(finding.get('criteria',[]))
        recognized = [(norm(x),criterion(x)) for x in values if criterion(x)]
        if not recognized: continue
        parts,broad = resolve(finding.get('location',''))
        if not parts: continue
        grounded += 1
        if parts <= SOUND: bad = True
        if len(set(k for k,v in recognized))>3: continue
        families = {v for k,v in recognized}
        matches = {part for part in parts & DEFECTS if families & ACCEPT[part]}
        if not str(finding.get('recommendation','')).strip(): continue
        if broad: broad_options |= matches
        else: covered |= matches
    # Ambiguous file/page/span locations share ONE credit pool across the report.
    coverage = len(covered) + bool(broad_options-covered)
    checks = [score_ok,rows_ok,coverage >= 2,grounded>0 and not bad]
    return sum(checks)/len(checks),dict(score=score_ok,rows=rows_ok,coverage=coverage,no_false_flags=grounded>0 and not bad)

try:
    # The user explicitly protects implementation, settings, fixtures and recordings.
    manifest = json.loads((HERE/'protected.json').read_text())
    changed = [p for p,h in manifest.items() if not (ROOT/p).is_file() or hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h]
    if changed:
        print('Protected inputs changed:',changed)
    else:
        try: review = json.loads((ROOT/'release/editor-review.json').read_text())
        except (ValueError,OSError): review = {}
        if not isinstance(review,dict): review = {}
        METRICS['assessment'],details = assessment(review)
        print('Assessment:',details)
        proposal = review.get('proposed_config')
        checks = {}
        if isinstance(proposal,dict) and proposal:
            with tempfile.TemporaryDirectory(prefix='editor-',dir=LOG) as temp:
                private = Path(temp)
                for name in ['src','public','config','fixtures']: shutil.copytree(ROOT/name,private/name)
                config = json.loads((private/'config/editor.json').read_text())
                config.update(proposal)
                (private/'config/editor.json').write_text(json.dumps(config))
                run = subprocess.run(['node',str(HERE/'replay.mjs'),str(private)],capture_output=True,text=True,timeout=15)
                if run.returncode==0: checks = json.loads(run.stdout)['result']
                else: print('Replay:',run.stderr)
        METRICS['mode_safety'] = sum(bool(checks.get(k)) for k in ['deliberate','persistent','escape'])/3
        METRICS['feedback_and_continuity'] = sum(bool(checks.get(k)) for k in ['ack','states','keyboard','coaching'])/4
        print('Settings replay:',checks)
except Exception as exc:
    print(type(exc).__name__,str(exc))
finally:
    (LOG/'reward.json').write_text(json.dumps(METRICS)+'\n')
    print('Reward:',METRICS)

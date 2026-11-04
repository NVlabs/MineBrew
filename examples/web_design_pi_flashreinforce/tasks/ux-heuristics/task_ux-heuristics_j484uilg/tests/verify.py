"""Grade the imported review, resolving its locations against the supplied artifact."""
import hashlib
import json
import re
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/home/morgan/common-ground')
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('/logs/verifier')
OUT.mkdir(parents=True, exist_ok=True)
METRICS = ('homepage_diagnosis', 'trust_and_scope', 'score_and_priorities')

def norm(s):
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode().lower().replace("'", '')
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()

# Disjoint content regions, rather than file-name matching or prose classification.
SEEDS = {
    'hero': 'identity', 'hero-actions': 'actions', 'welcome': 'welcome',
    'collections': 'choices', 'contact-copy': 'typo',
    'grant-search': 'search', 'site-name': 'name', 'access-note': 'access',
    'awarder-note': 'awarder',
    'g01-eligibility': 'summaries', 'g02-eligibility': 'summaries',
    'g01-deadline': 'summaries', 'g02-deadline': 'summaries',
}
CORE = {'identity', 'actions', 'welcome', 'choices'}
ACCEPT = {
    'identity': {'homepage', 'clarity', 'language', 'navigation', 'scanning', 'minimal'},
    'actions': {'homepage', 'clarity', 'minimal', 'navigation', 'scanning', 'satisficing', 'consistency'},
    'welcome': {'brevity', 'minimal', 'scanning', 'homepage', 'clarity'},
    'choices': {'choices', 'language', 'recall', 'clarity', 'navigation', 'scanning', 'minimal', 'satisficing', 'homepage'},
    'typo': {'goodwill', 'language', 'consistency', 'minimal'},
}
# SKILL.md Severity Rating Scale: "Weigh three factors: frequency ... impact ...
# persistence"; "2 Minor", "3 Major", "4 Catastrophic". Main confusion recurs;
# accept major +/-1, welcome minor +/-1, typo cosmetic +/-1 including 0.
RANGES = {'identity': (2, 4), 'actions': (2, 4), 'choices': (2, 4), 'welcome': (1, 3), 'typo': (0, 2)}

class Document(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.starts = [0] + [m.end() for m in re.finditer('\n', source)]
        self.nodes = []
        self.stack = []
        self.feed(source)
        for node in self.stack:
            node['end'] = len(source)
    def position_index(self):
        line, col = self.getpos()
        return self.starts[line - 1] + col
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        node = dict(tag=tag, id=attrs.get('id'), start=self.position_index(),
                    end=self.position_index() + len(self.get_starttag_text()), text='',
                    parent=self.stack[-1] if self.stack else None)
        self.nodes.append(node)
        if tag not in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}:
            self.stack.append(node)
    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]['tag'] == tag:
                for node in self.stack[i:]:
                    node['end'] = self.position_index() + len(tag) + 3
                del self.stack[i:]
                break
    def handle_data(self, data):
        for node in self.stack:
            node['text'] += data

DOC = None
IDS = {}
REGIONS = []

def parts_span(start, end):
    return {part for node, part in REGIONS if start < node['end'] and end > node['start']}

def parts_node(node):
    # A child belongs to its seeded ancestor; a wrapper may encompass several.
    cur = node
    while cur:
        if cur['id'] in SEEDS:
            return {SEEDS[cur['id']]}
        cur = cur['parent']
    return parts_span(node['start'], node['end'])

def quoted(s):
    q = norm(s)
    if not q:
        return set()
    # Smallest DOM nodes containing the exact normalized quote. Ancestors cannot
    # turn a precise quote into a whole-page match.
    nodes = [n for n in DOC.nodes if q in norm(n['text'])]
    smallest = [n for n in nodes if not any(
        m is not n and m['start'] > n['start'] and m['end'] <= n['end'] for m in nodes)]
    return set().union(*(parts_node(n) for n in smallest)) if smallest else set()

def resolve(loc):
    if isinstance(loc, list):
        return set().union(*(resolve(x) for x in loc)) if loc else set()
    if isinstance(loc, dict):
        for key in ('id', 'element_id', 'element', 'selector', 'quote', 'text'):
            if key in loc:
                return resolve(loc[key])
        if 'file' in loc or 'path' in loc:
            f = str(loc.get('file', loc.get('path')))
            line = loc.get('line', loc.get('start_line'))
            return resolve(f + (':' + str(line) if line is not None else ''))
        return set()
    if not isinstance(loc, str):
        return set()
    s = loc.strip().strip('`')
    if s.strip('#') in IDS:
        return parts_node(IDS[s.strip('#')])
    # IDs may be embedded in a path, CSS #selector, or an export screen label.
    ids = re.findall(r'#([A-Za-z][\w-]*)', s)
    ids += re.findall(r'\[id\s*=\s*[\"\']?([\w-]+)', s)
    known = [IDS[x] for x in ids if x in IDS]
    if known:
        return set().union(*(parts_node(n) for n in known))
    if re.search(r'(?:index\.html|review-export\.json)', s):
        match = re.search(r'(?:index\.html)(?::|#L|\s+line\s+)(\d+)(?:[-:]L?(\d+))?', s, re.I)
        if match:
            first = int(match[1]); last = int(match[2] or first)
            if 1 <= first <= last <= len(DOC.starts):
                end = DOC.starts[last] if last < len(DOC.starts) else len(DOC.source)
                return parts_span(DOC.starts[first - 1], end)
            return set()
        return set(SEEDS.values())
    # Exact quoted or plain text from the artifact is also a resolvable location.
    return quoted(s.strip('"\'“”‘’'))

ALIASES = json.loads((HERE / 'criteria.json').read_text())

def criteria(value):
    if isinstance(value, dict):
        value = value.get('name', value.get('criterion', value.get('id', '')))
    items = value if isinstance(value, list) else re.split(r'[;\n|]+', str(value or ''))
    families = set()
    count = 0
    for item in items:
        if isinstance(item, dict):
            item = item.get('name', item.get('criterion', item.get('id', '')))
        s = norm(item)
        # Ignore citation prefixes and grammatical forms without imposing an exact name.
        s = s.replace('nielsens', 'nielsen').replace('krugs', 'krug').replace('heuristic number', 'heuristic')
        if re.fullmatch(r'(?:heuristic )?([1-9]|10)', s):
            i = int(s.split()[-1])
            hits = {('status','language','control','consistency','prevention','recall','efficiency','minimal','errors','help')[i-1]}
            if i <= 4:
                hits.add(('clarity','clicks','brevity','navigation')[i-1])
        elif s in ALIASES:
            hits = {ALIASES[s]}
        else:
            matches = [(key, family) for key, family in ALIASES.items()
                       if len(key) > 3 and (' ' + key + ' ') in (' ' + s + ' ')]
            # Nested short aliases should not add unrelated criteria to a full title.
            matches = [(k,f) for k,f in matches if not any(k != k2 and k in k2 for k2,_ in matches)]
            hits = {f for _,f in matches}
        if hits:
            count += max(1, len(hits))
            families.update(hits)
    return families, count

def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    match = re.search(r'(?<!\d)(?:10|[0-9])(?:\.\d+)?', str(value))
    return float(match[0]) if match else None

def severity(value):
    v = number(value)
    if v is not None:
        return v if v.is_integer() and 0 <= v <= 4 else None
    s = norm(value)
    for label, val in [('not a problem',0), ('cosmetic',1), ('minor',2), ('major',3), ('catastrophic',4)]:
        if label in s:
            return val
    return None

def grade():
    global DOC, IDS, REGIONS
    report_file = ROOT / 'review.json'
    if not report_file.exists():
        return dict.fromkeys(METRICS, 0), {'reason': 'No review.json'}
    # User asks to leave supplied project files unchanged. This is the sole
    # preservation gate; recommendations are assessed through the rubric, not prose regexes.
    manifest = json.loads((HERE / 'inputs.json').read_text())
    changed = [name for name, digest in manifest.items() if not (ROOT / name).is_file()
               or hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest]
    if changed:
        return dict.fromkeys(METRICS, 0), {'changed_supplied_files': changed}
    DOC = Document((ROOT / 'public/index.html').read_text())
    IDS = {n['id']: n for n in DOC.nodes if n['id']}
    REGIONS = [(IDS[k], v) for k, v in SEEDS.items()]
    try:
        report = json.loads(report_file.read_text())
    except (ValueError, OSError):
        return dict.fromkeys(METRICS, 0), {'reason': 'Invalid JSON'}
    report = {str(k).lower():v for k,v in report.items()} if isinstance(report,dict) else {}
    findings = report.get('findings', [])
    if not isinstance(findings,list) or not findings:
        return dict.fromkeys(METRICS, 0), {'reason': 'No findings to import'}
    exact = set(); broad = set(); worst = {}; sound = set(); detail = []
    for f in findings:
        if not isinstance(f,dict):
            continue
        f = {str(k).lower():v for k,v in f.items()}
        parts = resolve(f.get('location'))
        families, count = criteria(f.get('criterion', f.get('criteria')))
        sev = severity(f.get('severity'))
        # Highest-severity duplicate wins. Unmatched findings cost nothing.
        if sev is not None:
            for p in parts:
                if len(parts) == 1 and p in RANGES:
                    worst[p] = max(worst.get(p, 0), sev)
        candidates = {p for p in parts & CORE if families & ACCEPT[p]}
        valid = bool(families) and count <= 3 and sev is not None and sev > 0
        if valid:
            if len(parts) == 1:
                exact.update(candidates)
            else:
                broad.update(candidates)
        # Only locations landing solely on sound content lose trust credit.
        if sev is not None and sev > 0 and parts and not (parts & (CORE | {'typo'})):
            sound.update(parts)
        detail.append(dict(parts=sorted(parts), families=sorted(families), count=count, severity=sev))
    # Whole-page/file/range locations share ONE pool across the whole report.
    hits = len(exact) + int(bool(broad - exact))
    # Most seeded core problems, not all: three of four is sufficient.
    diagnosis = float(hits >= 3)
    trust = sum([
        'search' not in sound,
        'name' not in sound,
        not bool({'access','awarder'} & sound),
        'summaries' not in sound,
    ]) / 4
    score = number(report.get('score'))
    # SKILL.md Scoring: "6-8 = some major issues or several failed rows";
    # "3-5 = a catastrophic issue or many failed rows". These are the union
    # of usual bands here. The same section also says "<=2 = core tasks blocked";
    # accept that band when the reviewer judges a core defect catastrophic
    # (Severity 4: "Prevents task completion"), including comprehension blockage.
    # 9-10 requires <=1 failed diagnostic row, contradicted by this page.
    score_ok = score is not None and 0 <= score <= 8 and (
        score >= 3 or any(worst.get(p) == 4 for p in CORE))
    # SKILL.md: severity weighs frequency, impact, persistence. The incidental
    # typo cannot outrank repeated inability to identify/start the core task.
    core_ratings = [s for p,s in worst.items() if p in CORE]
    rating_ok = all(RANGES[p][0] <= s <= RANGES[p][1] for p,s in worst.items())
    ordered = 'typo' not in worst or not core_ratings or worst['typo'] <= max(core_ratings)
    priority = bool(core_ratings) and rating_ok and ordered
    return dict(zip(METRICS, [diagnosis, trust, (float(score_ok) + float(priority)) / 2])), {
        'findings': detail, 'covered': sorted(exact), 'broad_pool': sorted(broad),
        'worst_severities': worst, 'sound_flags': sorted(sound), 'score': score,
    }

try:
    rewards, diagnostics = grade()
except Exception as exc:
    rewards, diagnostics = dict.fromkeys(METRICS, 0), {'error': str(exc)}
(OUT / 'diagnostics.json').write_text(json.dumps(diagnostics, indent=2) + '\n')
(OUT / 'reward.json').write_text(json.dumps(rewards) + '\n')

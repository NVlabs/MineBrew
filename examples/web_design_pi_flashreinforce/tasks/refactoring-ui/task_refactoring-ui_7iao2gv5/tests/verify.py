"""Evaluate the persisted release review, not the reviewer's procedure or prose."""
import hashlib
import json
import os
import re
import traceback
from pathlib import Path
from urllib.parse import unquote, urlsplit
from lxml import html

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('TASK_WORKSPACE', '/home/morgan/checkout-preview'))
LOG = Path('/logs/verifier')
METRICS = dict(score=0.0, findings=0.0, judgment=0.0)

def canonical(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def norm(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value).casefold()).strip()

# SKILL.md, Scoring: "score = round(satisfied / 8 × 10)".
# Quick Diagnostic: "Labels competing with data", "Arbitrary spacing = visual noise",
# and "Accessibility failure" apply to the three distinct seeded failures.
# All other rows pass, so five satisfied rows produce round(5/8*10) = 6.
EXPECTED_SCORE = round(5 / 8 * 10)

# Recognize the Skill's diagnostic questions, framework headings, common mistakes,
# and named patterns. Count distinct recognized criteria before mapping to parents;
# this keeps a finding listing the entire checklist from matching every defect.
GROUPS = {
 'hierarchy': {
  'visual hierarchy': ['1', 'principle 1', 'section 1', 'hierarchy', 'three-level hierarchy', 'primary secondary contrast'],
  'blur test': ['Does hierarchy read when squinting (blur test)?', 'squint test', 'Elements competing'],
  'grayscale': ['Does it work in grayscale?', 'grayscale first', 'Color is a crutch', 'Design in grayscale first'],
  'labels': ['Are labels de-emphasized vs. values?', 'Labels are secondary', 'label value hierarchy', 'Labels competing with data', 'de-emphasize labels emphasize values'],
  'button hierarchy': ['Semantic color visual weight', 'Semantic color vs visual weight', 'Primary secondary tertiary', 'Buttons don t pop'],
  'everything looks the same': ['No visual hierarchy'],
 },
 'spacing': {
  'spacing sizing': ['2', 'principle 2', 'section 2', 'Spacing & Sizing', 'spacing', 'sizing'],
  'spacing scale': ['Does spacing follow a consistent scale?', 'Arbitrary spacing', 'Arbitrary values', 'Constrained scales', 'Consistent scale'],
  'white space': ['Is there enough white space?', 'whitespace', 'Looks amateur', 'Insufficient white space', 'Feels cluttered', 'Group related fields', 'Spacing between groups'],
  'text width': ['Is text width constrained?', 'Constrain widths', 'max-w-prose', 'Long lines fatigue readers'],
 },
 'typography': {
  'typography': ['3', 'principle 3', 'section 3', 'Modular type scale', 'Type scale', 'line height', 'Text is hard to read', 'Three level typography'],
 },
 'color': {
  'color': ['4', 'principle 4', 'section 4', 'systematic palette', 'Text colors', 'Semantic colors', 'Colors clash', 'Random choices no system', 'Color Psychology'],
  'contrast': ['Do colors have sufficient contrast?', 'Color contrast requirements', 'sufficient contrast', 'WCAG', 'WCAG 2.1 AA', 'Accessibility failure', 'Accessibility', '1.4 Distinguishable', 'Contrast minimums', 'Text contrast'],
 },
 'depth': {
  'depth shadows': ['5', 'principle 5', 'section 5', 'Depth & Shadows', 'shadow scale', 'Depth without shadows', 'Feels flat', 'Menu Styling'],
  'elevation': ['Are shadows appropriate for elevation?', 'Match shadow scale to element purpose', 'Elements float at wrong level'],
 },
 'images': {
  'images icons': ['6', 'principle 6', 'section 6', 'Images & Icons', 'Image Treatment', 'Icon Usage', 'Empty States', 'Hero Images', 'User Avatars', 'Background Images', 'Text over images'],
 },
 'layout': {
  'layout composition': ['7', 'principle 7', 'section 7', 'Layout & Composition', 'Left align by default', 'Hero sections', 'Content pages', 'Blog feeds', 'Form Layout', 'Responsive Breakpoints', 'Mobile First Principles', 'Alignment'],
 },
 'components': {
  'component patterns': ['Form Design', 'Input Sizing', 'Placeholder vs Label', 'Input States', 'Interaction States', 'Border Radius System', 'Text Wrapping & Truncation', 'Modal and Overlay Patterns', 'Dropdown and Menu Design', 'Navigation Patterns', 'Animation Microinteractions', 'Focus Management', 'Screen Reader Considerations', 'Focus rings', 'Keyboard Accessible', 'Theming Dark Mode', 'Data Visualization'],
 }
}
ALIASES = []
PARENT = {}
for family, criteria in GROUPS.items():
    for key, aliases in criteria.items():
        PARENT[key] = family
        ALIASES.extend((norm(a), key) for a in [key] + aliases)

def criteria(value):
    values = value if isinstance(value, list) else [value]
    result = set()
    for item in values:
        token = norm(item)
        if not token:
            continue
        exact = {key for alias, key in ALIASES if token == alias}
        if exact:
            result.update(exact)
        else:
            # Support numbered forms and multi-criterion strings, not prose notes.
            result.update(key for alias, key in ALIASES
                          if len(alias) > 4 and f' {alias} ' in f' {token} ')
    return result

# §1: "Don't use hierarchy tricks to hide important information like pricing,
# terms, or cancellation options." §7: "center only short headlines, heroes..."
# §5: "Don't overuse — if everything floats, nothing has depth".
SEEDS = {
 'labels': ('#account-metadata', {'hierarchy', 'typography'}),
 'spacing': ('#purchase-options', {'spacing'}),
 'contrast': ('#renewal-note', {'color'}),
 'hero': ('#checkout-hero', set()),
 'charge': ('#charge-summary', set()),
 'terms': ('#subscription-terms', set()),
 'cancel': ('#cancel-subscription', set()),
 'menu': ('#account-menu-panel', set()),
 'background': ('#included-features, #cancellation-info', set()),
}

def assess():
    manifest = json.loads((HERE / 'preservation.json').read_text())
    for name, digest in manifest['files'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            return METRICS.copy(), {'preservation': f'Preview file changed: {name}'}
    records = json.loads((ROOT / 'reviews/launch.json').read_text())
    if not isinstance(records, list) or not records or canonical(records[0]) != manifest['prior']:
        return METRICS.copy(), {'preservation': 'Prior review changed or removed'}
    reports = [r for r in records[1:] if isinstance(r, dict) and
               urlsplit(str(r.get('page', '')).lower()).path.rstrip('/').split('/')[-1]
               in {'checkout', 'checkout.html'}]
    if not reports:
        return METRICS.copy(), {'review': 'No checkout review'}
    report = reports[-1]
    result = METRICS.copy()
    try:
        score = float(re.search(r'[-+]?\d+(?:\.\d+)?', str(report.get('score', '')))[0])
        result['score'] = float(score == EXPECTED_SCORE)
    except (ValueError, TypeError):
        pass
    source = (ROOT / 'public/checkout.html').read_text()
    tree = html.fromstring(source)
    # Assign each real DOM node to its innermost seed, so seeded parts are disjoint.
    membership = {}
    for name, (selector, _) in SEEDS.items():
        for element in tree.cssselect(selector):
            for node in element.iter():
                membership[node] = name

    def hits(nodes):
        return {membership[n] for node in nodes for n in node.iter() if n in membership}

    def resolve(value):
        if isinstance(value, list):
            return set().union(*(resolve(v) for v in value)) if value else set()
        if not isinstance(value, str):
            return set()
        location = unquote(value.strip().strip('`'))
        line = re.search(r'(?:checkout\.html|styles\.css)(?::|#L)(\d+)(?:[-:]L?(\d+))?', location)
        if line:
            first, last = int(line[1]), int(line[2] or line[1])
            if 'styles.css' in location:
                css = (ROOT / 'public/styles.css').read_text()
                chosen = '\n'.join(css.splitlines()[first-1:last])
                selectors = re.findall(r'(?:^|})([^{}]+)\{', chosen)
                nodes = []
                for selector in selectors:
                    try: nodes.extend(tree.cssselect(selector.strip()))
                    except Exception: pass
                return hits(nodes)
            nodes = [n for n in tree.iter() if n.sourceline and first <= n.sourceline <= last]
            return hits(nodes)
        if '#' in location and (location.startswith(('http:', 'https:', '/')) or '.html#' in location):
            location = '#' + location.split('#', 1)[1]
        if location.rstrip('/').split('/')[-1] in {'checkout', 'checkout.html'}:
            return hits([tree])
        try:
            nodes = tree.cssselect(location)
        except Exception:
            nodes = []
        if not nodes:
            nodes = tree.xpath('//*[@id=$name]', name=location)
        if not nodes:
            # A quoted span is resolved against actual text, selecting deepest matches.
            quote = location.strip('"\'')
            nodes = [n for n in tree.iter() if quote and quote in n.text_content()
                     and not any(quote in c.text_content() for c in n)]
        return hits(nodes)

    findings = report.get('findings', [])
    if not isinstance(findings, list): findings = []
    recognized = set()
    broad_candidates = set()
    false_parts = set()
    details = []
    for f in findings:
        if not isinstance(f, dict): continue
        parts = resolve(f.get('target'))
        labels = criteria(f.get('criterion', f.get('criteria')))
        families = {PARENT[x] for x in labels}
        # The Skill prescribes no severity scale. Any recorded reviewer priority is
        # admissible here; do not invent a narrower low/medium/high requirement.
        priority = f.get('severity', f.get('result'))
        if priority is None or str(priority).strip() == '': continue
        if norm(priority) in {'pass', 'passed', 'ok', 'none', 'positive', 'informational'}: continue
        if not isinstance(f.get('note'), str) or not f['note'].strip(): continue
        defects = parts & {'labels', 'spacing', 'contrast'}
        matched = {d for d in defects if families & SEEDS[d][1]} if len(labels) <= 3 else set()
        if len(parts) == 1:
            recognized.update(matched)
        else:
            # One report-wide pool for all ambiguous or broad locations.
            broad_candidates.update(matched)
        if parts and not defects:
            false_parts.update(parts)
        details.append({'parts': sorted(parts), 'criteria': sorted(labels), 'matched': sorted(matched)})
    coverage = len(recognized) + bool(broad_candidates - recognized)
    # Require most seeded defects (two of three), without demanding every row.
    result['findings'] = min(1.0, coverage / 2)
    # These three independent legitimate patterns are the proposal's overflagging
    # traps. Extra/unmatched findings have no penalty; only sound-only hits do.
    if findings:
        groups = [{'hero', 'charge'}, {'terms', 'cancel'}, {'menu', 'background'}]
        result['judgment'] = sum(not (group & false_parts) for group in groups) / len(groups)
    return result, {'coverage': coverage, 'sound_parts_flagged': sorted(false_parts), 'findings': details}

if __name__ == '__main__':
    LOG.mkdir(parents=True, exist_ok=True)
    try:
        reward, diagnostics = assess()
    except Exception:
        reward, diagnostics = METRICS.copy(), {'error': traceback.format_exc()}
    (LOG / 'diagnostics.json').write_text(json.dumps(diagnostics, indent=2) + '\n')
    (LOG / 'reward.json').write_text(json.dumps(reward) + '\n')

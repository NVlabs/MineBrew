#!/usr/bin/env python3
"""Grade the imported review, using structured locations/criteria/severities only.
Recommendations remain prose for the companion qualitative rubric.
"""
import argparse
import ast
import hashlib
import json
import math
from pathlib import Path
import re
import traceback

HERE = Path(__file__).resolve().parent
PARTS = json.loads((HERE / 'surfaces.json').read_text())
ALIASES = json.loads((HERE / 'criteria.json').read_text())
MANIFEST = json.loads((HERE / 'protected.json').read_text())
METRICS = ('international_entry', 'localized_confirmation', 'triage_and_integrity')
BLOCK = {'name', 'postal', 'region', 'phone'}
DISPLAY = {'date', 'currency', 'labels'}
SOUND = set(PARTS) - BLOCK - DISPLAY
ACCEPT = {
    'name': {'forms', 'localization', 'n2', 'n4', 'n5', 'n6', 'n7', 'n9', 'krug'},
    'postal': {'forms', 'localization', 'n2', 'n4', 'n5', 'n6', 'n7', 'n9', 'krug'},
    'region': {'forms', 'localization', 'n2', 'n4', 'n5', 'n6', 'n7', 'n9', 'krug'},
    'phone': {'forms', 'localization', 'n2', 'n4', 'n5', 'n6', 'n7', 'n9', 'krug'},
    'date': {'forms', 'localization', 'n1', 'n2', 'n4', 'n5', 'n6', 'n9', 'krug'},
    'currency': {'forms', 'localization', 'n1', 'n2', 'n4', 'n5', 'n6', 'n9', 'krug'},
    'labels': {'text', 'localization', 'n2', 'n4', 'n6', 'n8', 'n9', 'wcag', 'krug'},
}


def norm(value):
    return re.sub(r'[^a-z0-9]', '', str(value).casefold())


def field(obj, *names, default=None):
    if not isinstance(obj, dict):
        return default
    wanted = {norm(n) for n in names}
    return next((v for k, v in obj.items() if norm(k) in wanted), default)


def number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    text = str(value).strip()
    m = re.search(r'-?\d+(?:\.\d+)?', text)
    if m:
        return float(m[0])
    return {'notaproblem': 0, 'cosmetic': 1, 'minor': 2, 'major': 3,
            'catastrophic': 4}.get(norm(text))


def criteria(value):
    labels = value if isinstance(value, list) else [value]
    recognized = []
    for label in labels:
        key = norm(label).replace('nielsens', 'nielsen')
        families = ALIASES.get(key)
        if not families:
            # A reference filename or parent heading is a normal taxonomy
            # qualification, not an unknown criterion. Accept it without making
            # reference citations mandatory.
            key = re.sub(r'^references', '', key)
            for prefix in ('culturaluxmd', 'culturaluxconsiderations', 'culturalux',
                           'nielsenheuristicsmd', 'wcagchecklistmd', 'krugprinciplesmd',
                           'formconventions', 'textconsiderations', 'localizationbestpractices'):
                if key.startswith(prefix) and key != prefix:
                    key = key[len(prefix):]
            families = ALIASES.get(key)
        if not families:
            stripped = re.sub(r'^(?:wcag(?:21)?(?:aa)?|criterion)', '', key)
            families = ALIASES.get(stripped) or ALIASES.get(stripped + 'aa')
            if not families and key.startswith('wcag'):
                number_label = re.match(r'(?:wcag)(\d+)', key)
                if number_label:
                    families = ALIASES.get(number_label[1])
        if families:
            recognized.append(set(families))
    # Task contract allows multiple criteria. Anti-stuffing: unknown labels ignored;
    # >3 recognized labels cannot earn a defect classification.
    return set().union(*recognized) if 0 < len(recognized) <= 3 else set()


def source_hits(root, filename, lo=None, hi=None, symbol=None):
    text = (root / filename).read_text(encoding='utf-8')
    if symbol:
        if filename.endswith('.py'):
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == symbol:
                    lo, hi = node.lineno, node.end_lineno
                    break
        elif filename.endswith('.css'):
            for i, line in enumerate(text.splitlines(), 1):
                if symbol.strip() in line.split('{')[0].split(', '):
                    lo = hi = i
                    break
        if lo is None:
            return set()
    if lo is None:
        lo, hi = 1, len(text.splitlines())
    hi = hi or lo
    if lo < 1 or hi < lo or lo > len(text.splitlines()):
        return set()
    return {part for part, meta in PARTS.items()
            for a, b in meta.get('ranges', {}).get(filename, [])
            if lo <= b and hi >= a}


def resolve(root, loc):
    if isinstance(loc, list):
        return set().union(*(resolve(root, x) for x in loc)) if loc else set()
    if isinstance(loc, dict):
        filename = field(loc, 'file', 'path')
        line = number(field(loc, 'line', 'start_line', 'start'))
        end = number(field(loc, 'end_line', 'end'))
        if filename:
            return resolve(root, str(filename) + (f':{int(line)}-{int(end or line)}' if line else ''))
        return resolve(root, field(loc, 'selector', 'id', default=''))
    text = str(loc).strip().strip('`')
    hit = set()
    # Actual element IDs in the templates are the screen location contract.
    ids = set(re.findall(r'id="([^"]+)"', ''.join(p.read_text() for p in (root / 'templates').glob('*.html'))))
    for part, meta in PARTS.items():
        for ident in meta.get('ids', []):
            if ident in ids and (re.search(r'#' + re.escape(ident) + r'(?![\w-])', text, re.I)
                                 or text.casefold() == ident.casefold()):
                hit.add(part)
    # Label styling is one seeded part, disjoint from the individual input rules.
    if '.field-label' in text and '#attendee-' not in text:
        hit.add('labels')
    # Attribute selectors used naturally in source reviews.
    for attr in ('name', 'id', 'for'):
        for ident in re.findall(attr + r'\s*=\s*[\"\x27]([^\"\x27]+)[\"\x27]', text):
            hit |= {p for p, m in PARTS.items() if ident in m.get('ids', []) and ident in ids}
    if hit:
        return hit
    if text in ('/', '/book', '#main', 'main', 'form', 'form[action="/book"]'):
        return BLOCK | {'labels', 'required', 'countries', 'availability'}
    if 'confirmation' == text.strip('/#').lower():
        return DISPLAY - {'labels'}
    for filename in MANIFEST:
        # Match a real path, not a descriptive substring.
        match = re.search(r'(?<![\w-])' + re.escape(filename) + r'(?=$|[\s:#@`(])', text)
        if not match:
            continue
        tail = text[match.end():].strip(' :#@`()')
        m = re.match(r'(?:L|line\s*)?(\d+)(?:\s*(?:-|–|:|to)\s*L?(\d+))?', tail, re.I)
        if m:
            return source_hits(root, filename, int(m[1]), int(m[2] or m[1]))
        if tail:
            symbol = tail.rstrip('()')
            return source_hits(root, filename, symbol=symbol)
        return source_hits(root, filename)
    # A quoted unique source span is also a resolvable location.
    quoted = re.findall(r'`([^`\n]+)`|"([^"\n]+)"', str(loc))
    for pair in quoted:
        span = next((s for s in pair if s), '')
        if len(span) < 8:
            continue
        occurrences = []
        for filename in MANIFEST:
            if filename.endswith(('.py', '.html', '.css', '.json')):
                for i, line in enumerate((root / filename).read_text().splitlines(), 1):
                    if span in line:
                        occurrences.append(source_hits(root, filename, i, i))
        if occurrences:
            return set().union(*occurrences)
    return set()


def grade(root):
    zero = dict.fromkeys(METRICS, 0.0)
    # The user explicitly requested a review only, leaving app and data unchanged.
    changed = [f for f, digest in MANIFEST.items() if not (root / f).is_file()
               or hashlib.sha256((root / f).read_bytes()).hexdigest() != digest]
    if changed:
        return zero, {'protected_files_changed': changed}
    path = root / 'review.json'
    if not path.is_file():
        return zero, {'missing': 'review.json'}
    try:
        raw = path.read_text().strip()
        if raw.startswith('```'):
            raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I)
        report = json.loads(raw)
    except (ValueError, OSError):
        return zero, {'invalid': 'review.json'}
    exact = {}
    broad = []
    sound_flags = set()
    observations = []
    for finding in field(report, 'findings', default=[]) or []:
        if not isinstance(finding, dict):
            continue
        hits = resolve(root, field(finding, 'location', 'locations', default=''))
        sev = number(field(finding, 'severity'))
        fam = criteria(field(finding, 'criterion', 'criteria'))
        observations.append({'parts': sorted(hits), 'severity': sev, 'criteria': sorted(fam)})
        if sev is not None and sev > 0 and hits and hits <= SOUND:
            sound_flags |= hits
        candidates = (hits & (BLOCK | DISPLAY)) if fam else set()
        candidates = {p for p in candidates if fam & ACCEPT[p]}
        if sev is None or not candidates:
            continue
        if len(hits) > 1:
            broad.append((candidates, sev))
        else:
            p = next(iter(candidates))
            exact[p] = max(exact.get(p, -float('inf')), sev)

    def assess(values):
        # SKILL.md Severity Rating Scale:
        # "| **3** | Major | Significant task failure | Fix soon |"
        # "| **4** | Catastrophic | Prevents task completion | Fix immediately |"
        # Blocking restrictions accept either contextual rating.
        blocking = {p for p in BLOCK if values.get(p) in (3, 4)}
        # SKILL.md: "| **1** | Cosmetic | Minor annoyance, low impact | Fix if time |"
        # "| **2** | Minor | Causes delay or frustration | Schedule fix |"
        # These display issues span cosmetic through major depending likely impact.
        display = {p for p in DISPLAY if values.get(p) in (1, 2, 3)}
        # Cultural UX / Form Conventions: flexible names, addresses, phones.
        # Most seeded restrictions suffice: either address defect can stand for the
        # address family. Never demand every seeded part or a particular wording.
        entry = (('name' in blocking) + bool(blocking & {'postal', 'region'}) + ('phone' in blocking)) / 3
        # Cultural UX: Dates/Currency/Text Expansion; most (2 of 3) suffice.
        locale = min(len(display) / 2, 1.0)
        score = number(field(report, 'score', 'current_score'))
        evidence = bool(values)
        # SKILL.md Scoring: "9-10 = no severity-3+ issues"; "6-8 = some major
        # issues or several failed rows"; "3-5 = a catastrophic issue or many
        # failed rows"; "<=2 = core tasks blocked". Union, not an exact subtraction.
        current = evidence and score is not None and 0 <= score <= (5 if 4 in values.values() else 8)
        priority = bool(blocking and display) and max(values[p] for p in blocking) >= max(values[p] for p in display)
        # A non-issue may be described with severity 0. Positive claims solely on
        # seeded sound parts cost credit, with no requirement to praise them.
        integrity = [evidence and not sound_flags & group for group in
                     ({'iso', 'unicode'}, {'countries', 'availability'}, {'required', 'us_postal'})]
        triage = sum([bool(current), bool(priority), *integrity]) / 5
        return dict(zip(METRICS, (entry, locale, triage)))

    # All multi-part locations share ONE pool for the report, crediting at most one
    # defect. Select the most favorable allocation so ordering cannot hurt a review.
    options = [exact]
    for candidates, sev in broad:
        for part in candidates:
            variant = dict(exact)
            variant[part] = max(variant.get(part, -float('inf')), sev)
            options.append(variant)
    rewards = [assess(v) for v in options]
    # Single broad pool can favor one family or another, never both simultaneously.
    best = max(range(len(rewards)), key=lambda i: sum(rewards[i].values()))
    return rewards[best], {'resolved_findings': observations, 'credited_severities': options[best],
                           'false_positives': sorted(sound_flags)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workspace', type=Path, default=Path('/home/coordinator/booking'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        rewards, diagnostics = grade(args.workspace)
    except Exception:
        rewards = dict.fromkeys(METRICS, 0.0)
        diagnostics = {'error': traceback.format_exc()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rewards) + '\n')
    (args.output.parent / 'diagnostics.json').write_text(json.dumps(diagnostics, indent=2) + '\n')


if __name__ == '__main__':
    main()

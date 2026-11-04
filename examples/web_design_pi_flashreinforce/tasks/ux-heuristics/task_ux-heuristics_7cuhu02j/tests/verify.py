"""Check the review-sheet contract; free prose is evaluated by rubric, not keywords."""
import hashlib
import json
import os
from pathlib import Path
import re
from difflib import SequenceMatcher

ROOT = Path(os.environ.get('ASSET_CONSOLE_ROOT', '/workspace/asset-console'))
LOG = Path('/logs/verifier')
TESTS = Path(__file__).resolve().parent
SECTIONS = ('conflict', 'context', 'decision', 'mitigation', 'validation')


def sections(text):
    result = {s: [] for s in SECTIONS}
    current = None
    for line in text.splitlines():
        # Heading levels/order and Markdown decoration are presentation choices.
        title = re.sub(r'^\s*(?:#{1,6}\s*|\d+[.)]\s*)', '', line)
        title = re.sub(r'[*_`#:]+', '', title).strip().casefold()
        title = title.removesuffix('s') if title in ('conflicts', 'mitigations') else title
        if title in result:
            current = title
        elif current:
            result[current].append(line)
    return {s: '\n'.join(lines).strip() for s, lines in result.items()}


def selection_value(line):
    # This is the user's machine-readable Selection field, not an analysis of prose.
    plain = re.sub(r'[*_`]', '', line).strip()
    match = re.match(r'^(?:[-+>]\s*|\|\s*)?selection\s*(?::|=|\|)\s*(.*?)\s*\|?$', plain, re.I)
    return match.group(1).strip() if match else None


def identify(value):
    words = re.findall(r'[a-z]+', value.casefold())
    names = ('dock', 'lens', 'relay')
    hits = [(i, n) for i, w in enumerate(words) for n in names if w == n]
    if not hits:
        # Allow a minor misspelling in an otherwise recognizable version name.
        hits = [(i, n) for i, w in enumerate(words) for n in names
                if len(w) >= 3 and SequenceMatcher(None, w, n).ratio() >= 0.85]
    if not hits:
        return None
    first_i, first = hits[0]
    for next_i, other in hits[1:]:
        if other != first:
            between = words[first_i + 1:next_i]
            # Lists are not a single choice; parenthetical rationale may name an alternative.
            if not between or all(w in ('and', 'or', 'plus', 'version') for w in between):
                return None
    return first


def grade():
    # User: "leave the console and evidence files as they are". One preservation
    # gate covers original inputs only; extra files and runtime caches are ignored.
    originals = json.loads((TESTS / 'originals.json').read_text())
    changed = [p for p, digest in originals.items()
               if not (ROOT / p).is_file()
               or hashlib.sha256((ROOT / p).read_bytes()).hexdigest() != digest]
    if changed:
        return 0.0, {'changed_inputs': changed}
    path = ROOT / 'decision.md'
    text = path.read_text() if path.is_file() else ''
    doc = sections(text)
    choices = [identify(v) for line in doc['decision'].splitlines()
               if (v := selection_value(line)) is not None]

    # Source: heuristic-conflicts.md, Resolution Framework Step 3:
    # "Critical data, irreversible | Error prevention > Efficiency"
    # "Frequent actions, low stakes | Efficiency > Error prevention".
    # SKILL.md Nielsen 3: "Undo beats ... dialogs"; Nielsen 7: "keyboard
    # shortcuts, bulk actions ... Progressive disclosure".
    # Relay is the only implemented option satisfying both task contexts:
    # collapsed advanced controls + bulk/keyboard + archive undo + purge review.
    # This is determined from the seeded app and service, not a reference answer.
    right_choice = bool(choices) and all(c == 'relay' for c in choices)

    # Source: heuristic-conflicts.md Decision Documentation: "Conflict", "Context",
    # "Decision", "Mitigation", "Validation". Five independent completeness
    # assertions; no word counts, mandatory citations, UX scores or prose lexicon.
    # For a choice every assertion requires the right choice. The rubric judges
    # explanation quality, actual costs, recommendations and proposed validation.
    present = {}
    for name in SECTIONS:
        body = '\n'.join(line for line in doc[name].splitlines()
                         if selection_value(line) is None)
        body = re.sub(r'[\s#*_`>\-|=]+', '', body)
        present[name] = bool(body)
    checks = [right_choice and present[s] for s in SECTIONS]
    return sum(checks) / len(checks), {'selection': choices, 'sections_present': present,
                                    'assertions': checks}


LOG.mkdir(parents=True, exist_ok=True)
(LOG / 'reward.txt').unlink(missing_ok=True)
try:
    score, diagnostic = grade()
except Exception as exc:
    score, diagnostic = 0.0, {'error': type(exc).__name__, 'detail': str(exc)}
(LOG / 'diagnostics.json').write_text(json.dumps(diagnostic, indent=2) + '\n')
(LOG / 'reward.json').write_text(json.dumps({'release_recommendation': score}) + '\n')

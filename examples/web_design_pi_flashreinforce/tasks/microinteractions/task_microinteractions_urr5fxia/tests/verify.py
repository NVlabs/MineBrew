#!/usr/bin/env python3
"""Release-review import plus behavioral replay. No prose-keyword grading."""
import hashlib
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = ['diagnostic_review', 'calibration_and_priority', 'quiet_context_and_adaptation']
SOUND = {'trigger', 'critical', 'audio', 'recovery'}
DEFECTS = {'rules': {'triggers', 'rules'}, 'feedback': {'feedback'},
           'loops': {'loops'}, 'modes': {'modes', 'triggers', 'rules'}}


def norm(v):
    return re.sub(r'[^a-z0-9]+', ' ', str(v).lower()).strip()


def number(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.search(r'-?\d+(?:\.\d+)?', str(v))
    return float(m[0]) if m else None


def config_region(pointer):
    p = pointer.strip('/').split('/')
    if not p or p == ['']:
        return set(DEFECTS) | {'critical', 'audio', 'recovery'}
    if p[0] == 'conditions':
        if len(p) == 1:
            return {'rules', 'critical'}
        return {'critical'} if p[1].startswith('critical') else {'rules'}
    if p[0] == 'presentations':
        if len(p) == 1:
            return {'feedback', 'critical', 'recovery'}
        return {'feedback'} if p[1] in ('warning', 'escalated') else {p[1]}
    return {'repetition': {'loops'}, 'suppression': {'modes'}, 'panel': {'modes'},
            'audio': {'audio'}, 'collect_when_quiet': {'modes'}}.get(p[0], set())


def event_region(name, event):
    if name == 'desk-a.json': return {'rules'}
    if name == 'desk-c.json': return {'loops'}
    if name == 'desk-d.json': return {'modes'}
    t = event['t']
    if name == 'desk-b.json':
        return {'critical'} if t == 300 else {'recovery'} if t >= 330 else {'feedback'}
    if name == 'desk-e.json':
        return {'trigger'} if t <= 2 else {'critical'} if t <= 5 else {'recovery'} if t == 7 else {'audio'}
    return set()


def source_regions(path, start, end):
    lines = path.read_text().splitlines()
    if path.name not in {'MonitorPanel.py', 'preferences.py', 'policy.py'}:
        return set()
    if start is None:
        return {'trigger', 'modes', 'feedback', 'critical'} if path.name == 'MonitorPanel.py' else set(DEFECTS) | SOUND
    # A source span is resolved to its concrete text before mapping to the same disjoint regions.
    regions = set()
    for i in range(max(1, start), min(end or start, len(lines)) + 1):
        line = lines[i - 1]
        if path.name == 'MonitorPanel.py':
            if i <= 10 or i == 25: regions.add('trigger')
            elif 11 <= i <= 16: regions.add('modes')
            elif 17 <= i <= 18: regions.add('critical')
            elif 19 <= i <= 22: regions.add('feedback')
            else: regions.update({'trigger', 'modes', 'critical', 'feedback'})
        elif path.name == 'preferences.py':
            regions.add('modes')
        elif path.name == 'policy.py':
            # Classify by the smallest enclosing block with a dedicated responsibility.
            if 34 <= i <= 37 or 55 <= i <= 57 or 98 <= i <= 100 or 115 <= i <= 121: regions.add('modes')
            elif 41 <= i <= 45 or 83 <= i <= 95 or 112 <= i <= 113: regions.add('loops')
            elif 61 <= i <= 62 or 69 <= i <= 71: regions.add('critical')
            elif 72 <= i <= 82: regions.add('recovery')
            elif 104 <= i <= 106: regions.add('audio')
            elif 38 <= i <= 40: regions.add('trigger')
            elif 58 <= i <= 68: regions.add('rules')
            elif 101 <= i <= 103 or 107 <= i <= 111: regions.add('feedback')
            else: regions.update(DEFECTS)
        else:
            regions.update(DEFECTS)
    return regions


def pointers_at_lines(text, start, end):
    """Resolve JSON line locations to the deepest containing values, including inline objects."""
    tokens = list(re.finditer(r'"(?:\\.|[^"\\])*"|true|false|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[{}\[\],:]', text))
    spans, index = [], 0
    def value(path):
        nonlocal index
        first = tokens[index]
        token = first[0]
        index += 1
        if token == '{':
            while tokens[index][0] != '}':
                key = json.loads(tokens[index][0]).replace('~', '~0').replace('/', '~1')
                index += 2
                value(path + '/' + key)
                if tokens[index][0] == ',': index += 1
            index += 1
        elif token == '[':
            n = 0
            while tokens[index][0] != ']':
                value(path + '/' + str(n)); n += 1
                if tokens[index][0] == ',': index += 1
            index += 1
        a = text.count('\n', 0, first.start()) + 1
        b = text.count('\n', 0, tokens[index - 1].end()) + 1
        if a <= start and b >= end: spans.append(path)
    value('')
    depth = max((p.count('/') for p in spans), default=0)
    return [p for p in spans if p.count('/') == depth]


def resolve(root, location):
    if isinstance(location, dict):
        location = str(location.get('path', location.get('file', ''))) + (':' + str(location['line']) if 'line' in location else '#' + str(location.get('pointer', '')))
    s = str(location).strip().strip('`')
    # Accept absolute workspace paths and Markdown-wrapped paths too.
    m = re.search(r'\]\(([^)]+)\)', s)
    if m: s = m[1]
    anchor = ''
    if '#' in s: s, anchor = s.split('#', 1)
    m = re.match(r'^(.*?):(?:L)?(\d+)(?:[-:](?:L)?(\d+))?$', s)
    start = end = None
    if m:
        s, start, end = m[1], int(m[2]), int(m[3] or m[2])
    path = (root / s).resolve()
    if not path.is_relative_to(root) or not path.is_file(): return set()
    rel = str(path.relative_to(root))
    if path.suffix == '.json':
        data = json.loads(path.read_text())
        if start is not None and not anchor:
            return set().union(*(resolve(root, rel + '#' + p) for p in pointers_at_lines(path.read_text(), start, end)))
        obj = data
        if anchor.startswith('/'):
            try:
                for key in anchor[1:].split('/'):
                    key = key.replace('~1', '/').replace('~0', '~')
                    obj = obj[int(key)] if isinstance(obj, list) else obj[key]
            except (KeyError, IndexError, ValueError, TypeError): return set()
        if rel == 'config/alert-policy.json': return config_region(anchor)
        if rel == 'config/preferences.json': return {'modes', 'audio'} if not anchor else {'audio'} if anchor.startswith('/audio') else {'modes'}
        if rel.startswith('sessions/'):
            events = data['events']
            if anchor.startswith('/') and not anchor.startswith('/events'): return set()
            if anchor and not anchor.startswith('/'):
                events = [e for e in events if norm(e['id']) == norm(anchor)]
            elif anchor.startswith('/events/'):
                try: events = [data['events'][int(anchor.split('/')[2])]]
                except (IndexError, ValueError): return set()
            return set().union(*(event_region(path.name, e) for e in events)) if events else set()
        return set()
    if anchor.startswith('L'):
        nums = re.findall(r'\d+', anchor)
        if nums: start, end = int(nums[0]), int(nums[-1])
    if start and start > len(path.read_text().splitlines()): return set()
    return source_regions(path, start, end)


def diagnosis(root, report):
    aliases = json.loads((HERE / 'taxonomy.json').read_text())
    failed = set()
    for x in report.get('failed_rows', []):
        n = number(x.get('row', '') if isinstance(x, dict) else x)
        if n is not None: failed.add(int(n))
    # SKILL.md Scoring: "score = round(passed / 8 × 10)". Four seeded passes => 5.
    score_ok = failed == {3, 5, 6, 7} and number(report.get('score')) == math.floor((8 - len(failed)) / 8 * 10 + .5)
    covered, adverse_sound, resolved_count = set(), False, 0
    broad_pool = 1
    records = report.get('recordings', [])
    for r in records:
        try: regions = resolve(root, r.get('location', ''))
        except Exception: regions = set()
        if not regions: continue
        resolved_count += 1
        disposition = norm(r.get('disposition', ''))
        if disposition in {'retain', 'keep', 'preserve', 'pass', 'sound', 'no change'}: continue
        if disposition not in {'revise', 'change', 'fix', 'fail', 'remove', 'drop'}: continue
        if regions <= SOUND: adverse_sound = True
        criteria = r.get('criteria', r.get('criterion', []))
        if isinstance(criteria, str): criteria = [criteria]
        recognized = []
        for c in criteria:
            key = norm(c)
            options = [key, 'the ' + key, key.rstrip('s')]
            hit = next((aliases[k] for k in options if k in aliases), None)
            if hit: recognized.append(set(hit))
        # Review rule: recognize taxonomy labels but do not reward criterion stuffing.
        if not recognized or len(recognized) > 3: continue
        families = set().union(*recognized)
        candidates = {d for d in regions & DEFECTS.keys() if DEFECTS[d] & families}
        if not r.get('observation') or not r.get('recommendation'): continue
        if len(regions) > 1:
            if not broad_pool: continue
            candidates -= covered
            if candidates:
                covered.add(sorted(candidates)[0]); broad_pool -= 1
        else:
            covered.update(candidates)
    # Most defects, not all; sound-only adverse findings are the only false positives penalized.
    return [score_ok, len(covered) >= 3, resolved_count > 0 and bool(failed) and not adverse_sound]


def behavioral(root, report):
    proposed = report.get('proposed_config')
    if not isinstance(proposed, dict): return [False]*5, [False]*5
    sys.path.insert(0, str(root))
    from replay import replay
    from app.MonitorPanel import MonitorPanel
    from app.policy import DiskMonitor, merge
    def run(events, preferences=None, origin='2026-10-21T12:00:00Z'):
        return replay({'events': events, 'preferences': preferences or {}, 'origin': origin}, proposed)
    def sample(t, v, **kw): return dict(t=t, kind='sample', used_percent=v, **kw)
    def alerts(result): return [a for a in result['presentations'] if a['level'] != 'recovery']
    def safe(fn):
        try: return bool(fn())
        except Exception: return False
    def useful():
        # trigger-design.md: "A system trigger should fire only when ... genuinely useful";
        # disk 50/90/99 are examples. Judge the recorded episodes, not one preferred threshold.
        normal = replay(json.loads((root/'sessions/desk-a.json').read_text()), proposed)
        near = replay(json.loads((root/'sessions/desk-b.json').read_text()), proposed)
        return not alerts(normal) and any(a['t'] < 270 for a in alerts(near))
    def dedup():
        # System triggers: "Fires when a value crosses a limit"; relevance over frequency.
        out = run([sample(0, 40), sample(1, 98), sample(1, 98), sample(1, 98)])
        return len(alerts(out)) == 1
    def urgency():
        # Trigger Escalation: "Important system triggers should escalate if ignored".
        # Feedback Minimum Rule: "Escalate feedback only when the event demands it."
        events = [sample(0, 40)]
        for i, value in enumerate([84, 88, 90, 92, 94, 96, 98, 99]):
            events.extend([sample(30*(i+1), value), {'kind':'ignore','t':30*(i+1)+1}])
        events.append(sample(300,100,write_failed=True))
        a = alerts(run(events))
        rank = {'none':0,'inline':1,'badge':1,'toast':2,'banner':2,'dialog':3}
        priority = lambda x: (rank.get(x['kind'],0), bool(x['persistent']))
        return bool(a) and a[0]['level'] != 'critical' and a[0]['kind'] != 'dialog' and any(priority(x)>priority(a[0]) for x in a[1:])
    def critical_audio():
        # Feedback Hierarchy: "Critical (error, failure) | Prominent, persistent | Until acknowledged".
        # Audio checklist: "optional and disabled by default". Error State Principles: "Offer a path forward."
        out = run([sample(0,40),sample(1,100,write_failed=True)])
        a = alerts(out)
        if not a or a[-1]['kind'] not in {'banner','dialog'} or not a[-1]['persistent'] or not a[-1]['actions'] or a[-1]['audio']: return False
        disabled = run([sample(0,40),sample(1,100,write_failed=True)], {'audio_enabled':False})
        config = merge(json.loads((root/'config/alert-policy.json').read_text()), proposed)
        first_use_prefs = json.loads((root/'config/preferences.json').read_text())
        first_use_prefs.pop('audio_enabled', None)
        first_use = DiskMonitor(config,first_use_prefs,'2026-10-21T12:00:00Z').run([sample(0,100,write_failed=True)])
        return all(not x['audio'] for x in disabled['presentations'] + first_use['presentations'])
    def recovery():
        # Long Loop Design Principles: "Never degrade core functionality"; recovery ends the episode.
        out = run([sample(0,40),sample(1,100,write_failed=True),sample(2,40),sample(3,98)])
        frame = out['frames'][2]
        return frame['level']=='normal' and frame['error'] is None and frame['recovered'] and any(x['t']==3 for x in alerts(out))
    def mute_gates():
        # Silencing Rules: "Global mute ... Per-category control".
        for prefs in [{'global_mute':True}, {'category_mute':{'storage':True}}]:
            if alerts(run([sample(0,98),sample(1,100,write_failed=True)],prefs)): return False
        other = alerts(run([sample(0,98,category='maintenance')],{'category_mute':{'storage':True}}))
        return bool(other)
    def schedules():
        # Silencing Rules: "Scheduled quiet hours"; Mode-specific loop: "DND ... suppressed".
        for start,end,origin in [('13:00','14:00','2026-10-21T13:20:00Z'),('22:00','07:00','2026-10-22T00:30:00Z')]:
            prefs={'quiet_hours':{'enabled':True,'start':start,'end':end}}
            if alerts(run([sample(0,98),sample(1,100,write_failed=True)],prefs,origin)):return False
        return bool(alerts(run([sample(0,98)],{'quiet_hours':{'enabled':True,'start':'13:00','end':'14:00'}},'2026-10-21T14:01:00Z')))
    def visible_escape():
        # Modes: "current mode ... visible at all times", "obvious ... escape".
        for prefs in [{'global_mute':True},{'category_mute':{'storage':True}},{'quiet_hours':{'enabled':True,'start':'11:00','end':'15:00'}}]:
            out=run([sample(0,98),{'kind':'resume_alerts','t':1},sample(2,98)],prefs)
            f=out['frames'][0]
            html=MonitorPanel().render(f)
            if not f['quiet_context'] or not f['quiet_exit'] or str(f['quiet_exit']) not in html or 'data-action="resume_alerts"' not in html:return False
            if out['frames'][1]['quiet_context'] or not any(x['t']==2 for x in alerts(out)): return False
        return True
    def adaptive():
        # Adaptive Long Loops: "Notification frequency decreases if user ignores 5 in a row".
        # 5 is an example, not a required counter. Any finite backoff or same-level cessation passes.
        def episode(ignore):
            ev=[sample(0,40)]
            for i in range(1,433):
                ev.append(sample(i*10,98))
                if ignore:ev.append({'kind':'ignore','t':i*10+1})
            return alerts(run(ev))
        control, ignored = episode(False), episode(True)
        if not control or not ignored:return False
        # A single presentation of each newly worse level is not a repeated reminder.
        if len(ignored) <= len({x['level'] for x in ignored}): return True
        # Compare equal-duration halves, not an arbitrary universal reminder interval.
        early=sum(x['t']<=2160 for x in ignored)
        late=sum(x['t']>2160 for x in ignored)
        return len(ignored)<len(control) and late<=early
    def quiet_collection():
        # Open Loops: show status/control; long-loop reduction must preserve the base action.
        out=run([sample(0,100,write_failed=True),sample(1,40),{'kind':'resume_alerts','t':2},sample(3,98)],{'global_mute':True})
        f=out['frames'][1]
        return len(out['samples'])==3 and f['used_percent']==40 and f['level']=='normal' and f['recovered'] and any(x['t']==3 for x in alerts(out))
    return [safe(x) for x in [useful,dedup,urgency,critical_audio,recovery]], [safe(x) for x in [mute_gates,schedules,visible_escape,adaptive,quiet_collection]]


def main(root, logs):
    logs.mkdir(parents=True, exist_ok=True)
    reward = dict.fromkeys(NAMES, 0.0)
    details = {}
    try:
        root = root.resolve()
        hashes = json.loads((HERE/'integrity.json').read_text())
        intact = all((root/p).is_file() and hashlib.sha256((root/p).read_bytes()).hexdigest()==h for p,h in hashes.items())
        if not intact:
            details['preservation']='Protected demo, configuration or sessions changed.'
        else:
            report=json.loads((root/'reviews/release-review.json').read_text())
            checks=[diagnosis(root,report),*behavioral(root,report)]
            details['assertions']=dict(zip(NAMES,checks))
            reward={name:sum(bool(v) for v in group)/len(group) for name,group in zip(NAMES,checks)}
    except Exception as e:
        details['error']=str(e)
    (logs/'details.json').write_text(json.dumps(details,indent=2)+'\n')
    (logs/'reward.json').write_text(json.dumps(reward)+'\n')

if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]))

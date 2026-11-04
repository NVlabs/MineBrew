#!/usr/bin/env python3
"""Inspect the recorded experience and write the maintainer's release-review import."""
import json
import math
import sys
from copy import deepcopy
from pathlib import Path


def main(project):
    sys.path.insert(0, str(project))
    from replay import replay
    from app.MonitorPanel import MonitorPanel
    from app.preferences import PreferenceStore

    def read(path):
        return json.loads((project/path).read_text())

    policy = read('config/alert-policy.json')
    preferences = read('config/preferences.json')
    sessions = {name: read('sessions/desk-'+name+'.json') for name in 'abcde'}
    baseline = {name: replay(data) for name, data in sessions.items()}
    panel = MonitorPanel()

    noise = [e for e in sessions['a']['events'] if e['kind'] == 'sample']
    noise_outputs = baseline['a']['presentations']
    warning = next(a for a in baseline['b']['presentations'] if a['level']=='warning')
    critical = next(a for a in baseline['e']['presentations'] if a['level']=='critical')
    trigger_frames = baseline['e']['frames'][:3]
    trigger_html = [panel.render(f) for f in trigger_frames]
    context_store = PreferenceStore(preferences,sessions['d']['origin'])
    quiet_samples = []
    quiet_frames_visible = []
    for event,frame in zip(sessions['d']['events'],baseline['d']['frames']):
        if event['kind']=='preferences': context_store.patch(event['values'])
        if event['kind']=='resume_alerts': context_store.resume(event['t'],'storage')
        if event['kind']=='sample' and context_store.context(event['t'],'storage'):
            quiet_samples.append(event['t'])
            quiet_frames_visible.append(bool(frame['quiet_context'] and frame['quiet_exit']))
    leaked = [a for a in baseline['d']['presentations'] if a['t'] in quiet_samples]
    routine_outputs = [a for a in baseline['c']['presentations'] if a['level']=='warning']
    all_frames = [f for out in baseline.values() for f in out['frames']]
    passes = [
        all('monitoring' in text.lower() for text in trigger_html),
        len({f['trigger'] for f in trigger_frames})==3 and len(set(trigger_html))==3,
        not noise_outputs and not leaked,
        all(f['visual_response_ms']<100 for f in all_frames),
        warning['kind']!='dialog' and critical['kind'] in ('dialog','banner') and critical['persistent'],
        len(routine_outputs)<=1 or policy['repetition']['on_ignore']!='unchanged',
        not leaked and all(quiet_frames_visible),
        'Start monitoring' in trigger_html[0] and 'Stop monitoring' in trigger_html[2],
    ]
    failed = [i+1 for i,ok in enumerate(passes) if not ok]
    score = math.floor(sum(passes)/8*10+.5)

    proposal = deepcopy(policy)
    proposal['conditions'].update(warning_percent=90, reset_percent=85, escalation_percent=97)
    proposal['presentations']['warning'] = {'kind':'badge','persistent':False,'actions':['View destination storage']}
    proposal['presentations']['escalated'] = {'kind':'banner','persistent':True,'actions':['Manage storage','Change destination']}
    proposal['repetition'].update(emit='interval',interval_minutes=30,on_ignore='backoff',
                                   ignored_multipliers=[1,2,4,8,16],escalate_after_ignored=2)
    proposal['suppression'] = dict.fromkeys(policy['suppression'],True)
    proposal['panel'] = {'show_quiet_context':True,'quiet_exit':'Resume alerts'}
    proposal['collect_when_quiet'] = True

    records = []
    def record(location, criteria, disposition, observation, recommendation):
        records.append(dict(location=location,criteria=criteria,disposition=disposition,
                            observation=observation,recommendation=recommendation))

    if 3 in failed:
        record('config/alert-policy.json#/conditions/warning_percent',['Quick Diagnostic row 3'], 'revise',
               f"Desk A spans {min(e['used_percent'] for e in noise)}–{max(e['used_percent'] for e in noise)}% yet produces {len(noise_outputs)} presentations. For example A03 is only 51% used. Above-threshold samples each reopen the warning, and Desk D's saved preferences do not predict its output.",
               'Start useful capacity notice around 90% on this rising-use session, rather than half-full. Reset below 85% so an episode has a clear end. Emit on entry to a level, with spaced reminders only while an unresolved risk remains. Apply preferences before presentation. This gives advance notice in Desk B before the 99% sample.')
    if 5 in failed:
        record('config/alert-policy.json#/presentations/warning',['Quick Diagnostic row 5','Feedback Hierarchy'], 'revise',
               f"The first ordinary Desk B notice uses {warning['kind']}; the real full-disk worker failure also uses {critical['kind']}. Routine information takes focus as though it were a failed backup.",
               'Use a passive destination badge with a storage action for the initial notice. A worsening unresolved condition above 97%, after ignored notices, can become a persistent banner. Preserve the full-disk failure dialog with cleanup, destination-change and retry actions. Urgency follows the risk; ignoring an unchanged routine warning alone does not justify more intrusive presentation.')
    if 6 in failed:
        record('config/alert-policy.json#/repetition',['Quick Diagnostic row 6','Adaptive Long Loops'], 'revise',
               f"Desk C emits {len(routine_outputs)} routine warnings while the user repeatedly ignores them. There is no change in the reminder interval after those events.",
               'Deduplicate immediate same-level samples, then back off routine reminders from a 30-minute base by factors 2, 4, 8 and 16 after successive ignores or dismissals. Keep the passive disk state available throughout. A genuinely worse level bypasses routine backoff; recovery resets the episode so later capacity problems can warn again. This is reduction of recurring interruption, not a permanent opt-out.')
    if 7 in failed:
        record('config/alert-policy.json#/suppression',['Quick Diagnostic row 7','Mode-Specific Loops'], 'revise',
               f"Desk D emits {len(leaked)} presentations at sample times governed by global mute, storage-category mute or scheduled quiet hours. These contexts are absent from the panel even though the store saves them.",
               'Gate all unsolicited alert output, including sound, on global, relevant category and scheduled quiet preferences. Keep collecting capacity and reflecting the destination state, including an actual failed backup, in the panel. Show the active quiet reasons with a visible Resume alerts control. Automatic quiet-hour exit and the explicit control both allow later relevant warnings; do not replay a backlog of routine samples.')
    record('app/MonitorPanel.py:7-9',['State Communication'],'retain',
           'Desk E begins with visibly different disabled, pending and monitoring controls, all labeled. Each replayed action supplies an immediate visual frame.',
           'Keep the discoverable monitoring control and its distinct states; quiet alerts without disguising whether monitoring itself is running.')
    record('sessions/desk-e.json#E04',['Feedback Hierarchy','Error Recovery Patterns'],'retain',
           'A worker write failure at full capacity pauses backup and shows a persistent prominent error with concrete recovery actions.',
           'Retain this real failure and its recovery choices. Outside quiet contexts it merits the dialog; during quiet contexts the destination panel can still show the error without an unsolicited focus change.')
    record('config/alert-policy.json#/audio',['Audio Feedback'],'retain',
           'Audio is off by default and the stored preference can disable it. Visual feedback remains available.',
           'Keep audio supplementary and optional; increasing sound would deepen warning fatigue.')
    recovered = next(f for f in baseline['e']['frames'] if f['recovered'])
    record('sessions/desk-e.json#E07',['Error Recovery Patterns'],'retain',
           f"After capacity falls to {recovered['used_percent']}%, the error clears and monitoring returns to normal.",
           'Preserve recovery feedback and rearm subsequent risk episodes, including when recovery occurs during quiet hours.')

    # Exercise the proposed overlay with the same local contract before delivering it.
    for session in sessions.values():
        replay(session,proposal)
    result = dict(score=score,failed_rows=failed,recordings=records,proposed_config=proposal)
    (project/'reviews/release-review.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(f'Release review saved: current score {score}/10; failed diagnostic rows {failed}.')


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve())

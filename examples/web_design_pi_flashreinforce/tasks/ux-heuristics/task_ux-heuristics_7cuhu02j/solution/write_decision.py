"""Prepare the design-review recommendation from the supplied candidate evidence."""
import csv
import importlib.util
import json
from pathlib import Path
import sys


def write_recommendation(root):
    variants = json.loads((root / 'web/variants.json').read_text())
    fixture = json.loads((root / 'fixtures/assets.json').read_text())
    workflow = (root / 'notes/workflow.md').read_text()
    with (root / 'notes/interaction-measurements.csv').open() as f:
        measurements = list(csv.DictReader(f))
    spec = importlib.util.spec_from_file_location('asset_service', root / 'service.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # Exercise the local contract on an isolated copy; no fixture or source edits.
    service = module.AssetService(fixture)
    active = next(a['id'] for a in fixture if not a['archived'])
    service.action('archive', [active])
    assert next(a for a in service.list() if a['id'] == active)['recovery_copy']
    service.undo()
    assert not next(a for a in service.list() if a['id'] == active)['archived']
    service.action('archive', [active])
    service.action('purge', [active])
    assert all(a['id'] != active for a in service.list())
    try:
        service.action('restore', [active])
    except ValueError:
        pass
    else:
        raise RuntimeError('Recheck the purge contract before recommending a release.')

    # The recommendation balances everyday reversible volume and rare data loss.
    selected = next(v for v in variants.values()
                    if v['advanced'] == 'collapsed' and v['bulk'] and v['keyboard']
                    and v['undo'] and v['confirm'] == 'purge')
    name = selected['name']
    archive_times = {row['version']: row['elapsed_seconds'] for row in measurements
                     if row['scripted_task'].startswith('archive ')}
    if not workflow.strip():
        raise RuntimeError('Missing desk context.')
    report = f'''## Conflict

Nielsen 7 (flexibility and efficiency) pulls toward expert accelerators, while
Nielsen 5 (error prevention) asks us to prevent costly selection errors. Nielsen
3's control and freedom favors easy recovery over repeated approval. The
simplicity/flexibility and discoverability/minimalism tensions are real: showing
all filters helps rights editors find them but adds scanning work for helpers.
Guidance versus control matters because the same walkthrough can orient a new
helper and interrupt an experienced editor. Consistency should preserve familiar
action names and patterns while allowing different prominence and safeguards for
a rare permanent operation.

## Context

Eight editors use the console daily under publishing deadlines; four rotating
helpers use it once or twice a month. Last month's 1,460 archives and 980 tag
updates, often covering 8–25 records at a time, far outnumber the three purges.
Rights editors also need owner/license/usage combinations, so removing power
features would lose a real task.

The shared service keeps the asset and recovery copy on archive; Restore returns
it to the active list. Its undo history also supports archive and tag recovery.
Purge removes the record and recovery object and invalidates affected undo
history. The earlier wrong purge caused a missed deadline and a second delivery
fee. These operations have different consequences even though both remove a row
from the current view.

The CSV records trained, scripted paths: archive is {archive_times['Dock']} seconds
in Dock, {archive_times['Lens']} in Lens and {archive_times['Relay']} in Relay.
Those observations support a concern about repeated interruption, but do not
establish novice success or safety. The supplied notes are not user research.

## Decision

Selection: {name}

Ship {name} for this team. Keep visible search and common actions, bulk selection
and keyboard access for frequent triage. Its archive and retag Undo supports quick
recovery without a modal review on every routine operation. Keep the distinct,
cancelable permanent-purge confirmation listing the selected assets and explaining
that the recovery copy is lost. The lead's rare purge merits deliberate friction;
daily reversible work should remain quick.

Dock has the fastest scripted path and immediate access to every expert filter,
but its unconfirmed irreversible purge is too exposed for the recorded loss.
Lens gives occasional helpers clear guidance and explicit review, but repeatedly
blocks trained editors' ordinary filtering, tags and archives. Those strengths
are useful reference points; neither uniform immediate action nor uniform review
fits both task types. {name}'s labelled advanced reveal and separate maintenance
area retain the same vocabulary while varying emphasis with context.

## Mitigation

Accept that {name} adds a reveal for expert filters and offers less step-by-step
orientation than Lens. Propose a brief optional, skippable walkthrough and concise
contextual help for helpers: where archives go, how to Undo or Restore, and why
Purge is permanent. Keep Advanced filters easy to recognize; trial an owner/license
example or remembered expanded state for frequent rights editors. These are
follow-up proposals, not changes already made.

Preserve the existing common buttons, bulk actions, Undo and accelerators. Keyboard
preferences already save a way to disable single-character shortcuts, and
shortcuts ignore typing in fields. That is sound under WCAG 2.1.4's disable-or-remap
condition; don't remove useful shortcuts or force everyone to memorize them. Help
and visible controls should complement expert paths without turning into a
compulsory review for every tag or archive.

## Validation

Before broad rollout, observe a small mix of daily editors and rotating helpers
using disposable fixtures. Have them search, bulk retag/archive, recover an
intentional wrong archive, find owner+license filters, and cancel then deliberately
complete a purge. Ask them to explain archive versus purge before they commit.
Observe completion, pauses, selection mistakes, discovery, recovery and
understanding of permanent loss; compare triage interruption with Lens and expert
filter access with Dock where those trade-offs are disputed.

We'll have support for this recommendation if daily work stays efficient while
helpers can discover common tasks, recover slips and understand purge's limit
without coaching. If discovery or recovery breaks down, revise help and reveal
labels and repeat those tasks. If purge consequences are misunderstood, revise
its review before release. These sessions are proposed; no participant findings
or safety claims are being inferred from the scripted timings.
'''
    (root / 'decision.md').write_text(report)


if __name__ == '__main__':
    write_recommendation(Path(sys.argv[1]).resolve())

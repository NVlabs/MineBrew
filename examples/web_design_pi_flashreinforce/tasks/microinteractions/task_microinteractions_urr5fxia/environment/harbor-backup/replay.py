#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
from app.policy import DiskMonitor, merge
from app.MonitorPanel import MonitorPanel

ROOT = Path(__file__).resolve().parent

def replay(session, proposed=None):
    config = json.loads((ROOT / 'config/alert-policy.json').read_text())
    config = merge(config, proposed or {})
    prefs = json.loads((ROOT / 'config/preferences.json').read_text())
    prefs = merge(prefs, session.get('preferences', {}))
    return DiskMonitor(config, prefs, session['origin']).run(session['events'])

if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Replay the local destination monitor with a virtual clock.')
    p.add_argument('session', help='session JSON path')
    p.add_argument('--review', help='release-review JSON, overlays proposed_config')
    p.add_argument('--html', help='write the last MonitorPanel frame as HTML')
    args = p.parse_args()
    proposed = json.loads(Path(args.review).read_text()).get('proposed_config') if args.review else None
    out = replay(json.loads(Path(args.session).read_text()), proposed)
    if args.html:
        Path(args.html).write_text(MonitorPanel().render(out['frames'][-1]))
    print(json.dumps(out, indent=2))

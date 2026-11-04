# Harbor Backup destination monitor

This is the local monitor harness for the desktop utility. The capacity source and clock are virtual. Nothing reads or writes an actual backup destination. Python 3.12, standard library only.

Run a recorded session from this directory:

    python3 replay.py sessions/desk-b.json
    python3 replay.py sessions/desk-d.json --html /tmp/monitor.html
    python3 replay.py sessions/desk-b.json --review reviews/release-review.json

Output contains panel frames, presentation events, and collected capacity samples. `--html` exports the last MonitorPanel frame for inspection. Presentation `kind` is one of none, inline, badge, toast, banner, dialog; only dialog takes focus. The exported HTML is a snapshot; controls dispatch the corresponding replay event in the desktop shell.

The recordings are synthetic exports from tester sessions. `t` is elapsed minutes from `origin` (UTC). Preference events persist for subsequent events. `ignore` means the user continued working without acting on the alert. `dismiss` closes a transient presentation. `acknowledge` closes the current presentation. Monitoring controls use `monitor` events with `state` monitoring, pending, or disabled. The `resume_alerts` control clears the current silencing preferences. Samples can include a failed write reported by the backup worker.

The release tooling imports `reviews/release-review.json` using `reviews/review.schema.json`. Record locations can be JSON pointers (`config/alert-policy.json#/conditions`), event IDs (`sessions/desk-a.json#A03`), or source file line locations. Recordings are review observations, not runtime events. Proposed config is overlaid on the current policy for replay. See `config/format.md` for the policy field contract.

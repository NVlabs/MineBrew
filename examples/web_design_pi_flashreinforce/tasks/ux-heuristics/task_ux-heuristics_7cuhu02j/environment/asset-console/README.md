# Editorial asset console — release candidates

Three frontend candidates share a local Python service and the same synthetic asset fixture.
Python 3.12 is the only dependency. No network, account, or build step is needed.

Run `python3 server.py` and open http://localhost:8080. Choose Dock, Lens, or Relay
from the landing page. Each page starts a separate in-memory session from the fixture.
Reload to start over. The service accepts JSON at `/api/session`, `/api/action`, and
`/api/undo`; requests carry a session id returned by `/api/session`. The browser uses
these endpoints directly. The fixture is never written by the service.

- `web/variants.json`: candidate configuration
- `web/app.js`, `web/index.html`, `web/styles.css`: shared frontend
- `service.py`: asset operations and session history
- `fixtures/assets.json`: synthetic records
- `notes/workflow.md`, `notes/interaction-measurements.csv`: release-review inputs
- `decision.md`: review sheet, awaiting the release recommendation

The three candidates support search, owner/license/usage/date filtering, sorting,
selection, retagging, archiving, restoring, and permanent purge. The toolbar works
with buttons as well as accelerators. The Keyboard preferences panel saves the
single-character shortcut preference in this browser, across candidate pages.

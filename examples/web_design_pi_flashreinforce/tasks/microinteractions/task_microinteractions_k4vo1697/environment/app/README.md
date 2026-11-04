# Archive Desk

Run `npm start` and open http://localhost:4173. This is the desk used by our two archivists: an upload form, a collection list and a working notes page. The app has no build step.

`index.html` holds the UI. `transport.js` is the local ingest adapter, backed by `catalog.json` and `recordings.json`. The selected packages are metadata only: the adapter never allocates or sends the archives. The playback selector helps reproduce field-office reports without a server.

The adapter's `start(archive, profile)` returns a task ID. Subscribe to its `upload` events for `ack`, `committing`, `committed`, `failed`, and `cancelled`. Each event includes `id` and `at`; byte events contain `acknowledgedBytes` and `totalBytes`. Failed events carry a message and support detail. Counters in these captures come from the retransmission layer and can be revised. There is no commit-duration measurement in this adapter.

`cancel(id)` stops the ingest task and sends a cancelled event. `retry(id)` resumes a failed task with the same archive and task ID; it returns false if that task cannot be retried. Starting again creates a separate ingest task. `window.archiveTransport.history` records control requests for local debugging.

Notes are stored in this browser's local storage. The catalog and captures are shared with the ingest team's other tools.

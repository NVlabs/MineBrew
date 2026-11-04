# Alder Fielddesk

Local development copy of North crew’s dispatch client. Node 22, no client build step.

```
npm start
```

Open http://localhost:4173. `PORT` overrides the listener. The Node fixture service serves the client and the `/api/dispatch`, `/api/jobs/:id`, `/api/messages` and `/api/preferences` endpoints. Changes last until the service restarts; `data/dispatch.json` is the starting shift.

The shell and route rendering live in `public/`. Direct links to all seven routes work. Work orders cycle through their service statuses, Jobs searches the current round, Messages sends to the crew thread, and Settings saves personal preferences. Map shows the ordered site list; Training holds expandable service notes.

The latest client telemetry and call notes are under `evidence/`, along with phone captures from this build. The browser automation library is available at `/opt/browser-tools/node_modules/playwright`; Chromium is preinstalled for local checks.

# Cedar Training bookings

Run `python3 server.py`, then open http://localhost:8000. No dependencies or external services are needed.

The server renders the booking and confirmation screens. `?locale=en-GB&event=facilitation-ca` selects a locale and session; the controls do the same. Draft input is retained when a submission is declined. The demo writes accepted reservations to `data/reservations.json`. Restarting the server keeps them.

`data/attendees.json` contains synthetic attendee records used by operations for desk checks. `data/events.json` is the current session catalog. Country names come from the public-domain tz country table; `data/countries.json` also holds dialing and shipping metadata where operations has it.

The certificate printer needs the attendee's legal booking name. We phone attendees about last-minute access changes and mail their course pack, so we need a reachable phone and deliverable mailing address. The sessions are remote, start at 14:00 UTC, and are invoiced in the session's billing currency. There is no currency conversion or card charge on this site.

Our backlog importer accepts the audit export described in `audit-export.schema.json`. Each location can be a screen element ID (for example `#event-picker`), a CSS selector, or a source file with line number(s). More than one criterion may be recorded for a finding. Narrative details go in issue and recommendation. The score is the current experience's score out of ten. Keep any additional context in extra JSON fields if useful.

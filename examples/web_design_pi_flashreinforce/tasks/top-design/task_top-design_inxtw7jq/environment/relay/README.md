# Relay / launch candidate

Local release candidate for the Relay tracing-tool launch. Copy and illustration exports are signed off; this checkout is the engineering handback candidate.

Run `npm run dev` from this folder and open http://localhost:5173. Dependencies and Chromium are installed in the image. `npm run build` produces the static release bundle. Playwright is available via `@playwright/test` (Chromium at the image's standard path).

The signup transport replays local JSON recordings, without a network service. Default submission succeeds. Use `?signup=error`, `?signup=empty`, or `?signup=success` to select the response, then submit an address. `?signup=pending` holds the request open for checking the pending view. The response files live in fixtures/. Reloading returns to the initial form. No addresses are persisted.

Our review importer uses review-template.json; see review-format.md. Release notes and stakeholder signoff are in handoff.md.

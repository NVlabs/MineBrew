# Common Ground workshops

Run `npm start`, then open http://localhost:4173/workshops/kiln-basics.
The app uses native ES modules; there is no build step. Chromium and Playwright
are installed for local browser work.

`public/components/BookingForm.js` renders the booking panel. Shared field styles
live in `public/styles.css`; session drafts use `public/lib/draft.js`.
`support/session-482.json` is the event recording attached to the latest ticket.

The local venue simulator implements the production booking contract:
- GET /api/workshops/:id returns workshop details, capacity and remaining seats.
- POST /api/bookings accepts JSON `{workshopId, name, email, seats}`.
  Responses: 201 `{booking: {id, ...}}`, or 409/422 `{message, fields}`.
  Optional `Idempotency-Key` header identifies a single booking intent; replays
  return the original result, even after available seats change.
- For local development, POST /__venue/reset restores fixtures. POST /__venue/plan
  with `{responses: ["conflict", "unavailable", "ok"]}` sets successive replies.
  GET /__venue/ledger returns submitted payloads and confirmed bookings.
  Disconnecting or holding HTTP responses in browser tooling simulates a venue
  connection stall. The server commits independently of delivery to the browser.

`tools/connections.mjs` provides ordinary, congested, disconnected and silent
connection profiles for a Playwright page. Call `installConnection(page, profile)`
before opening the page. Its controller exposes `received()`, `advance(ms)` and
`release()` so browser sessions can drive virtual time and held replies locally.

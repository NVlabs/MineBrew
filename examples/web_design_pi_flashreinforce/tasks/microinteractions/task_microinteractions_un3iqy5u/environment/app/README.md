# Fieldline bulletin web app

Run `node server.cjs`, then open http://localhost:8000. Plain ES modules, no build step.
The shell is deployed on phones and tablets; the feed is the independently scrolling panel.

`public/bulletins.json` is the cached board. The local depot service at `/api/bulletins`
returns `{bulletins: [{id, title, body, author}]}`. `service-response.json` controls its
HTTP status, response delay in milliseconds, and bulletin payload for development.
The service's response is a full snapshot, not a delta.

`service.js` exports `loadBulletins()`. `preferences.js` exports `readPreferences()` and
`writePreferences(patch)` for per-device `successfulPulls` and `lastRefreshAt` (Unix ms).
`shell.js` exports `onForeground(callback)`: callbacks receive the raw return-to-app Unix
timestamp, also emitted as `field:foreground` with `{returnedAt}` in its detail. Multiple
shell listeners can report the same return. The adjacent Shift contacts link is used on shift.

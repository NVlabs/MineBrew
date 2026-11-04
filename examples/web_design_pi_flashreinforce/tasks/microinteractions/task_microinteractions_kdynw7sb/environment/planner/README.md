# Tideline planner

Run `npm start`, then open http://localhost:4173. This is the mobile-web preferences page; CSS pixels use the default viewport scale.

`src/QuietHoursSwitch.js` owns the quiet-hours control. `src/preferences.js` wraps the account preferences endpoint. Assets are in `public/icons` and colors in `src/palette.css`.

The local service mirrors the account endpoint. GET /api/preferences returns the account value; PUT accepts `{quietHours: boolean, revision?: number}` and returns the resulting preference. Revisions are optional monotonically increasing client intent numbers; the service ignores writes older than its stored revision. Revisions continue from the value returned by GET. A response describes the write when accepted, so a delayed response may contain an older snapshot. Failed writes do not commit. This preference affects notification delivery only; schedule entries are retained.

For local debugging, GET /__dev/state lists writes and pending replies. POST /__dev/reset accepts `{quietHours, manual, reject}`; manual mode holds responses, and reject is a list of write ordinals to reject. POST /__dev/release accepts `{id}` to release a held reply. These routes are local-only development fixtures. Aggregate production operations are in `data/notification-writes.csv`.

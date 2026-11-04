# Parcelhouse operations

Run `npm start` and open http://localhost:3000. This is a standalone internal report; it uses browser modules and has no build step.

`src/ReturnsPanel.js` renders the weekly review. `src/chart.js` is the local SVG adapter. `src/data.js` reads the warehouse CSV export in `data/returns.csv`. The export stores refunds in USD cents and counts completed returns; reason names come from the intake taxonomy. Weeks begin on Monday. The period selector defaults to the latest week.

The detail grid is copied into meeting notes by selecting its cells in the browser. The CSV is the source export, so keep that file intact. There are no service calls, accounts, or external assets.

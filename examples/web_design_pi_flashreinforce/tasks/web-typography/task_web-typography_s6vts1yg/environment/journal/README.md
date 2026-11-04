# The Lantern preview

Run `node serve.mjs` from this directory and open http://localhost:3000. No build or network access is needed.

`theme.json` holds the saved `headingPreset`. The picker changes only the current tab. The journal loads the saved preset on a fresh visit; preset IDs and font stacks are in `presets.js`.

`compare.html` puts the shortlisted faces next to one another with the same copy and sizes. Its phone panels show the full journal at a narrow viewport. You can also open each full preview from that page.

The editorial copy is in `content.json`; local fonts and their license notices are under `fonts/`. Browser automation is available as `require('/opt/browser-tools/node_modules/playwright')`.

# Tide Ledger feature preview

This directory is the release candidate for our long-form feature page. `site/` is the submitted implementation. The copy and service figures are synthetic; all assets are local. Our production design uses operating-system fonts.

Run `npm run preview` and open http://localhost:4173. Node dependencies are already installed in the review environment. `npm run capture` regenerates the local Chromium screenshots and computed layout data under `qa/captures/`; start the preview server first. The capture script records ordinary desktop, narrow phone, and desktop browser zoom states.

`qa/captures/` contains the pre-release browser captures at the page's implemented sizes, not enlarged type specimens. Measurements include line boxes, computed styles, resource transfers, viewport geometry, and element bounds. These are Linux Chromium runs; no other operating systems are represented.

Our release importer accepts `release-review.json` in the format described by `release-report.schema.json`. `file` is project-relative; `selector` identifies the affected rendered element(s); `property` names the source property or comma-separated properties. `criterion` is the reviewer's diagnostic label, and `severity` uses the reviewer's assessment vocabulary. `evidence.observed` holds the actual value or values in JSON (with units where useful), while `evidence.context` and `recommendation` are free text. These fields are shared by our other release reviews.

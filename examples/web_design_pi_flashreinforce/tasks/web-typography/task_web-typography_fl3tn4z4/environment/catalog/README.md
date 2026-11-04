# Alder & Clay catalog

A small English-language catalog for our independent homewares shop. Source Sans 3 is our approved family for the catalog, including product notes in italic. The source files from the brand handoff and their license are in assets/brand/source-sans-3.

Build with `python scripts/build.py`. Serve the release folder with `python -m http.server 8000 --directory dist` and open http://localhost:8000. The release is a static site; the basket stays in the current tab and checkout shows an order preview for our in-person collection desk.

Edit index.html, styles/, and shop.js, then rebuild. No package manager or external service is needed.

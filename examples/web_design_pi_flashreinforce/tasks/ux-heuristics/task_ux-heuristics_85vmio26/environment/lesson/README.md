# Bench handoff lesson

A three-section workshop induction lesson. Run `python3 serve.py` from this directory and open http://localhost:8000. The section links work with browser history. Everything is local; there are no service accounts or build steps.

The player uses the in-house film in assets/. The edit script in production/ belongs to the learning team and is kept with the film source. The review exporter consumes review.json using review-export.schema.json.

Python Playwright, Chromium, and the axe-core JavaScript bundle at /opt/audit-tools/axe.min.js are installed for browser work. serve.py previews the lesson with byte-range support for the film.

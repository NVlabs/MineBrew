# Alder Bench membership preview
Run `python3 server.py`, then open http://localhost:8080/offer. No packages or network services are needed. This is a local preview, not a live payment system. All money is GBP.

`views/` contains the rendered page fragments; `server.py` handles forms and billing. `data/` contains the current cohort, billing catalogue and anonymised support exports. The preview clock is fixed by `data/cohort.json` so the November cohort can be replayed. API reads: `/api/prices`, `/api/inventory`, `/api/member`. Restarting the server resets the demo member. Use any nonempty demo card token (never real card data). Payment submission records a local receipt only. `/trial` previews the member popup for the same demo account.

`review-format.json` describes the issue import used by our planning board. It does not change the preview app.

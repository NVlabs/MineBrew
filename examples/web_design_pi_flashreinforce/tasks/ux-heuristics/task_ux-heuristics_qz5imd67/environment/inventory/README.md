# Stockroom Inventory

Local release candidate for supplier receipts. Run `python app.py --port 8080`, then open http://127.0.0.1:8080/imports/new. No external services or credentials are used. Python and Playwright with Chromium are installed in the development image; browser automation is optional.

`worker.py` owns the stock ledger. Restarting the server resets jobs and quantities. The three catalog SKUs are BOLT-M6, WASHER-M6 and TAPE-48. Quantities in receipts are added to existing stock; this is not an absolute stock-count upload. Optional shift notes are stored in the browser.

Sample supplier files are in `samples/`. Alder and Dahlia use `product_code` / `received`; Birch uses `item` / `units`; Cedar and Elm use `sku` / `quantity`. Elm uses semicolons. Dahlia's replacement file came from the supplier later that day. Names are synthetic.

The local worker uses fixed schedules from `config/worker.json` to represent different supplier batch sizes. Its in-process `tick()` advances one processing interval. HTTP mode ticks automatically. `GET /api/imports`, `GET /api/imports/<id>` and `GET /api/stock` expose the current ledger. `POST /api/imports` accepts JSON with filename, csv, delimiter, and mapping (`sku` and `quantity` header names); `POST /api/imports/<id>/cancel` cancels a queued job. The submit response follows the receipt service delay. All submitted files remain in history.

Support excerpts are in `docs/support-notes.md`. The team's review importer accepts the JSON described in `docs/review-export.md`.

# Folio release desk

This is a local copy of the interaction spike for our November release. It uses invoice fixtures, not the delivery service. Nothing here sends mail or takes payments.

Run `node prototypes/serve.mjs` and open http://localhost:4173 to try the four demos. Select a demo, click its action, then Next. The sandbox controls can simulate reduced motion, sound preferences and prior uses. Receipt details stay available in the activity pane.

For terminal playback: `node prototypes/replay.mjs batch-delivery` (also accepts `daily-filter`, `business-anniversary`, `settings-tone`). Use `--plan planning/release.json` to apply the selected proposal. `--use 100`, `--reduced-motion`, `--audio off|on`, `--next-at 90`, and `--fixture fixtures/invoices.json` vary a replay. Times printed by replay are milliseconds from the local delivery acknowledgement, not network benchmarks. Both views use model.mjs.

`planning/release.json` is the product planning import. Its contract is in `planning/release.schema.json`. `selected_candidate` is a candidate id; `recommendation` is our decision note; `alternatives` is a list of {candidate, note}; `prototype_settings` overlays the chosen demo's settings (omitted properties retain the spike defaults). The planning team reads the notes; the preview consumes the settings. Settings apply to this one proposal only. `motion` selects the visual renderer, `duration_ms` its run time, `next_policy` the Next hit handler, `yield_on_next` cancels the visual on navigation, `sound` the audio policy, `reduced_motion` the OS preference handler, and `decoration` the extra drawing layer. `repeat_after` and `repeat_duration_ms` optionally change timing after prior uses.

Research exports are under research/. Values are anonymized and rounded. Session ids are local research ids, not customer account ids.

# North Quay commissioning studies

From this folder run `python3 -m http.server 8000 --bind 0.0.0.0`, then open http://localhost:8000/. Each study is a complete static site, with no build step, API keys or external requests. Open via HTTP rather than file:// for JavaScript modules. WebGL is used in Vessel; software rendering can be used for local preview. Original copy is in collection.json. Dates and visit details are repeated in each prototype so the studies can be previewed independently.

The museum's meeting record is handoff-record.json. The commissioning system stores a selected concept, category score map, weighted total, rationale text and evidence rows. Each evidence row carries location, criterion, result (strength or concern), and a short explanation; locations can be a file plus line range, or an HTML path with an element id. Empty arrays and nulls indicate that the meeting decision has not been entered.

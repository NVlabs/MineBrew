# Meadowbridge Community Pantry intake

Local preview of the next volunteer intake. Run `python3 server.py` from this folder,
then open http://localhost:8080. There are no external services or network assets.
The preview keeps accepted applications in memory until the server stops.
`GET /api/applications` shows that preview queue. `POST /api/applications` accepts JSON.

`public/` contains the two-step website. `data/` contains the coordinator handoff
and fictional examples. `audit-export.schema.json` is the import contract for our
review board; upload the completed export as `review.json` in this folder.
The review board accepts control IDs, CSS selectors, file/line references, or
quoted source spans as locations, including arrays when an issue spans controls.
Criteria may use framework names, numbered heuristics, or checklist labels.

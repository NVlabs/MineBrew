# Harborline docs

Static output is in `public/`; shared source fragments are in `templates/`.
Start locally with `python3 -m http.server 8000 --directory public` and open
http://localhost:8000/getting-started/index.html. All runtime assets are local.

`screen-map.json` lists rendered page and element IDs used by the owner-review importer.
`owner-review.schema.json` is the import contract. Findings accept one location or
several when the same observation applies to multiple elements. Extra report fields
are retained by the importer. The score is numeric; observations and recommendations
are free text. The importer accepts named usability criteria and numeric or named
severity ratings.

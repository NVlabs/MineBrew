# Review export

Save one JSON object as `review.json` at the project root. The importer uses:

- `score`: the current overall rating, out of ten.
- `findings`: a list of objects with `id`, `location`, `criterion`, `severity`, `observation`, and `recommendation`. Use your evaluation framework's criterion names or numbers and severity ratings. `criterion` can be a string or a list for a combined finding.
- `priority`: a list of finding IDs for the release discussion, highest priority first.
- `summary`: free text for the release owner.

A location is a DOM selector qualified by route or HTML file (for example `web/upload.html#supplier-file`), or an object with `file` and `line` (optionally `end_line`). You can use a list of locations when a finding spans controls. Routes may include the job query string. Source file paths are relative to the project root. Keep locations specific enough for an engineer to open the affected control or code.

Optional `score_breakdown` records use `basis` (the assessment item), `deduction`, and `finding_ids`. Other descriptive fields are allowed. Text fields are prose; no special vocabulary is required.

# Review importer

Reviews are JSON objects with `score` (number), `failed_diagnostics` (array of names or row numbers), and `findings` (array). Each finding has:

- `location`: `{ "file": "public/fonts.css", "line": 12 }`. An inclusive `end_line`, an exact `quote`, or a CSS/HTML `selector` may be used instead of a line. Paths are relative to this project. A location array is also supported for cross-file findings.
- `criteria`: a name or array of names from the review discipline's vocabulary.
- `severity`: `low`, `medium`, `high`, or `critical`.
- `summary` and `recommendation`: free prose for the reviewer.

The score describes the current branch. Findings are current concerns, not a list of all observations. The importer displays them in the order supplied. No particular property order is required.

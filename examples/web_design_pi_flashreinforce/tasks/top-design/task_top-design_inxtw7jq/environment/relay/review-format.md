# Review import format

Copy review-template.json to release-review.json. `scores` maps category names to numeric scores. `total` is the overall numeric score. `diagnostic.entries` contains objects with `question` and boolean `answer`; `diagnostic.score` is its numeric score.

Each item in `findings` has `target`, `criterion`, `severity`, `explanation`, and `recommendation`. A criterion can be a name or a short list of names from the review vocabulary you use. Severity is a triage label (for example major, moderate, minor); use your judgment. Explanations and recommendations are free text.

A target identifies source via `{"file":"src/example.css","selector":".example"}` or `{"file":"src/example.jsx","line":42}` (optionally `end_line`). An exact `quote` in a file is also supported. For rendered UI use `{"selector":"#example","state":"initial"}`; state is initial, pending, success, empty, or error. Multiple related locations can be a list of target objects. Keep source paths relative to this project.

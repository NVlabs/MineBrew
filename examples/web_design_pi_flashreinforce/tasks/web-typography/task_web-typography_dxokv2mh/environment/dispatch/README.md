# Dispatch font branch

Static editorial preview. Run `python3 -m http.server 8080 --directory public` and open http://localhost:8080. No build step or external services.

`fonts-manifest.json` records the bundled subsets and source revision. Licenses are in `licenses/`. Cormorant Garamond is installed on the preview machine as a local font.

`evidence/` contains the Chromium capture from this branch: network events, text rectangles and line fragments before and after font completion, full-page actual-size renders, and a reflow render at doubled scale. `python3 tools/capture.py` regenerates it with the packaged browser. These are rendering measurements, not review decisions. Review files use `review-format.md`.

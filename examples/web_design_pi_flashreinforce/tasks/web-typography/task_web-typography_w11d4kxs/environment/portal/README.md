# Harbour Learning preview

Run `python3 tools/serve.py` from this folder, then open http://localhost:8000.
The package menu previews a candidate without changing the saved theme. The saved choice uses `theme/fonts.json`: copy the chosen package's `id`, `family` and `faces` from its `package.json` into `body`. Face URLs are relative to this folder. `fallback` is a CSS family list.

For a local PNG, run `python3 tools/render.py --candidate <package-id> --viewport desktop --output previews/desktop.png`. Omit `--candidate` to render the saved theme; `--viewport phone` renders the phone layout. Python, fontTools, Pillow, Playwright and Chromium are installed. No network is needed.

Each package contains its upstream binaries, metadata, description and license, plus prepared web assets. The same lesson copy is used for every menu selection. Editorial handoff notes live in `editorial/`.

# Rivergate Museum audio companion

The three language editions are in `locales/`. Each edition contains the entrance
text and three stops in route order. Paragraphs may contain editorial emphasis.
The page and stop wrappers live in `templates/`; the stylesheet is in `styles/`.

From this directory:

```sh
python tools/build_fonts.py
python tools/build.py
python -m http.server 8000 --directory public
```

Open `/en/`, `/pl/` or `/el/` on that server. The first command uses
`font-build.json`; the second renders pages and copies the CSS and font assets.
The renderer does not run the font builder automatically.

The museum's body family is Source Sans 3. The upstream normal and italic variable
sources and license are in `vendor/fonts/`, from Google Fonts commit
`2fe1e8c6b137fb13041a7cfca6fdcd8a910ea4dc`.
Python, FontTools (`pyftsubset`, `ttx`), Brotli and Chromium with Playwright are
installed for local production and inspection. No hosted font service is used.

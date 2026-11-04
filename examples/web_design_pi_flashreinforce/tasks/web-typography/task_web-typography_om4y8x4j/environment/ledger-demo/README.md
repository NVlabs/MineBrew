# Alder / finance demo

A static prototype for internal demos, using synthetic balances only.

Run `python3 -m http.server 8000` here, then open http://localhost:8000.
There is no build step or external API. The replay controls consume `replay.json`;
Next update advances one frame and Reset returns to the first. Replay loops until paused.
`preview.html` is the text preview used for design checks. Fonts are hosted in
`assets/fonts/`; the accompanying license covers embedding them.

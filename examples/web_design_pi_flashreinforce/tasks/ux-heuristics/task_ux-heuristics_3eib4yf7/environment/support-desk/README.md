# Lumen support pilot

A small local queue and reply composer used by the billing support pilot.

Run `npm start` and open http://localhost:4173. The server also serves direct ticket links such as `/tickets/TK-2048?locale=ar`. The language selector switches the current view. There is no backend account dependency; ticket records live in `public/data/tickets.json`. Drafts are stored in browser local storage. The preview languages come from the translation export.

`public/app.js` renders the views and `public/styles.css` contains the dashboard styles. The signed-off language exports are in `public/locales/`; translator context is in `notes/`. Browser tooling is installed for local UI checks (`playwright` in devDependencies).

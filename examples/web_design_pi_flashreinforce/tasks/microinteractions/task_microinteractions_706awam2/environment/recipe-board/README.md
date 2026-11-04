# Pantry Board

A browser app for the recipes a household plans to cook. Run `npm start` and open http://localhost:3000. Data stays in this browser. The four sample households can be opened with `?profile=new-household`, `?profile=search-regular`, `?profile=returning-cook`, or `?profile=frequent-rearranger`. Other profile names start from a new household. The JSON files in data are exported sample households and the recipe catalogue.

The board has pointer dragging and per-card buttons. Search is a separate page within the app. The header contains Help. There is no backend account service; src/storage.js is the local profile adapter.

Node and Playwright (including Chromium) are installed in the development image. Start the server on a different port with `PORT=3001 npm start`.

# Folio

A small document organizer. Run `npm start`, then open http://localhost:3000.

The browser loads `data/library.json` into an in-memory store. Reloading the page restores the fixture. Collection deletion removes the collection and clears its documents' collection association; the documents remain in the library. Search and sorting operate on the local collection list.

The app uses browser modules and plain CSS; there is no build step or remote service.

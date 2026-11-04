Fix the delete-collection dialog in Folio before our keyboard-accessibility release. Keyboard users lose their place when it opens and closes, and the confirmation feels much more alarming than the rest of the organizer.

The app is in `/app/folio`. The collection names, document counts, and local deletion behavior are correct; keep those semantics intact. This is a dialog repair, with no backend work needed.

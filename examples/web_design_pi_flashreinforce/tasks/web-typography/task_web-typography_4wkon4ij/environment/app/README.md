# Fieldnotes story gallery

Run `node server.cjs` and open http://localhost:4173. No build step or network is needed.

The gallery fetches `src/StoryCard.html` once and fills it from `src/stories.json` in all three placements. Artwork is local. The width sliders resize each placement independently. In a browser console, `gallery.setWidth('main', 700)` does the same thing; slot names are `main`, `split`, and `rail`. `gallery.ready` resolves after the cards mount. Requested widths are limited by the space available on the page.

Typography lives in `src/type.css` and `src/story-card.css`; layout and gallery controls are in `src/gallery.css` and `src/gallery.js`.

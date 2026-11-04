# Mara Vale — portfolio

React and Vite. Run `npm run dev -- --port 5173` from this folder. `npm run build` makes a production bundle.

Pages: `/books/tide-lines`, `/journal/field-notes`, and `/contact`.
Book copy is in `src/book.js`. `SpreadGallery` is shared by the book page and the journal's related-book column. Artwork and the display face are local, so the site also runs offline.

Playwright and Chromium are installed. Browser scripts can import `chromium` from `@playwright/test`; in the container the browser binaries live in `/ms-playwright`.

import './style.css';
import photos from './photos.json';
import { illuminate } from './installation-light.js';

const photograph = (p, hero = false) => `<figure class="${hero ? 'hero-photo' : 'installation'}" data-photo="${p.id}">
  <img src="${p.file}" alt="${p.alt}" ${hero ? 'loading="lazy"' : ''}>
  <figcaption>${p.caption}</figcaption>
</figure>`;

document.querySelector('#app').innerHTML = `
<header><a href="#">North Quay</a><a href="#visit">Plan your visit</a></header>
<main>
<section class="opening"><p class="eyebrow">Mara Vale · 14 November — 28 February</p>
<h1>Soft<br><em>Structures</em></h1>
${photograph(photos[0], true)}
<p class="opening-note">An exhibition on holding space.</p></section>
<section class="essay"><p class="eyebrow">About the exhibition</p><h2>What remains<br>when a room exhales?</h2>
<p>Mara Vale works with cloth, glass and the changing light of the dock. Made for North Quay’s former sail loft, these installations trace the quiet negotiations between a material and the room that holds it.</p>
<p>Nothing here is still. Folds gather the morning; blue glass keeps a little of the river. As visitors move between rooms, shadows become another kind of structure.</p></section>
<section class="gallery" aria-label="Installation views">${photos.slice(1).map(p => photograph(p)).join('')}</section>
<section class="light-room"><div class="light-sweep" aria-hidden="true"></div><p class="eyebrow">A note on the light</p><h2>Stay a little longer.</h2><p>The work changes through the day. Return to the north room as the last light reaches the floor.</p></section>
<section id="visit"><h2>Visit North Quay</h2><p>Tuesday–Sunday, 11:00–18:00 · Admission free</p><p>14 Dry Dock Lane · Press enquiries: press@northquay.example</p></section>
</main><footer>North Quay · Art beside the water</footer>`;
illuminate(document.querySelector('.light-room'));

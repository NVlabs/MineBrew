import './site.css';
import { Hero } from './Hero.js';
import collection from '../content/collection.json';
import maker from '../content/maker.json';

document.querySelector('#app').innerHTML = `
  <header class="site-header">
    <a href="#" aria-label="Kiln House home"><img src="/wordmark.svg" alt="Kiln House" width="180" height="34"></a>
    <nav aria-label="Main navigation"><a href="#collection">Collection</a><a href="#maker">The maker</a></nav>
  </header>
  <main>${Hero()}
    <section id="collection" class="collection" aria-labelledby="collection-title">
      <div class="section-top"><h2 id="collection-title">The Ember Collection</h2><p>Autumn 2026 · 24 pieces</p></div>
      <div class="pieces">${collection.map(piece=>`<article><img src="${piece.image}" alt="${piece.alt}" width="900" height="900" loading="lazy"><h3>${piece.name}</h3><p>${piece.material}</p><p>£${piece.price}</p></article>`).join('')}</div>
    </section>
    <section id="maker" class="maker"><h2>${maker.name}</h2><p>${maker.biography}</p><a href="mailto:studio@kilnhouse.example">Contact the studio</a></section>
  </main>
  <footer>© 2026 Kiln House · Hebden Bridge, West Yorkshire</footer>`;

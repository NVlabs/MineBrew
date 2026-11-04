import {openProfile} from './storage.js';
import {mountBoard} from './board.js';
import {helpMenu} from './help.js';
const store = await openProfile();
const recipes = await fetch('/data/recipes.json').then(r => r.json());
const app = document.querySelector('#app');
app.innerHTML = `<header><a class="brand" href="/">Pantry Board</a><nav aria-label="Main"><button id="board-nav">Board</button><button id="search-nav">Search</button></nav><div id="help-host"></div></header><main></main><footer>Good food, less planning.</footer>`;
app.querySelector('#help-host').append(helpMenu());
const main = app.querySelector('main');
let cleanup = () => {};
function board() { cleanup(); cleanup = mountBoard(main, recipes, store); }
function search() {
  cleanup(); cleanup = () => {};
  main.innerHTML = `<h1>Find a recipe</h1><form><label for="query">Search recipes</label><div class="search-row"><input id="query" type="search"><button>Find recipes</button></div></form><div id="results"></div>`;
  main.querySelector('form').onsubmit = e => {
    e.preventDefault();
    store.profile.activity.search.completed += 1;
    store.save();
    const query = main.querySelector('input').value.toLowerCase();
    main.querySelector('#results').replaceChildren(...recipes.filter(r => (r.name + r.tags.join(' ')).toLowerCase().includes(query)).map(r => {
      const p = document.createElement('p'); p.textContent = r.name; return p;
    }));
  };
}
app.querySelector('#board-nav').onclick = board;
app.querySelector('#search-nav').onclick = search;
board();

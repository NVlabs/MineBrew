import {loadBulletins} from './service.js';
import {readPreferences, writePreferences} from './preferences.js';
import {onForeground} from './shell.js';
const feed = document.querySelector('#feed');
const list = document.querySelector('#bulletins');
const feedback = document.querySelector('#refresh-feedback');
function render(items) {
  list.replaceChildren(...items.map(item => {
    const card = document.createElement('article');
    const title = document.createElement('h2'); title.textContent = item.title;
    const body = document.createElement('p'); body.textContent = item.body;
    const author = document.createElement('small'); author.textContent = item.author;
    card.dataset.id = item.id; card.append(title, body, author); return card;
  }));
}
render(await (await fetch('/bulletins.json')).json());
async function refresh() {
  feedback.textContent = 'Getting bulletins…';
  try {
    render(await loadBulletins());
    writePreferences({lastRefreshAt: Date.now(), successfulPulls: readPreferences().successfulPulls + 1});
    feedback.textContent = '';
  } catch { feedback.textContent = ''; }
}
let startY = null;
feed.addEventListener('touchstart', event => {startY = event.touches[0].clientY;}, {passive:true});
feed.addEventListener('touchmove', event => {
  if (startY !== null && event.touches[0].clientY > startY) {startY = null; refresh();}
}, {passive:true});
feed.addEventListener('touchend', () => {startY = null;});
onForeground(() => refresh());

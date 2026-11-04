import {loadBulletins} from './service.js';
import {readPreferences, writePreferences} from './preferences.js';
import {onForeground} from './shell.js';

const feed = document.querySelector('#feed');
const list = document.querySelector('#bulletins');
const status = document.querySelector('#refresh-feedback');
const stylesheet = document.createElement('link');
stylesheet.rel = 'stylesheet';
stylesheet.href = '/refresh.css';
document.head.append(stylesheet);

const refreshButton = document.createElement('button');
refreshButton.type = 'button';
refreshButton.className = 'refresh-action';
refreshButton.textContent = 'Refresh bulletins';
document.querySelector('#actions').prepend(refreshButton);

const coaching = document.createElement('p');
coaching.className = 'refresh-coaching';
coaching.textContent = 'Pull down at the top to refresh';
feed.prepend(coaching);
const pullView = document.createElement('div');
pullView.className = 'pull-view';
pullView.setAttribute('aria-hidden', 'true');
const wheel = document.createElement('span');
wheel.className = 'refresh-wheel';
wheel.textContent = '↻';
const pullText = document.createElement('span');
pullView.append(wheel, pullText);
const message = document.createElement('span');
message.className = 'refresh-message';
status.replaceChildren(pullView, message);

const THRESHOLD = 70;
let start = null;
let armed = false;
let busy = false;
let lastAttempt = readPreferences().lastRefreshAt || -Infinity;

function updateCoaching() {
  coaching.hidden = readPreferences().successfulPulls >= 3;
}
function render(items) {
  const position = feed.scrollTop;
  list.replaceChildren(...items.map(item => {
    const card = document.createElement('article');
    card.dataset.id = item.id;
    const title = document.createElement('h2');
    const body = document.createElement('p');
    const author = document.createElement('small');
    title.textContent = item.title;
    body.textContent = item.body;
    author.textContent = item.author;
    card.append(title, body, author);
    return card;
  }));
  feed.scrollTop = position;
}
function resetPull() {
  start = null;
  armed = false;
  if (busy) return;
  pullView.hidden = true;
  pullView.style.height = '';
  wheel.style.transform = '';
}
function begin(x, y, id) {
  if (busy || feed.scrollTop > 0) return;
  resetPull();
  start = {x, y, id};
}
function move(x, y, event) {
  if (!start) return;
  const dy = y - start.y;
  if (dy <= 0 || Math.abs(x - start.x) > dy || feed.scrollTop > 0) {
    resetPull();
    return;
  }
  event.preventDefault();
  armed ||= dy >= THRESHOLD;
  pullView.hidden = false;
  const progress = Math.min(dy / THRESHOLD, 1);
  wheel.style.transform = `rotate(${progress * 360}deg)`;
  pullView.style.height = `${Math.min(dy, THRESHOLD) + Math.sqrt(Math.max(0, dy - THRESHOLD))}px`;
  pullText.textContent = armed ? 'Release to refresh' : 'Pull to refresh';
  pullView.classList.toggle('armed', armed);
}
function release() {
  const ready = start !== null && armed;
  resetPull();
  if (ready) refresh('gesture');
}
async function refresh(source) {
  const now = Date.now();
  if (busy || now - lastAttempt < 5000) return;
  busy = true;
  lastAttempt = now;
  start = null;
  armed = false;
  refreshButton.disabled = true;
  refreshButton.textContent = 'Refreshing…';
  pullView.hidden = false;
  pullView.style.height = '48px';
  pullView.classList.remove('armed');
  pullView.classList.add('working');
  pullText.textContent = 'Refreshing bulletins…';
  status.removeAttribute('data-error');
  message.textContent = '';

  let next, failure;
  try { next = await loadBulletins(); }
  catch (error) { failure = error; }
  await new Promise(done => setTimeout(done, Math.max(0, 500 - (Date.now() - now))));
  if (!failure) {
    render(next);
    const prefs = readPreferences();
    writePreferences({lastRefreshAt: Date.now(), successfulPulls: prefs.successfulPulls + (source === 'gesture' ? 1 : 0)});
    updateCoaching();
    message.textContent = 'Bulletins are up to date.';
  } else {
    status.dataset.error = 'true';
    message.textContent = 'Could not refresh. Your bulletins are still here. Try Refresh again.';
  }
  busy = false;
  refreshButton.disabled = false;
  refreshButton.textContent = 'Refresh bulletins';
  pullView.classList.remove('working');
  resetPull();
}

refreshButton.addEventListener('click', () => refresh('button'));
feed.addEventListener('touchstart', event => {
  if (event.touches.length !== 1) return resetPull();
  const t = event.touches[0];
  begin(t.clientX, t.clientY, t.identifier);
}, {passive:true});
feed.addEventListener('touchmove', event => {
  if (event.touches.length !== 1) return resetPull();
  const t = event.touches[0];
  if (start && start.id === t.identifier) move(t.clientX, t.clientY, event);
}, {passive:false});
feed.addEventListener('touchend', release);
feed.addEventListener('touchcancel', resetPull);
// Mouse/pen dragging uses the same interaction; touch sequences use touch events.
feed.addEventListener('pointerdown', event => {
  if (event.pointerType === 'touch' || event.button !== 0) return;
  begin(event.clientX, event.clientY, event.pointerId);
  if (start) feed.setPointerCapture(event.pointerId);
});
feed.addEventListener('pointermove', event => {
  if (event.pointerType !== 'touch' && start?.id === event.pointerId) move(event.clientX, event.clientY, event);
});
feed.addEventListener('pointerup', event => {
  if (event.pointerType !== 'touch') release();
});
feed.addEventListener('pointercancel', resetPull);
feed.addEventListener('lostpointercapture', event => {
  if (event.pointerType !== 'touch' && start) resetPull();
});
onForeground(returnedAt => {
  if (returnedAt - readPreferences().lastRefreshAt > 5 * 60 * 1000) refresh('foreground');
});
render(await (await fetch('/bulletins.json')).json());
updateCoaching();
resetPull();

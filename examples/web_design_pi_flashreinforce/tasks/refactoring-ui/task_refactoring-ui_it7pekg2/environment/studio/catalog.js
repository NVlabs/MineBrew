const app = document.querySelector('#app');
const workshops = await fetch('/workshops.json').then(r => r.json());
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon = name => `<img class="icon ${name}" src="/assets/${name}.svg" alt="${name}">`;
const newLink = `<a class="button primary" href="/workshops/new">${icon('plus')}New workshop</a>`;
function card(w, i) {
  return `<article class="workshop-card" data-workshop="${w.id}">
    <div class="media"><img class="artwork" src="/${w.image}" alt=""><h2>${esc(w.title)}</h2></div>
    <div class="card-body"><p class="summary">${esc(w.summary)}</p>
      <div class="schedule"><span>${icon('calendar')}${w.date}</span><span>${icon('clock')}${w.duration}</span></div>
      <footer><div class="host"><img class="portrait" style="width:${[24,54,38,30,46,26][i]}px;height:${[30,54,46,30,46,26][i]}px" src="/${w.portrait || 'assets/iris.png'}" alt="${esc(w.host)}"><span>${esc(w.host)}</span></div><button class="save" data-save="${w.id}" aria-pressed="false">${icon('bookmark')}</button></footer>
    </div></article>`;
}
function catalog(empty) {
  app.innerHTML = `<section class="page-heading"><div><p class="eyebrow">Studio sessions</p><h1>Workshops</h1><p>Practical learning for teams doing meaningful work.</p></div>${empty ? '' : newLink}</section>
    ${empty ? '<section class="empty">No items</section>' : `<section class="catalog-grid">${workshops.map(card).join('')}</section>`}`;
  app.querySelectorAll('[data-save]').forEach(b => b.onclick = () => { const saved = b.getAttribute('aria-pressed') === 'true'; b.setAttribute('aria-pressed', String(!saved)); });
}
function newWorkshop() {
  app.innerHTML = `<section class="form-page"><a href="/catalog">← Workshops</a><p class="eyebrow">Studio sessions</p><h1>New workshop</h1><p>Add a session to the catalog so clients can explore what your studio teaches.</p><form><label>Workshop title<input name="title" required></label><label>Short description<textarea name="description" required></textarea></label><button class="button primary">Save draft</button></form></section>`;
  app.querySelector('form').onsubmit = e => { e.preventDefault(); const data = new FormData(e.target); localStorage.setItem('workshopDraft', JSON.stringify({title:data.get('title'), description:data.get('description')})); app.innerHTML = `<section class="form-page"><h1>Draft saved</h1><p>${esc(data.get('title'))}</p><a href="/catalog">Back to workshops</a></section>`; };
}
if (location.pathname === '/workshops/new') newWorkshop();
else if (location.pathname === '/guide') app.innerHTML = `<section class="form-page"><h1>Your workshop catalog</h1><p>Your catalog is where clients discover upcoming studio sessions, meet the hosts, and choose what to learn next. Add a workshop to begin building your program.</p>${newLink}<p>Drafts stay local until your team is ready to publish.</p></section>`;
else catalog(location.pathname === '/catalog/empty');

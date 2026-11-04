const app = document.querySelector('#app');
const workshops = await fetch('/workshops.json').then(r => r.json());
const esc = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon = name => `<img class="icon" src="/assets/${name}.svg" alt="" aria-hidden="true">`;
const newLink = `<a class="button primary" href="/workshops/new">${icon('plus')}<span>New workshop</span></a>`;

function hostIdentity(w) {
  const initials = w.host.split(' ').map(word => word[0]).join('');
  return `<div class="host"><span class="avatar ${w.hostType}" aria-hidden="true"><span>${esc(initials)}</span>${w.portrait ? `<img src="/${w.portrait}" alt="" onerror="this.remove()">` : ''}</span><span>${esc(w.host)}</span></div>`;
}
function card(w) {
  return `<article class="workshop-card" data-workshop="${w.id}">
    <div class="media"><img class="artwork" src="/${w.image}" alt=""><h2>${esc(w.title)}</h2></div>
    <div class="card-body"><p class="summary">${esc(w.summary)}</p>
      <div class="schedule"><span>${icon('calendar')}<span>${w.date}</span></span><span>${icon('clock')}<span>${w.duration}</span></span></div>
      <footer>${hostIdentity(w)}<button class="save" data-save="${w.id}" aria-label="Save ${esc(w.title)}" aria-pressed="false">${icon('bookmark')}</button></footer>
    </div></article>`;
}
function catalog(empty) {
  app.innerHTML = `<section class="page-heading"><div><p class="eyebrow">Studio sessions</p><h1>Workshops</h1><p>Practical learning for teams doing meaningful work.</p></div>${empty ? '' : newLink}</section>
    ${empty ? `<section class="empty"><img src="/assets/workshop-table.png" alt=""><div><h2>Make room for your first workshop</h2><p>Your catalog is where clients discover studio sessions and meet the people who teach them. Add a workshop to start sharing your program.</p>${newLink}<p class="draft-note">Start with a draft. Publish when your team is ready.</p></div></section>` : `<section class="catalog-grid">${workshops.map(card).join('')}</section>`}`;
  app.querySelectorAll('[data-save]').forEach(button => {
    button.onclick = () => {
      const saved = button.getAttribute('aria-pressed') === 'true';
      const w = workshops.find(w => w.id === button.dataset.save);
      button.setAttribute('aria-pressed', String(!saved));
      button.setAttribute('aria-label', `${saved ? 'Save' : 'Unsave'} ${w.title}`);
    };
  });
}
function newWorkshop() {
  app.innerHTML = `<section class="form-page"><a href="/catalog">← Workshops</a><p class="eyebrow">Studio sessions</p><h1>New workshop</h1><p>Add a session to the catalog so clients can explore what your studio teaches.</p><form><label>Workshop title<input name="title" required></label><label>Short description<textarea name="description" required></textarea></label><button class="button primary">Save draft</button></form></section>`;
  app.querySelector('form').onsubmit = e => {
    e.preventDefault();
    const data = new FormData(e.target);
    localStorage.setItem('workshopDraft', JSON.stringify({title:data.get('title'), description:data.get('description')}));
    app.innerHTML = `<section class="form-page"><h1>Draft saved</h1><p>${esc(data.get('title'))}</p><a href="/catalog">Back to workshops</a></section>`;
  };
}
if (location.pathname === '/workshops/new') newWorkshop();
else if (location.pathname === '/guide') app.innerHTML = `<section class="form-page"><h1>Your workshop catalog</h1><p>Your catalog is where clients discover upcoming studio sessions, meet the hosts, and choose what to learn next. Add a workshop to begin building your program.</p>${newLink}<p>Drafts stay local until your team is ready to publish.</p></section>`;
else catalog(location.pathname === '/catalog/empty');

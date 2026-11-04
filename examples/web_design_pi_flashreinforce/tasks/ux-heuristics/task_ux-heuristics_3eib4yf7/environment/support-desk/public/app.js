const params = new URLSearchParams(location.search);
const locale = params.get('locale') || 'en';
const arabic = locale.startsWith('ar');
const language = arabic ? 'ar' : 'en';
const formatLocale = arabic ? 'ar-EG' : 'en-US';
const [copy,tickets] = await Promise.all([fetch(`/locales/${locale}.json`).then(r=>r.json()),fetch('/data/tickets.json').then(r=>r.json())]);
const selected = decodeURIComponent(location.pathname.split('/')[2] || '');
const ticket = tickets.find(t=>t.id===selected);
let stage = 0;
let draft = localStorage.getItem(`draft:${selected}`) || '';
const esc = s => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon = (name) => {
 const paths = {back:'M17 4 7 12l10 8 M7 12h18',next:'m7 4 10 8-10 8 M17 12H1',reply:'M13 4 3 12l10 8 M3 12h14q8 0 8 9',play:'m8 4 16 10-16 10z'};
 return `<svg class="icon ${name}-icon" data-icon="${name}" viewBox="0 0 28 28" aria-hidden="true"><path d="${paths[name]}" fill="${name==='play'?'currentColor':'none'}" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>`;
};
const money = t => new Intl.NumberFormat('en-US',{style:'currency',currency:t.currency}).format(t.amount);
const date = t => new Intl.DateTimeFormat('en-US',{year:'numeric',month:'long',day:'numeric',timeZone:'UTC'}).format(new Date(t.opened));
const url = id => `/tickets/${id}?locale=${locale}`;
function values(t) {
 return `<dl class="facts">
 <div><dt>${copy.reference}</dt><dd><span class="reference">${t.id}</span></dd></div>
 <div><dt>${copy.phone}</dt><dd><span class="phone">${t.phone}</span></dd></div>
 <div><dt>${copy.opened}</dt><dd><time class="opened" datetime="${t.opened}">${date(t)}</time></dd></div>
 <div><dt>${copy.total}</dt><dd><span class="amount">${money(t)}</span></dd></div>
 <div><dt>${copy.clock}</dt><dd><span class="clock">${t.clock}</span></dd></div>
 <div><dt>${copy.equation}</dt><dd><span class="equation">${t.equation}</span></dd></div>
 </dl>`;
}
function render() {
 document.documentElement.lang = language;
 document.body.className = arabic ? 'arabic' : 'english';
 document.querySelector('#app').innerHTML = `
 <div class="shell">
 <aside id="sidebar"><img class="brand" src="/assets/lumen.svg" alt="Lumen"><nav aria-label="${copy.app}">
 <a class="active" href="/?locale=${locale}" aria-current="page">${copy.tickets}</a>
 <button type="button" class="nav-link" data-panel="team">${copy.team}</button>
 <button type="button" class="nav-link" data-panel="help">${copy.help}</button></nav></aside>
 <main id="main"><header><h1>${ticket ? copy.details : copy.inbox}</h1><label>${copy.language} <select id="locale" aria-label="${copy.language}">
 ${[['en','English'],['ar','العربية'],['en-XA','English · Preview'],['ar-XB','العربية · معاينة']].map(([v,n])=>`<option value="${v}" ${locale===v?'selected':''}>${n}</option>`).join('')}</select></label></header>
 <div id="notice" role="status"></div>
 ${ticket ? detail(ticket) : list()}
 <dialog id="guide"><form method="dialog"><button aria-label="Close">×</button></form><h2>${copy.guide}</h2><video id="help-video" controls preload="metadata" width="480" src="/assets/billing.webm"></video></dialog>
 </main></div>`;
 document.querySelector('#locale').onchange=e=>{params.set('locale',e.target.value);location.search=params.toString();};
 document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>{if(b.dataset.panel==='help')document.querySelector('#guide').showModal();else document.querySelector('#notice').textContent=copy.assignee;});
 document.querySelector('#launch-guide')?.addEventListener('click',()=>document.querySelector('#guide').showModal());
 document.querySelector('#reply-start')?.addEventListener('click',()=>{stage=0;composer();document.querySelector('#composer').scrollIntoView({block:'nearest'});});
 document.querySelector('#search')?.addEventListener('input',e=>{document.querySelectorAll('.ticket-row').forEach(row=>row.hidden=!row.textContent.toLowerCase().includes(e.target.value.toLowerCase()));});
}
function list() {
 return `<label class="search-label">${copy.search}<input id="search" type="search"></label><section id="ticket-list">${tickets.map(t=>`<article class="ticket-row"><a href="${url(t.id)}"><h2>${esc(t.subject[language])}</h2><span class="reference">${t.id}</span></a><p>${t.customer} · ${copy.status}</p><div class="row-meta"><time class="opened" datetime="${t.opened}">${date(t)}</time><span class="amount">${money(t)}</span></div></article>`).join('')}</section>`;
}
function detail(t) {
 return `<a id="back-list" class="text-link" href="/?locale=${locale}">${icon('back')}${copy.backList}</a>
 <section id="summary-card" class="card summary-card"><div class="summary-heading"><img class="brand" src="/assets/lumen.svg" alt="Lumen"><h2>${copy.summary}</h2></div>${values(t)}<button id="launch-guide" class="action">${icon('play')}<span>${copy.guide}</span></button></section>
 <article id="ticket-detail" class="card"><h2>${esc(t.subject[language])}</h2><p class="customer">${esc(t.customer)} · ${copy.channel}</p><p class="conversation">${esc(t.body[language])}</p>${values(t)}<button id="reply-start" class="action primary">${icon('reply')}<span>${copy.reply}</span></button></article><section id="composer" class="card" hidden></section>`;
}
function composer() {
 const el=document.querySelector('#composer'); el.hidden=false;
 el.innerHTML=`<h2>${copy.reply}</h2><ol id="steps">${copy.steps.map((label,i)=>`<li data-step="${i}" ${i===stage?'aria-current="step"':''}><span>${i+1}</span>${label}</li>`).join('')}</ol>
 ${stage===0?`<label class="message-label">${copy.message}<textarea id="message" placeholder="${copy.messagePlaceholder}">${esc(draft)}</textarea></label>`:stage===1?`<p>${copy.review}</p><p id="review-message">${esc(draft)}</p>`:`<p role="status">${copy.saved}</p>`}
 <div id="composer-actions">${stage===1?`<button id="previous" class="action">${icon('back')}<span>${copy.back}</span></button>`:''}
 ${stage===0?`<button id="save" class="action"><span>${copy.save}</span></button>`:''}
 ${stage<2?`<button id="next" class="action primary"><span>${stage===0?copy.next:copy.send}</span>${icon('next')}</button>`:''}<button id="cancel" class="action"><span>${copy.cancel}</span></button></div>`;
 document.querySelector('#message')?.addEventListener('input',e=>draft=e.target.value);
 document.querySelector('#next')?.addEventListener('click',()=>{stage++;composer();});
 document.querySelector('#previous')?.addEventListener('click',()=>{stage--;composer();});
 document.querySelector('#save')?.addEventListener('click',()=>{localStorage.setItem(`draft:${selected}`,draft);document.querySelector('#notice').textContent=copy.draft;});
 document.querySelector('#cancel').onclick=()=>el.hidden=true;
}
render();

const routes = [
  {path:'today',label:'Today',icon:'◷',description:'Shift overview'},
  {path:'jobs',label:'Jobs',icon:'▣',description:'Work orders'},
  {path:'map',label:'Map',icon:'⌖',description:'Site locations'},
  {path:'messages',label:'Messages',icon:'✉',description:'Crew and dispatch'},
  {path:'training',label:'Training',icon:'▤',description:'Service guides'},
  {path:'settings',label:'Settings',icon:'⚙',description:'Your preferences'},
  {path:'about',label:'About',icon:'ⓘ',description:'Support and version'}
];
const escapeHTML = value => String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state;
function routeName(){return location.pathname.split('/')[1] || 'today'}
function renderNavigation(){
  document.querySelector('.desktop-nav').innerHTML = routes.map(r=>`<a href="/${r.path}" class="${routeName()===r.path?'current':''}">${r.label}</a>`).join('');
  document.querySelector('#compact-menu').innerHTML = routes.map(r=>`<a href="/${r.path}" title="${r.description}"><span aria-hidden="true">${r.icon}</span><span class="destination-name">${r.label}</span></a>`).join('');
}
const workCard = j => `<article class="card work-card"><div class="row"><span class="eyebrow">${j.id}</span><span class="tag">${j.status}</span></div><h3>${j.customer}</h3><p>${j.task}</p><p class="muted">${j.window} · ${j.address}</p><p>${j.note}</p><button data-job="${j.id}" class="secondary">${j.status==='Scheduled'?'Mark on site':j.status==='On site'?'Complete job':'Reopen job'}</button></article>`;
const messageList = () => state.messages.map(m=>`<article class="message"><div class="row"><strong>${escapeHTML(m.sender)}</strong><span class="muted">${m.time}</span></div><p>${escapeHTML(m.text)}</p></article>`).join('');
function render(){
  renderNavigation();
  const route = routes.find(r=>r.path===routeName()) || routes[0];
  document.title = `${route.label} · Alder Fielddesk`;
  let content='';
  if(route.path==='today') content = `<div class="grid"><section class="card"><h2>Assigned today</h2><div class="stat">${state.jobs.length}</div><p>Work orders for ${state.technician.name}</p></section><section class="card"><h2>First arrival</h2><p><strong>Cedar Court · 08:30</strong></p><p>Collect pump seals from van 6.</p></section></div><h2>Your next stop</h2>${workCard(state.jobs[0])}<section class="card"><h2>Dispatch note</h2><p>Send a message before leaving your last site so Nina can confirm tomorrow’s parts run.</p></section>`;
  if(route.path==='jobs') content = `<label for="job-search">Find a work order</label><input id="job-search" type="search" placeholder="Customer, address or order"><p id="job-count">${state.jobs.length} work orders</p><div id="job-list">${state.jobs.map(workCard).join('')}</div>`;
  if(route.path==='map') content = `<section class="card"><h2>North district stops</h2><div class="map-art" role="img" aria-label="Overview of three North district sites"><span class="pin" style="top:35px;left:22%">1</span><span class="pin" style="top:100px;left:58%">2</span><span class="pin" style="top:155px;left:39%">3</span></div>${state.jobs.map((j,i)=>`<p><strong>${i+1}. ${j.customer}</strong><br>${j.address} · ${j.window}</p>`).join('')}</section>`;
  if(route.path==='messages') content = `<section class="card"><h2>North crew</h2><div id="message-list">${messageList()}</div><form id="message-form"><label for="message-text">Message dispatch</label><textarea id="message-text" name="message" rows="3" required></textarea><p><button>Send message</button></p></form></section>`;
  if(route.path==='training') content = `<p>Service notes for the equipment on your round.</p>${state.training.map(t=>`<details class="card"><summary>${t.title}</summary><p>${t.text}</p></details>`).join('')}`;
  if(route.path==='settings') content = `<section class="card"><h2>Shift preferences</h2><form id="preferences-form"><label><input id="notify" type="checkbox" ${state.preferences.notify?'checked':''}> Dispatch notifications</label><label for="unit">Temperature unit</label><select id="unit"><option ${state.preferences.unit==='Celsius'?'selected':''}>Celsius</option><option ${state.preferences.unit==='Fahrenheit'?'selected':''}>Fahrenheit</option></select><p><button>Save preferences</button></p></form></section>`;
  if(route.path==='about') content = `<section class="card"><h2>Alder Service · Fielddesk</h2><p>Fielddesk keeps North crew’s work orders, site details and dispatch conversations together.</p><p>Version 0.8.0 · Service desk: 01632 960 224</p><p>For urgent access changes, call dispatch before travelling.</p></section>`;
  document.querySelector('main').innerHTML = `<p class="eyebrow">${state.technician.date} · ${state.technician.crew}</p><h1>${route.label}</h1>${content}`;
  bindContent();
}
async function api(path,method,data){const response=await fetch('/api/'+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});if(!response.ok)throw Error('Could not save');return response.json()}
function notify(text){document.querySelector('#notice').textContent=text;setTimeout(()=>document.querySelector('#notice').textContent='',4000)}
function bindContent(){
  document.querySelectorAll('[data-job]').forEach(button=>button.onclick=async()=>{
    const job=state.jobs.find(j=>j.id===button.dataset.job);
    const status=job.status==='Scheduled'?'On site':job.status==='On site'?'Complete':'Scheduled';
    Object.assign(job,await api('jobs/'+job.id,'PATCH',{status}));render();notify('Work order updated');
  });
  const search=document.querySelector('#job-search');
  if(search)search.oninput=()=>{const term=search.value.toLowerCase();let shown=0;document.querySelectorAll('.work-card').forEach(card=>{card.hidden=!card.textContent.toLowerCase().includes(term);if(!card.hidden)shown++});document.querySelector('#job-count').textContent=shown+' work orders'};
  const messages=document.querySelector('#message-form');
  if(messages)messages.onsubmit=async event=>{event.preventDefault();state.messages.push(await api('messages','POST',{text:document.querySelector('#message-text').value}));document.querySelector('#message-list').innerHTML=messageList();messages.reset();notify('Message sent')};
  const preferences=document.querySelector('#preferences-form');
  if(preferences)preferences.onsubmit=async event=>{event.preventDefault();state.preferences=await api('preferences','PUT',{notify:document.querySelector('#notify').checked,unit:document.querySelector('#unit').value});notify('Preferences saved')};
}
document.addEventListener('click',event=>{
  const link=event.target.closest('a[href]');
  if(!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button!==0)return;
  const url=new URL(link.href);if(url.origin!==location.origin)return;
  event.preventDefault();history.pushState({},'',url.pathname);document.querySelector('.compact-switch').classList.remove('open');render();window.scrollTo(0,0);
});
window.addEventListener('popstate',()=>render());
fetch('/api/dispatch').then(r=>r.json()).then(data=>{state=data;render()}).catch(()=>{document.querySelector('main').textContent='Dispatch is unavailable. Reload to try again.'});

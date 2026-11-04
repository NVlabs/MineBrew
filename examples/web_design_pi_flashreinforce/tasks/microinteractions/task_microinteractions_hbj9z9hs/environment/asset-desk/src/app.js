import {library} from './library.js';
import {notify} from './notifications.js';
const selected=new Set();let showTrash=false;
window.addEventListener('asset-notice',event=>notify(event.detail));
function render(){
 const state=library.state();
 const query=document.querySelector('#search').value.toLowerCase();
 const host=document.querySelector('#assets'); host.replaceChildren();
 for(const asset of state.assets.filter(a=>a.trashed===showTrash && a.name.toLowerCase().includes(query))){
  const row=document.createElement('label');row.className='asset';row.dataset.id=asset.id;
  const check=document.createElement('input');check.type='checkbox';check.checked=selected.has(asset.id);check.setAttribute('aria-label','Select '+asset.name);
  check.onchange=()=>{check.checked?selected.add(asset.id):selected.delete(asset.id);updateSelection();};
  const text=document.createElement('span');text.textContent=asset.name;
  const meta=document.createElement('small');meta.textContent=asset.format;
  row.append(check,text,meta);host.append(row);
 }
 document.querySelector('#event-log').textContent=state.events.map(e=>JSON.stringify(e)).join('\n');
 document.querySelector('#connection').textContent=state.transport.online?'Go offline':'Reconnect';
 updateSelection();
}
function updateSelection(){document.querySelector('#selection-count').textContent=selected.size?selected.size+' selected':'Nothing selected';}
document.querySelector('#search').oninput=render;
document.querySelector('#all').onclick=()=>{showTrash=false;selected.clear();render();};
document.querySelector('#trash-view').onclick=()=>{showTrash=true;selected.clear();render();};
document.querySelector('#delete').onclick=()=>{library.trash([...selected]);selected.clear();render();};
document.querySelector('#connection').onclick=()=>library.setOnline(!library.state().transport.online);
let previewOrigin;
function closePreview(){document.querySelector('#preview-dialog').hidden=true;for(const el of document.querySelectorAll('header,main,footer'))el.inert=false;previewOrigin?.focus();}
document.querySelector('#preview').onclick=()=>{previewOrigin=document.activeElement;document.querySelector('#preview-dialog').hidden=false;for(const el of document.querySelectorAll('header,main,footer'))el.inert=true;document.querySelector('#close-preview').focus();};
document.querySelector('#close-preview').onclick=closePreview;
document.querySelector('#preview-dialog').onkeydown=e=>{if(e.key==='Escape'){e.stopPropagation();closePreview();}if(e.key==='Tab'){e.preventDefault();document.querySelector('#close-preview').focus();}};
window.addEventListener('library-change',render);render();

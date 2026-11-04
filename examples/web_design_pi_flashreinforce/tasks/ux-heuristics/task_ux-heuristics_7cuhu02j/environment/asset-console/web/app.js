const $ = id => document.getElementById(id);
const variants = await (await fetch('variants.json')).json();
const key = location.pathname.split('/').filter(Boolean)[0];
const cfg = variants[key];
if (cfg) {
  $('landing').hidden = true;
  $('console').hidden = false;
  $('title').textContent = `${cfg.name} — Assets`;
  document.title = `${cfg.name} — Editorial assets`;
  document.querySelector(`nav a[href="${key}"]`).setAttribute('aria-current','page');
  let assets = [], selected = new Set(), visible = [], filters = {}, session;
  const chars = $('characters');
  chars.checked = localStorage.getItem('asset-character-shortcuts') !== 'off';
  chars.onchange = () => localStorage.setItem('asset-character-shortcuts', chars.checked ? 'on' : 'off');
  $('guide').hidden = !cfg.guide;
  $('reveal').hidden = cfg.advanced === 'visible';
  $('advanced').hidden = cfg.advanced !== 'visible';
  $('undo').hidden = !cfg.undo;
  if (cfg.advanced === 'collapsed') {
    $('maintenance').hidden = false;
    $('maintenance').append(document.querySelector('[data-op="purge"]'));
  }
  $('reveal').onclick = () => {
    $('advanced').hidden = !$('advanced').hidden;
    $('reveal').setAttribute('aria-expanded',String(!$('advanced').hidden));
  };
  async function api(path, data) {
    const res = await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    const reply = await res.json();
    if (!res.ok) throw new Error(reply.error);
    return reply;
  }
  function count() { $('count').textContent = `${selected.size} selected`; }
  function render() {
    const f = filters;
    visible = assets.filter(a => (!f.search || (a.name+' '+a.tags.join(' ')).toLowerCase().includes(f.search.toLowerCase())) &&
      (f.status === 'all' || a.archived === (f.status === 'archived')) &&
      (!f.owner || a.owner === f.owner) && (!f.license || a.license === f.license) &&
      (!f.used || a.used === (f.used === 'yes')) && (!f.since || a.created >= f.since));
    visible.sort((a,b)=>f.sort === 'name' ? a.name.localeCompare(b.name) : b.created.localeCompare(a.created));
    $('rows').replaceChildren();
    for (const a of visible) {
      const row = document.createElement('tr'), cell = document.createElement('td'), box = document.createElement('input');
      box.type = 'checkbox'; box.checked = selected.has(a.id); box.setAttribute('aria-label',`Select ${a.name}`);
      box.onchange = () => { box.checked ? selected.add(a.id) : selected.delete(a.id); count(); syncAll(); };
      cell.append(box); row.append(cell);
      for (const val of [a.name,a.owner,a.license,a.used?'Yes':'No',a.created,a.tags.join(', '),a.archived?'Archived':'Active']) {
        const td=document.createElement('td'); td.textContent=val; row.append(td);
      }
      $('rows').append(row);
    }
    count(); syncAll();
  }
  function syncAll() {
    const n = visible.filter(a=>selected.has(a.id)).length;
    $('all').checked = visible.length>0 && n===visible.length;
    $('all').indeterminate = n>0 && n<visible.length;
  }
  $('all').onchange = () => {
    for (const a of visible) $('all').checked ? selected.add(a.id) : selected.delete(a.id);
    render();
  };
  let pendingResolve;
  $('review-cancel').onclick = () => $('review').close('cancel');
  $('review').addEventListener('close',()=>{ if(pendingResolve) { pendingResolve($('review').returnValue==='confirm'); pendingResolve=null; } });
  function confirmAction(operation, ids) {
    return new Promise(resolve=>{
      pendingResolve=resolve;
      $('review-title').textContent=operation==='purge'?'Purge permanently?':`Review ${operation}`;
      $('review-copy').textContent=operation==='purge'?'This removes the selected assets AND their recovery copies. It cannot be undone.':`Apply ${operation} to ${ids.length} selected asset(s)?`;
      $('review-items').replaceChildren();
      for (const id of ids) {
        const li=document.createElement('li');li.textContent=assets.find(a=>a.id===id)?.name || id;$('review-items').append(li);
      }
      $('review-next').textContent=cfg.guide?'Continue':'Confirm';
      $('review-next').onclick=()=>{
        if (cfg.guide && $('review-next').textContent==='Continue') {
          $('review-copy').textContent += ' Review complete. Confirm to apply, or cancel to return.';
          $('review-next').textContent='Confirm';
        } else $('review').close('confirm');
      };
      $('review').returnValue='';$('review').showModal();
    });
  }
  function readFilters() { return Object.fromEntries(['search','status','sort','owner','license','used','since'].map(id=>[id,$(id).value])); }
  $('apply').onclick=async()=>{
    if (cfg.confirm==='all' && !await confirmAction('filters',[])) return;
    filters=readFilters(); selected.clear(); render(); $('message').textContent=`${visible.length} assets shown.`;
  };
  async function act(operation) {
    const ids=[...selected];
    if (!ids.length) { $('message').textContent='Select at least one asset first.';return; }
    const tag=$('tag').value;
    if (operation==='retag' && !tag.trim()) { $('message').textContent='Enter a tag before applying it.'; $('tag').focus(); return; }
    if ((cfg.confirm==='all' || cfg.confirm===operation) && !await confirmAction(operation,ids)) return;
    try {
      $('message').textContent='Applying change…';
      const data=await api('/api/action',{session,operation,ids,tag});
      assets=data.assets; selected.clear(); render();
      $('message').textContent=`${operation} completed for ${ids.length} asset(s).`;
      // Purge is never added to the reversible history.
      $('undo').disabled=operation==='purge';
    } catch(e) { $('message').textContent=e.message; }
  }
  document.querySelectorAll('[data-op]').forEach(b=>b.onclick=()=>act(b.dataset.op));
  $('undo').onclick=async()=>{
    try { assets=(await api('/api/undo',{session})).assets;render();$('message').textContent='Last change undone.'; }
    catch(e) { $('message').textContent=e.message;$('undo').disabled=true; }
  };
  document.addEventListener('keydown',event=>{
    if (!cfg.keyboard || $('review').open || event.target.closest('input,select,textarea,[contenteditable="true"]')) return;
    if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase()==='z' && cfg.undo) {
      event.preventDefault(); if(!$('undo').disabled) $('undo').click(); return;
    }
    if (!chars.checked || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key==='/') { event.preventDefault();$('search').focus(); }
    if (event.key.toLowerCase()==='a') { event.preventDefault();act('archive'); }
  });
  try { const data=await api('/api/session',{}); session=data.session;assets=data.assets;filters=readFilters();render();$('message').textContent='Assets loaded.'; }
  catch(e) { $('message').textContent=`Could not load assets: ${e.message}. Reload to try again.`; }
}

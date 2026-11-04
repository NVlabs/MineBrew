import {Editor} from './editor.mjs';
import {PagePreview} from './PagePreview.mjs';
const [config,page] = await Promise.all(['/config/editor.json','/fixtures/page.json'].map(p => fetch(p).then(r=>r.json())));
const root = document.querySelector('#app');
const store = {get: k => localStorage.getItem(k), set: (k,v) => localStorage.setItem(k,v)};
function reconcile(live, next) {
  if (live.nodeType === 3) { if (live.data !== next.data) live.data = next.data; return; }
  for (const attr of [...live.attributes]) if (!next.hasAttribute(attr.name)) live.removeAttribute(attr.name);
  for (const attr of [...next.attributes]) if (live.getAttribute(attr.name) !== attr.value) live.setAttribute(attr.name, attr.value);
  const desired = [...next.childNodes];
  for (let i = 0; i < desired.length; i++) {
    const want = desired[i]; let have = live.childNodes[i];
    const match = node => node && node.nodeType === want.nodeType && (node.nodeType === 3 || (node.nodeName === want.nodeName && node.id === want.id));
    if (!match(have)) {
      const keyed = want.id && [...live.childNodes].find(n => n.id === want.id);
      if (keyed) live.insertBefore(keyed, have || null);
      else live.insertBefore(want.cloneNode(true), have || null);
      have = live.childNodes[i];
    }
    reconcile(have, want);
  }
  while (live.childNodes.length > desired.length) live.lastChild.remove();
}
function draw() {
  const shell = document.createElement('div');
  shell.innerHTML = PagePreview(editor.snapshot(), config, page);
  reconcile(root, shell);
}
const editor = new Editor(config,{storage:store,changed:draw});
draw();
function targetFor(e) {
  const pencil = e.target.closest('[data-pencil]');
  if (pencil) return `pencil:${pencil.dataset.pencil}`;
  const button = e.target.closest('button'); if (button) return button.id;
  const block = e.target.closest('[data-block]'); return block ? `block:${block.dataset.block}` : null;
}
for (const type of ['pointerover','pointerout','pointerdown','pointerup','click','dblclick','keydown']) {
  root.addEventListener(type, e => {
    const target = targetFor(e) || e.target.id; if (!target) return;
    if (type === 'pointerover' || type === 'pointerout') {
      if (e.target.closest('button')?.contains(e.relatedTarget)) return;
    }
    if (target === 'help' && type === 'click') {editor.event('show-tip'); return;}
    if (target === 'dismiss-tip' && type === 'click') {editor.event('dismiss-tip'); return;}
    if ((editor.mode === 'edit' || target.startsWith('pencil:')) && type === 'click') e.preventDefault();
    if (type === 'keydown' && ['Enter',' ','Escape'].includes(e.key) && (editor.mode === 'edit' || !target.startsWith('block:'))) e.preventDefault();
    const event = type === 'pointerover' ? 'pointerenter' : type === 'pointerout' ? 'pointerleave' : type;
    editor.event(event, target, {key:e.key,href:e.target.closest('[data-block]')?.dataset.href});
    if (editor.focus === 'edit-page' && type === 'keydown' && e.key === 'Escape') document.getElementById('edit-page')?.focus();
  });
}
// Used by the local session capture panel in devtools.
window.preview = {editor,config,page};

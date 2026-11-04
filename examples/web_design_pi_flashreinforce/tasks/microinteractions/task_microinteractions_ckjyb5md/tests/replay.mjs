import fs from 'node:fs';
import {pathToFileURL} from 'node:url';
const base = process.argv[2];
const {Editor} = await import(pathToFileURL(base+'/src/editor.mjs'));
const {SessionClock} = await import(pathToFileURL(base+'/src/clock.mjs'));
const {PagePreview} = await import(pathToFileURL(base+'/src/PagePreview.mjs'));
const config = JSON.parse(fs.readFileSync(base+'/config/editor.json'));
const page = JSON.parse(fs.readFileSync(base+'/fixtures/page.json'));
const css = fs.readFileSync(base+'/public/style.css','utf8');
const inline = config.interaction === 'inline';
const result = {}, errors = {};
function session(storage = new Map()) {
  const clock = new SessionClock(); const e = new Editor(config,{clock,storage});
  return {e,clock,html: () => PagePreview(e.snapshot(),config,page)};
}
function open(s, keyboard = false) {
  const target = inline ? 'pencil:hours' : 'edit-page';
  if (keyboard) {s.e.event('focus',target); s.e.event('keydown',target,{key:'Enter'});}
  else {s.e.event('pointerdown',target); s.e.event('click',target);}
  s.clock.advance(80);
}
function check(name, fn) {try {result[name] = !!fn();} catch(err) {result[name] = false; errors[name] = String(err);}}
// "Entering and exiting a mode should require a conscious action ... not ... hover, proximity."
check('deliberate', () => {
  const s = session();
  s.e.event('pointerenter','edit-page'); s.clock.advance(800);
  s.e.event('pointerleave','edit-page'); s.clock.advance(5000);
  s.e.event('click','block:directions',{href:'#travel'});
  const browsing = s.e.mode === 'view' && !s.e.pending && s.e.destination === '#travel' && s.e.selected === null;
  open(s);
  return browsing && (inline ? s.e.mode === 'view' && s.e.drawer : s.e.mode === 'edit');
});
// "Make the current mode unmistakably visible." A mode switch or labeled Done Editing
// control can communicate context without a separate banner; a brief flash alone cannot.
check('persistent', () => {
  const s = session(); open(s);
  for (const dt of [0, 1000, 12000, 600000, 86400000]) {
    s.clock.advance(dt); const html = s.html();
    if (inline) {
      if (s.e.mode !== 'view' || !html.includes('id="close-field"')) return false;
      s.e.event('click','block:directions',{href:'#travel'});
      if (s.e.destination !== '#travel') return false;
    } else if (s.e.mode !== 'edit' || !['mode-notice','mode-switch','done-editing'].some(id => html.includes(`id="${id}"`))) return false;
  }
  return true;
});
// "The escape route should be visible at all times while in the mode."
check('escape', () => {
  const s = session(); open(s); s.clock.advance(600000); const html = s.html();
  const target = inline ? 'close-field' : html.includes('id="done-editing"') ? 'done-editing' : 'view-page';
  if (!html.includes(`id="${target}"`)) return false;
  s.e.event('click',target);
  return s.e.mode === 'view' && !s.e.drawer && s.e.selected === null;
});
// Feedback says "under 100ms"; diagnostic says "within 100ms". Accept their union, <=100.
check('ack', () => {
  const s = session(); if (!inline) open(s);
  s.e.event('click',inline ? 'pencil:hours' : 'block:hours'); s.clock.advance(100);
  return s.e.selected === 'hours' && s.html().includes(inline ? 'id="field-panel"' : 'class="selection-note"');
});
// "Make trigger states -- default, hover, active, disabled, loading -- visually distinct."
check('states', () => {
  // Isolated render states are also used by the operator capture when testing the lock.
  const s = session(); const renderings = new Set();
  for (const state of ['default','hover','pressed','disabled','loading']) {
    const html = PagePreview({...s.e.snapshot(),trigger:state,pending:state==='loading',locked:state==='disabled'}, config, page);
    const id = inline ? 'pencil-hours' : 'edit-page';
    const button = html.match(new RegExp(`<button id="${id}"[^]*?<\/button>`))?.[0];
    if (!button || !css.includes(state === 'default' ? '.trigger {' : '.trigger.'+state)) return false;
    renderings.add(button);
  }
  return renderings.size === 5 && css.includes(':focus-visible');
});
check('keyboard', () => {
  const s = session(); open(s,true);
  if (!inline) {s.e.event('focus','block:hours'); s.e.event('keydown','block:hours',{key:'Enter'});
    const acknowledgment = s.clock.tasks.find(task => task.id === s.e.selectionTimer);
    if (acknowledgment) s.clock.advance(acknowledgment.at - s.clock.now);}
  if (s.e.selected !== 'hours') return false;
  if (inline) s.e.event('keydown','close-field',{key:'Enter'});
  else s.e.event('keydown','field-editor',{key:'Escape'});
  return s.e.mode === 'view' && !s.e.drawer && (inline || s.e.focus === 'edit-page');
});
// "Track per-feature, not globally"; "Provide a way back"; "Never degrade core functionality."
check('coaching', () => {
  const storage = new Map([['asset-picker.tip-dismissed',true]]);
  let s = session(storage); open(s); if (!s.e.tip) return false;
  s.e.event('dismiss-tip'); s = session(storage); open(s);
  if (s.e.tip || (inline ? !s.e.drawer : s.e.mode !== 'edit')) return false;
  s.e.event('show-tip'); return s.e.tip && s.html().includes('id="editor-tip"');
});
process.stdout.write(JSON.stringify({result,errors}));

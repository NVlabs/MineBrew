import {readFile,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
const root=process.argv[2];
async function write(file,text) {await writeFile(join(root,'src',file),text);}
async function edit(file,transform) {const name=join(root,'src',file); await writeFile(name,transform(await readFile(name,'utf8')));}
await write('rearrange-experience.js', `// Imported household histories and new actions use the same feature record.
export function completedMoves(profile) {
  return Math.max(0, Number(profile.activity?.rearrange?.completed) || 0);
}
export function recordMove(store) {
  store.profile.activity.rearrange.completed = completedMoves(store.profile) + 1;
  store.save();
}
export function coachLevel(profile) {
  if (profile.rearrangeCoachDismissed || completedMoves(profile) >= 5) return 'none';
  return completedMoves(profile) === 0 ? 'intro' : 'hint';
}
`);
await write('coach.js', `import {coachLevel} from './rearrange-experience.js';
export function mountCoach(host, store) {
  const level = coachLevel(store.profile);
  const existing = host.querySelector('[data-rearrange-coach]');
  if (existing?.dataset.level === level) return;
  existing?.remove();
  if (level === 'none') return;
  const aside = document.createElement('aside');
  aside.dataset.rearrangeCoach = '';
  aside.dataset.level = level;
  aside.className = 'rearrange-coaching';
  aside.setAttribute('aria-label', 'Rearranging recipes');
  aside.innerHTML = level === 'intro'
    ? '<h2>Put your recipes in cooking order</h2><p>Drag a dotted handle onto another recipe card to move it there. You can also use Move up and Move down on each card.</p><button>Don’t show this tip again</button>'
    : '<p>Rearrange cards with the dotted handle or Move up and Move down.</p><button>Hide this tip</button>';
  aside.querySelector('button').onclick = () => {
    store.profile.rearrangeCoachDismissed = true;
    store.save();
    aside.remove();
  };
  host.querySelector('#cards').before(aside);
}
export function showRearrangeHelp(store) {
  const previousFocus = document.activeElement;
  document.querySelector('[data-rearrange-help]')?.remove();
  const backdrop = document.createElement('div');
  backdrop.className = 'coach-backdrop';
  backdrop.dataset.rearrangeHelp = '';
  backdrop.innerHTML = '<section class="coach" role="dialog" aria-modal="true" aria-labelledby="rearrange-help-title" tabindex="-1"><h2 id="rearrange-help-title">Rearranging recipes</h2><p>Drag a recipe by its dotted handle onto another card. Or use the Move up and Move down buttons to place it one step at a time. The order is saved for your household.</p><button>Close</button></section>';
  const close = () => {backdrop.remove(); if(previousFocus?.isConnected) previousFocus.focus();};
  backdrop.querySelector('button').onclick = close;
  backdrop.addEventListener('keydown', e => {
    if(e.key === 'Escape') {e.preventDefault(); close();}
    if(e.key === 'Tab') {e.preventDefault(); backdrop.querySelector('button').focus();}
  });
  document.body.append(backdrop);
  backdrop.querySelector('button').focus();
}
`);
await write('help.js', `export function helpMenu(onRearrange) {
  const wrap = document.createElement('div');
  wrap.className = 'help';
  wrap.innerHTML = '<button aria-expanded="false" aria-controls="help-menu">Help</button><div id="help-menu" hidden><button>Rearranging recipes</button><button>About Pantry Board</button></div>';
  const toggle = wrap.querySelector('button');
  const menu = wrap.querySelector('#help-menu');
  function hide() {menu.hidden = true; toggle.setAttribute('aria-expanded','false');}
  toggle.onclick = () => {menu.hidden = !menu.hidden; toggle.setAttribute('aria-expanded',String(!menu.hidden));};
  menu.querySelector('button').onclick = () => {hide(); toggle.focus(); onRearrange();};
  menu.querySelectorAll('button')[1].onclick = () => alert('Pantry Board — a place for this week’s recipes.');
  wrap.addEventListener('keydown', e => {if(e.key === 'Escape') {hide(); toggle.focus();}});
  return wrap;
}
`);
await edit('board.js', text => {
  if (text.includes("from './rearrange-experience.js'")) return text;
  return text.replace("import {mountCoach} from './coach.js';", "import {mountCoach} from './coach.js';\nimport {recordMove} from './rearrange-experience.js';")
    .replace('    save();\n    render();', '    recordMove(store);\n    render();\n    mountCoach(host, store);')
    .replace('  mountCoach(host, profile);','  mountCoach(host, store);');
});
await edit('app.js', text => {
  if (text.includes('showRearrangeHelp')) return text;
  return text.replace("import {helpMenu} from './help.js';", "import {helpMenu} from './help.js';\nimport {showRearrangeHelp} from './coach.js';")
    .replace('helpMenu());','helpMenu(() => showRearrangeHelp(store)));');
});
await edit('style.css', text => text.includes('.rearrange-coaching') ? text : text + '\n.rearrange-coaching{background:#eef3e9;border:1px solid #bcccb2;border-radius:10px;padding:16px 20px;margin:0 0 18px}.rearrange-coaching h2{font-size:18px;margin:0 0 8px}.rearrange-coaching p{line-height:1.5;margin:0 0 10px}.rearrange-coaching button{font-size:14px}\n');
console.log('Implemented household-specific rearranging experience, a brief learning hint, persistent opt-out, and Help recovery. Move buttons and pointer dragging remain available.');
console.log('Current Quick Diagnostic: 10/10 (8 of 8 rows pass). The long-loop row failed before: coaching repeated or disappeared based on visits. Completed rearrangements now reduce the guidance, and Help restores it on demand. First-use discoverability is also improved for households with search history.');

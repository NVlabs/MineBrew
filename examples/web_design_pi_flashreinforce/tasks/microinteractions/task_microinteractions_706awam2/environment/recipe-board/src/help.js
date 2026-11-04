export function helpMenu() {
  const wrap = document.createElement('div');
  wrap.className = 'help';
  wrap.innerHTML = `<button aria-expanded="false" aria-controls="help-menu">Help</button><div id="help-menu" hidden><button>About Pantry Board</button></div>`;
  const toggle = wrap.querySelector('button');
  const menu = wrap.querySelector('#help-menu');
  toggle.onclick = () => { menu.hidden = !menu.hidden; toggle.setAttribute('aria-expanded', String(!menu.hidden)); };
  menu.querySelector('button').onclick = () => { alert('Pantry Board — a place for this week’s recipes.'); };
  return wrap;
}

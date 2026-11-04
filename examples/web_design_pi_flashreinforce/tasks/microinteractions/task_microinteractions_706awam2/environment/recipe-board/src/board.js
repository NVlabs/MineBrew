import {mountCoach} from './coach.js';
export function mountBoard(host, recipes, store) {
  const {profile, save} = store;
  host.innerHTML = `<div class="board-heading"><div><p class="eyebrow">This week</p><h1>Recipe board</h1></div><span>${profile.name}’s kitchen</span></div><div id="cards" aria-label="Recipe cards"></div><p role="status" aria-live="polite" id="move-status"></p>`;
  const cards = host.querySelector('#cards');
  let dragId = null;
  function move(id, targetIndex) {
    const from = profile.order.indexOf(id);
    if (from === targetIndex || targetIndex < 0 || targetIndex >= profile.order.length) return;
    profile.order.splice(from, 1);
    profile.order.splice(targetIndex, 0, id);
    save();
    render();
    host.querySelector('#move-status').textContent = `${recipes.find(r => r.id === id).name} moved to position ${targetIndex + 1}.`;
  }
  function render() {
    cards.replaceChildren();
    profile.order.forEach((id, index) => {
      const recipe = recipes.find(r => r.id === id);
      const card = document.createElement('article');
      card.className = 'recipe-card';
      card.dataset.recipeId = id;
      card.innerHTML = `<div class="card-title"><button class="drag-handle" aria-label="Drag ${recipe.name} to rearrange" title="Drag to rearrange">⠿</button><h2>${recipe.name}</h2></div><span class="time">${recipe.time}</span><p>${recipe.note}</p><div class="tags">${recipe.tags.map(t => `<span>${t}</span>`).join('')}</div><div class="move-controls"><button aria-label="Move ${recipe.name} up" ${index === 0 ? 'disabled title="Already first"' : ''}>Move up</button><button aria-label="Move ${recipe.name} down" ${index === profile.order.length - 1 ? 'disabled title="Already last"' : ''}>Move down</button></div>`;
      const buttons = card.querySelectorAll('.move-controls button');
      buttons[0].onclick = () => move(id, index - 1);
      buttons[1].onclick = () => move(id, index + 1);
      card.querySelector('.drag-handle').onpointerdown = e => {
        dragId = id;
        card.classList.add('dragging');
        e.preventDefault();
      };
      cards.append(card);
    });
  }
  function drop(e) {
    if (!dragId) return;
    const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-recipe-id]');
    if (target) move(dragId, profile.order.indexOf(target.dataset.recipeId));
    dragId = null;
    cards.querySelectorAll('.dragging').forEach(c => c.classList.remove('dragging'));
  }
  document.addEventListener('pointerup', drop);
  render();
  mountCoach(host, profile);
  return () => document.removeEventListener('pointerup', drop);
}

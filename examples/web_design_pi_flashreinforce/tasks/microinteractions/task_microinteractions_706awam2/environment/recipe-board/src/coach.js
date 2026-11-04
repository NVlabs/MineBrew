export function mountCoach(host, profile) {
  if (profile.appVisits >= 8) return;
  const backdrop = document.createElement('div');
  backdrop.className = 'coach-backdrop';
  backdrop.innerHTML = `<section role="dialog" aria-modal="true" aria-labelledby="coach-title" class="coach"><h2 id="coach-title">Arrange your recipes</h2><p>Drag a recipe by its dotted handle onto another card to move it there. Or use Move up and Move down on each card.</p><button>Got it</button></section>`;
  backdrop.querySelector('button').onclick = () => backdrop.remove();
  host.append(backdrop);
}

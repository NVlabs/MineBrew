window.gallery = {};
gallery.setWidth = (name, width) => {
 const slot = document.querySelector(`[data-slot="${name}"]`);
 slot.style.setProperty('--slot-width', `${width}px`);
 slot.querySelector('input').value = width;
 slot.querySelector('output').textContent = `${width}px`;
};
gallery.ready = (async () => {
 const [template, stories] = await Promise.all([fetch('src/StoryCard.html').then(r=>r.text()), fetch('src/stories.json').then(r=>r.json())]);
 for (const slot of document.querySelectorAll('.placement')) {
  for (const story of stories) {
   const wrapper = document.createElement('div'); wrapper.innerHTML = template;
   const card = wrapper.firstElementChild;
   card.dataset.story = story.id;
   for (const field of card.querySelectorAll('[data-field]')) {
    const key = field.dataset.field;
    if(key === 'image') field.src = story[key]; else field.textContent = story[key];
   }
   slot.querySelector('.cards').append(card);
  }
  slot.querySelector('input').addEventListener('input', e => gallery.setWidth(slot.dataset.slot, +e.target.value));
 }
})();

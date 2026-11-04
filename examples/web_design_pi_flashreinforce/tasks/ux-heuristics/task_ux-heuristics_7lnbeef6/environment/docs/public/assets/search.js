const dialog = document.querySelector('#search-dialog');
const query = document.querySelector('#search-query');
const results = document.querySelector('#search-results');
let entries = [];
fetch('/assets/search-index.json').then(r => r.json()).then(data => { entries = data; });
document.querySelectorAll('[data-open-search]').forEach(button => button.addEventListener('click', () => { dialog.showModal(); query.focus(); }));
query.addEventListener('input', () => {
  results.replaceChildren();
  const term = query.value.trim().toLowerCase();
  if (!term) return;
  entries.filter(entry => (entry.title + ' ' + entry.text).toLowerCase().includes(term)).forEach(entry => {
    const item = document.createElement('li');
    const link = document.createElement('a');
    link.href = entry.url;
    link.textContent = entry.title;
    item.append(link); results.append(item);
  });
});

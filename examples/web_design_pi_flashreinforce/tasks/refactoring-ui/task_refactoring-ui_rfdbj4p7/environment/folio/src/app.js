import {loadLibrary, collections, documentCount, deleteCollection, subscribe} from './store.js';
import {DeleteCollectionDialog} from './DeleteCollectionDialog.js';
const list = document.querySelector('#collection-list');
const search = document.querySelector('#search');
const sort = document.querySelector('#sort');
const dialog = new DeleteCollectionDialog(document.querySelector('#dialog-root'), deleteCollection);
function render() {
  document.querySelector('#document-total').textContent = documentCount();
  const items = collections().filter(item => item.name.toLowerCase().includes(search.value.toLowerCase()));
  items.sort((a, b) => sort.value === 'count' ? b.documentCount - a.documentCount : a.name.localeCompare(b.name));
  list.replaceChildren();
  for (const collection of items) {
    const row = document.createElement('article');
    row.className = 'collection';
    row.dataset.collectionId = collection.id;
    const info = document.createElement('div');
    const title = document.createElement('h2');
    title.textContent = collection.name;
    const count = document.createElement('p');
    count.textContent = `${collection.documentCount} ${collection.documentCount === 1 ? 'document' : 'documents'}`;
    info.append(title, count);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'danger delete-trigger';
    button.textContent = 'Delete';
    button.setAttribute('aria-label', `Delete ${collection.name}`);
    button.addEventListener('click', () => dialog.open(collection));
    row.append(info, button);
    list.append(row);
  }
  if (!items.length) {
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = search.value ? 'No matching collections.' : 'No collections yet.';
    list.append(empty);
  }
}
await loadLibrary();
subscribe(render);
search.addEventListener('input', render);
sort.addEventListener('change', render);
render();

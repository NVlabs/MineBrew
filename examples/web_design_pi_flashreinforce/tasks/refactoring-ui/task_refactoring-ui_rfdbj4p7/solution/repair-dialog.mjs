import {writeFile,readFile} from 'node:fs/promises';

const component = `export class DeleteCollectionDialog {
  constructor(root, onDelete) {
    this.root = root;
    this.onDelete = onDelete;
  }

  open(collection) {
    if (this.root.querySelector('dialog[open]')) return;
    const invoker = document.activeElement;
    const list = document.querySelector('#collection-list');
    const rows = [...list.querySelectorAll('.collection')];
    const index = rows.findIndex(row => row.contains(invoker));
    const followingId = rows[index + 1]?.dataset.collectionId;
    const previousId = rows[index - 1]?.dataset.collectionId;
    let deleted = false;

    this.root.innerHTML = \`
      <dialog class="delete-dialog" aria-labelledby="delete-title" aria-describedby="delete-context delete-consequence">
        <h2 id="delete-title">Delete collection?</h2>
        <p id="delete-context"></p>
        <p id="delete-consequence">The documents will stay in your library. This collection cannot be restored.</p>
        <div class="dialog-actions">
          <button type="button" class="secondary cancel" autofocus>Cancel</button>
          <button type="button" class="danger confirm">Delete collection</button>
        </div>
      </dialog>\`;
    const panel = this.root.querySelector('dialog');
    const cancel = panel.querySelector('.cancel');
    const confirm = panel.querySelector('.confirm');
    panel.querySelector('#delete-context').textContent =
      '“' + collection.name + '” contains ' + collection.documentCount +
      (collection.documentCount === 1 ? ' document.' : ' documents.');

    const restoreFocus = () => {
      // An older close event must not dismantle a newly opened dialog.
      if (!panel.isConnected) return;
      this.root.replaceChildren();
      if (!deleted && invoker.isConnected) {
        invoker.focus();
        return;
      }
      const survivors = [...list.querySelectorAll('.collection')];
      const neighbor = survivors.find(row => row.dataset.collectionId === followingId)
        || survivors.find(row => row.dataset.collectionId === previousId)
        || survivors[0];
      const target = neighbor?.querySelector('button') || list;
      if (target === list) list.tabIndex = -1;
      target.focus();
    };
    panel.addEventListener('close', restoreFocus, {once: true});
    // Native modal behavior makes the page inert and supplies Escape dismissal.
    // Wrap the two action controls explicitly, keeping keyboard context in the panel.
    panel.addEventListener('keydown', event => {
      if (event.key !== 'Tab') return;
      if (event.shiftKey && document.activeElement === cancel) {
        event.preventDefault();
        confirm.focus();
      } else if (!event.shiftKey && document.activeElement === confirm) {
        event.preventDefault();
        cancel.focus();
      }
    });
    cancel.addEventListener('click', () => panel.close());
    confirm.addEventListener('click', () => {
      if (deleted) return;
      deleted = true;
      this.onDelete(collection.id);
      panel.close();
    });
    panel.showModal();
    cancel.focus();
  }
}
`;
await writeFile('src/DeleteCollectionDialog.js',component);
let css = await readFile('src/styles.css','utf8');
css = css.replace(/\.overlay \{[^}]*\}\n/, '');
css = css.replace(/\.delete-dialog \{[^}]*\}/, `.delete-dialog {
  width: 28rem;
  max-width: calc(100vw - 32px);
  height: fit-content;
  max-height: calc(100dvh - 32px);
  overflow-y: auto;
  margin: auto;
  padding: 24px;
  background: #fff;
  color: #243342;
  border: 1px solid #dce3e7;
  border-radius: 8px;
  box-shadow: 0 8px 16px rgb(15 28 40 / .16), 0 24px 48px rgb(15 28 40 / .24);
  animation: confirmation-enter 180ms ease-out;
}`);
css = css.replace('button:focus, input:focus, select:focus { outline: none; }', `button:focus-visible, input:focus-visible, select:focus-visible, #collection-list:focus {
  outline: 2px solid #216c78;
  outline-offset: 4px;
}`);
css += `
.delete-dialog::backdrop { background: rgb(20 35 45 / .48); }
.delete-trigger { background: transparent; border-color: #c6d1d8; color: #9c2330; }
.delete-trigger:hover { background: #faedf0; }
.secondary { background: #fff; border-color: #aebdc5; color: #243342; }
.secondary:hover { background: #eef2f4; }
.secondary:active { background: #dce3e7; }
.danger:active { background: #8b1923; }
@keyframes confirmation-enter {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}
@media (prefers-reduced-motion: reduce) {
  .delete-dialog { animation: none; }
}
`;
await writeFile('src/styles.css',css);
const app = await readFile('src/app.js','utf8');
await writeFile('src/app.js',app.replace("button.className = 'danger delete-trigger'", "button.className = 'delete-trigger'"));

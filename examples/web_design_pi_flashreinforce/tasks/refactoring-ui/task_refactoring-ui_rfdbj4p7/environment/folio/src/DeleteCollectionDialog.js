export class DeleteCollectionDialog {
  constructor(root, onDelete) {
    this.root = root;
    this.onDelete = onDelete;
  }
  open(collection) {
    this.collection = collection;
    this.root.innerHTML = `
      <div class="overlay">
        <div class="delete-dialog">
          <h2>Delete collection?</h2>
          <p class="delete-description"></p>
          <p>The documents will stay in your library. This collection cannot be restored.</p>
          <div class="dialog-actions">
            <button type="button" class="danger cancel">Cancel</button>
            <button type="button" class="danger confirm">Delete collection</button>
          </div>
        </div>
      </div>`;
    this.root.querySelector('.delete-description').textContent = `“${collection.name}” contains ${collection.documentCount} ${collection.documentCount === 1 ? 'document' : 'documents'}.`;
    this.root.querySelector('.cancel').addEventListener('click', () => this.close());
    this.root.querySelector('.confirm').addEventListener('click', () => {
      this.onDelete(this.collection.id);
      this.close();
    });
  }
  close() { this.root.replaceChildren(); }
}

let library;
const listeners = new Set();
export async function loadLibrary() {
  library = await fetch('/data/library.json').then(response => response.json());
}
export function collections() {
  return library.collections.map(collection => ({...collection, documentCount: library.documents.filter(doc => doc.collectionId === collection.id).length}));
}
export function documentCount() { return library.documents.length; }
export function deleteCollection(id) {
  library.collections = library.collections.filter(collection => collection.id !== id);
  library.documents = library.documents.map(doc => doc.collectionId === id ? {...doc, collectionId: null} : doc);
  listeners.forEach(listener => listener());
}
export function subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); }

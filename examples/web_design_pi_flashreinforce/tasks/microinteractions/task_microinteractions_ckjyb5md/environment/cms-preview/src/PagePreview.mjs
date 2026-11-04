const esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function PagePreview(state, config, page) {
  const editing = state.mode === 'edit';
  let modeUI = '';
  if (editing && state.notice) modeUI += '<div id="mode-notice" role="status">Editing page</div>';
  if (editing && config.exitPresentation === 'button') modeUI += '<button id="done-editing">Done Editing</button>';
  if (editing && config.exitPresentation === 'mode-switch') modeUI += '<label id="mode-switch">Editing <button id="view-page">View page</button></label>';
  if (editing && config.exitPresentation === 'menu') modeUI += `<button id="editor-menu">Page actions</button>${state.menu ? '<button id="done-editing">Done Editing</button>' : ''}`;
  const button = !editing && config.interaction !== 'inline' ? `<button id="edit-page" class="trigger ${esc(state.trigger)}" ${state.pending || state.locked ? 'disabled' : ''} aria-busy="${state.pending}">${state.pending ? '<span class="spinner" aria-hidden="true">◌</span> Opening editor…' : 'Edit Page'}</button>` : '';
  return `<header><strong>Quay / Pages</strong><span>Autumn programme</span>${button}${modeUI}<button id="help">?</button></header>
    ${state.locked ? '<p id="permission-message">Page locked by another editor. Try again when they finish.</p>' : ''}
    ${state.tip ? '<aside id="editor-tip">Choose a paragraph to edit its text. <button id="dismiss-tip">Got it, don’t show again</button></aside>' : ''}
    <main id="page-preview"><h1>${esc(page.title)}</h1>${page.blocks.map(block => `<section id="block-${esc(block.id)}" class="block ${state.selected === block.id ? 'selected' : ''}" ${editing ? 'tabindex="0"' : ''} data-block="${esc(block.id)}" data-href="${esc(block.href || '')}">${block.href ? `<a href="${esc(block.href)}">${esc(block.text)}</a>` : `<p>${esc(block.text)}</p>`}${config.interaction === 'inline' ? `<button id="pencil-${esc(block.id)}" class="trigger ${esc(state.trigger)}" ${state.pending || state.locked ? 'disabled' : ''} data-pencil="${esc(block.id)}" aria-label="Edit ${esc(block.id)}">✎</button>` : ''}${state.selected === block.id && editing ? '<span class="selection-note">Selected</span>' : ''}</section>`).join('')}</main>
    ${state.selected && (editing || state.drawer) ? `<aside id="field-panel"><label>Text <textarea id="field-editor">${esc(page.blocks.find(b => b.id === state.selected)?.text)}</textarea></label>${state.drawer ? '<button id="close-field">Done</button>' : ''}<p>Local draft</p></aside>` : ''}`;
}

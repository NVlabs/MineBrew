const form = document.querySelector('#import-form');
const fileInput = document.querySelector('#supplier-file');
const format = document.querySelector('#format-picker');
const sku = document.querySelector('#sku-column');
const quantity = document.querySelector('#quantity-column');
let csvText = '';
function populateColumns() {
  const headers = csvText.trim().split(/\r?\n/)[0].split(format.value);
  const previous = [sku.value, quantity.value];
  [sku, quantity].forEach((select, n) => {
    select.replaceChildren(new Option('Choose a column', ''));
    headers.forEach(header => select.add(new Option(header, header)));
    if (headers.includes(previous[n])) select.value = previous[n];
  });
}
fileInput.addEventListener('change', async () => {
  csvText = await fileInput.files[0].text();
  populateColumns();
});
format.addEventListener('change', populateColumns);
function clearMapping() {
  sku.value = '';
  quantity.value = '';
}
async function submitImport(event) {
  event.preventDefault();
  const payload = {filename:fileInput.files[0].name, csv:csvText, delimiter:format.value,
    mapping:{sku:sku.value, quantity:quantity.value}};
  const response = await fetch('/api/imports', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
  const result = await response.json();
  if (!response.ok) {
    clearMapping();
    return;
  }
  window.location.assign('/imports/detail?id=' + encodeURIComponent(result.job_id));
}
form.addEventListener('submit', submitImport);
const notes = document.querySelector('#shift-notes');
notes.value = localStorage.getItem('shiftNotes') || '';
document.querySelector('#save-notes').addEventListener('click', () => {
  localStorage.setItem('shiftNotes', notes.value);
});

import {transport, catalog, profiles} from './transport.js';

const view = document.querySelector('#view');
const tray = document.querySelector('#tray');
let route = 'upload';
let selected = catalog.archives[0].id;
let profile = 'office';
let task;
let reminder;

// Keep the task and its accessible status outside the route's lifetime.
tray.innerHTML = `<section hidden id="task-card" aria-label="Archive task">
  <h2>Archive task</h2><p id="task-name"></p><p id="task-phase"></p>
  <div id="task-meter"><progress aria-label="Archive upload" max="100" value="0"></progress> <output>0%</output></div>
  <p id="task-time" class="muted"></p><p id="task-wait" class="muted"></p>
  <p id="task-error" class="error" role="alert"></p>
  <details id="task-details" hidden><summary>Support details</summary><pre></pre></details>
  <button id="cancel-task" hidden>Cancel upload</button><button id="retry-task" hidden>Retry upload</button>
</section>`;
const card = tray.querySelector('#task-card');
const meter = card.querySelector('progress');
const live = document.createElement('p');
live.setAttribute('aria-live', 'polite');
live.setAttribute('role', 'status');
live.className = 'sr-only';
document.body.append(live);
const setText = (id, text) => { card.querySelector(id).textContent = text; };
const active = () => task && ['transferring', 'confirming'].includes(task.state);
function announce(text) { if (live.textContent !== text) live.textContent = text; }

function validation(archive) {
  if (!catalog.allowedSuffixes.some(s => archive.name.toLowerCase().endsWith(s)))
    return `Choose an archive in ${catalog.allowedSuffixes.join(', ')} format.`;
  if (archive.bytes <= 0) return 'This archive is empty. Export a collection containing files first.';
  if (archive.bytes > catalog.capacityBytes)
    return `The package exceeds the available ${gib(catalog.capacityBytes)} GiB. Choose a smaller archive or free some space.`;
  return '';
}
function gib(bytes) { return (bytes / 1024 ** 3).toLocaleString(undefined, {maximumFractionDigits: 1}); }
function scheduleReminder() {
  clearTimeout(reminder);
  reminder = setTimeout(() => {
    if (!active()) return;
    task.longWait = true;
    announce('Still working. You can continue using the app, keep waiting, or cancel the upload.');
    paintTask();
  }, 30500);
}
function begin() {
  if (active()) return;
  const archive = catalog.archives.find(a => a.id === selected);
  const problem = validation(archive);
  view.querySelector('#validation').textContent = problem;
  if (problem) return;
  task = {archive, id: transport.start(archive, profile), state: 'transferring',
    highBytes: 0, percent: 0, samples: [{at: Date.now(), bytes: 0}],
    estimate: null, milestone: 0, longWait: false, error: '', detail: ''};
  announce('Starting archive upload.');
  scheduleReminder();
  paintTask();
}
function retry() {
  if (!task || task.state !== 'failed') return;
  if (!transport.retry(task.id)) return;
  // The adapter resumes this task. Retain the acknowledged high water.
  task.state = 'transferring';
  task.samples = [{at: Date.now(), bytes: task.highBytes}];
  task.estimate = null;
  task.error = ''; task.detail = ''; task.longWait = false;
  announce('Retrying archive upload.');
  scheduleReminder();
  paintTask();
}
card.querySelector('#cancel-task').onclick = () => { if (active()) transport.cancel(task.id); };
card.querySelector('#retry-task').onclick = retry;

function paintTask() {
  card.hidden = !task;
  tray.hidden = !task;
  const start = view.querySelector('#start');
  if (start) { start.disabled = !!active(); start.textContent = active() ? 'Upload in progress' : 'Upload archive'; }
  for (const select of view.querySelectorAll('select')) select.disabled = !!active();
  if (!task) return;
  setText('#task-name', task.archive.name);
  const labels = {
    transferring: 'Uploading archive…',
    confirming: 'Finalizing archive on the server. Waiting for confirmation; time remaining is unknown.',
    confirmed: 'Server confirmed the archive.', committed: 'Archive upload complete.', failed: 'Upload failed.', cancelled: 'Upload cancelled.'
  };
  setText('#task-phase', labels[task.state]);
  card.dataset.state = task.state;
  card.querySelector('#task-meter').hidden = task.state === 'cancelled';
  meter.value = task.percent;
  meter.setAttribute('aria-valuenow', task.percent);
  meter.setAttribute('aria-valuemin', '0');
  meter.setAttribute('aria-valuemax', '100');
  card.querySelector('output').textContent = `${Math.round(task.percent)}%`;
  setText('#task-time', task.state === 'transferring'
    ? task.estimate === null ? 'Estimating transfer time…'
      : `At the last observed rate: about ${Math.ceil(task.estimate)} seconds remaining to send. Server confirmation follows.`
    : '');
  setText('#task-wait', active() && task.longWait ? 'Still working. You can use the other pages while this continues, or cancel.' : '');
  setText('#task-error', task.error);
  card.querySelector('#task-details').hidden = !task.detail;
  card.querySelector('pre').textContent = task.detail;
  card.querySelector('#cancel-task').hidden = !active();
  card.querySelector('#retry-task').hidden = task.state !== 'failed';
}
transport.addEventListener('upload', ({detail: event}) => {
  if (!active() || event.id !== task.id) return;
  switch (event.type) {
    case 'ack': {
      const next = Math.max(task.highBytes, Math.max(0, Math.min(event.acknowledgedBytes, event.totalBytes)));
      if (next > task.highBytes) {
        task.samples.push({at: event.at, bytes: next});
        task.samples = task.samples.slice(-5);
        const first = task.samples[0];
        const elapsed = (event.at - first.at) / 1000;
        const rate = elapsed > 0 ? (next - first.bytes) / elapsed : 0;
        task.estimate = rate > 0 ? (event.totalBytes - next) / rate : null;
      }
      task.highBytes = next;
      task.percent = Math.max(task.percent, 95 * next / event.totalBytes);
      if (next >= event.totalBytes) {
        task.state = 'confirming';
        announce('Finalizing archive. Waiting for server confirmation.');
      } else {
        const milestone = Math.floor(task.percent / 20);
        if (milestone > task.milestone) {
          task.milestone = milestone;
          announce(`Uploading archive, ${Math.round(task.percent)} percent.`);
        }
      }
      break;
    }
    case 'committing':
      task.state = 'confirming';
      announce('Finalizing archive. Waiting for server confirmation.');
      break;
    case 'committed':
      task.state = 'confirmed'; task.percent = 100; clearTimeout(reminder);
      {
        const confirmedTask = task;
        setTimeout(() => {
          if (task !== confirmedTask) return;
          task.state = 'committed';
          announce('Archive upload complete.');
          paintTask();
        }, 250);
      }
      break;
    case 'failed':
      task.state = 'failed'; clearTimeout(reminder);
      task.error = `${event.message || 'The upload could not finish.'} Check the connection and retry to resume this archive.`;
      task.detail = event.detail || '';
      announce('Upload failed. Your archive is selected and Retry upload is available.');
      break;
    case 'cancelled':
      task.state = 'cancelled'; task.percent = 0; task.highBytes = 0;
      task.estimate = null; task.samples = []; clearTimeout(reminder);
      announce('Upload cancelled.');
      break;
  }
  paintTask();
});

function renderRoute() {
  for (const b of document.querySelectorAll('[data-route]')) b.setAttribute('aria-current', b.dataset.route === route ? 'page' : 'false');
  if (route === 'upload') {
    view.innerHTML = `<h2>Upload archive</h2><label for="archive">Archive package</label><select id="archive"></select>
      <p id="package-info" class="muted"></p><p id="limits" class="muted"></p>
      <details><summary>Local playback</summary><label for="profile">Connection capture</label><select id="profile"></select></details>
      <button id="start" class="primary">Upload archive</button><p id="validation" class="error" role="alert"></p>`;
    const a = view.querySelector('#archive'), p = view.querySelector('#profile');
    catalog.archives.forEach(x => a.add(new Option(x.name, x.id))); a.value = selected;
    Object.entries(profiles).forEach(([k,v]) => p.add(new Option(v,k))); p.value = profile;
    const describe = () => {
      const archive = catalog.archives.find(x => x.id === selected);
      view.querySelector('#package-info').textContent = `${archive.description} · ${gib(archive.bytes)} GiB`;
      view.querySelector('#validation').textContent = '';
    };
    a.onchange = () => { selected = a.value; describe(); };
    p.onchange = () => { profile = p.value; };
    view.querySelector('#limits').textContent = `${gib(catalog.capacityBytes)} GiB available. Accepted: ${catalog.allowedSuffixes.join(', ')}.`;
    view.querySelector('#start').onclick = begin;
    describe();
  } else if (route === 'collections') {
    view.innerHTML = '<h2>Collections</h2><ul><li>Harbor maps · 218 items</li><li>Oral histories · 93 items</li><li>Municipal ledgers · 1,408 items</li></ul>';
  } else {
    view.innerHTML = '<h2>Working notes</h2><label for="notes">Accession notes</label><textarea id="notes"></textarea><button id="save-notes">Save notes</button><p id="note-result" role="status"></p>';
    const box = view.querySelector('textarea'); box.value = localStorage.getItem('accessionNotes') || '';
    view.querySelector('#save-notes').onclick = () => {
      localStorage.setItem('accessionNotes', box.value);
      view.querySelector('#note-result').textContent = 'Notes saved';
    };
  }
  paintTask();
}
document.querySelectorAll('[data-route]').forEach(b => b.onclick = () => { route = b.dataset.route; renderRoute(); });
renderRoute();

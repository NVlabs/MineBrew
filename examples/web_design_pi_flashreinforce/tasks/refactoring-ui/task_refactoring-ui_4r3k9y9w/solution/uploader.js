import {validate, upload} from '../lib/fixture-adapter.js';

const form = document.querySelector('#attachment-form');
const picker = document.querySelector('#attachment');
const submit = document.querySelector('#upload');
const cancel = document.querySelector('#cancel');
const scenarioPicker = document.querySelector('#scenario');
const feedback = document.querySelector('#feedback');
const list = document.querySelector('#attachments');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

const message = document.createElement('div');
message.className = 'feedback-message';
message.setAttribute('role', 'status');
message.setAttribute('aria-live', 'polite');
message.setAttribute('aria-atomic', 'true');
const indicator = document.createElement('span');
indicator.className = 'spinner';
indicator.setAttribute('aria-hidden', 'true');
indicator.hidden = true;
const transfer = document.createElement('div');
transfer.className = 'transfer';
transfer.hidden = true;
const meter = document.createElement('progress');
meter.max = 100;
meter.value = 0;
meter.setAttribute('aria-label', 'Document upload progress');
const percent = document.createElement('span');
percent.className = 'percentage';
percent.setAttribute('aria-hidden', 'true');
transfer.append(meter, percent);
feedback.replaceChildren(indicator, message, transfer);

let active = null;
let statusAnimation;
function say(text, tone = '') {
  message.textContent = text;
  feedback.dataset.tone = tone;
  statusAnimation?.cancel();
  if (!reducedMotion.matches) {
    statusAnimation = message.animate(
      [{opacity: 0, transform: 'translateY(4px)'}, {opacity: 1, transform: 'translateY(0)'}],
      {duration: 200, easing: 'ease-out'}
    );
  }
}
reducedMotion.addEventListener('change', () => {
  if (reducedMotion.matches) statusAnimation?.cancel();
});
function setPending(pending) {
  submit.disabled = pending;
  submit.setAttribute('aria-busy', String(pending));
  picker.disabled = pending;
  scenarioPicker.disabled = pending;
  cancel.hidden = !pending;
  submit.textContent = pending ? 'Working…' : 'Upload attachment';
}
function updateProgress(operation, loaded, total) {
  if (active !== operation || operation.controller.signal.aborted || total <= 0) return;
  operation.percent = Math.max(operation.percent, Math.min(100, Math.round(loaded / total * 100)));
  meter.value = operation.percent;
  percent.textContent = `${operation.percent}%`;
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (active) return;
  const file = picker.files[0];
  if (!file) { say('Choose a document first.', 'error'); return; }

  const operation = {controller: new AbortController(), percent: 0, phase: 'validation'};
  active = operation;
  const signal = operation.controller.signal;
  const scenario = scenarioPicker.value;
  transfer.hidden = true;
  indicator.hidden = true;
  setPending(true);
  say('Checking document…');
  const delayedIndicator = setTimeout(() => {
    if (active === operation && operation.phase === 'validation' && !signal.aborted) {
      indicator.hidden = false;
    }
  }, 400);

  try {
    await validate(file, {signal, scenario});
    clearTimeout(delayedIndicator);
    indicator.hidden = true;
    operation.phase = 'upload';
    updateProgress(operation, 0, file.size);
    transfer.hidden = false;
    say('Uploading document…');
    const attachment = await upload(file, {
      signal, scenario,
      onProgress: ({loaded, total}) => updateProgress(operation, loaded, total)
    });
    updateProgress(operation, file.size, file.size);
    const row = document.createElement('li');
    row.textContent = attachment.name;
    list.append(row);
    say('Attachment uploaded.', 'success');
  } catch (error) {
    transfer.hidden = true;
    say(error.name === 'AbortError' ? 'Upload cancelled.' : error.message,
      error.name === 'AbortError' ? '' : 'error');
  } finally {
    clearTimeout(delayedIndicator);
    indicator.hidden = true;
    if (active === operation) {
      const returnFocus = document.activeElement === cancel;
      active = null;
      setPending(false);
      if (returnFocus) submit.focus();
    }
  }
});
cancel.addEventListener('click', () => active?.controller.abort());

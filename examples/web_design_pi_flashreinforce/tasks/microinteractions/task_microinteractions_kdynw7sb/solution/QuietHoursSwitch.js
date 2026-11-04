import {loadPreferences, savePreferences} from './preferences.js';

export async function mountQuietHoursSwitch(root) {
  root.innerHTML = `
    <div class="preference">
      <div><h3 id="quiet-label">Quiet hours</h3><p>Pause notification delivery on your schedule.</p></div>
      <button id="quiet-switch" type="button" role="switch" aria-labelledby="quiet-label"
        aria-describedby="quiet-availability" aria-checked="false" aria-disabled="true">
        <span class="track" aria-hidden="true"><span class="thumb"><img src="/icons/off.svg" alt=""></span></span>
        <span class="value-label" aria-hidden="true">Off</span>
      </button>
    </div>
    <p id="quiet-availability">Loading account preferences…</p>
    <p class="save-state" role="status" aria-live="polite"></p>
    <fieldset id="quiet-times" disabled aria-describedby="schedule-help">
      <legend>Daily schedule</legend>
      <label>Start <input type="time" value="22:00"></label>
      <label>End <input type="time" value="07:00"></label>
    </fieldset>
    <p id="schedule-help">Turn on Quiet hours to edit these times.</p>
    <p class="error" role="alert" aria-live="assertive"></p>`;

  const ui = {
    control: root.querySelector('[role="switch"]'),
    value: root.querySelector('.value-label'),
    icon: root.querySelector('img'),
    times: root.querySelector('fieldset'),
    help: root.querySelector('#schedule-help'),
    availability: root.querySelector('#quiet-availability'),
    status: root.querySelector('.save-state'),
    error: root.querySelector('.error'),
  };
  let available = false;
  let current = false;
  let confirmed = false;
  let intent = 0;
  let revision = 0;
  let timer;
  let inFlight = false;
  let readyToSave = false;

  function render() {
    ui.control.setAttribute('aria-checked', String(current));
    ui.control.setAttribute('aria-disabled', String(!available));
    ui.control.classList.toggle('is-on', current);
    ui.value.textContent = current ? 'On' : 'Off';
    ui.icon.src = current ? '/icons/on.svg' : '/icons/off.svg';
    ui.times.disabled = !available || !current;
    ui.help.textContent = current ? 'Notifications pause between these times.' : 'Turn on Quiet hours to edit these times.';
  }

  function showPending(pending) {
    ui.control.setAttribute('aria-busy', String(pending));
    ui.status.textContent = pending ? 'Updating…' : '';
  }

  // Serialize accepted writes while preserving all immediate local interactions.
  // The debounce can expire during a request; drain that final intent when it completes.
  async function drain() {
    if (inFlight || !readyToSave) return;
    inFlight = true;
    readyToSave = false;
    const submitted = current;
    const submittedIntent = intent;
    const submittedRevision = revision;
    try {
      const account = await savePreferences(submitted, submittedRevision);
      confirmed = account.quietHours;
      if (submittedIntent === intent) showPending(false);
    } catch {
      if (submittedIntent === intent) {
        current = confirmed;
        ui.control.dataset.phase = 'error';
        render();
        showPending(false);
        ui.error.textContent = 'Could not save Quiet hours. Your previous setting was restored. Try the switch again.';
      }
    } finally {
      inFlight = false;
      if (readyToSave) drain();
    }
  }

  function activate() {
    if (!available) return;
    current = !current;
    intent += 1;
    revision += 1;
    delete ui.control.dataset.phase;
    ui.error.textContent = '';
    render();
    showPending(true);
    clearTimeout(timer);
    readyToSave = false;
    timer = setTimeout(() => {
      readyToSave = true;
      drain();
    }, 500);
  }

  ui.control.addEventListener('click', activate);
  ui.control.addEventListener('keydown', event => {
    if (event.key === 'Enter') event.preventDefault();
    if (event.key === ' ') {
      event.preventDefault();
      if (!event.repeat) activate();
    }
  });

  try {
    const account = await loadPreferences();
    current = confirmed = account.quietHours;
    revision = account.revision;
    available = true;
    ui.availability.textContent = '';
    render();
  } catch {
    ui.availability.textContent = 'Account preferences are unavailable. Reload this page to try again.';
    ui.error.textContent = 'Could not load Quiet hours.';
  }
}

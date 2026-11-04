const form = document.querySelector('#application');
const fields = ['name', 'email', 'pronouns', 'referral', 'availability'];
const model = Object.fromEntries(fields.map(key => [key, '']));
let step = 1;
function showStep(value, record = true) {
  step = value;
  document.querySelector('#contact-step').hidden = step !== 1;
  document.querySelector('#availability-step').hidden = step !== 2;
  document.querySelectorAll('#step-indicator li').forEach((li, i) => {
    if (i + 1 === step) li.setAttribute('aria-current', 'step');
    else li.removeAttribute('aria-current');
  });
  if (record) history.pushState({step}, '', step === 1 ? '/' : '/?step=2');
  refreshGuard();
}
function refreshGuard() {
  const blocked = !model.pronouns.trim();
  document.querySelector('#submit').disabled = blocked;
  document.querySelector('#submission-guard').textContent = blocked ? 'Complete your contact details before sending.' : '';
}
fields.forEach(key => {
  document.getElementById(key).addEventListener('input', event => {
    model[key] = event.target.value;
    refreshGuard();
  });
});
document.querySelector('#email').addEventListener('input', () => {
  const invalid = !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(model.email);
  document.querySelector('#email-error').textContent = invalid ? 'Enter an email address with @ and a domain, for example alex@example.org.' : '';
  document.querySelector('#email').setAttribute('aria-invalid', String(invalid));
});
document.querySelector('#next').addEventListener('click', () => showStep(2));
document.querySelector('#back').addEventListener('click', () => showStep(1));
window.addEventListener('popstate', event => showStep(event.state?.step || 1, false));
history.replaceState({step: 1}, '', '/');
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!model.pronouns.trim()) return;
  const feedback = document.querySelector('#submission-feedback');
  feedback.textContent = 'Sending application…';
  document.querySelector('#submit').disabled = true;
  try {
    const response = await fetch('/api/applications', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(model)});
    const result = await response.json();
    feedback.textContent = response.ok ? '' : 'Invalid submission';
    if (response.ok) document.querySelector('#receipt').textContent = `Application received. Your reference is ${result.reference}. We'll email your induction details.`;
    fields.forEach(key => { model[key] = ''; document.getElementById(key).value = ''; });
    document.querySelector('#email-error').textContent = '';
    showStep(1);
  } catch (error) {
    feedback.textContent = 'Could not connect. Try sending again.';
  } finally { refreshGuard(); }
});
refreshGuard();

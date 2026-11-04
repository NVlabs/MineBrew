const menu = document.querySelector('#account-menu');
if (location.pathname === '/fixtures/menu-open' && menu) menu.open = true;
const form = document.querySelector('#purchase-form');
if (form) {
  form.addEventListener('change', () => {
    const monthly = form.elements.plan.value === 'monthly';
    document.querySelectorAll('.plan-option').forEach(label => label.classList.toggle('selected', label.querySelector('input').checked));
    document.querySelector('.charge').innerHTML = `${monthly ? '$15' : '$144'}<span class="currency"> USD</span>`;
    document.querySelector('.supporting').textContent = `Studio ${monthly ? 'monthly' : 'annual'} · one member`;
    document.querySelector('#renewal-note').textContent = monthly ? "Renews at $15 on December 3, 2026. We'll email you before renewal." : "Renews at $144 on November 3, 2027. We'll email you before renewal.";
    document.querySelector('#subscribe-button').textContent = `Subscribe · ${monthly ? '$15' : '$144'} today`;
  });
}
const fixture = document.querySelector('#fixture-content');
if (fixture) {
  const pages = {
    '/terms': ['Subscription terms', 'Studio renews on the selected cycle at the displayed price. Cancel in Billing settings before renewal to avoid the next charge. Your paid access continues until the end of the period.'],
    '/account/billing': ['Billing settings', 'Your fixture account has no pending charges. Use the cancellation preview below to view the confirmation.'],
    '/fixtures/cancel': ['Cancel your subscription?', 'Turning off renewal keeps access through the current paid period. This is a preview: no account will be changed.'],
    '/fixtures/receipt': ['Subscription preview complete', 'No charge was made. The selected plan and payment details are fictional.']
  };
  const [title, text] = pages[location.pathname] || pages['/terms'];
  document.querySelector('h1').textContent = title;
  document.querySelector('#fixture-copy').textContent = text;
  document.title = `${title} | Fieldnote`;
}

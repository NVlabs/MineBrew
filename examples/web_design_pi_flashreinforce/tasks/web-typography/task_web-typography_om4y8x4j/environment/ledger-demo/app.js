let recording;
let frameIndex = 0;
let timer = null;
const money = (cents, currency = 'USD') => new Intl.NumberFormat('en-US', {
  style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 2
}).format(cents / 100).replace('-', '−');

function render() {
  const frame = recording.frames[frameIndex];
  document.querySelector('#total').textContent = money(frame.total);
  document.querySelector('#balances').replaceChildren(...recording.accounts.map((account, i) => {
    const tr = document.createElement('tr');
    const label = document.createElement('th');
    label.scope = 'row'; label.textContent = account.name;
    const balance = document.createElement('td');
    balance.className = 'amount'; balance.textContent = money(frame.balances[i], account.currency);
    const change = document.createElement('td');
    change.className = 'delta'; change.textContent = money(frame.changes[i], account.currency);
    tr.append(label, balance, change);
    return tr;
  }));
  document.querySelector('#history').replaceChildren(...frame.history.map((cents, i) => {
    const row = document.createElement('div'); row.className = 'history-item';
    const label = document.createElement('span'); label.textContent = ['08:45', '09:00', '09:15', '09:30'][i];
    const bar = document.createElement('span'); bar.className = 'history-bar';
    const fill = document.createElement('i'); fill.style.width = `${Math.max(5, Math.min(100, cents / 2000000 * 100))}%`; bar.append(fill);
    const value = document.createElement('span'); value.className = 'history-value'; value.textContent = money(cents);
    row.append(label, bar, value); return row;
  }));
  document.querySelector('#status').textContent = `Snapshot ${frameIndex + 1} of ${recording.frames.length}`;
}
function next() { frameIndex = (frameIndex + 1) % recording.frames.length; render(); }
document.querySelector('#next').addEventListener('click', next);
document.querySelector('#reset').addEventListener('click', () => { frameIndex = 0; render(); });
document.querySelector('#play').addEventListener('click', () => {
  if (timer) { clearInterval(timer); timer = null; } else { timer = setInterval(next, 1800); }
  document.querySelector('#play').textContent = timer ? 'Pause' : 'Replay';
});
fetch('replay.json').then(response => response.json()).then(data => { recording = data; render(); });

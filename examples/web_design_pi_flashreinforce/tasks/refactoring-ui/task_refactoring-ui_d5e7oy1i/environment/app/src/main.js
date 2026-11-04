import { loadReturns } from './data.js';
import { ReturnsPanel } from './ReturnsPanel.js';

const app = document.querySelector('#app');
try {
  const rows = await loadReturns();
  const periods = [...new Set(rows.map(row => row.period))].sort().reverse();
  app.innerHTML = `<header class="page-header"><div><p class="eyebrow">Parcelhouse / Operations</p>
    <h1>Weekly returns review</h1></div>
    <label>Week beginning <select id="period" aria-label="Week beginning">${periods.map(p => `<option value="${p}">${p}</option>`).join('')}</select></label></header>
    <div id="report"></div>`;
  const select = app.querySelector('select');
  const update = () => ReturnsPanel(app.querySelector('#report'), rows, select.value);
  select.addEventListener('change', update);
  update();
} catch (error) { app.textContent = error.message; }

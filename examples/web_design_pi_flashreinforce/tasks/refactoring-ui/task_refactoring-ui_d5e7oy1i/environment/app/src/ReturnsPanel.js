import { forPeriod } from './data.js';
import { chart } from './chart.js';

const palette = ['#ef4444', '#f97316', '#eab308', '#22c55e', '#06b6d4', '#3b82f6', '#8b5cf6', '#ec4899', '#a16207'];
const money = cents => cents >= 100000 ? `$${(cents / 100000).toFixed(1)}k` : `$${cents / 100}`;
export function ReturnsPanel(host, rows, period) {
  const details = forPeriod(rows, period);
  const count = details.reduce((n, row) => n + row.count, 0);
  const refund = details.reduce((n, row) => n + row.refund_cents, 0);
  host.innerHTML = `<section class="returns-panel"><h2>Return reasons</h2><p>Completed returns · ${period}</p>
    <div class="chart-layout"><div class="chart-host"></div><ul class="legend">${details.map((r, i) => `<li><i style="background:${palette[i]}"></i>${r.reason}</li>`).join('')}</ul></div>
    <h3>Detail</h3><table><thead><tr><th>Return reason</th><th>Returns</th><th>Refund total (USD)</th></tr></thead>
    <tbody>${details.map(r => `<tr><td>${r.reason}</td><td>${r.count}</td><td>${money(r.refund_cents)}</td></tr>`).join('')}</tbody>
    <tfoot><tr><th>Total</th><td>${count}</td><td>${money(refund)}</td></tr></tfoot></table></section>`;
  const graphic = chart({type: 'pie', items: details.map(r => ({label: r.reason, value: r.count})), colors: palette});
  graphic.classList.add('pie');
  host.querySelector('.chart-host').append(graphic);
}

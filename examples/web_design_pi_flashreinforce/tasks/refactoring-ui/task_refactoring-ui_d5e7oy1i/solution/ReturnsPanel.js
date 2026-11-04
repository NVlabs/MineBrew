import { forPeriod } from './data.js';
import { chart, svgNode } from './chart.js';

const countFormat = new Intl.NumberFormat('en-US');
const dollarFormat = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const dollars = cents => dollarFormat.format(cents / 100);
const escape = text => String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');

function summarize(details) {
  const ranked = [...details].sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason));
  const items = ranked.slice(0, 5).map(row => ({label: row.reason, value: row.count}));
  const remainder = ranked.slice(5);
  if (remainder.length) items.push({label: 'Other', value: remainder.reduce((total, row) => total + row.count, 0)});
  return { ranked, items, remainder };
}

function drawComparison(host, items, period) {
  const height = 48 + items.length * 56;
  const graphic = chart({
    type: 'bar', items, colors: ['#2563eb'], horizontal: true,
    width: 1040, height, labelSpace: 440, inset: 48,
    thickness: 32, gap: 24, directLabels: true,
    domain: [0, Math.max(1, ...items.map(item => item.value))]
  });
  graphic.setAttribute('role', 'img');
  graphic.setAttribute('aria-labelledby', 'returns-chart-title returns-chart-description');
  graphic.prepend(svgNode('desc', {id: 'returns-chart-description'},
    `Completed returns for the week of ${period}. ${items.map(item => `${item.label}: ${item.value}`).join('; ')}. The full table below includes every reason and exact refunds in USD.`));
  graphic.prepend(svgNode('title', {id: 'returns-chart-title'}, 'Return counts by reason'));
  graphic.append(svgNode('line', {x1: 440, x2: 440, y1: 40, y2: height - 36, stroke: '#cbd5e1'}));
  graphic.append(svgNode('text', {x: 464, y: height - 12, class: 'axis-note'}, 'completed returns'));
  host.append(graphic);
}

export function ReturnsPanel(host, rows, period) {
  const details = forPeriod(rows, period);
  const { ranked, items, remainder } = summarize(details);
  const total = details.reduce((result, row) => ({
    count: result.count + row.count, cents: result.cents + row.refund_cents
  }), {count: 0, cents: 0});

  host.innerHTML = `<section class="returns-panel" aria-labelledby="returns-title">
    <header class="panel-heading"><h2 id="returns-title">Return reasons</h2>
      <p>Week of ${escape(period)} · ${countFormat.format(total.count)} completed returns · ${dollars(total.cents)} refunded</p></header>
    <figure aria-labelledby="comparison-caption">
      <figcaption id="comparison-caption">Compare by return volume</figcaption>
      <div class="chart-host"></div>
      ${remainder.length ? `<p class="chart-note">Other combines ${remainder.length} lower-volume reasons. Each is listed separately in the detail below.</p>` : ''}
    </figure>
    <div class="detail-heading"><h3>Reason detail</h3><p>All reasons · refund totals in USD</p></div>
    <div class="table-wrap"><table>
      <caption class="sr-only">Returns and exact USD refund totals by reason, week of ${escape(period)}</caption>
      <thead><tr><th scope="col">Return reason</th><th scope="col" class="numeric">Returns</th><th scope="col" class="numeric">Refund total (USD)</th></tr></thead>
      <tbody>${ranked.map(row => `<tr><th scope="row">${escape(row.reason)}</th><td class="numeric">${countFormat.format(row.count)}</td><td class="numeric">${dollars(row.refund_cents)}</td></tr>`).join('')}</tbody>
      <tfoot><tr><th scope="row">Total</th><td class="numeric">${countFormat.format(total.count)}</td><td class="numeric">${dollars(total.cents)}</td></tr></tfoot>
    </table></div>
  </section>`;
  drawComparison(host.querySelector('.chart-host'), items, period);
}

export function parseCSV(text) {
  const rows = [];
  let row = [], field = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '"') {
      if (quoted && text[i + 1] === '"') { field += '"'; i++; }
      else quoted = !quoted;
    } else if (!quoted && (ch === ',' || ch === '\n')) {
      row.push(field.replace(/\r$/, '')); field = '';
      if (ch === '\n') { if (row.some(Boolean)) rows.push(row); row = []; }
    } else field += ch;
  }
  if (field || row.length) { row.push(field.replace(/\r$/, '')); rows.push(row); }
  const [header, ...body] = rows;
  return body.map(cells => Object.fromEntries(header.map((key, i) => [key,
    key === 'count' || key === 'refund_cents' ? Number(cells[i]) : cells[i]])));
}
export async function loadReturns() {
  const response = await fetch('data/returns.csv');
  if (!response.ok) throw new Error('Could not load returns export');
  return parseCSV(await response.text());
}
export function forPeriod(rows, period) { return rows.filter(row => row.period === period); }

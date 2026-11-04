const query = new URLSearchParams(location.search).get('q') || '';
document.querySelector('#history-search').value = query;
async function loadHistory() {
  const jobs = await (await fetch('/api/imports?q=' + encodeURIComponent(query))).json();
  const rows = document.querySelector('#history-rows');
  rows.replaceChildren();
  jobs.forEach(job => {
    const tr = document.createElement('tr');
    const first = document.createElement('td');
    const link = document.createElement('a');
    link.href = '/imports/detail?id=' + encodeURIComponent(job.id);
    link.textContent = job.id;
    first.append(link); tr.append(first);
    [job.filename, job.status, job.error || job.result || 'Pending'].forEach(value => {
      const td = document.createElement('td'); td.textContent = value; tr.append(td);
    });
    rows.append(tr);
  });
  if (!jobs.length) rows.innerHTML = '<tr><td colspan="4">No imports found. Try a different search.</td></tr>';
  if (jobs.some(job => ['queued', 'running'].includes(job.status))) setTimeout(loadHistory, 1000);
}
loadHistory();

const jobId = new URLSearchParams(location.search).get('id');
const cancel = document.querySelector('#cancel-job');
async function refreshJob() {
  const response = await fetch('/api/imports/' + encodeURIComponent(jobId));
  const job = await response.json();
  document.querySelector('#job-name').textContent = job.id + ' · ' + job.filename;
  document.querySelector('#status-text').textContent =
    ['queued', 'running'].includes(job.status) ? 'Import in progress' :
    job.status + ': ' + (job.error || job.result);
  cancel.hidden = job.status !== 'queued';
  if (['queued', 'running'].includes(job.status)) setTimeout(refreshJob, 750);
}
cancel.addEventListener('click', async () => {
  const response = await fetch('/api/imports/' + encodeURIComponent(jobId) + '/cancel', {method:'POST'});
  const result = await response.json();
  document.querySelector('#cancel-result').textContent = result.error || result.result;
  refreshJob();
});
refreshJob();

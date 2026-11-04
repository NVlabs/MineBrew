const feedback = document.getElementById('feedback');
document.getElementById('assign').addEventListener('click', () => {
  feedback.textContent = 'Assigned to you for this preview session.';
});
document.getElementById('snooze').addEventListener('click', () => {
  feedback.textContent = 'Snoozed for 1 hour in this preview session.';
});
document.getElementById('note-form').addEventListener('submit', event => {
  event.preventDefault();
  const note = document.getElementById('note');
  feedback.textContent = note.value.trim() ? `Note saved: ${note.value.trim()}` : 'Enter a note before saving.';
});

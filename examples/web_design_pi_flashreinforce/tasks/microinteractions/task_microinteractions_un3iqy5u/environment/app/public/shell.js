// The installed web shell forwards a timestamp each time the app returns.
export function onForeground(callback) {
  const receive = event => callback(event.detail.returnedAt);
  window.addEventListener('field:foreground', receive);
  return () => window.removeEventListener('field:foreground', receive);
}
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') {
    window.dispatchEvent(new CustomEvent('field:foreground', {detail: {returnedAt: Date.now()}}));
  }
});

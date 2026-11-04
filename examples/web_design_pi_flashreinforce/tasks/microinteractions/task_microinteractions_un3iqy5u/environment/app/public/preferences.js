const key = 'field-bulletin.device';
export function readPreferences() {
  try { return {successfulPulls: 0, lastRefreshAt: 0, ...JSON.parse(localStorage.getItem(key) || '{}')}; }
  catch { return {successfulPulls: 0, lastRefreshAt: 0}; }
}
export function writePreferences(patch) {
  const next = {...readPreferences(), ...patch};
  localStorage.setItem(key, JSON.stringify(next));
  return next;
}

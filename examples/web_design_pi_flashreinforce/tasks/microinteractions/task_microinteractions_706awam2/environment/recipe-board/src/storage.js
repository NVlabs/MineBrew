const KEY = 'pantry-board.profiles.v1';
export async function openProfile() {
  const seeds = await fetch('/data/profiles.json').then(r => r.json());
  const id = new URLSearchParams(location.search).get('profile') || 'new-household';
  const all = JSON.parse(localStorage.getItem(KEY) || '{}');
  const profile = all[id] || structuredClone(seeds[id] || seeds['new-household']);
  function save() { all[id] = profile; localStorage.setItem(KEY, JSON.stringify(all)); }
  profile.appVisits += 1;
  save();
  return {id, profile, save};
}

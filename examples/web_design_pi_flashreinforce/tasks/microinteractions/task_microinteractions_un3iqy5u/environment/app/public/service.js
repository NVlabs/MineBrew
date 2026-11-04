export async function loadBulletins() {
  const response = await fetch('/api/bulletins', {cache: 'no-store'});
  if (!response.ok) throw new Error('Depot link unavailable');
  return (await response.json()).bulletins;
}

export const presets = [
  { id: 'open-sans', family: 'Open Sans', stack: '"Open Sans", Arial, sans-serif', weight: 700 },
  { id: 'playfair-display', family: 'Playfair Display', stack: '"Playfair Display", Georgia, serif', weight: 700 },
  { id: 'great-vibes', family: 'Great Vibes', stack: '"Great Vibes", cursive', weight: 400 }
];

export function findPreset(value) {
  const normalize = v => String(v ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
  return presets.find(p => normalize(p.id) === normalize(value) || normalize(p.family) === normalize(value));
}

export function applyPreset(preset, root = document.documentElement) {
  root.style.setProperty('--heading-font', preset.stack);
  root.style.setProperty('--heading-weight', preset.weight);
  root.dataset.preset = preset.id;
}

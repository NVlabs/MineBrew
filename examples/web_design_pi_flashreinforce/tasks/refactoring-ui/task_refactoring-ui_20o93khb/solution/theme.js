(() => {
  const key = 'signal-desk-theme';
  const system = matchMedia('(prefers-color-scheme: dark)');
  let explicit = null;
  try {
    const stored = localStorage.getItem(key);
    if (stored === 'light' || stored === 'dark') explicit = stored;
  } catch { /* The control still works if browser storage is unavailable. */ }

  function apply(mode) {
    document.documentElement.dataset.theme = mode;
    for (const name of ['light', 'dark']) {
      document.getElementById(`${name}-theme`)?.setAttribute('aria-pressed', String(name === mode));
    }
  }
  const current = () => explicit || (system.matches ? 'dark' : 'light');
  // Run in the head, before the preview is painted.
  apply(current());
  document.addEventListener('DOMContentLoaded', () => {
    for (const name of ['light', 'dark']) {
      document.getElementById(`${name}-theme`).addEventListener('click', () => {
        explicit = name;
        apply(name);
        try { localStorage.setItem(key, name); } catch { /* Session choice remains usable. */ }
      });
    }
    apply(current());
  });
  system.addEventListener('change', () => {
    if (!explicit) apply(current());
  });
})();

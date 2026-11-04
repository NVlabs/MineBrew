document.documentElement.dataset.theme = 'light';
document.addEventListener('DOMContentLoaded', () => {
  const light = document.getElementById('light-theme');
  const dark = document.getElementById('dark-theme');
  function choose(theme) {
    document.documentElement.dataset.theme = theme;
    light.setAttribute('aria-pressed', String(theme === 'light'));
    dark.setAttribute('aria-pressed', String(theme === 'dark'));
  }
  light.addEventListener('click', () => choose('light'));
  dark.addEventListener('click', () => choose('dark'));
  choose(document.documentElement.dataset.theme);
});

import { presets, findPreset, applyPreset } from './presets.js';
const [content, theme] = await Promise.all(['content.json', 'theme.json'].map(url => fetch(url).then(r => r.json())));
const selected = findPreset(new URLSearchParams(location.search).get('preset')) || findPreset(theme.headingPreset) || presets[0];
applyPreset(selected);
const picker = document.querySelector('#preset-picker');
for (const preset of presets) picker.add(new Option(preset.family, preset.id));
picker.value = selected.id;
picker.addEventListener('change', () => applyPreset(findPreset(picker.value)));
function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  if (className) el.className = className;
  return el;
}
const main = document.querySelector('#journal');
const issue = node('section', '', 'issue');
issue.append(node('div', content.issue, 'eyebrow'), node('h1', content.title), node('p', content.intro, 'prose'));
main.append(issue);
for (const story of content.articles) {
  const article = node('article'); article.id = story.id;
  article.append(node('div', story.kind, 'eyebrow'), node('h2', story.title), node('p', story.byline, 'byline'), node('p', story.caption, 'caption'));
  const prose = node('div', '', 'prose');
  for (const section of story.sections) {
    prose.append(node('h3', section.title));
    for (const paragraph of section.paragraphs) prose.append(node('p', paragraph));
  }
  article.append(prose); main.append(article);
}
document.documentElement.dataset.ready = 'true';

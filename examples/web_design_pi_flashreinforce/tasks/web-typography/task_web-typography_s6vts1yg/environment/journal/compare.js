import { presets, applyPreset } from './presets.js';
const content = await fetch('content.json').then(r => r.json());
for (const preset of presets) {
  const panel = document.createElement('section'); panel.className = 'specimen'; applyPreset(preset, panel);
  const name = document.createElement('p'); name.className = 'candidate-name'; name.textContent = preset.family; panel.append(name);
  for (const [size, text] of [['large',content.title],['medium',content.articles[1].title],['small',content.articles[0].sections[1].title]]) {
    const sample = document.createElement('p'); sample.className = 'sample ' + size; sample.textContent = text; panel.append(sample);
  }
  const body = document.createElement('p'); body.textContent = content.articles[0].sections[0].paragraphs[0]; panel.append(body);
  const link = document.createElement('a'); link.href = 'index.html?preset=' + preset.id; link.textContent = 'Open full journal'; panel.append(link);
  const phone = document.createElement('iframe'); phone.className = 'phone'; phone.title = preset.family + ' phone preview'; phone.src = link.href; panel.append(phone);
  document.querySelector('#specimens').append(panel);
}

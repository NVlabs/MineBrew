window.portalReady = (async () => {
  const config = await (await fetch('theme/fonts.json')).json();
  const lessons = await (await fetch('content/lessons.json')).json();
  const selected = new URLSearchParams(location.search).get('candidate') || '';
  document.querySelector('#candidate').value = selected;
  document.querySelector('#candidate').onchange = e => { location.search = e.target.value ? '?candidate=' + e.target.value : ''; };
  const body = selected ? await (await fetch('candidates/' + selected + '/package.json')).json() : config.body;
  const roles = {regular: [400, 'normal'], bold: [700, 'normal'], italic: [400, 'italic'], boldItalic: [700, 'italic']};
  if (body.package || body.id) {
    const style = document.createElement('style');
    style.textContent = Object.entries(roles).map(([role, [weight, posture]]) =>
      `@font-face { font-family: "Portal Body"; src: url("${body.faces[role]}") format("woff2"); font-weight: ${weight}; font-style: ${posture}; font-display: swap; }`).join('\n');
    document.head.append(style);
    document.documentElement.style.setProperty('--reading-family', '"Portal Body", ' + config.fallback.join(', '));
  }
  document.querySelector('#status').textContent = body.family || 'Theme not connected';
  const main = document.querySelector('#lessons');
  lessons.forEach(lesson => {
    const article = document.createElement('article'); article.id = lesson.id; article.lang = lesson.lang;
    article.innerHTML = `<h1>${lesson.title}</h1><div class="course">${lesson.code}</div>` + lesson.paragraphs.map(t => `<p>${t}</p>`).join('');
    main.append(article);
  });
  await document.fonts.ready;
})();

// Approved product facts, measured independently of font weight/style rendering.
exports.snapshot = async page => page.evaluate(() => {
  const norm = s => s.replace(/\s+/g, ' ').trim();
  const properties = ['fontSize','lineHeight','color','backgroundColor','paddingTop','paddingRight','paddingBottom','paddingLeft','marginTop','marginBottom','borderRadius','transform','display'];
  const items = [...document.querySelectorAll('h1,h2,p,li,nav a')].map(e => {
    const c = getComputedStyle(e);
    return {text:norm(e.textContent), style:Object.fromEntries(properties.map(k=>[k,c[k]])),
      fallbacks:c.fontFamily.split(',').slice(1).map(x=>norm(x).replace(/["']/g,'').toLowerCase())};
  });
  const probe = document.createElement('span'); document.body.append(probe);
  const tokens = {};
  for (const k of ['reading','navigation','label','heading','emphasis']) {
    probe.style.fontWeight = `var(--weight-${k})`;
    tokens[k] = getComputedStyle(probe).fontWeight;
  }
  probe.remove();
  const shell = document.querySelector('.shell');
  return {text:(()=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT),a=[];while(w.nextNode())a.push(w.currentNode);return a})().filter(n=>!['SCRIPT','STYLE'].includes(n.parentElement.tagName)).map(n=>n.textContent).join('').replace(/\s+/g,''), items, tokens,
    links:[...document.querySelectorAll('a')].map(e=>[norm(e.textContent),new URL(e.href).pathname]),
    layout:shell ? [getComputedStyle(shell).display,getComputedStyle(shell).gridTemplateColumns,getComputedStyle(shell).gap] : null};
});

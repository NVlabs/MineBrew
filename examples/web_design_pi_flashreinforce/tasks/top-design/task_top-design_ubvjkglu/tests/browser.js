// Browser observations; all numeric geometry tolerances are measurement noise,
// not new design targets. The approved style values come from the user's CSS.
() => {
  const nodes = [...document.querySelectorAll('body *')].filter(e =>
    !e.closest('script,style,noscript') && [...e.childNodes].some(n=>n.nodeType===3 && n.textContent.trim()));
  const raw = e => [...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('');
  const compact = s => s.replace(/\s/g,'');
  const textNodes=[]; const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  while(walker.nextNode()) if(!walker.currentNode.parentElement.closest('script,style,noscript')) textNodes.push(walker.currentNode.textContent);
  const groups={Syne:'', DMSans:''};
  for(const e of nodes) {
    const k=e.closest('h1,h2,.wordmark')?'Syne':'DMSans';
    const c=getComputedStyle(e); let t=raw(e);
    if(c.textTransform==='uppercase')t=t.toUpperCase();
    groups[k]+=t;
  }
  const boxes = s => [...document.querySelectorAll(s)].map(e=>{
    const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height];
  });
  const faceList=[...document.fonts].map(f=>({family:f.family.replace(/["']/g,''),weight:f.weight,display:f.display,status:f.status}));
  const primary=s=>getComputedStyle(document.querySelector(s)).fontFamily.split(',')[0].trim().replace(/["']/g,'');
  const visible = nodes.every(e=>{
    const r=e.getBoundingClientRect(), c=getComputedStyle(e);
    if(r.width<=0 || r.height<=0 || c.visibility!=='visible' || c.display==='none' || parseFloat(c.opacity)===0 || c.color==='rgba(0, 0, 0, 0)' || c.webkitTextFillColor==='rgba(0, 0, 0, 0)') return false;
    for(let p=e;p;p=p.parentElement)if(getComputedStyle(p).opacity==='0' || getComputedStyle(p).contentVisibility==='hidden')return false;
    return true;
  });
  return {
    copy:compact(textNodes.join('')),groups,visible,faces:faceList,
    primary:{Syne:primary('h1'),DMSans:primary('.description')},
    grid:boxes('.book'),
    boxes:{title:boxes('h1,.hero-bottom'),cards:boxes('.book,.book h2,.book-meta,.author,.description'),navigation:boxes('.masthead,.wordmark,nav,nav a')},
    links:[...document.querySelectorAll('a')].map(e=>[compact(e.textContent),e.getAttribute('href'),e.getAttribute('aria-label')]),
    images:[...document.images].map(e=>({alt:e.alt,ok:e.complete && e.naturalWidth>0,box:[e.getBoundingClientRect().width,e.getBoundingClientRect().height]})),
    preloads:[...document.querySelectorAll('link[rel~=preload]')].map(e=>({href:e.href,as:e.as,type:e.type,cors:e.hasAttribute('crossorigin') && e.crossOrigin!=='use-credentials'})),
    semantics:{main:!!document.querySelector('main'),nav:!!document.querySelector('nav[aria-label]'),headings:document.querySelectorAll('h1,h2').length},
  };
}

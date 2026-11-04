const fs = require('node:fs');
const read = name => fs.readFileSync('public/'+name,'utf8');
const write = (name,text) => fs.writeFileSync('public/'+name,text);
// The shift export and call notes identify the same four recurring destinations.
// Retain the other routes in a separate native disclosure.
let html=read('index.html');
const oldStart=html.indexOf('<div class="compact-switch"');
const oldEnd=html.indexOf('</header>',oldStart);
if(oldStart<0)throw Error('Expected original shared header');
html=html.slice(0,oldStart)+`<details class="more-screens"><summary><span aria-hidden="true">☰</span> More</summary><nav class="utility-links" aria-label="Other screens"></nav></details>`+html.slice(oldEnd);
html=html.replace('<div id="notice"','<nav class="daily-links" aria-label="Daily screens"></nav><div id="notice"');
write('index.html',html);
let js=read('app.js');
const start=js.indexOf('function renderNavigation(){');
const end=js.indexOf('const workCard',start);
js=js.slice(0,start)+`function renderNavigation(){
  const link = r => \`<a href="/\${r.path}" \${routeName()===r.path?'aria-current="page" class="current"':''}><span aria-hidden="true">\${r.icon}</span><span>\${r.label}</span></a>\`;
  document.querySelector('.desktop-nav').innerHTML = routes.map(link).join('');
  document.querySelector('.daily-links').innerHTML = routes.filter(r=>['today','jobs','map','messages'].includes(r.path)).map(link).join('');
  document.querySelector('.utility-links').innerHTML = routes.filter(r=>!['today','jobs','map','messages'].includes(r.path)).map(link).join('');
  document.querySelector('.more-screens summary').classList.toggle('current',['training','settings','about'].includes(routeName()));
}
function closeOtherScreens(restoreFocus=false){
  const details=document.querySelector('.more-screens');
  if(details.open){details.open=false;if(restoreFocus)details.querySelector('summary').focus()}
}
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeOtherScreens(true)});
document.addEventListener('click',event=>{if(!event.target.closest('.more-screens'))closeOtherScreens()});
`+js.slice(end);
js=js.replace("document.querySelector('.compact-switch').classList.remove('open');",'closeOtherScreens();');
js=js.replace("window.addEventListener('popstate',()=>render());","window.addEventListener('popstate',()=>{closeOtherScreens();render()});");
write('app.js',js);
let css=read('styles.css');
// Remove the retired mobile menu rules and replace that breakpoint together.
css=css.slice(0,css.indexOf('@media(max-width:700px)'));
css+=`
.more-screens,.daily-links{display:none}
a:focus-visible,button:focus-visible,summary:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid #a9461b;outline-offset:3px}
.desktop-nav a{display:flex;align-items:center;gap:10px}
@media(max-width:700px){
  body{font-size:16px}
  .topbar{height:auto;min-height:72px;padding:10px 16px;gap:12px}
  .brand{font-size:14px;gap:8px}.brand small{font-size:11px}.crew{display:none}
  .shell{display:block}.desktop-nav,.compact-switch{display:none}
  main{min-width:0;padding:22px 16px calc(100px + env(safe-area-inset-bottom))}
  .grid{grid-template-columns:1fr;gap:0}.card{padding:16px}h1{font-size:26px}.work-card h3{font-size:18px}
  .more-screens{display:block;position:relative}
  .more-screens summary{display:flex;align-items:center;justify-content:center;gap:7px;min-height:48px;min-width:86px;padding:8px 10px;border:1px solid #afc3b9;border-radius:7px;list-style:none;cursor:pointer}
  .more-screens summary::-webkit-details-marker{display:none}
  .utility-links{position:absolute;right:0;top:calc(100% + 8px);z-index:40;width:228px;max-width:calc(100vw - 32px);padding:8px;background:#fff;border:1px solid #b7cac0;border-radius:9px;box-shadow:0 8px 30px #173a2d26}
  .utility-links a{display:flex;align-items:center;gap:12px;min-height:48px;min-width:48px;padding:10px 12px;border-radius:6px;text-decoration:none}
  .daily-links{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));position:fixed;bottom:0;left:0;right:0;z-index:30;background:#fff;border-top:1px solid #afc3b9;padding-bottom:env(safe-area-inset-bottom)}
  .daily-links a{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:2px;min-height:60px;min-width:0;padding:6px 1px;text-decoration:none;font-size:12px;line-height:1.4;color:#245244}
  .daily-links a>span:first-child{font-size:20px;line-height:1.1}
  .daily-links a.current,.utility-links a.current,.more-screens summary.current{background:#dcebe2;color:#153e2e;font-weight:750;text-decoration:underline;text-underline-offset:4px}
  .daily-links a.current{box-shadow:inset 0 3px #205c4c}
  #notice{bottom:calc(80px + env(safe-area-inset-bottom));max-width:calc(100vw - 32px);text-align:center}
}
`;
write('styles.css',css);

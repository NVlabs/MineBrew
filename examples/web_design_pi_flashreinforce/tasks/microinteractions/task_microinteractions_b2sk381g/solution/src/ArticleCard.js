import {loadCover} from './cover-image.js';
export function ArticleCard(article,cached=false) {
 const card=document.createElement('article');card.className='article-card';card.dataset.article=article.id;
 
 function slot(tag,kind) {
  const el=document.createElement(tag);el.className='slot '+kind;
  if(!cached){const shell=document.createElement('span');shell.className='veil';shell.setAttribute('aria-hidden','true');const shape=document.createElement('span');shape.className='placeholder '+kind+'-shape';shell.append(shape);el.append(shell);}
  return el;
 }
 function fill(el,node) {
  const veil=el.querySelector('.veil');const body=document.createElement('span');body.className='resolved';body.append(node);el.append(body);
  if(veil){if(matchMedia('(prefers-reduced-motion: reduce)').matches){veil.remove();return;} const out=veil.animate([{opacity:1},{opacity:0}],{duration:200,easing:'ease-in-out',fill:'forwards'});body.animate([{opacity:0},{opacity:1}],{duration:200,easing:'ease-in-out'});out.finished.then(()=>veil.remove());}
 }
 const cover=slot('div','cover-slot'),heading=slot('h2','heading-slot'),lines=document.createElement('div');lines.className='article-lines';
 const paras=[slot('p','line-slot'),slot('p','line-slot')];lines.append(...paras);
 const byline=document.createElement('div');byline.className='byline';const avatar=slot('span','avatar-slot');const author=document.createElement('span');byline.append(avatar,author);card.append(cover,heading,lines,byline);
 card.populate=a=>{
  fill(heading,document.createTextNode(a.title));paras.forEach((p,i)=>fill(p,document.createTextNode(a.lines[i])));
  author.textContent=a.author;const img=new Image();img.src=a.avatar;img.className='avatar';img.alt='';fill(avatar,img);
  if(cached){const image=new Image();image.alt='';image.className='article-cover';image.src=a.cover;fill(cover,image);}
  else loadCover(a).then(image=>fill(cover,image));
 };
 if(article.title)card.populate(article);return card;
}

import {loadCover} from './cover-image.js';
export function ArticleCard(article,cached) {
 const card=document.createElement('article');card.className='article-card';card.dataset.article=article.id;
 const heading=document.createElement('h2');heading.textContent=article.title;
 card.append(heading);
 const body=document.createElement('div');body.className='article-lines';
 article.lines.forEach(line=>{const p=document.createElement('p');p.textContent=line;body.append(p)});card.append(body);
 const byline=document.createElement('div');byline.className='byline';
 const avatar=new Image();avatar.src=article.avatar;avatar.alt='';avatar.className='avatar';
 const author=document.createElement('span');author.textContent=article.author;byline.append(avatar,author);card.append(byline);
 loadCover(article,cached).then(img=>card.prepend(img));
 return card;
}

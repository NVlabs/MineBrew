import {ArticleCard} from './ArticleCard.js';
export function ArticleGrid(articles,cached=false) {
 const grid=document.createElement('section');grid.className='article-grid';grid.setAttribute('aria-label','Articles');
 const cards=articles.map(a=>ArticleCard(a,cached));grid.append(...cards);
 grid.populate=articles=>articles.forEach((a,i)=>cards[i].populate(a));return grid;
}

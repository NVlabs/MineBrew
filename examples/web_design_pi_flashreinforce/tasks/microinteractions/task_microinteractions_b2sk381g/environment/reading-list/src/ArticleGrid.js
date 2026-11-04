import {ArticleCard} from './ArticleCard.js';
export function ArticleGrid(articles,cached) {
 const grid=document.createElement('section');grid.className='article-grid';grid.setAttribute('aria-label','Articles');
 articles.forEach(article=>grid.append(ArticleCard(article,cached)));return grid;
}

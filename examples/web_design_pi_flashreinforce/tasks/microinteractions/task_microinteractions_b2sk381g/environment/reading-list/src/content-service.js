import {articles,collections} from './fixtures.js';
export const collectionIds = name => [...collections[name]];
export async function fetchArticles(name) {
 await new Promise(resolve=>setTimeout(resolve,1300));
 return collections[name].map(id=>({...articles[id],lines:[...articles[id].lines]}));
}
export async function fetchCover(article) {
 const index=Object.keys(articles).indexOf(article.id)%3;
 await new Promise(resolve=>setTimeout(resolve,1100+index*700));
 return article.cover;
}

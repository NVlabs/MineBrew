import {fetchCover} from './content-service.js';
export async function loadCover(article, cached=false) {
 const src=cached?article.cover:await fetchCover(article);
 const image=new Image();image.alt='';image.className='article-cover';image.src=src;
 await image.decode();return image;
}

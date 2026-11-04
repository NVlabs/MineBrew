import {readCache,writeCache} from './cache.js';
import {fetchArticles} from './content-service.js';
import {ArticleGrid} from './ArticleGrid.js';
let request=0;
async function navigate(name) {
 const current=++request;
 document.querySelectorAll('nav button').forEach(button=>button.setAttribute('aria-current',button.dataset.collection===name?'page':'false'));
 document.querySelector('#collection-title').textContent=name==='saved'?'Saved':'Discover';
 const route=document.querySelector('#route');
 route.innerHTML='<div class="loading-screen"><div class="spinner"></div></div>';
 const cached=readCache(name);
 const articles=cached?await new Promise(resolve=>setTimeout(()=>resolve(cached),650)):await fetchArticles(name);
 if(current!==request)return;
 writeCache(name,articles);route.replaceChildren(ArticleGrid(articles,!!cached));
}
document.querySelectorAll('[data-collection]').forEach(button=>button.addEventListener('click',()=>navigate(button.dataset.collection)));
navigate('saved');

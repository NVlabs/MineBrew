import {readCache,writeCache} from './cache.js';
import {fetchArticles,collectionIds} from './content-service.js';
import {ArticleGrid} from './ArticleGrid.js';
let revision=0;
const status=document.createElement('div');status.className='reading-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');document.querySelector('main').append(status);
async function navigate(name) {
 const turn=++revision;
 document.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-current',b.dataset.collection===name?'page':'false'));
 document.querySelector('#collection-title').textContent=name==='saved'?'Saved':'Discover';
 const cached=readCache(name),route=document.querySelector('#route');
 if(cached){status.textContent='';route.replaceChildren(ArticleGrid(cached,true));return;}
 const grid=ArticleGrid(collectionIds(name).map(id=>({id})),false);route.replaceChildren(grid);status.textContent='Fetching articles…';
 try {const articles=await fetchArticles(name);if(turn!==revision)return;
  grid.populate(articles);writeCache(name,articles);status.textContent='Articles ready.';
 } catch {if(turn===revision)status.textContent='Could not load articles. Choose a collection to try again.';}
}
document.querySelectorAll('[data-collection]').forEach(b=>b.addEventListener('click',()=>navigate(b.dataset.collection)));
navigate('saved');

import {articles,collections} from './fixtures.js';
const cache = new Map([['saved',collections.saved.map(id=>articles[id])]]);
export const readCache = key => cache.get(key);
export const writeCache = (key,value) => cache.set(key,value);

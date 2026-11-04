import {createTransport} from './transport.js';
const assets = [
 ['dawn','Dawn campaign.png','Image'],['badge','Launch badge.svg','Vector'],
 ['cover','Summer cover.jpg','Image'],['logo','Partner logo.svg','Vector'],
 ['poster','Event poster.png','Image'],['tile','Social tile.png','Image'],
 ['guide','Brand guide.pdf','Document'],['draft','Draft layout.psd','Design']
].map(([id,name,format])=>({id,name,format,trashed:false}));
const journal = [];
const record = event => {journal.push({...event, at:Date.now()}); window.dispatchEvent(new Event('library-change'));};
const transport = createTransport(id=>{const asset=assets.find(a=>a.id===id);if(asset)asset.trashed=false;}, record);
function emit(notice) { record({kind:'notice', type:notice.type, key:notice.key, message:notice.message}); window.dispatchEvent(new CustomEvent('asset-notice',{detail:notice})); }
function trash(ids) {
 for (const id of ids) {
  const asset=assets.find(a=>a.id===id); if(!asset || asset.trashed)continue;
  asset.trashed=true; record({kind:'trash',id});
  emit({type:'undo', key:'trash-'+id, message:asset.name+' moved to trash', action:{label:'Undo',run:()=>transport.restore(id)}});
 }
}
export const library = {
 emit, trash,
 state:()=>({assets:assets.map(a=>({...a})), events:journal.map(e=>({...e})), transport:transport.snapshot()}),
 setOnline:value=>transport.setOnline(value)
};
window.assetApp=library;

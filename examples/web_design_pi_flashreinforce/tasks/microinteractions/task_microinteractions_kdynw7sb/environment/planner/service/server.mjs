import http from 'node:http';
import {readFile,writeFile} from 'node:fs/promises';
import path from 'node:path';
const root=process.cwd();
const file=path.join(root,'data/account.json');
let account=JSON.parse(await readFile(file,'utf8'));
let manual=false, reject=[], writes=[], held=new Map();
const send=(res,status,data)=>{res.writeHead(status,{'Content-Type':'application/json'});res.end(JSON.stringify(data));};
const body=async req=>{let s='';for await(const c of req)s+=c;return s?JSON.parse(s):{};};
http.createServer(async(req,res)=>{try{
 const url=new URL(req.url,'http://localhost');
 if(url.pathname==='/__dev/state')return send(res,200,{account,writes,pending:[...held.keys()]});
 if(url.pathname==='/__dev/reset'&&req.method==='POST'){
  const b=await body(req); account={quietHours:!!b.quietHours,revision:0}; manual=!!b.manual; reject=b.reject||[]; writes=[];held.clear(); await writeFile(file,JSON.stringify(account)); return send(res,200,account);
 }
 if(url.pathname==='/__dev/release'&&req.method==='POST'){
  const {id}=await body(req); const fn=held.get(id); if(fn){held.delete(id);fn();}return send(res,200,{released:!!fn});
 }
 if(url.pathname==='/api/preferences'&&req.method==='GET')return send(res,200,account);
 if(url.pathname==='/api/preferences'&&req.method==='PUT'){
  const b=await body(req); if(typeof b.quietHours!=='boolean')return send(res,400,{error:'quietHours must be boolean'});
  const id=writes.length+1; const failed=reject.includes(id); const revision=Number.isFinite(b.revision)?b.revision:account.revision+1;
  writes.push({id,quietHours:b.quietHours,revision,failed});
  if(!failed&&revision>=account.revision){account={quietHours:b.quietHours,revision};await writeFile(file,JSON.stringify(account));}
  const snapshot={...account}; const reply=()=>send(res,failed?503:200,failed?{error:'Preferences temporarily unavailable'}:snapshot);
  if(manual)held.set(id,reply);else setTimeout(reply,id%2?240:80); return;
 }
 let p=url.pathname==='/'?'public/index.html':url.pathname.slice(1);
 if(!p.startsWith('src/')&&!p.startsWith('public/'))p='public/'+p;
 if(p.includes('..'))return send(res,403,{});
 const ext=path.extname(p); const types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'};
 res.writeHead(200,{'Content-Type':types[ext]||'text/plain'});res.end(await readFile(path.join(root,p)));
}catch(e){if(!res.headersSent)send(res,404,{error:'Not found'});else res.end();}}).listen(Number(process.env.PORT)||4173,'0.0.0.0');

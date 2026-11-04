import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, resolve } from 'node:path';
const fixture = JSON.parse(await readFile(new URL('./data/workshops.json', import.meta.url)));
let workshops, submitted, bookings, replies, keys;
function reset() { workshops=structuredClone(fixture); submitted=[]; bookings=[]; replies=[]; keys=new Map(); }
reset();
const json = (res, status, body) => {res.writeHead(status, {'Content-Type':'application/json'}); res.end(JSON.stringify(body));};
async function body(req) {let s=''; for await (const chunk of req) s+=chunk; return JSON.parse(s || '{}');}
http.createServer(async (req,res)=>{
 try {
  const path = new URL(req.url,'http://local').pathname;
  if(path==='/__venue/reset' && req.method==='POST') {reset(); return json(res,200,{ok:true});}
  if(path==='/__venue/plan' && req.method==='POST') {replies=(await body(req)).responses || [];return json(res,200,{ok:true});}
  if(path==='/__venue/ledger') return json(res,200,{submitted,bookings});
  if(path.startsWith('/api/workshops/')) {const w=workshops.find(w=>w.id===path.split('/').pop()); return json(res,w?200:404,w||{message:'Workshop not found'});}
  if(path==='/api/bookings' && req.method==='POST') {
   const p=await body(req), key=req.headers['idempotency-key']; submitted.push(p);
   if(key && keys.has(key)) return json(res,201,keys.get(key));
   const mode=replies.shift() || 'ok';
   if(mode==='conflict') return json(res,409,{message:'Please check the email address.',fields:{email:'This email already has a booking. Use another address or contact the studio.'}});
   if(mode==='unavailable') return json(res,503,{message:'The venue connection is unavailable. Please try again.'});
   const w=workshops.find(w=>w.id===p.workshopId);
   if(!w) return json(res,404,{message:'Workshop not found'});
   if(!p.name?.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(p.email || '')) return json(res,422,{message:'Please check your details.',fields:{email:'Enter a complete email address.'}});
   if(!Number.isInteger(Number(p.seats)) || Number(p.seats)<1 || Number(p.seats)>w.remaining) return json(res,409,{message:'The seat count is unavailable.',fields:{seats:`Choose between 1 and ${w.remaining} remaining seats.`}});
   const booking={id:`CG-${1001+bookings.length}`,...p,seats:Number(p.seats)};
   bookings.push(booking); w.remaining-=booking.seats;
   const result={booking}; if(key) keys.set(key,result); return json(res,201,result);
  }
  const file = path==='/' || path.startsWith('/workshops/') ? 'index.html' : path.replace(/^\//,'');
  const base=resolve('public'), target=resolve(base,file);
  if(!target.startsWith(base+'/')) return json(res,403,{message:'Forbidden'});
  const data=await readFile(target);
  res.writeHead(200,{'Content-Type':({'.html':'text/html','.js':'text/javascript','.css':'text/css'})[extname(file)] || 'text/plain'}); res.end(data);
 } catch(e) {json(res,404,{message:'Not found'});}
}).listen(Number(process.env.PORT || 4173),'0.0.0.0');

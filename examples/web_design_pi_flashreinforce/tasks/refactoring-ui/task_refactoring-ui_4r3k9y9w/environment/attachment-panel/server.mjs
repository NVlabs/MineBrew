import http from 'node:http';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
const root = process.cwd();
const types = {'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.txt':'text/plain'};
http.createServer(async (req,res) => {
  const file = path.resolve(root, '.' + (new URL(req.url,'http://localhost').pathname === '/' ? '/index.html' : new URL(req.url,'http://localhost').pathname));
  if (!file.startsWith(root + '/')) { res.writeHead(403).end(); return; }
  try { res.setHeader('Content-Type',types[path.extname(file)] || 'application/octet-stream'); res.end(await readFile(file)); }
  catch {res.writeHead(404).end('Not found');}
}).listen(Number(process.env.PORT || 4173),'0.0.0.0',()=>console.log('Attachment panel ready'));

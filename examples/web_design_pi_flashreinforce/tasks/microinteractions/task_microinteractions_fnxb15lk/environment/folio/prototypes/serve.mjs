import http from 'node:http';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
const root = process.cwd();
const types = {'.mjs':'text/javascript', '.json':'application/json', '.html':'text/html', '.css':'text/css'};
http.createServer(async (req,res) => {
  const pathname = new URL(req.url,'http://localhost').pathname;
  const file = path.resolve(root, '.' + (pathname === '/' ? '/prototypes/index.html' : pathname));
  if (!file.startsWith(root + path.sep)) {res.writeHead(403).end();return;}
  try {res.setHeader('Content-Type',types[path.extname(file)] ?? 'text/plain');res.end(await readFile(file));}
  catch {res.writeHead(404).end('Not found');}
}).listen(4173,'0.0.0.0',() => console.log('Folio sandbox: http://localhost:4173'));

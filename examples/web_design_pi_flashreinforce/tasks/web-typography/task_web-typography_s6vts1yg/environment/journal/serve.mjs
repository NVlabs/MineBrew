import http from 'node:http';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
const root = process.cwd();
const types = {'.html':'text/html', '.css':'text/css', '.js':'text/javascript', '.json':'application/json', '.woff2':'font/woff2'};
http.createServer(async (req, res) => {
  const file = path.resolve(root, '.' + decodeURIComponent(new URL(req.url, 'http://local').pathname === '/' ? '/index.html' : new URL(req.url, 'http://local').pathname));
  if (!file.startsWith(root + '/')) {res.writeHead(403).end(); return;}
  try {res.setHeader('Content-Type', types[path.extname(file)] || 'text/plain'); res.end(await readFile(file));}
  catch {res.writeHead(404).end('Not found');}
}).listen(Number(process.env.PORT || 3000), '0.0.0.0', () => console.log('Journal preview ready'));

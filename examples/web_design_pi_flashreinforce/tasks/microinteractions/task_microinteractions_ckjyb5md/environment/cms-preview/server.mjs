import http from 'node:http';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
const root = process.cwd();
http.createServer(async (req,res) => {
  try {
    const file = path.resolve(root, '.' + (req.url === '/' ? '/public/index.html' : req.url.split('?')[0]));
    if (!file.startsWith(root + path.sep)) throw new Error('path');
    const body = await readFile(file);
    const ext = path.extname(file);
    res.setHeader('Content-Type', {'.html':'text/html','.mjs':'text/javascript','.css':'text/css','.json':'application/json','.md':'text/plain'}[ext] || 'application/octet-stream');
    res.end(body);
  } catch { res.writeHead(404); res.end('Not found'); }
}).listen(Number(process.env.PORT || 4173), '0.0.0.0', () => console.log('Quay preview: http://localhost:4173'));

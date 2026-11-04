const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const types = {'.html':'text/html; charset=utf-8','.css':'text/css','.ttf':'font/ttf','.txt':'text/plain; charset=utf-8'};
http.createServer((req,res) => {
  const name = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
  const file = path.resolve(__dirname, '.' + (name === '/' ? '/release-notes.html' : name));
  if (!file.startsWith(__dirname + path.sep)) { res.writeHead(403).end(); return; }
  fs.readFile(file,(err,data) => { if(err) { res.writeHead(404).end('Not found'); return; }
    res.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream'); res.end(data);
  });
}).listen(4173, '0.0.0.0', () => console.log('Relay docs: http://localhost:4173/release-notes.html'));

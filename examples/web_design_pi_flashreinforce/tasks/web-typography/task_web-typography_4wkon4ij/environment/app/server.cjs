const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
const types = {'.html':'text/html','.css':'text/css','.js':'text/javascript','.json':'application/json','.svg':'image/svg+xml'};
http.createServer((req,res) => {
 const name = decodeURIComponent(req.url.split('?')[0]);
 const file = path.resolve(root, '.' + (name === '/' ? '/index.html' : name));
 if (!file.startsWith(root + path.sep)) { res.writeHead(403).end(); return; }
 fs.readFile(file,(err,data) => {
  if(err) {res.writeHead(404).end('Not found'); return;}
  res.writeHead(200, {'Content-Type':types[path.extname(file)] || 'application/octet-stream'}); res.end(data);
 });
}).listen(Number(process.env.PORT || 4173), '0.0.0.0');

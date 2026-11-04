const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
http.createServer((req, res) => {
  const name = decodeURIComponent(req.url.split('?')[0]);
  const file = path.resolve(root, '.' + (name === '/' ? '/index.html' : name));
  if (!file.startsWith(root + '/')) { res.writeHead(403).end(); return; }
  fs.readFile(file, (err, body) => {
    if (err) { res.writeHead(404).end('Not found'); return; }
    const type = {'.html':'text/html', '.css':'text/css', '.svg':'image/svg+xml', '.js':'text/javascript'}[path.extname(file)];
    res.writeHead(200, {'Content-Type': type || 'application/octet-stream'}); res.end(body);
  });
}).listen(Number(process.env.PORT || 4173), '0.0.0.0');

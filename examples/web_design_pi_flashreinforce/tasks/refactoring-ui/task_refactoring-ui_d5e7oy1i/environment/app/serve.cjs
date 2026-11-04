const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
const types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.csv': 'text/csv'};
http.createServer((request, response) => {
  let file = path.resolve(root, '.' + decodeURIComponent(request.url.split('?')[0]));
  if (file === root) file = path.join(root, 'index.html');
  if (!file.startsWith(root + path.sep)) { response.writeHead(403); response.end(); return; }
  fs.readFile(file, (error, content) => {
    if (error) { response.writeHead(404); response.end('Not found'); return; }
    response.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream');
    response.setHeader('Cache-Control', 'no-store');
    response.end(content);
  });
}).listen(3000, '0.0.0.0', () => console.log('Returns review: http://localhost:3000'));

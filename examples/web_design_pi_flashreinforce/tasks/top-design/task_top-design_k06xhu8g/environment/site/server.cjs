const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
const types = {'.html':'text/html', '.css':'text/css', '.js':'text/javascript', '.ttf':'font/ttf', '.svg':'image/svg+xml'};
http.createServer((req,res) => {
  let file = path.join(root, decodeURIComponent(new URL(req.url, 'http://localhost').pathname));
  if (!file.startsWith(root + path.sep)) {res.writeHead(403); return res.end();}
  if (file.endsWith(path.sep)) file += 'index.html';
  fs.readFile(file, (error, data) => {
    res.writeHead(error ? 404 : 200, {'Content-Type':types[path.extname(file)] || 'text/plain'});
    res.end(error ? 'Page not found' : data);
  });
}).listen(Number(process.env.PORT || 4173), '0.0.0.0');

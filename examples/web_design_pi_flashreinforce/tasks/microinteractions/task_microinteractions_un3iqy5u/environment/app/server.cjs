const http = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');
const publicRoot = path.join(__dirname, 'public');
const types = {'.html':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css','.json':'application/json'};
http.createServer(async (req, res) => {
  try {
    const route = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
    if (route === '/api/bulletins') {
      const response = JSON.parse(await fs.readFile(path.join(__dirname, 'service-response.json'), 'utf8'));
      await new Promise(resolve => setTimeout(resolve, response.delayMs || 0));
      res.writeHead(response.status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});
      res.end(JSON.stringify(response.status === 200 ? {bulletins:response.bulletins} : {error:'Depot link unavailable'}));
      return;
    }
    const file = path.resolve(publicRoot, '.' + (route === '/' ? '/index.html' : route));
    if (!file.startsWith(publicRoot + path.sep)) {res.writeHead(403);res.end();return;}
    const data = await fs.readFile(file);
    res.writeHead(200, {'Content-Type':types[path.extname(file)] || 'application/octet-stream'});
    res.end(data);
  } catch {res.writeHead(404);res.end('Not found');}
}).listen(Number(process.env.PORT || 8000), '0.0.0.0');

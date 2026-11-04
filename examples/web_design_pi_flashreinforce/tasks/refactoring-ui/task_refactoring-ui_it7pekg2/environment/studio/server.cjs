const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
const types = {'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.png':'image/png','.svg':'image/svg+xml'};
http.createServer((req,res) => {
  let pathname = decodeURIComponent(req.url.split('?')[0]);
  if (['/','/catalog','/catalog/empty','/guide','/workshops/new'].includes(pathname)) pathname = '/index.html';
  const file = path.resolve(root, '.'+pathname);
  if (!file.startsWith(root+'/')) { res.writeHead(403); return res.end(); }
  fs.readFile(file,(err,data)=>{ if(err){res.writeHead(404);return res.end('Not found');} res.setHeader('Content-Type',types[path.extname(file)]||'application/octet-stream');res.end(data); });
}).listen(Number(process.env.PORT || 3000), '0.0.0.0');

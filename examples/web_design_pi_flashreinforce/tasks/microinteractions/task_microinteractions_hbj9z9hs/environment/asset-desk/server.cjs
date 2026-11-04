const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
http.createServer((req,res)=>{
  const name = path.resolve(root, '.' + decodeURIComponent(req.url.split('?')[0] === '/' ? '/index.html' : req.url.split('?')[0]));
  if (!name.startsWith(root + path.sep)) {res.writeHead(403);return res.end();}
  fs.readFile(name,(err,data)=>{
    if(err){res.writeHead(404);return res.end('Missing');}
    res.setHeader('Content-Type', ({'.html':'text/html','.js':'text/javascript','.css':'text/css'})[path.extname(name)] || 'text/plain');res.end(data);
  });
}).listen(Number(process.env.PORT || 4173), '0.0.0.0');

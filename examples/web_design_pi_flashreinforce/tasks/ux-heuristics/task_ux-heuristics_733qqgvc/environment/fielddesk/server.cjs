const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const initial = JSON.parse(fs.readFileSync(path.join(__dirname, 'data/dispatch.json')));
let state = structuredClone(initial);
const send = (res, code, value) => {res.writeHead(code, {'Content-Type':'application/json'});res.end(JSON.stringify(value));};
http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname.startsWith('/api/')) {
    let body = '';
    for await (const chunk of req) body += chunk;
    let data;
    try {data = body ? JSON.parse(body) : {};} catch {return send(res,400,{error:'Invalid JSON'});}
    if (req.method === 'GET' && url.pathname === '/api/dispatch') return send(res,200,state);
    if (req.method === 'PATCH' && /^\/api\/jobs\/[^/]+$/.test(url.pathname)) {
      const job = state.jobs.find(j=>j.id===url.pathname.split('/').pop());
      if (!job || !['Scheduled','On site','Complete'].includes(data.status)) return send(res,400,{error:'Unknown job or status'});
      job.status = data.status; return send(res,200,job);
    }
    if (req.method === 'POST' && url.pathname === '/api/messages' && data.text?.trim()) {
      const message = {id:'m'+(state.messages.length+1),sender:'You',text:data.text.trim(),time:'Just now'};
      state.messages.push(message); return send(res,201,message);
    }
    if (req.method === 'PUT' && url.pathname === '/api/preferences') {
      state.preferences = {...state.preferences,...data}; return send(res,200,state.preferences);
    }
    return send(res,404,{error:'Not found'});
  }
  const file = path.join(__dirname,'public',url.pathname === '/' || !path.extname(url.pathname) ? 'index.html' : url.pathname);
  if (!file.startsWith(path.join(__dirname,'public')+path.sep)) return send(res,403,{error:'Forbidden'});
  fs.readFile(file,(err,content)=>{
    if(err) {res.writeHead(404);return res.end('Not found');}
    res.writeHead(200,{'Content-Type':({'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml'})[path.extname(file)]||'application/octet-stream'});res.end(content);
  });
}).listen(Number(process.env.PORT || 4173),'0.0.0.0',()=>console.log('Fielddesk ready'));

from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
import json
import uuid
from service import AssetService

ROOT = Path(__file__).resolve().parent
SESSIONS = {}
FIXTURE = json.loads((ROOT/'fixtures/assets.json').read_text())

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT/'web'), **kwargs)

    def do_GET(self):
        if self.path.split('?')[0] in ('/', '/dock', '/lens', '/relay'):
            self.path = '/index.html'
        super().do_GET()

    def do_POST(self):
        try:
            data = json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))))
            if self.path == '/api/session':
                sid = uuid.uuid4().hex
                SESSIONS[sid] = AssetService(FIXTURE)
                reply = {'session':sid, 'assets':SESSIONS[sid].list()}
            else:
                service = SESSIONS[data['session']]
                if self.path == '/api/action':
                    items = service.action(data['operation'], data['ids'], data.get('tag',''))
                elif self.path == '/api/undo':
                    items = service.undo()
                else:
                    raise ValueError('Unknown endpoint.')
                reply = {'assets':items}
            body = json.dumps(reply).encode()
            self.send_response(200)
        except (ValueError, KeyError) as exc:
            body = json.dumps({'error':str(exc)}).encode()
            self.send_response(400)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()

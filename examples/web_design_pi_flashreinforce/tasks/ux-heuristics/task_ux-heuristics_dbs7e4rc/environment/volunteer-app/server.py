"""Offline preview server for Meadowbridge's volunteer intake."""
import json
import re
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
CATEGORIES = {item['code'] for item in json.loads((ROOT / 'data/categories.json').read_text())}
accepted = []

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'public'), **kwargs)

    def reply(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path == '/api/applications':
            self.reply(200, accepted)
        else:
            super().do_GET()

    def do_POST(self):
        if self.path != '/api/applications':
            self.reply(404, {'error': 'Not found'})
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            if not isinstance(data, dict):
                raise ValueError()
        except (ValueError, TypeError):
            self.reply(400, {'error': 'Expected an application object'})
            return
        errors = {}
        if not str(data.get('name', '')).strip():
            errors['name'] = 'Enter a contact name for the induction list.'
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', str(data.get('email', ''))):
            errors['email'] = 'Enter an email address with @ and a domain, such as alex@example.org.'
        if data.get('availability') not in CATEGORIES:
            errors['availability'] = 'Choose an available shift category.'
        if errors:
            self.reply(422, {'error': 'Invalid submission', 'fields': errors})
            return
        reference = f'MB-{len(accepted) + 1:04d}'
        accepted.append({**data, 'reference': reference})
        self.reply(201, {'reference': reference})

if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()

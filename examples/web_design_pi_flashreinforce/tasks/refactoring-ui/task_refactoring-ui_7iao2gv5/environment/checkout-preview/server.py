from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PUBLIC = Path(__file__).parent / 'public'

class Preview(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def do_GET(self):
        route = urlsplit(self.path).path
        if route in ('/', '/checkout', '/fixtures/menu-open'):
            self.path = '/checkout.html'
        elif route in ('/terms', '/account/billing', '/fixtures/cancel', '/fixtures/receipt'):
            self.path = '/fixture.html'
        super().do_GET()

if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 4173), Preview).serve_forever()

from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from pathlib import Path
import json
from views import screen, LOCALES
from validation import validate
from storage import save_booking

ROOT = Path(__file__).parent
EVENTS = json.loads((ROOT / "data/events.json").read_text())


class Handler(BaseHTTPRequestHandler):
    def send(self, text, status=200, mime="text/html; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.end_headers()
        self.wfile.write(text.encode("utf-8"))

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/static/styles.css":
            return self.send((ROOT / "static/styles.css").read_text(), mime="text/css")
        if url.path == "/help":
            return self.send('<h1>Cedar Training booking help</h1><p>Bookings reserve your seat. We invoice separately. For changes contact the training desk.</p><a href="/">Back to bookings</a>')
        if url.path == "/api/events":
            return self.send(json.dumps(EVENTS), mime="application/json")
        data = {k:v[0] for k,v in parse_qs(url.query).items()}
        self.show(data)

    def show(self, data, errors=None, confirmed=False):
        locale = data.get("locale", "en-US")
        if locale not in LOCALES:
            locale = "en-US"
        event = next((e for e in EVENTS if e["id"] == data.get("event")), EVENTS[0])
        return self.send(screen(locale, event, EVENTS, data, errors, confirmed), 422 if errors else 200)

    def do_POST(self):
        data = {k:v[0] for k,v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length",0))).decode(), keep_blank_values=True).items()}
        if self.path == "/edit":
            return self.show(data)
        if self.path != "/book":
            return self.send("Not found", 404)
        errors = validate(data)
        if errors:
            return self.show(data, errors)
        event = next((e for e in EVENTS if e["id"] == data.get("event")), EVENTS[0])
        save_booking(data, event)
        return self.show(data, confirmed=True)


if __name__ == "__main__":
    print("Cedar Training at http://localhost:8000", flush=True)
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()

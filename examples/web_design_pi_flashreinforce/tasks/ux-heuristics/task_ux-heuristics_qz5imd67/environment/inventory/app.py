"""Run the local inventory web app: python app.py --port 8080."""
import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from worker import ImportWorker

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config/worker.json").read_text())
worker = ImportWorker(CONFIG)
lock = threading.RLock()

def clock():
    while True:
        time.sleep(CONFIG["tick_seconds"])
        with lock:
            worker.tick()

class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        with lock:
            if url.path == "/api/imports":
                return self.send_json(200, worker.history(parse_qs(url.query).get("q", [""])[0]))
            if url.path.startswith("/api/imports/"):
                job = worker.get(url.path.rsplit("/", 1)[1])
                return self.send_json(200 if job else 404, job or {"error": "Job not found"})
            if url.path == "/api/stock":
                return self.send_json(200, worker.stock)
        routes = {"/": "upload.html", "/imports/new": "upload.html", "/imports/detail": "detail.html", "/imports": "history.html"}
        relative = routes.get(url.path, url.path.removeprefix("/"))
        file = (ROOT / "web" / relative).resolve()
        if ROOT / "web" not in file.parents or not file.is_file():
            return self.send_json(404, {"error": "Page not found"})
        body = file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", {".html":"text/html", ".js":"text/javascript", ".css":"text/css"}.get(file.suffix, "text/plain"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/imports":
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            with lock:
                status, result = worker.submit(payload)
            time.sleep(CONFIG["receipt_delay_seconds"])
            return self.send_json(status, result)
        if path.startswith("/api/imports/") and path.endswith("/cancel"):
            with lock:
                status, result = worker.cancel(path.split("/")[-2])
            return self.send_json(status, result)
        return self.send_json(404, {"error": "Route not found"})

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    threading.Thread(target=clock, daemon=True).start()
    print(f"Inventory: http://127.0.0.1:{args.port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()

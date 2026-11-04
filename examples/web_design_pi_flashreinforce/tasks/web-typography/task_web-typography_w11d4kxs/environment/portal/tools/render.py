#!/usr/bin/env python3
"""Capture either a package preview or the saved theme without network access."""
import argparse, threading
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright
parser = argparse.ArgumentParser()
parser.add_argument('--candidate', default='')
parser.add_argument('--viewport', choices=['phone','desktop'], default='desktop')
parser.add_argument('--output', required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(root)))
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width':390,'height':844} if args.viewport=='phone' else {'width':1280,'height':900}, device_scale_factor=1)
        page.goto(f'http://127.0.0.1:{server.server_port}/?candidate={args.candidate}')
        page.evaluate('window.portalReady')
        page.evaluate('document.fonts.ready')
        out = Path(args.output); out.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out), full_page=True)
        print(out)
        browser.close()
finally:
    server.shutdown()

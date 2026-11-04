#!/usr/bin/env python3
"""Serve the local reading preview."""
import argparse
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
parser = argparse.ArgumentParser()
parser.add_argument('--port', type=int, default=8000)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
print(f'Preview: http://localhost:{args.port}', flush=True)
ThreadingHTTPServer(('0.0.0.0', args.port), partial(SimpleHTTPRequestHandler, directory=str(root))).serve_forever()

"""Inspect the release through an actual browser and local HTTP responses."""
from pathlib import Path
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from functools import partial
import threading
from playwright.sync_api import sync_playwright

class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(Path('dist').resolve())))
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
        page=browser.new_page()
        responses=[]
        page.on('response',lambda response: responses.append(response) if response.request.resource_type=='font' else None)
        page.goto(f'http://127.0.0.1:{server.server_port}/')
        page.evaluate('document.fonts.ready')
        sizes={r.url:len(r.body()) for r in responses}
        print('Browser font transfers:')
        for url,size in sizes.items(): print(f'  {url.rsplit("/",1)[-1]}: {size:,} bytes')
        print(f'Combined font bytes: {sum(sizes.values()):,}')
        print('Body family:',page.locator('body').evaluate('(e)=>getComputedStyle(e).fontFamily'))
        browser.close()
finally:
    server.shutdown(); server.server_close()

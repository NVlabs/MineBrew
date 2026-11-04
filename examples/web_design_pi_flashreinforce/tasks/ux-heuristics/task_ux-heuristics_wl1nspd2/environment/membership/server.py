from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from datetime import datetime
import json

ROOT = Path(__file__).parent
PRICES = json.loads((ROOT/'data/prices.json').read_text())
COHORT = json.loads((ROOT/'data/cohort.json').read_text())
MEMBER = {'status':'active', 'library':'inactive', 'marketing':False, 'receipt':None}
CART = {}

def first_month(at=None):
    moment = datetime.fromisoformat(at or COHORT['as_of'])
    return PRICES['early_bird_first_month'] if moment < datetime.fromisoformat(COHORT['early_bird_ends_at']) else PRICES['monthly']

def seats():
    return COHORT['capacity'] - sum(b['status']=='confirmed' for b in COHORT['bookings'])

def render(view, values=None):
    content = (ROOT/'views'/view).read_text()
    for key, value in (values or {}).items():
        content = content.replace('{{'+key+'}}', str(value))
    return """<!doctype html><html lang="en"><meta charset="utf-8"><title>Alder Bench membership</title>
    <style>body{font:18px system-ui;max-width:760px;margin:32px auto;padding:20px;color:#202b28;background:#faf8f3}a{color:#135a41;margin-right:24px}button,.primary{display:inline-block;padding:14px;margin:8px 12px 8px 0}input{padding:12px}section,div{margin:20px 0}nav{padding:16px 0;border-bottom:1px solid #777}button{cursor:pointer}</style>
    <header><a href="/offer">Alder Bench · Woodworking</a><nav><a href="/offer">Club offer</a><a href="/account">Your account</a><a href="/help">Search &amp; help</a></nav></header><main>""" + content + '</main></html>'

class App(BaseHTTPRequestHandler):
    def send(self, body, kind='text/html', code=200):
        self.send_response(code); self.send_header('Content-Type',kind+'; charset=utf-8'); self.end_headers(); self.wfile.write(body.encode())
    def redirect(self, path):
        self.send_response(303); self.send_header('Location',path); self.end_headers()
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/': return self.redirect('/offer')
        if path == '/api/prices': return self.send(json.dumps({**PRICES,'first_month_now':first_month(),'early_bird_ends_at':COHORT['early_bird_ends_at']}),'application/json')
        if path == '/api/inventory': return self.send(json.dumps({'capacity':COHORT['capacity'],'available':seats(),'bookings':COHORT['bookings']}),'application/json')
        if path == '/api/member': return self.send(json.dumps(MEMBER),'application/json')
        pages = {'/offer':'offer.html','/checkout':'checkout.html','/review':'review.html','/trial':'trial.html','/account':'account.html','/retention':'retention.html','/retention/confirm':'contact.html','/help':'help.html'}
        if path not in pages: return self.send('Page not found',code=404)
        vals = {'first':first_month(),'seats':seats(),'seconds':PRICES['countdown_seconds'],**MEMBER,**CART}
        self.send(render(pages[path],vals))
    def do_POST(self):
        path = urlsplit(self.path).path
        fields = parse_qs(self.rfile.read(int(self.headers.get('Content-Length',0))).decode())
        if path == '/payment-details':
            if not fields.get('card'): return self.send('Enter a demo token, then try again.',code=400)
            CART.update(materials=PRICES['materials_pack'] if 'materials' in fields else 0,extra=PRICES['extra_class'] if 'extra' in fields else 0)
            CART['total'] = first_month()+PRICES['enrolment_fee']+CART['materials']+CART['extra']
            MEMBER['marketing'] = 'marketing' in fields
            return self.redirect('/review')
        if path == '/purchase':
            if not CART: return self.redirect('/checkout')
            MEMBER.update(status='active',receipt=dict(CART))
            return self.redirect('/account')
        if path == '/trial/start':
            MEMBER['library'] = {'status':'trial','days':PRICES['trial_days'],'renewal':PRICES['trial_monthly']}
            return self.redirect('/account')
        if path == '/trial/dismiss': return self.redirect('/account')
        return self.send('Action not found',code=404)

if __name__ == '__main__':
    print('Alder Bench preview: http://localhost:8080/offer',flush=True)
    HTTPServer(('0.0.0.0',8080), App).serve_forever()

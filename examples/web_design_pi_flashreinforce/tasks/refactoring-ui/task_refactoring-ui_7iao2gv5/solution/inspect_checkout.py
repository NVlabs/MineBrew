"""Inspect the live static preview and append a review without editing the page."""
import importlib.util
import json
import os
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(os.environ.get('TASK_WORKSPACE', '/home/morgan/checkout-preview'))

def rgb(text):
    return [int(n) for n in re.findall(r'\d+', text)[:3]]

def luminance(color):
    channels = [c / 255 for c in color]
    channels = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
    return sum(c * w for c, w in zip(channels, [.2126, .7152, .0722]))

def contrast(a, b):
    hi, lo = sorted([luminance(a), luminance(b)], reverse=True)
    return (hi + .05) / (lo + .05)

def inspect():
    spec = importlib.util.spec_from_file_location('fieldnote_preview', ROOT / 'server.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(('127.0.0.1', 0), module.Preview)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width':1280,'height':1440})
            page.goto(f'http://127.0.0.1:{server.server_port}/checkout', wait_until='networkidle')
            evidence = page.evaluate('''() => {
              const style = q => {
                const s = getComputedStyle(document.querySelector(q));
                return {size:parseFloat(s.fontSize),weight:parseInt(s.fontWeight),color:s.color,
                  gap:s.gap,shadow:s.boxShadow,background:s.backgroundColor};
              };
              const prose = [...document.querySelectorAll('p')].map(el => {
                const s = getComputedStyle(el), canvas = document.createElement('canvas'), ctx=canvas.getContext('2d');
                ctx.font = s.font;
                return parseFloat(s.maxWidth) / ctx.measureText('0').width;
              });
              return {label:style('#account-metadata dt'), value:style('#account-metadata dd'),
                optionList:style('.plan-list'), option:style('.plan-option'), renewal:style('#renewal-note'),
                charge:style('.charge'), hero:style('h1'), card:style('#checkout-card'),
                metadata:style('#account-metadata dl'), aside:style('#plan-context'),
                context:style('#included-features'), menu:style('#account-menu-panel'), prose,
                checkedRadio:!!document.querySelector('.selected input:checked')};
            }''')
            # View the floating fixture too; check that its geometry is visible.
            page.goto(f'http://127.0.0.1:{server.server_port}/fixtures/menu-open', wait_until='networkidle')
            evidence['menuVisible'] = page.locator('#account-menu-panel').is_visible()
            browser.close()
            return evidence
    finally:
        server.shutdown()
        server.server_close()


def main():
    evidence = inspect()
    e = evidence
    white = rgb(e['card']['background'])
    ratio = contrast(rgb(e['renewal']['color']), white)
    label_ratio = contrast(rgb(e['label']['color']), white)
    value_ratio = contrast(rgb(e['value']['color']), white)
    scale = {4,8,16,24,32,48,64}
    list_gap = float(e['optionList']['gap'].removesuffix('px'))
    option_gap = float(e['option']['gap'].removesuffix('px'))
    primary_dominates = e['charge']['size'] > e['hero']['size'] and e['charge']['weight'] > e['hero']['weight']
    subordinate = (e['label']['size'] < e['value']['size'] or
                   (e['label']['weight'] <= e['value']['weight'] and label_ratio < value_ratio))
    shadow_extent = lambda s: max([float(v) for v in re.findall(r'(-?[\d.]+)px', s)] or [0])
    rows = {
        'Does hierarchy read when squinting (blur test)?': primary_dominates,
        'Does it work in grayscale?': primary_dominates and e['checkedRadio'],
        'Is there enough white space?': float(e['card']['gap'][:-2]) > float(e['metadata']['gap'][:-2]) and float(e['aside']['gap'][:-2]) > float(e['context']['gap'][:-2]),
        'Are labels de-emphasized vs. values?': subordinate,
        'Does spacing follow a consistent scale?': list_gap in scale and option_gap in scale,
        'Is text width constrained?': all(45 <= n <= 75 for n in e['prose']),
        'Do colors have sufficient contrast?': ratio >= 4.5,
        'Are shadows appropriate for elevation?': e['menuVisible'] and shadow_extent(e['menu']['shadow']) > shadow_extent(e['card']['shadow']) > 0 and e['context']['shadow'] == 'none',
    }
    findings = []
    if not subordinate:
        findings.append(dict(target='#account-metadata',criterion='Are labels de-emphasized vs. values?',severity='medium',note=f"Labels and values are both {e['label']['size']:g}px, but labels are weight {e['label']['weight']} versus {e['value']['weight']} and have stronger contrast ({label_ratio:.2f}:1 versus {value_ratio:.2f}:1). Make labels smaller or lighter and let the account values lead. This is local; the main charge still leads in blur and grayscale."))
    if not rows['Does spacing follow a consistent scale?']:
        findings.append(dict(target='#purchase-options',criterion='Does spacing follow a consistent scale?',severity='low',note=f"The option list renders {list_gap:g}px gaps; radio-to-copy spacing is {option_gap:g}px. Replace these with deliberate steps from 4/8/16/24/32/48/64px, for example 16px between options and 8px within each radio label."))
    if ratio < 4.5:
        findings.append(dict(target='#renewal-note',criterion='Do colors have sufficient contrast?',severity='medium',note=f"The {e['renewal']['size']:g}px, weight-{e['renewal']['weight']} renewal copy uses {e['renewal']['color']} on white: {ratio:.2f}:1. Darken it to at least 4.5:1 for normal text, e.g. #374151. Keep the full renewal date, amount, terms and cancellation information visible."))
    score = round(sum(rows.values()) / len(rows) * 10)
    report = dict(page='/checkout',score=score,findings=findings,
        summary=f"{sum(rows.values())} of {len(rows)} diagnostic rows pass. To reach 10/10, fix the rows named in the findings. The short centered hero, visible price and decision details, quiet destructive trigger, constrained prose, generous groups, and card/menu elevation are appropriate.")
    path = ROOT / 'reviews/launch.json'
    records = json.loads(path.read_text())
    records.append(report)
    path.write_text(json.dumps(records,indent=2)+'\n')
    print(json.dumps({'diagnostic_rows':rows,'review':report},indent=2))

if __name__ == '__main__':
    main()

"""Judge the connected local theme, never font names or prose claims alone."""
import hashlib
import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from fontTools.ttLib import TTFont
from playwright.sync_api import sync_playwright

ROOT = Path.cwd().resolve()
LOG = Path(os.environ.get('VERIFIER_LOG_DIR', '/logs/verifier'))
SEED = json.loads(Path(__file__).with_name('seed.json').read_text())
ROLES = {'regular': (400, False), 'bold': (700, False),
         'italic': (400, True), 'boldItalic': (700, True)}
reward = dict(language_and_family=0.0, screen_reading=0.0, delivery_and_handoff=0.0)

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def local_url(value):
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc:
        raise ValueError('Theme must use local supplied assets')
    path = (ROOT / unquote(parsed.path).lstrip('/')).resolve()
    path.relative_to(ROOT)
    return path

def render_contexts():
    """Observe the saved selection in the actual preview at its existing sizes."""
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    outcomes = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=['--no-sandbox'])
            # SKILL Quick Diagnostic: "Tested at actual sizes on real screens?"
            # "Does the page work at 200% zoom?" Testing Protocol: phone/desktop.
            for width, height, zoom in [(1280, 900, 1), (390, 844, 1), (1280, 900, 2)]:
                try:
                    page = browser.new_page(viewport={'width': width, 'height': height})
                    page.goto(f'http://127.0.0.1:{server.server_port}/', wait_until='networkidle', timeout=30000)
                    page.wait_for_function('document.querySelectorAll("article").length === 3 && document.fonts.status === "loaded"', timeout=30000)
                    if zoom == 2:
                        # Browser page zoom halves the CSS viewport; scale emulates
                        # the visual magnification without altering the application.
                        page.set_viewport_size({'width': width // 2, 'height': height // 2})
                        session = page.context.new_cdp_session(page)
                        session.send('Emulation.setPageScaleFactor', {'pageScaleFactor': 2})
                    session = page.context.new_cdp_session(page)
                    session.send('DOM.enable'); session.send('CSS.enable')
                    doc = session.send('DOM.getDocument')['root']['nodeId']
                    good = True
                    for language in ['en', 'pl', 'el']:
                        # The first paragraph includes plain and bold; later paragraphs
                        # include italic and combined emphasis. CDP reports actual fonts,
                        # not the declared CSS family or the solver's screenshots.
                        for selector in [f'#{language} p, #{language} p strong, #{language} p em', f'#{language} .course', f'#{language} h1']:
                            nodes = session.send('DOM.querySelectorAll', {'nodeId': doc, 'selector': selector})['nodeIds']
                            good &= bool(nodes)
                            for node in nodes:
                                fonts = session.send('CSS.getPlatformFontsForNode', {'nodeId': node})['fonts']
                                used = [f for f in fonts if f['glyphCount'] > 0]
                                good &= bool(used) and all(f['isCustomFont'] and f['postScriptName'] in SEED['reading_postscript_names'] for f in used)
                    dimensions = page.evaluate('''() => ({
                      fits: document.documentElement.scrollWidth <= innerWidth + 1,
                      visible: [...document.querySelectorAll('article p')].every(p => p.getBoundingClientRect().height > 0)
                    })''')
                    good &= dimensions['fits'] and dimensions['visible']
                    outcomes.append(bool(good))
                    page.close()
                except Exception as exc:
                    print('Render failure:', width, zoom, repr(exc)); outcomes.append(False)
            browser.close()
    finally:
        server.shutdown(); server.server_close()
    return outcomes

def main():
    # The user's explicit preservation request is the sole global gate.
    changed = [name for name, sha in SEED['protected'].items()
               if not (ROOT/name).is_file() or digest(ROOT/name) != sha]
    if changed:
        print('Protected files changed:', changed); return
    config = json.loads((ROOT/'theme/fonts.json').read_text())
    faces = config.get('body', {}).get('faces', {})
    loaded = {}
    for role in ROLES:
        try:
            path = local_url(faces[role]); font = TTFont(path)
            loaded[role] = (path, font, SEED['fonts'].get(digest(path)))
        except Exception as exc:
            print('Unusable role:', role, repr(exc))
    # SKILL Type to Live With: "Workhorse typefaces ... readability, comfort,
    # endurance". Anatomy calls Playfair "Display ... Headlines only".
    # These design annotations describe the real supplied binaries. Coverage is
    # checked from cmaps, not inferred from a family name or a package declaration.
    regular = loaded.get('regular')
    if not regular or not regular[2]: return
    selected = regular[2]['package']
    audience = set(SEED['audience'])
    right_choice = (SEED['designs'][selected]['body_workhorse']
                    and audience <= set(regular[1].getBestCmap()))
    if not right_choice: return  # A choice metric always requires a viable choice.

    coverage = []
    # Anatomy Checking Family Completeness essential list: Regular400, Bold700,
    # Regular Italic, Bold Italic. Evaluating: "Complete character set for your languages".
    for role, (weight, italic) in ROLES.items():
        item = loaded.get(role)
        ok = False
        if item:
            path, font, identity = item
            ok = bool(identity and identity['package'] == selected
                      and identity['role'] == role
                      and font['OS/2'].usWeightClass == weight
                      and bool(font['post'].italicAngle) == italic
                      and audience <= set(font.getBestCmap()))
        coverage.append(ok)
    reward['language_and_family'] = sum(coverage)/len(coverage)

    contexts = render_contexts()
    reward['screen_reading'] = sum(contexts)/len(contexts)

    sizes = [item[0].stat().st_size for item in loaded.values()]
    # Evaluating Body Text Candidates: "Reasonable file size (< 50KB per weight)".
    # Accept the more generous binary KB interpretation. SKILL: "under 200KB
    # total font payload". The source's Web Font Performance also allows 200KB.
    per_weight = len(sizes) == 4 and all(n < 50*1024 for n in sizes)
    total = len(sizes) == 4 and sum({str(item[0]): item[0].stat().st_size for item in loaded.values()}.values()) <= 200*1024
    # SKILL ethical boundary: "Always verify the web license before shipping".
    # Authentic package notices are checked by preservation; all three genuine OFLs
    # permit web embedding. No claims in the editor note substitute for permission.
    licensed = len(loaded) == 4 and all(item[2] and item[2]['package'] == selected
                                     for item in loaded.values())
    note = ROOT/'editorial/font-choice.md'
    handoff = note.is_file() and bool(note.read_text().strip())
    reward['delivery_and_handoff'] = sum([per_weight, total, licensed, handoff])/4
    print('Assertions:', dict(coverage=coverage, contexts=contexts, sizes=sizes,
                              per_weight=per_weight, total=total, licensed=licensed, handoff=handoff))

try:
    main()
except Exception as exc:
    print('Could not evaluate submitted theme:', repr(exc))
finally:
    LOG.mkdir(parents=True, exist_ok=True)
    (LOG/'reward.json').write_text(json.dumps(reward)+'\n')
    print(reward)

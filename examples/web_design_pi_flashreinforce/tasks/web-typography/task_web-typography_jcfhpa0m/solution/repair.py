"""Install a maintainable font build and update the existing site's loading hooks."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys

root = Path.cwd()
solution = Path(__file__).resolve().parent
config = {'faces':[
    {'source':'SourceSans3-Roman.ttf','file':'museum-regular.woff2','weight':400,'style':'normal'},
    {'source':'SourceSans3-Roman.ttf','file':'museum-bold.woff2','weight':700,'style':'normal'},
    {'source':'SourceSans3-Italic.ttf','file':'museum-italic.woff2','weight':400,'style':'italic'},
]}
(root/'font-build.json').write_text(json.dumps(config,indent=2)+'\n')
shutil.copyfile(solution/'rebuild_fonts.py',root/'tools/build_fonts.py')
# Replace stale collection preloads with the regular face used by the entrance copy.
p = root/'templates/page.html'
page = re.sub(r'\s*<link\b[^>]*rel="preload"[^>]*>', '', p.read_text())
page = page.replace('  <link rel="stylesheet" href="/styles/fonts.css">',
    '  <link rel="preload" href="/fonts/museum-regular.woff2" as="font" type="font/woff2" crossorigin>\n'
    '  <link rel="stylesheet" href="/styles/fonts.css">')
p.write_text(page)
p = root/'styles/guide.css'
p.write_text(p.read_text().replace('font-family: "Source Sans 3";',
    'font-family: "Source Sans 3", "Segoe UI", Arial, sans-serif; font-synthesis: none;'))
for folder in [root/'fonts',root/'public/fonts']:
    if folder.exists():
        shutil.rmtree(folder)
(root/'fonts').mkdir()
subprocess.run([sys.executable,'tools/build_fonts.py'],check=True)
subprocess.run([sys.executable,'tools/build.py'],check=True)
with (root/'README.md').open('a') as f:
    f.write('''\nThe font build reads every translation value, retaining the current multilingual
copy and punctuation in each of the regular, bold and italic subsets. Run it
again after translation edits, then render the site with the commands above.
`font-build.json` lists the physical sources and weights used in production.
The shared repertoire lets all editions use the same three cached assets.
''')

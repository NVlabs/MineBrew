"""Export the catalogue's fonts from the designer's licensed masters."""
import io
import re
from html.parser import HTMLParser
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

class Copy(HTMLParser):
    def __init__(self):
        super().__init__(); self.in_body=False; self.parts=[]
    def handle_starttag(self, tag, attrs):
        if tag=='body':self.in_body=True
    def handle_endtag(self,tag):
        if tag=='body':self.in_body=False
    def handle_data(self,data):
        if self.in_body:self.parts.append(data)

root=Path.cwd()
html=(root/'index.html').read_text()
parser=Copy();parser.feed(html)
text=''.join(parser.parts)
# Include the letterforms produced by the catalogue's uppercase eyebrow.
characters=set(map(ord,text+text.upper()))
for master,output,weights in [('Syne','syne',(620,760)),('DMSans','dm-sans',(400,720))]:
    font=TTFont(root/f'assets/upstream/{master}.ttf')
    font=instantiateVariableFont(font,{'wght':weights},inplace=True)
    # Reload to materialize all variation tables before glyph closure/subsetting.
    stream=io.BytesIO();font.save(stream);stream.seek(0);font=TTFont(stream)
    options=subset.Options()
    options.layout_features=['*']
    export=subset.Subsetter(options=options)
    export.populate(unicodes=characters);export.subset(font)
    font.flavor='woff2';font.save(root/f'assets/fonts/{output}.woff2')

css=(root/'catalogue.css').read_text()
def face(match):
    block=match.group()
    interval='620 760' if 'Rive Display' in block else '400 720'
    block=re.sub(r'font-weight\s*:[^;]+;',f'font-weight: {interval};',block)
    return re.sub(r'font-display\s*:[^;]+;','font-display: swap;',block)
css=re.sub(r'@font-face\s*\{[^}]+\}',face,css)
(root/'catalogue.css').write_text(css)
preloads=''.join(f'  <link rel="preload" href="assets/fonts/{f}.woff2" as="font" type="font/woff2" crossorigin>\n' for f in ['syne','dm-sans'])
if 'as="font"' not in html:html=html.replace('  <link rel="stylesheet"',preloads+'  <link rel="stylesheet"')
(root/'index.html').write_text(html)

"""Inspect the real candidate assets and language repertoire for this project."""
import json
import string
from pathlib import Path
from html.parser import HTMLParser
from fontTools.ttLib import TTFont

class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(); self.chunks = []
    def handle_data(self, data):
        self.chunks.append(data)

reader = PlainText()
for lesson in json.loads(Path('content/lessons.json').read_text()):
    reader.feed(lesson['title'] + ' ' + lesson['code'])
    for paragraph in lesson['paragraphs']:
        reader.feed(paragraph)
reader.feed('Lessons Czytanki Μαθήματα Harbour Learning Reading together')
needed = {ord(c) for c in ''.join(reader.chunks) if not c.isspace()}
needed.update(map(ord, string.ascii_letters + string.digits + string.punctuation + '“”‘’—–−€£éñü'))
roles = [('regular', 400, False), ('bold', 700, False), ('italic', 400, True), ('boldItalic', 700, True)]
report = []
for manifest_file in sorted(Path('candidates').glob('*/package.json')):
    manifest = json.loads(manifest_file.read_text())
    package = manifest_file.parent
    result = dict(manifest=manifest, faces=[], ofl=False)
    license_text = (package/'OFL.txt').read_text()
    # Read the actual bundled notice, including its web-relevant redistribution
    # and embedding grant. No external licensing service is needed.
    result['ofl'] = ('SIL OPEN FONT LICENSE' in license_text
                     and 'embed' in license_text.lower()
                     and 'redistribut' in license_text.lower())
    for role, weight, italic in roles:
        path = Path(manifest['faces'][role])
        font = TTFont(path)
        missing = needed.difference(font.getBestCmap())
        result['faces'].append(dict(role=role, missing=''.join(map(chr, sorted(missing))),
            style_matches=(font['OS/2'].usWeightClass == weight
                           and bool(font['post'].italicAngle) == italic),
            bytes=path.stat().st_size,
            x_height=font['OS/2'].sxHeight/font['head'].unitsPerEm))
    # This is the publisher-supplied upstream description/classification, not
    # an inference that every serif is a display face.
    metadata = (package/'upstream/METADATA.pb').read_text()
    result['display'] = 'classifications: "DISPLAY"' in metadata
    report.append(result)
print(json.dumps(report, ensure_ascii=False, indent=2))

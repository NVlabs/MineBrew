"""Local production build: subset the museum family from its current editorial copy."""
import json
from html.parser import HTMLParser
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

PROJECT = Path(__file__).resolve().parents[1]

class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def translation_values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from translation_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from translation_values(item)
    elif isinstance(value, str):
        yield value


def main():
    text = Text()
    for locale in sorted((PROJECT / 'locales').glob('*.json')):
        for value in translation_values(json.loads(locale.read_text(encoding='utf-8'))):
            text.feed(value)
            text.feed(' ')
    # Keep the ordinary keyboard repertoire alongside the current editorial text.
    required = set(range(32,127)) | {ord(c) for c in ''.join(text.parts) if not c.isspace()}
    config = json.loads((PROJECT / 'font-build.json').read_text())
    destination = PROJECT / 'fonts'
    destination.mkdir(exist_ok=True)
    for face in config['faces']:
        font = TTFont(PROJECT / 'vendor' / 'fonts' / face['source'])
        missing = required.difference(font.getBestCmap())
        if missing:
            raise ValueError(f'{face["source"]}: unsupported characters '+', '.join(f'U+{c:04X}' for c in sorted(missing)))
        font = instantiateVariableFont(font, {'wght':face['weight']}, inplace=True, updateFontNames=True)
        options = subset.Options()
        options.layout_features = ['*']
        options.name_IDs = ['*']
        options.name_legacy = True
        options.name_languages = ['*']
        worker = subset.Subsetter(options=options)
        worker.populate(unicodes=required)
        worker.subset(font)
        font.flavor = 'woff2'
        output = destination / face['file']
        font.save(output)
        print(f'{output.name}: {output.stat().st_size:,} bytes')
    # Every face has the complete shared repertoire; no per-script routing is needed.
    css = []
    for face in config['faces']:
        css.append(f'''@font-face {{
  font-family: 'Source Sans 3';
  src: url('/fonts/{face['file']}') format('woff2');
  font-weight: {face['weight']};
  font-style: {face['style']};
  font-display: swap;
}}''')
    (PROJECT / 'styles/fonts.css').write_text('\n\n'.join(css)+'\n')

if __name__ == '__main__':
    main()

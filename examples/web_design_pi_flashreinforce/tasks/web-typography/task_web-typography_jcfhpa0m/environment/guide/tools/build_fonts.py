"""Rebuild the collection's local webfont assets."""
import json
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[1]

def main():
    config = json.loads((ROOT / 'font-build.json').read_text())
    (ROOT / 'fonts').mkdir(exist_ok=True)
    for job in config['jobs']:
        font = TTFont(ROOT / 'vendor/fonts' / job['source'])
        if 'weight' in job:
            font = instantiateVariableFont(font, {'wght': job['weight']}, inplace=True)
        options = subset.Options()
        options.layout_features = ['*']
        options.name_IDs = ['*']
        options.name_legacy = True
        options.name_languages = ['*']
        sub = subset.Subsetter(options=options)
        if job['unicodes'] == '*':
            sub.populate(unicodes=font.getBestCmap())
        else:
            sub.populate(unicodes=subset.parse_unicodes(job['unicodes']))
        sub.subset(font)
        font.flavor = 'woff2'
        font.save(ROOT / 'fonts' / job['output'])

if __name__ == '__main__':
    main()

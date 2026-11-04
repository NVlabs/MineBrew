"""Connect the supported body family and write the editorial handoff."""
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
eligible = []
for candidate in report:
    faces = candidate['faces']
    if (not candidate['display'] and candidate['ofl']
        and all(not f['missing'] and f['style_matches'] and f['bytes'] < 50_000 for f in faces)
        and sum(f['bytes'] for f in faces) < 200_000):
        eligible.append(candidate)
if len(eligible) != 1:
    raise SystemExit('The finalists need another reading/coverage review.')
chosen = eligible[0]
manifest = chosen['manifest']
config_file = Path('theme/fonts.json')
config = json.loads(config_file.read_text())
config['body'] = {'package': manifest['id'], 'family': manifest['family'], 'faces': manifest['faces']}
config_file.write_text(json.dumps(config, indent=2) + '\n')
lengths = [f['bytes'] for f in chosen['faces']]
# The structural observations below accompany the identical local passage
# captures made by solve.sh; nothing is claimed about untested platforms.
note = f'''Use **{manifest['family']}** for the body. In the identical lesson previews at 18px, with 14px navigation and 13px course references, its open e/c apertures, generous x-height and restrained stroke contrast support an even reading rhythm. This humanist workhorse stays quiet across several paragraphs. Il1, O0 and rn/m remain usable in our course codes.

Atkinson has especially helpful Latin differentiation for reduced vision, but its supplied files cannot cover Greek. Playfair has an appealing literary display voice; its delicate high-contrast strokes are less comfortable for continuous small copy, and it also lacks Greek. Source Sans covers the lesson characters in every real upright, bold, italic and bold-italic file, so readers retain one voice across languages and emphasis.

The bundled SIL OFL permits embedding and redistribution with its notice. The WOFF2 files are {', '.join(f'{n:,}' for n in lengths)} bytes, totalling {sum(lengths):,} bytes. Each is below 50KB and the total is below 200KB. Phone and desktop previews were captured locally in Chromium; rendering on other operating systems remains unverified.
'''
Path('editorial').mkdir(exist_ok=True)
Path('editorial/font-choice.md').write_text(note)
print('Connected', manifest['family'])

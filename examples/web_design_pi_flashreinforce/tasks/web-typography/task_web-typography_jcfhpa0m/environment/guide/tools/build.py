"""Render the audio companion to public/."""
import html
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def expand(template, values):
    for key, value in values.items():
        template = template.replace('{{' + key + '}}', str(value))
    return template

def main():
    out = ROOT / 'public'
    out.mkdir(exist_ok=True)
    for folder in ('styles', 'fonts'):
        shutil.copytree(ROOT / folder, out / folder, dirs_exist_ok=True)
    data = {p.stem: json.loads(p.read_text()) for p in sorted((ROOT / 'locales').glob('*.json'))}
    languages = ' '.join(f'<a href="/{lang}/" lang="{lang}">{html.escape(d["name"])}</a>' for lang, d in data.items())
    for lang, d in data.items():
        sections = []
        for stop in d['stops']:
            fields = {k: html.escape(v) for k, v in stop.items() if k != 'paragraphs'}
            fields['paragraphs'] = '\n'.join(f'<p>{p}</p>' for p in stop['paragraphs'])
            sections.append(expand((ROOT / 'templates/stop.html').read_text(), fields))
        page = expand((ROOT / 'templates/page.html').read_text(), {
            'locale': lang, 'title': html.escape(d['title']), 'intro': html.escape(d['intro']),
            'back': html.escape(d['back']), 'languages': languages, 'stops': '\n'.join(sections)})
        (out / lang).mkdir(exist_ok=True)
        (out / lang / 'index.html').write_text(page)
    (out / 'index.html').write_text('<meta http-equiv="refresh" content="0;url=/en/">')

if __name__ == '__main__':
    main()

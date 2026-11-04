"""Alder & Clay's static release copier."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'dist'
if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir()
for name in ['index.html', 'shop.js']:
    shutil.copy2(ROOT / name, OUT / name)
shutil.copytree(ROOT / 'styles', OUT / 'styles')
shutil.copytree(ROOT / 'assets' / 'brand' / 'source-sans-3' / 'desktop', OUT / 'fonts')
shutil.copy2(ROOT / 'assets' / 'brand' / 'source-sans-3' / 'OFL.txt', OUT / 'fonts' / 'OFL.txt')
print('Catalog release written to dist/')

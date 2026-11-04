"""Build Alder & Clay's catalog with local web fonts from the brand originals."""
from pathlib import Path
import shutil
from io import BytesIO
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools import subset

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'dist'
BRAND=ROOT/'assets/brand/source-sans-3'

def webfont(source,dest,weight):
    font=TTFont(source)
    font=instantiateVariableFont(font,{'wght':weight},inplace=True)
    # Round-trip the instance before subsetting so lazy variation tables are complete.
    buffer=BytesIO()
    font.save(buffer)
    font=TTFont(BytesIO(buffer.getvalue()))
    options=subset.Options()
    options.layout_features=['*']
    # Keep useful Latin coverage for future product copy, not just this week's strings.
    chars=set(range(0x250))|set(range(0x2000,0x2070))|set(range(0x20a0,0x20d0))|{0x2212}
    cutter=subset.Subsetter(options=options)
    cutter.populate(unicodes=chars)
    cutter.subset(font)
    font.flavor='woff2'
    font.save(dest)
    font.close()

if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir()
for name in ['index.html','shop.js']: shutil.copy2(ROOT/name,OUT/name)
shutil.copytree(ROOT/'styles',OUT/'styles')
fonts=OUT/'fonts'; fonts.mkdir()
webfont(BRAND/'SourceSans3[wght].ttf',fonts/'catalog-roman.woff2',(400,700))
webfont(BRAND/'SourceSans3-Italic[wght].ttf',fonts/'catalog-italic.woff2',400)
shutil.copy2(BRAND/'OFL.txt',fonts/'OFL.txt')
print('Catalog release written to dist/')

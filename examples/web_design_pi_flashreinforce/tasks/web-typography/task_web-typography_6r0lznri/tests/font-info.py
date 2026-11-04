import base64, io, json, sys
from fontTools.ttLib import TTFont
out = {}
for key, encoded in json.load(sys.stdin).items():
    try:
        f = TTFont(io.BytesIO(base64.b64decode(encoded)))
        out[key] = {'family': f['name'].getDebugName(16) or f['name'].getDebugName(1),
                    'italic': bool(f['OS/2'].fsSelection & 1), 'flavor': f.flavor,
                    'axes': {a.axisTag: [a.minValue, a.maxValue] for a in f['fvar'].axes} if 'fvar' in f else {}}
    except Exception as e:
        out[key] = {'error': str(e)}
json.dump(out, sys.stdout)

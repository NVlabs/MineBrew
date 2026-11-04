"""Apply figure roles while retaining the dashboard's typeface and geometry."""
from pathlib import Path
from fontTools.ttLib import TTFont
import io
import uharfbuzz as hb

# Inspect the supplied font, including the substitutions retained in the local webfont.
face = TTFont('assets/fonts/source-serif-4-regular.woff2')
face.flavor = None
buffer = io.BytesIO()
face.save(buffer)
font = hb.Font(hb.Face(buffer.getvalue()))
font.set_variations({'wght': 400})

def specimen(features):
    text = hb.Buffer()
    text.add_str('0123456789')
    text.guess_segment_properties()
    hb.shape(font, text, features)
    return [g.codepoint for g in text.glyph_infos], [g.x_advance for g in text.glyph_positions]

data_glyphs, data_widths = specimen({'tnum': 1, 'lnum': 1})
prose_glyphs, prose_widths = specimen({'pnum': 1, 'onum': 1})
assert len(set(data_widths)) == 1
assert len(set(prose_widths)) > 1 and data_glyphs != prose_glyphs

# The inherited low-level feature settings must be reset before high-level numeric
# variants can control each role. Replay creates fresh cells, so scope to their roles.
Path('editorial.css').write_text('''body {
  font-feature-settings: "onum" 1, "pnum" 1;
}

.editorial p {
  font-feature-settings: normal;
  font-variant-numeric: oldstyle-nums proportional-nums;
  font-variant-ligatures: normal;
}

.amount, .delta, .headline-value, .history-value {
  font-feature-settings: normal;
  font-variant-numeric: lining-nums tabular-nums;
}
''')
print('Financial values use tabular lining figures; commentary keeps proportional oldstyle figures and normal shaping.')

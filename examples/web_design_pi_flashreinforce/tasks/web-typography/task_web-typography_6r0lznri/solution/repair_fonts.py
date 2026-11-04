"""Read the installed family, then register its variable normal and italic faces."""
from pathlib import Path
import sys
from fontTools.ttLib import TTFont

project = Path(sys.argv[1])
rules = []
for file in sorted((project / 'assets/fonts').glob('*.woff2')):
    font = TTFont(file)
    axes = {a.axisTag: (a.minValue, a.defaultValue, a.maxValue) for a in font['fvar'].axes}
    italic = bool(font['OS/2'].fsSelection & 1)
    print(file.name, 'italic' if italic else 'normal', axes)
    low, _, high = axes['wght']
    rules.append(f'''@font-face {{
  font-family: "Inter";
  src: url("../assets/fonts/{file.name}") format("woff2");
  font-weight: {low:g} {high:g};
  font-style: {"italic" if italic else "normal"};
  font-display: swap;
}}''')

# The existing role declarations already express the intended weights and styles.
(project / 'styles/fonts.css').write_text('\n\n'.join(rules) + '''

html {
  font-family: var(--family-text);
}
''')

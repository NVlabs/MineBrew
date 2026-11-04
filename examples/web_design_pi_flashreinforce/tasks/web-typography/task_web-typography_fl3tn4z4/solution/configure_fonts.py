"""Connect the catalog to its new web assets, retaining its approved family."""
from pathlib import Path
import re

Path('styles/fonts.css').write_text('''@font-face {
  font-family: 'Source Sans 3';
  src: url('../fonts/catalog-roman.woff2') format('woff2');
  font-weight: 400 700;
  font-style: normal;
  font-display: swap;
}

@font-face {
  font-family: 'Source Sans 3';
  src: url('../fonts/catalog-italic.woff2') format('woff2');
  font-weight: 400;
  font-style: italic;
  font-display: swap;
}
''')
p=Path('styles/catalog.css')
p.write_text(p.read_text().replace("font-family: 'Source Sans 3';", "font-family: 'Source Sans 3', system-ui, -apple-system, 'Segoe UI', Arial, sans-serif;"))
p=Path('index.html')
s=re.sub(r'\s*<link\b(?=[^>]*\brel=[\'"]preload[\'"])[^>]*>', '', p.read_text(),flags=re.I)
s=s.replace('</head>', '  <link rel="preload" href="fonts/catalog-roman.woff2" as="font" type="font/woff2" crossorigin>\n</head>')
p.write_text(s)

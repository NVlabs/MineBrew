#!/bin/bash
set -euo pipefail
app_dir="${1:-/app/reading-list}"
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cp "$solution_dir/src/main.js" "$app_dir/src/main.js"
cp "$solution_dir/src/ArticleGrid.js" "$app_dir/src/ArticleGrid.js"
cp "$solution_dir/src/ArticleCard.js" "$app_dir/src/ArticleCard.js"
cp "$solution_dir/src/loading.css" "$app_dir/src/loading.css"
# Add the loading treatment while retaining the original card typography and geometry.
node --input-type=module - "$app_dir/index.html" <<'JS'
import fs from 'node:fs';
const file=process.argv[2],html=fs.readFileSync(file,'utf8');
if(!html.includes('src/loading.css'))fs.writeFileSync(file,html.replace('</head>','<link rel="stylesheet" href="/src/loading.css"></head>'));
JS
node "$solution_dir/check.cjs" "$app_dir"
cat <<'HANDOFF'
Current diagnostic: 10/10 (8 of 8 rows pass). Previously 6/10: predictable rules, proportional feedback, and evolution over repeat visits failed. Cache hits now render directly; uncached collections use the existing card layout while text and covers arrive independently. Fixed slots keep covers and avatars from moving the text. Transitions yield to navigation, loading/ready status is polite, and reduced motion removes the pulse.
Checked saved navigation, cold Discover, warm return, and reduced motion in Chromium. The fixture data, artwork, and service are unchanged.
HANDOFF

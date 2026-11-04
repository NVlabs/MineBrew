const fs = require('node:fs');
const path = require('node:path');
const workspace = path.resolve(process.argv[2] || '/app/gallery');
if (!fs.existsSync(path.join(workspace, 'index.html'))) throw new Error('Gallery not found');
fs.copyFileSync(path.join(__dirname, 'foundation.css'), path.join(workspace, 'styles/tokens.css'));
fs.copyFileSync(path.join(__dirname, 'components.css'), path.join(workspace, 'styles/gallery.css'));

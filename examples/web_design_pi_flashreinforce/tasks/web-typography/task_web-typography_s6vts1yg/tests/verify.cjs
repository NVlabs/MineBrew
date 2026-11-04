const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const { chromium } = require('playwright');

const root = path.resolve(process.argv[2] || process.cwd());
const logs = process.argv[3] || '/logs/verifier';
const original = JSON.parse(fs.readFileSync(path.join(__dirname, 'originals.json')));
const reward = { companion_contrast: 0, role_discipline: 0, headline_usability: 0 };
const diagnostics = {};
const normalize = x => String(x).toLowerCase().replace(/[^a-z0-9]/g, '');
const canonical = x => JSON.stringify(x, (_, v) => v && !Array.isArray(v) && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
const mean = xs => xs.filter(Boolean).length / xs.length;
// The pinned variable font reports its default instance as "Source Sans 3
// ExtraLight" through CDP even while rendering a requested 400/700 instance.
const source = name => normalize(name).startsWith('sourcesans3');
const playfair = name => normalize(name) === 'playfairdisplay';
const content = original.content;
const headings = [content.title, ...content.articles.flatMap(a => [a.title, ...a.sections.map(s => s.title)])];
const paragraphs = content.articles.flatMap(a => a.sections.flatMap(s => s.paragraphs));
const requiredCopy = [content.journal, content.issue, content.title, content.intro, ...content.articles.flatMap(a => [a.kind, a.title, a.byline, a.caption, ...a.sections.flatMap(s => [s.title, ...s.paragraphs])])];

async function inspect(page) {
  return page.evaluate(({ headings, paragraphs, content, requiredCopy }) => {
    const normalizeSpace = s => s.replace(/\s+/g, ' ').trim();
    const elements = [...document.body.querySelectorAll('*')];
    const find = text => elements.find(e => normalizeSpace(e.textContent) === normalizeSpace(text) && ![...e.children].some(c => normalizeSpace(c.textContent) === normalizeSpace(text)));
    const style = e => {
      if (!e) return null;
      const s = getComputedStyle(e), r = e.getBoundingClientRect();
      return { family: s.fontFamily, size: parseFloat(s.fontSize), weight: Number(s.fontWeight), line: parseFloat(s.lineHeight), color: s.color, visible: r.width > 0 && r.height > 0 && s.visibility === 'visible' && Number(s.opacity) > 0, index: e.dataset.fontCheck };
    };
    const parents = new Set();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode, e = node.parentElement;
      if (!node.textContent.trim() || ['SCRIPT','STYLE','OPTION'].includes(e.tagName)) continue;
      const s = getComputedStyle(e);
      if (e.getClientRects().length && s.visibility === 'visible' && s.display !== 'none') parents.add(e);
    }
    [...parents].forEach((e, i) => e.dataset.fontCheck = i);
    const text = normalizeSpace(document.body.innerText);
    const headingNodes = headings.map(find);
    const clipped = e => {
      if (!e || !style(e).visible) return true;
      const range = document.createRange(); range.selectNodeContents(e);
      for (const r of range.getClientRects()) {
        // One CSS pixel absorbs integer rounding of scrollWidth/clientWidth.
        if (r.left < -1 || r.right > innerWidth + 1) return true;
        for (let p = e; p && p !== document.body; p = p.parentElement) {
          const s = getComputedStyle(p), b = p.getBoundingClientRect();
          if (['hidden','clip'].includes(s.overflowY) && (r.top < b.top - 1 || r.bottom > b.bottom + 1)) return true;
          if (['hidden','clip'].includes(s.overflowX) && (r.left < b.left - 1 || r.right > b.right + 1)) return true;
        }
      }
      return false;
    };
    const level = [style(find(content.title)), style(find(content.articles[0].title)), style(find(content.articles[0].sections[0].title)), style(find(paragraphs[0]))];
    // SKILL.md Building Type Hierarchies: "Create distinction through controlled
    // variation in size, weight, and color". No particular scale is required here.
    const hierarchy = level.every(Boolean) && level.slice(1).every((s, i) => s.size !== level[i].size || s.weight !== level[i].weight || s.color !== level[i].color);
    return {
      copy: requiredCopy.every(s => text.includes(normalizeSpace(s))),
      rows: [...parents].map(e => ({ ...style(e), text: e.textContent })),
      headings: headingNodes.map(style),
      body: paragraphs.map(t => style(find(t))),
      nav: [...document.querySelectorAll('nav a')].map(style),
      captions: content.articles.map(a => style(find(a.caption))),
      bylines: content.articles.map(a => style(find(a.byline))),
      layout: hierarchy && document.documentElement.scrollWidth <= innerWidth + 1 && [...headingNodes, ...paragraphs.map(find)].every(e => !clipped(e)),
      faces: [...document.fonts].map(f => ({ family: f.family.replace(/["']/g, ''), weight: f.weight, style: f.style, status: f.status }))
    };
  }, { headings, paragraphs, content, requiredCopy });
}

async function actualFonts(page, rows) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('DOM.enable'); await cdp.send('CSS.enable');
  const { root: doc } = await cdp.send('DOM.getDocument');
  for (const row of rows) {
    const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: doc.nodeId, selector: `[data-font-check="${row.index}"]` });
    const { fonts } = nodeId ? await cdp.send('CSS.getPlatformFontsForNode', { nodeId }) : { fonts: [] };
    row.fonts = fonts.filter(f => f.glyphCount > 0);
  }
  await cdp.detach();
}

(async () => {
  let browser, server;
  try {
    // Only the editorial copy and supplied font assets are protected files, as
    // requested. JSON formatting/key order is immaterial. CSS/JS may be edited.
    const intact = canonical(JSON.parse(fs.readFileSync(path.join(root, 'content.json')))) === canonical(content)
      && Object.entries(original.assets).every(([file, hash]) => crypto.createHash('sha256').update(fs.readFileSync(path.join(root, file))).digest('hex') === hash);
    const theme = JSON.parse(fs.readFileSync(path.join(root, 'theme.json')));
    // pairing-strategies.md Too Similar explicitly names Open Sans + Source Sans;
    // Script Overuse: "Scripts are accents only, never primary". Of this shortlist,
    // Playfair is the structural companion. Every choice metric requires it.
    const chosen = normalize(theme.headingPreset) === 'playfairdisplay';
    diagnostics.chosen = chosen; diagnostics.assetsAndCopy = intact;
    const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.woff2': 'font/woff2' };
    server = http.createServer((req, res) => {
      const pathname = decodeURIComponent(new URL(req.url, 'http://local').pathname);
      const file = path.resolve(root, '.' + (pathname === '/' ? '/index.html' : pathname));
      if (!file.startsWith(root + '/')) { res.writeHead(403).end(); return; }
      fs.readFile(file, (err, data) => { if (err) res.writeHead(404).end(); else { res.setHeader('Content-Type', types[path.extname(file)] || 'text/plain'); res.end(data); } });
    });
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const url = `http://127.0.0.1:${server.address().port}/`;
    browser = await chromium.launch({ channel: 'chromium', headless: true });
    const open = async (width, scale = 1) => {
      // Page zoom changes the layout viewport and CSS/device-pixel relationship.
      // Emulate both together, rather than pinch zoom, which does not reflow text.
      const page = await browser.newPage({ viewport: { width: Math.round(width / scale), height: Math.round(900 / scale) }, deviceScaleFactor: scale });
      await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 });
      await page.getByText(content.title, { exact: true }).waitFor({ timeout: 20000 });
      await page.evaluate(() => document.fonts.ready);
      return page;
    };
    const page = await open(1280);
    const baseline = await inspect(page);
    await actualFonts(page, baseline.rows);
    const byIndex = new Map(baseline.rows.map(r => [r.index, r]));
    const uses = (row, predicate) => {
      const fonts = byIndex.get(row?.index)?.fonts || [];
      return fonts.length > 0 && fonts.every(f => predicate(f.familyName) && f.isCustomFont);
    };
    const same = (row, size, line) => row?.visible && uses(row, source) && row.size === size && Math.abs(row.line - line) < .01 && row.weight === 400;
    const approved = baseline.body.every(r => same(r, 18, 28.8))
      && baseline.nav.length >= 1 && baseline.nav.every(r => same(r, 16, 25.6))
      && baseline.captions.every(r => same(r, 14, 21)) && baseline.bylines.every(r => same(r, 16, 25.6));
    const gate = intact && approved && baseline.copy;
    diagnostics.preservation = { gate, approved, renderedCopy: baseline.copy };

    const renderedHeadings = baseline.headings.map(r => r?.visible && uses(r, playfair));
    const deliveredChoice = chosen && renderedHeadings[0];
    diagnostics.deliveredChoice = deliveredChoice;
    let note = false;
    try { note = !!fs.readFileSync(path.join(root, 'recommendation.md'), 'utf8').trim(); } catch {}
    // Pairing Contrast Principle: "clear, intentional contrast"; Contrast by Role:
    // "Headlines | Display, personality" vs "Body | Workhorse, neutral".
    const contrast = [content.articles.every(a => renderedHeadings[headings.indexOf(a.title)]),
      content.articles.every(a => a.sections.every(s => renderedHeadings[headings.indexOf(s.title)])), note];

    // Fundamental Rule: "One to two typefaces maximum". Count rendered families,
    // not unused @font-face declarations or fallbacks in the comparison desk.
    const active = [...new Set(baseline.rows.flatMap(r => r.fonts.map(f => f.familyName)))];
    // Script Overuse: "Script headline + Script subhead + Script accent" and
    // "Scripts are accents only, never primary". The supplied script is Great Vibes.
    const discipline = [active.length > 0 && active.length <= 2,
      baseline.headings.every(r => {
        const fonts = byIndex.get(r?.index)?.fonts || [];
        return fonts.length > 0 && !fonts.some(f => normalize(f.familyName).includes('greatvibes'));
      })];

    // evaluating-typefaces.md Headline Candidates: "At least 2-3 weights available"
    // and "Maintains character down to ~24px". Allow any genuine used weights and
    // any declaration structure. The protected variable file supplies real masters.
    const headingAliases = new Set(baseline.headings.filter(Boolean).map(h => normalize(h.family.split(',')[0])));
    const weights = baseline.faces.filter(f => headingAliases.has(normalize(f.family)) && f.style === 'normal').flatMap(f => {
      const nums = f.weight.match(/\d+/g)?.map(Number) || [];
      return nums.length === 1 ? [[nums[0], nums[0]]] : [[nums[0], nums[1]]];
    });
    // 400..900 is the genuine axis range of this licensed, protected asset,
    // not a Skill threshold. Any two supported weights are acceptable.
    const available = [...new Set(weights.flatMap(([a,b]) => [Math.max(a,400), Math.min(b,900)]))].filter(w => w >= 400 && w <= 900).sort((a,b) => a-b);
    const covers = w => w >= 400 && w <= 900 && weights.some(([a,b]) => a <= w && w <= b);
    const realStyles = available.length >= 2 && baseline.headings.every(r => r && covers(r.weight) && uses(r, playfair));
    // Exercise real section copy at ~24px in both genuine styles, rather than
    // accepting a note saying the font was tested. No required shipped size/weight.
    const small = await page.evaluate(async ({text,weights,family}) => {
      const el = document.createElement('div');
      el.style.cssText = 'font-size:24px;max-width:100%;overflow-wrap:break-word;';
      el.style.fontFamily = family;
      el.textContent = text; document.body.append(el);
      const widths = [];
      for (const w of weights) { el.style.fontWeight = w; await document.fonts.load(`${w} 24px ${family}`, text); widths.push(el.getBoundingClientRect().height > 0 && el.scrollWidth <= el.clientWidth); }
      el.remove(); return widths.every(Boolean);
    }, {text:content.articles[1].sections[0].title, weights:[available[0] || 400, available.at(-1) || 700], family:baseline.headings[0]?.family || '"Playfair Display",serif'});
    const zooms = [];
    // Testing Your Pairing, Zoom Test: "View at 50% and 200%. Does it hold?"
    // Responsive checklist: "No horizontal scroll on mobile".
    for (const scale of [.5, 2]) {
      const results = [];
      for (const width of [1280, 390]) {
        let zoomPage;
        try {
          zoomPage = await open(width, scale);
          const state = await inspect(zoomPage);
          await actualFonts(zoomPage, state.rows);
          const rows = new Map(state.rows.map(r => [r.index, r]));
          const headingFaces = state.headings.every(h => {
            const fonts = rows.get(h?.index)?.fonts || [];
            return fonts.length > 0 && fonts.every(f => playfair(f.familyName) && f.isCustomFont);
          });
          results.push(state.copy && state.layout && headingFaces);
        }
        catch (e) { results.push(false); diagnostics[`zoom_${width}_${scale}`] = String(e); }
        finally { if (zoomPage) await zoomPage.close(); }
      }
      zooms.push(results.every(Boolean));
    }
    diagnostics.activeFamilies = active;
    diagnostics.assertions = { contrast, discipline, usability: [realStyles && small, ...zooms] };
    if (gate) {
      reward.companion_contrast = deliveredChoice ? mean(contrast) : 0;
      reward.role_discipline = deliveredChoice ? mean(discipline) : 0;
      reward.headline_usability = deliveredChoice ? mean([realStyles && small, ...zooms]) : 0;
    }
  } catch (e) { diagnostics.error = e.stack || String(e); }
  finally {
    if (browser) await browser.close();
    if (server) await new Promise(resolve => server.close(resolve));
    fs.mkdirSync(logs, { recursive: true });
    fs.writeFileSync(path.join(logs, 'diagnostics.json'), JSON.stringify(diagnostics, null, 2) + '\n');
    fs.writeFileSync(path.join(logs, 'reward.json'), JSON.stringify(reward) + '\n');
  }
})();

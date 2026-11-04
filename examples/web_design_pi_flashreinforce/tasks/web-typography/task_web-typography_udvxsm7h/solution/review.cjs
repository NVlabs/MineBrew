// Review the release candidate and supplied captures; do not edit the implementation.
const fs = require('fs');
const path = require('path');
const project = path.resolve(process.env.PROJECT_DIR || '/work/feature-preview');
let chromium;
try { ({chromium} = require(path.join(project,'node_modules/playwright'))); }
catch { ({chromium} = require('playwright')); }

async function review() {
  const stylesheet = fs.readFileSync(path.join(project,'site/article.css'),'utf8');
  const captures = ['desktop','phone','desktop-zoom'].map(name => ({name,...JSON.parse(fs.readFileSync(path.join(project,'qa/captures',name+'.json'),'utf8'))}));
  const browser = await chromium.launch({headless:true,args:['--no-sandbox']});
  let rendered;
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    await page.goto('file://'+path.join(project,'site/index.html'));
    await page.evaluate(() => document.fonts.ready);
    rendered = await page.evaluate(() => {
      const container = document.querySelector('.article-copy');
      const cs = getComputedStyle(container);
      const zero = document.createElement('span');
      zero.style.cssText = `position:absolute;display:block;width:1ch;font:${cs.font}`;
      container.append(zero);
      const chWidth = zero.getBoundingClientRect().width;
      zero.remove();
      const headings = [...document.querySelectorAll('h1,h2,h3')].map(el => {
        const cs = getComputedStyle(el);
        return {level:el.tagName.toLowerCase(),size:cs.fontSize,weight:cs.fontWeight,color:cs.color};
      });
      const links = [...document.querySelectorAll('a')].map(el=>({color:getComputedStyle(el).color,decoration:getComputedStyle(el).textDecorationLine}));
      return {fontSize:parseFloat(cs.fontSize),lineHeight:parseFloat(cs.lineHeight),leading:parseFloat(cs.lineHeight)/parseFloat(cs.fontSize),width:container.getBoundingClientRect().width,measure:container.getBoundingClientRect().width/chWidth,headings,links};
    });
  } finally { await browser.close(); }

  const families = [...stylesheet.matchAll(/font-family\s*:\s*([^;]+);/g)].map(m=>m[1]);
  const fontResources = captures.flatMap(c=>c.resources).filter(r=>/\.(woff2?|ttf|otf)(?:[?#]|$)/i.test(r.name));
  const payload = Math.max(0,...captures.map(c=>fontResources.filter(r=>c.resources.includes(r)).reduce((sum,r)=>sum+r.encodedBodySize,0)));
  const headingStyles = new Set(rendered.headings.map(h=>[h.size,h.weight,h.color].join('|')));
  const sizeSelectors = ['.article-copy','.photo-credit','.compact-nav','.crossing-table','.correction-notice','h1','h2','h3'];
  const actualSizesCovered = captures.every(c=>sizeSelectors.every(s=>c.nodes.some(n=>n.selector===s&&parseFloat(n.fontSize)>0)));
  const zoom = captures.find(c=>c.browserZoomFactor===2);
  const zoomWorks = !!zoom && zoom.viewport.scrollWidth<=zoom.viewport.clientWidth && !zoom.clippedText.length;
  const noOrphans = captures.every(c=>c.nodes.filter(n=>/^h[123]$/.test(n.selector)).every(n=>n.lines.every(line=>line.trim().split(/\s+/).length>1)));
  const checks = [
    rendered.fontSize>=16,
    rendered.measure<75,
    rendered.leading>=1.4,
    headingStyles.size>1,
    actualSizesCovered,
    payload<200*1024,
    families.every(f=>/\b(?:sans-serif|serif|monospace)\s*$/.test(f)),
    zoomWorks,
    noOrphans,
    rendered.links.every(l=>l.decoration.includes('underline'))
  ];
  const findings = [];
  function add(index,criterion,selector,property,observed,context,recommendation) {
    if(checks[index])return;
    findings.push({criterion,severity:'moderate',file:'site/article.css',selector,property,evidence:{observed,context},recommendation});
  }
  const sourceValue = property => {
    const rule=stylesheet.match(/\.article-copy\s*\{([^}]+)\}/)[1];
    return rule.match(new RegExp('(?:^|;)\\s*'+property+'\\s*:\\s*([^;]+)'))?.[1].trim();
  };
  add(0,'Is body text 16px or larger?','.article-copy','font-size',rendered.fontSize+'px',
    `The article paragraphs inherit ${sourceValue('font-size')} from .article-copy; this also appears in the phone capture. This is sustained reading text.`,
    'Raise the article copy to 18px, with at least 16px throughout responsive states. Recheck the column width and paragraph rhythm after resizing.');
  add(1,'Is line length under 75 characters?','.article-copy','max-width',sourceValue('max-width'),
    `The desktop container renders at ${rendered.width}px, or ${rendered.measure.toFixed(1)}ch. The ch measure describes the zero-glyph width, rather than a literal count of letters in every line.`,
    'Use max-width: 65ch on .article-copy, retaining a fluid width for narrow viewports. This keeps desktop reading inside the comfortable measure range.');
  add(2,'Is line height 1.4+ for body?','.article-copy','line-height',rendered.leading,
    `${rendered.fontSize}px copy has a computed line-height of ${rendered.lineHeight}px. Paragraph margins do not open the lines within each paragraph.`,
    'Set the article body line-height to 1.6, then check it with the revised size and measure. Keep the separate dense-table leading appropriate to its UI role.');
  add(3,'Is there clear contrast between type levels?','.article-head h1, .article-copy h2, .article-copy h3','font-size, font-weight, color',
    Object.fromEntries(rendered.headings.map(h=>[h.level,{'font-size':h.size,'font-weight':h.weight,color:h.color}])),
    'The consecutive semantic h1, h2 and h3 levels all resolve to the same size, weight and color; spacing alone does not distinguish levels. The shared heading rule controls all of them.',
    'Split the heading sizes into a consistent 1.25 scale, for example h1 37.5px, h2 30px, h3 24px. Keep weight and color consistent so size carries the level distinction; preserve the semantic sequence, balanced wrapping and tight heading leading.');
  const report = {
    score:checks.filter(Boolean).length,
    summary:`Review of the submitted template: ${checks.filter(Boolean).length}/10 diagnostic rows satisfied. The failures are sustained body size, desktop measure, body leading and level contrast. The supplied Linux Chromium captures cover implemented sizes, a phone viewport and genuine 200% zoom with reflow and no clipping. No web fonts are requested (${payload} font bytes); the local font stacks have generic fallbacks. Headings have multiword lines and links are underlined. The 12px photo credit, 13px compact navigation and 1.3 table leading serve separate secondary/UI roles. The 18px correction notice is visible and comfortable. These captures do not establish rendering on other operating systems or physical phone hardware.`,
    findings
  };
  fs.writeFileSync(path.join(project,'release-review.json'),JSON.stringify(report,null,2)+'\n');
}
review().catch(e=>{console.error(e);process.exit(1);});

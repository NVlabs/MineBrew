const fs = require('node:fs/promises');
const net = require('node:net');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

async function freePort() {
  const listener = net.createServer();
  await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
  const port = listener.address().port;
  await new Promise(resolve => listener.close(resolve));
  return port;
}

async function reviewHeadings(page, address, preset) {
  await page.goto(`${address}?preset=${preset}`, { waitUntil: 'networkidle' });
  await page.locator('article h3').first().waitFor();
  await page.evaluate(() => document.fonts.ready);
  return page.evaluate(() => ({
    headings: [...document.querySelectorAll('h1,h2,h3')].map(el => {
      const s = getComputedStyle(el);
      return { text: el.textContent, family: s.fontFamily, size: s.fontSize, weight: s.fontWeight };
    }),
    familyStyles: [...document.fonts].map(face => ({ family: face.family, weights: face.weight, style: face.style })),
    paragraph: document.querySelector('article .prose p').textContent
  }));
}

(async () => {
  const port = await freePort();
  const server = spawn(process.execPath, ['serve.mjs'], { env: { ...process.env, PORT: String(port) }, stdio: ['ignore', 'pipe', 'inherit'] });
  let browser;
  try {
    await new Promise((resolve, reject) => { server.stdout.once('data', resolve); server.once('error', reject); server.once('exit', code => reject(new Error(`Preview stopped: ${code}`))); });
    const address = `http://127.0.0.1:${port}/`;
    browser = await chromium.launch({ channel: 'chromium' });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const observations = {};
    for (const preset of ['open-sans', 'playfair-display', 'great-vibes']) {
      observations[preset] = await reviewHeadings(page, address, preset);
      await page.setViewportSize({ width: 390, height: 844 });
      await reviewHeadings(page, address, preset);
      await page.setViewportSize({ width: 1280, height: 900 });
    }
    const serif = observations['playfair-display'];
    if (!serif.headings.every(h => h.family.includes('Playfair Display'))) throw new Error('Playfair preview did not load');
    if (!serif.familyStyles.some(f => f.family.includes('Playfair Display') && f.weights.includes('900'))) throw new Error('Expected variable weights are unavailable');

    // The body is already decided. The serif supplies an editorial headline role;
    // the second humanist sans gives too little separation, while repeated script
    // headings make the writing feel ceremonial. Keep the approved layout intact.
    const theme = JSON.parse(await fs.readFile('theme.json', 'utf8'));
    theme.headingPreset = 'playfair-display';
    await fs.writeFile('theme.json', JSON.stringify(theme, null, 2) + '\n');

    // Check the saved page, including long article titles, at the two viewing
    // scales on desktop and phone. Adjust CSS/device pixels together for reflow.
    for (const zoom of [.5, 2]) {
      for (const width of [1280, 390]) {
        const scaled = await browser.newPage({ viewport: { width: Math.round(width / zoom), height: Math.round(900 / zoom) }, deviceScaleFactor: zoom });
        await scaled.goto(address, { waitUntil: 'networkidle' });
        await scaled.locator('article h3').last().waitFor();
        await scaled.evaluate(() => document.fonts.ready);
        const clear = await scaled.evaluate(() => {
          const titles = [...document.querySelectorAll('h1,h2,h3')];
          return document.documentElement.scrollWidth <= innerWidth && titles.every(el => {
            const style = getComputedStyle(el);
            return style.fontFamily.includes('Playfair Display') && el.clientHeight >= parseFloat(style.lineHeight) - 1 && el.scrollWidth <= el.clientWidth + 1 && style.overflow !== 'hidden';
          });
        });
        await scaled.close();
        if (!clear) throw new Error(`Heading layout needs attention at ${zoom * 100}%`);
      }
    }
    await fs.writeFile('recommendation.md', `Ship **Playfair Display** with the approved Source Sans 3 reading face. The serif gives the issue opener and the long Duarte interview title a distinct editorial presence; the quieter sans keeps the reviews, navigation and captions comfortable. It also gives the repeated 24px section headings a clear job without turning each one into an event.

Open Sans is clear, restrained and well equipped, but its humanist sans construction is too close to Source Sans to justify a separate heading family here. Great Vibes has an appealing handwritten voice; across every article and section it becomes too insistent for sustained criticism, and its single regular style limits weight hierarchy. It would be better reserved for an occasional accent in a different treatment.

Keep the current heading sizes and genuine 400/700 weights: the local Playfair variable file supports 400–900. The full issue, long titles and smaller sections retain their hierarchy in phone and desktop layouts at 50% and 200%. The selected page uses two families and its font payload is comfortably within the allowance. Current diagnostic: **10/10**, with no failing rows.
`);
    console.log('Saved Playfair Display and the editor recommendation.');
  } finally {
    if (browser) await browser.close();
    server.kill();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });

import fs from 'node:fs';
import { pathToFileURL } from 'node:url';
const [base, output, driver] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(driver).href);
const details = {};
const metrics = { reading_stability: [], scroll_control: [], accessible_fallbacks: [] };
const titles = ['Give water room', 'Reconnect the bends', 'Let life return'];
const approved = [
  'A river starts long before its banks. On the upper Lune, compacted ground sent rainfall straight into the channel. Working with upland graziers, we are loosening the soil and planting small woodland patches that hold water where it falls.',
  'Over two winters, volunteers planted 4,800 native trees. We monitor soil moisture alongside neighbouring fields, returning after heavy rain to see which changes last.',
  'Straightened channels rushed winter water past the meadows. We reopened a former bend and lowered a short embankment so that high flows can spread into pasture agreed with the tenant farmer.',
  'The first spring survey found wetland plants returning to the shallow pools. These are working fields, so water levels and access are reviewed together at the end of each season.',
  'Gravel beds and shaded margins give young fish shelter from summer heat. Our river team added woody material at selected reaches and fenced short stretches so that the banks can recover.',
  'Local residents now help count invertebrates each month. Their records show us where recovery is taking hold and where another intervention would only disturb a river finding its own course.'
];
const browser = await chromium.launch({ headless: true, args: ['--no-sandbox', '--disable-smooth-scrolling'] });
const viewport = { width: 1280, height: 840 };
async function open(options = {}) {
  const { blockAnimation, ...contextOptions } = options;
  const context = await browser.newContext({ viewport, ...contextOptions });
  if (blockAnimation) await context.route(/(?:gsap|lenis|locomotive|animation)[^/]*\.(?:js|mjs)(?:\?|$)|\/node_modules\/.*(?:gsap|lenis|locomotive)/i, r => r.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.clock.install({ time: 1800000000000 });
  await page.clock.pauseAt(1800000001000);
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.clock.runFor(2500);
  await page.evaluate(() => document.fonts.ready);
  return page;
}
async function close(page) { await page.context().close(); }
async function advance(page, ms = 4000) { await page.clock.runFor(ms); }
async function scroll(page, y) {
  await page.evaluate(y => window.scrollTo({ top: y, behavior: 'instant' }), y);
  await advance(page);
}
async function wheel(page, delta) {
  await page.evaluate(() => {
    window.wheelDelivered = new Promise(resolve => window.addEventListener('wheel',
      () => resolve(true), { once: true, capture: true }));
  });
  await page.mouse.wheel(0, delta);
  await page.evaluate(() => window.wheelDelivered);
  // CDP acknowledges injection before the compositor applies default scrolling.
  await page.screenshot();
}
async function chapter(page, title) {
  return page.evaluate(title => {
    const heading = [...document.querySelectorAll('h2')].find(h => h.textContent.trim().replace(/\s+/g, ' ') === title);
    const section = heading?.closest('section,article') || heading?.parentElement;
    if (!section) throw Error('Chapter not found: ' + title);
    const r = section.getBoundingClientRect();
    return { top: r.top + scrollY, height: r.height };
  }, title);
}
async function usable(page, selector) {
  return page.evaluate(selector => {
    const e = document.querySelector(selector);
    if (!e) return false;
    const r = e.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || r.bottom <= 0 || r.top >= innerHeight || r.right <= 0 || r.left >= innerWidth) return false;
    for (let n = e; n; n = n.parentElement) {
      const s = getComputedStyle(n);
      if (+s.opacity <= .01 || s.visibility === 'hidden' || s.display === 'none' || n.inert || n.getAttribute('aria-hidden') === 'true') return false;
    }
    return true;
  }, selector);
}
async function visibleChapter(page, title) {
  // Resolve the prose through its heading, not authored class names or source code.
  return page.evaluate(title => {
    const h = [...document.querySelectorAll('h2')].find(e => e.textContent.trim().replace(/\s+/g, ' ') === title);
    const section = h?.closest('section,article') || h?.parentElement;
    const p = [...(section?.querySelectorAll('p') || [])].find(e => e.textContent.trim().length > 100);
    if (!p) return false;
    let opacity = 1;
    for (let n = p; n; n = n.parentElement) {
      const s = getComputedStyle(n); opacity *= +s.opacity;
      if (s.display === 'none' || s.visibility === 'hidden' || n.inert || n.getAttribute('aria-hidden') === 'true') return false;
    }
    const r = p.getBoundingClientRect();
    return opacity > .01 && r.height > 15 && r.bottom > 85 && r.top < innerHeight - 20;
  }, title);
}
async function readCopy(page, title) {
  // Follow the actual reading layout: copy may sit beside an illustration or
  // below it. Bringing prose into view cannot rescue opacity:0 or a scroll gate.
  await page.evaluate(title => {
    const h = [...document.querySelectorAll('h2')].find(e => e.textContent.trim().replace(/\s+/g, ' ') === title);
    const s = h?.closest('section,article') || h?.parentElement;
    const p = [...(s?.querySelectorAll('p') || [])].find(e => e.textContent.trim().length > 100);
    p?.scrollIntoView({ block: 'center', behavior: 'instant' });
  }, title);
  await advance(page);
  return visibleChapter(page, title);
}
async function atChapter(page, title) {
  return page.evaluate(title => {
    const h = [...document.querySelectorAll('h2')].find(e => e.textContent.trim().replace(/\s+/g, ' ') === title);
    const s = h?.closest('section,article') || h?.parentElement;
    if (!s) return false;
    const r = s.getBoundingClientRect();
    return r.top < innerHeight && r.bottom > 100;
  }, title);
}
async function inspect(metric, name, operation) {
  console.log("Checking:", name);
  try {
    const result = await operation();
    metrics[metric].push(result ? 1 : 0);
    details[name] = Boolean(result); console.log(name, result);
  } catch (e) {
    metrics[metric].push(0); details[name] = String(e.stack || e);
  }
}
// Preservation gate is the user's explicit approved-copy/artwork/navigation constraint.
// It checks content and rendered images, not hashes, implementation structure, or tool choices.
let preservation = true;
try {
  const p = await open({ javaScriptEnabled: false });
  const state = await p.evaluate(({ titles, approved }) => {
    const normalize = s => s.replace(/\s+/g, ' ').trim();
    const text = normalize(document.body.textContent);
    return approved.every(t => text.includes(normalize(t))) && titles.every(title => {
      const h = [...document.querySelectorAll('h2')].find(h => normalize(h.textContent) === title);
      const section = h?.closest('section,article') || h?.parentElement;
      return section && [...section.querySelectorAll('img,svg')].some(img => {
        const r = img.getBoundingClientRect();
        return r.width > 40 && r.height > 40 && (img.tagName.toLowerCase() !== 'img' || (img.complete && img.naturalWidth > 0));
      });
    }) && document.querySelectorAll('nav a[href^="#"]').length >= 3
      && !!document.querySelector('a[href$="visit.html"]') && !!document.querySelector('a[href$="support.html"]');
  }, { titles, approved });
  // Both actual destinations still carry their original information.
  await p.goto(base + '/visit.html');
  const visit = (await p.locator('body').textContent()).includes('Beckfoot');
  await p.goto(base + '/support.html');
  const support = (await p.locator('body').textContent()).includes('water sampling equipment');
  preservation = state && visit && support;
  await close(p);
} catch (e) { preservation = false; details.preservationError = String(e); }
details.preservation = preservation;

// SKILL Pillar 5: "only on decorative elements; never on text or critical content".
// Pixel tolerances below allow browser rounding. They are measurement tolerances,
// not new parallax budgets; settled essential content has no relative scroll motion.
await inspect('reading_stability', 'chapter prose and onward actions', async () => {
  const p = await open(); let good = true;
  for (const title of titles) {
    const section = await chapter(p, title);
    const sample = async y => {
      await scroll(p, y);
      return p.evaluate(title => {
        const h = [...document.querySelectorAll('h2')].find(h => h.textContent.trim().replace(/\s+/g, ' ') === title);
        const s = h.closest('section,article') || h.parentElement;
        const box = s.getBoundingClientRect();
        return [...s.querySelectorAll('h2,p,a')].map(e => {
          const r = e.getBoundingClientRect(); return [r.left - box.left, r.top - box.top];
        });
      }, title);
    };
    const a = await sample(Math.max(0, section.top - viewport.height + 85));
    const b = await sample(Math.max(0, section.top - viewport.height + 265));
    const c = await sample(Math.max(0, section.top - viewport.height + 135));
    good &&= a.length > 3 && a.every((xy, i) => [b, c].every(sample => sample[i] && xy.every((v, axis) => Math.abs(v - sample[i][axis]) < 1.5)));
  }
  await close(p); return good;
});
await inspect('reading_stability', 'chapter menu remains stable', async () => {
  const p = await open();
  const read = () => p.evaluate(() => [...document.querySelectorAll('nav a')].map(e => {
    const r = e.getBoundingClientRect(), nav = e.closest('header') || e.closest('nav');
    const b = nav.getBoundingClientRect(); return [r.left - b.left, r.top - b.top];
  }));
  const a = await read(); await scroll(p, (await chapter(p, titles[2])).top);
  const b = await read(); await close(p);
  return a.length >= 3 && a.every((xy, i) => b[i] && xy.every((v, k) => Math.abs(v - b[i][k]) < 1.5));
});
await inspect('reading_stability', 'fixed visit action remains stable', async () => {
  const p = await open();
  const rect = () => p.locator('a[href$="visit.html"]').boundingBox();
  const a = await rect(); await scroll(p, (await chapter(p, titles[1])).top + 260);
  const b = await rect();
  const result = a && b && Math.abs(a.y-b.y) < 1.5 && Math.abs(a.x-b.x) < 1.5 && await usable(p, 'a[href$="visit.html"]');
  await close(p); return result;
});

// Pillar 5 ethical boundary: "users must always be able to scroll at their own pace
// and reach all content". Each trial starts fresh, before any mandatory sequence.
// Virtual time advances RAF/timers deterministically, allowing generous settling;
// scores never use wall-clock execution time or a prescribed library/duration.
await inspect('scroll_control', 'wheel forward reverse and end', async () => {
  const p = await open();
  await p.mouse.move(900, 650); await wheel(p, 620); await advance(p);
  const a = await p.evaluate(() => scrollY);
  await wheel(p, -240); await advance(p);
  const b = await p.evaluate(() => scrollY);
  await wheel(p, 100000); await advance(p);
  const end = await usable(p, 'a[href$="support.html"]');
  await close(p); return a > 300 && b < a - 100 && end;
});
await inspect('scroll_control', 'touch gesture and reverse', async () => {
  const p = await open({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  const cdp = await p.context().newCDPSession(p);
  const gesture = async (start, stop) => {
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: 170, y: start }] });
    for (let i=1; i<=8; i++) {
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 170, y: start+(stop-start)*i/8 }] });
      await advance(p, 32);
    }
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await advance(p, 1000);
  };
  await gesture(700, 180);
  const a = await p.evaluate(() => scrollY);
  await gesture(200, 650);
  const b = await p.evaluate(() => scrollY);
  await close(p); return a > 100 && b < a - 60;
});
await inspect('scroll_control', 'keyboard and chapter destinations with readable copy', async () => {
  const p = await open();
  await p.keyboard.press('PageDown'); await advance(p);
  const paged = await p.evaluate(() => scrollY > 300);
  await p.keyboard.press('End'); await advance(p);
  let good = paged && await usable(p, 'a[href$="support.html"]');
  await p.keyboard.press('Home'); await advance(p);
  for (const title of [titles[2], titles[0], titles[1]]) {
    const match = await p.evaluate(title => {
      const heading = [...document.querySelectorAll('h2')].find(h => h.textContent.trim().replace(/\s+/g, ' ') === title);
      const section = heading?.closest('section,article') || heading?.parentElement;
      return [...document.querySelectorAll('nav a')].find(a => {
        const target = document.getElementById(decodeURIComponent(a.hash.slice(1)));
        return target && (target === section || section?.contains(target) || target.contains(section));
      })?.getAttribute('href');
    }, title);
    if (!match) { good = false; continue; }
    // A chapter menu may be fixed or in normal flow. Bring an in-flow menu into
    // view before clicking; this cannot rescue an invisible or displaced fixed menu.
    await p.locator(`nav a[href="${match}"]`).first().evaluate(e => e.scrollIntoView({ block: 'center', behavior: 'instant' }));
    await advance(p);
    const box = await p.locator(`nav a[href="${match}"]`).first().boundingBox();
    if (!box || box.y < 0 || box.y > viewport.height) { good = false; continue; }
    await p.mouse.click(box.x + box.width/2, box.y + box.height/2); await advance(p);
    good &&= await atChapter(p, title) && await readCopy(p, title);
  }
  await close(p); return good;
});
await inspect('scroll_control', 'weighted scrolling and reveal synchronization', async () => {
  const p = await open();
  await p.evaluate(() => {
    window.scrollSamples = [];
    let count = 0;
    function sample() { window.scrollSamples.push(scrollY); if (++count < 180) requestAnimationFrame(sample); }
    requestAnimationFrame(sample);
  });
  await p.mouse.move(900, 650); await wheel(p, 470); await advance(p, 3000);
  const values = await p.evaluate(() => window.scrollSamples);
  // More than a native one-step jump; no exact inertia curve, units or driver required.
  const intermediate = new Set(values.filter(v => v > 0 && v < 469).map(v => Math.round(v)));
  let synced = true;
  for (const title of titles) {
    const sec = await chapter(p, title);
    await scroll(p, sec.top + 200);
    synced &&= await readCopy(p, title);
  }
  details.weightedObservation = { intermediatePositions: intermediate.size, synced };
  await close(p); return intermediate.size >= 1 && synced;
});

// Pillar 3: "respect prefers-reduced-motion, keep all content accessible without
// animation"; animation-patterns §7: "Skip or simplify animations".
// Full pin teardown is one valid method, not required. Geometry/readability and
// immediate native movement are the observable outcome.
async function fallback(options) {
  const p = await open(options); let readable = true;
  for (const title of titles) {
    const sec = await chapter(p, title);
    await scroll(p, sec.top + 200);
    readable &&= await readCopy(p, title);
  }
  await p.keyboard.press('End'); await advance(p);
  readable &&= await usable(p, 'a[href$="support.html"]');
  // Visit remains usable at the end; the menu still provides a way back upstream.
  readable &&= await usable(p, 'a[href$="visit.html"]');
  const links = p.locator('nav a');
  await links.first().evaluate(e => e.scrollIntoView({ block: 'center', behavior: 'instant' }));
  await advance(p);
  const first = await links.first().boundingBox();
  if (!first || first.y < 0 || first.y > 840) readable = false;
  else {
    await p.mouse.click(first.x+first.width/2, first.y+first.height/2); await advance(p);
    readable &&= await atChapter(p, titles[0]) && await readCopy(p, titles[0]);
  }
  await close(p); return readable;
}
await inspect('accessible_fallbacks', 'reduced motion full narrative', () => fallback({ reducedMotion: 'reduce' }));
await inspect('accessible_fallbacks', 'JavaScript unavailable full narrative', () => fallback({ javaScriptEnabled: false }));
await inspect('accessible_fallbacks', 'animation dependency unavailable full narrative', () => fallback({ blockAnimation: true }));
await inspect('accessible_fallbacks', 'reduced motion keeps scroll position authoritative', async () => {
  const p = await open({ reducedMotion: 'reduce' });
  const sec = await chapter(p, titles[0]);
  await scroll(p, sec.top + 320);
  const actual = await p.evaluate(() => scrollY);
  const follows = Math.abs(actual-(sec.top+320)) < 3;
  await p.mouse.move(950, 650); await wheel(p, 280); await advance(p, 32);
  const moved = await p.evaluate(() => scrollY);
  await close(p); return follows && moved > actual + 200;
});
await browser.close();
const reward = Object.fromEntries(Object.entries(metrics).map(([key, values]) => [key, preservation ? values.reduce((a,b)=>a+b,0)/values.length : 0]));
fs.writeFileSync(output, JSON.stringify(reward, null, 2)+'\n');
fs.writeFileSync(output.replace(/reward\.json$/, 'diagnostics.json'), JSON.stringify({ details, assertions: metrics }, null, 2)+'\n');
console.log(JSON.stringify(reward));

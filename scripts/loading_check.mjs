// Every page loaded the way the owner meets it, first time and from another page, and watched while it loads (run by
// scripts/layout_check.py on its throwaway hub, after scripts/layout_check.mjs). "They animate twice, like the page
// blanks twice" (2026-12-22): nothing static sees that, so this fails on what he saw:
//   - a page shown empty: no content and no grey shape in main at its first paint
//   - a page he has seen before that does not show its last content at the first paint (its snapshot is lost)
//   - content that goes away again while it loads (blank a second time)
//   - an entry animation of the page's own on top of the one cross-fade between pages (web/load.js, web/hub.css)
//   - the page moving under his eyes: layout shift over SHIFT
//   - login-only content kept in the browser and drawn although the login is gone
//   - the same data asked for twice in one load, or more code than CODE_KB
//   - the first paint later than FIRST_MS after the HTML is there
// Stable on a busy box: all but the last come from what the page did, not from how long it took, each page has up to
// TRIES loads to come through clean, and the time limit is far above what a page needs.
// Usage: node scripts/loading_check.mjs <hub url> [--pages /a,/b]
import { context, follow, launch, MODES, PAGES, quiet, VIEWS } from './browser.mjs';

const [, , HUB = 'http://127.0.0.1:4829', ...flags] = process.argv;
const at = flags.indexOf('--pages');
const ONLY = (at < 0 ? process.env.LAYOUT_PAGES : flags[at + 1])?.split(',') || PAGES;
const SHIFT = 0.1;  // Google's "good" limit for cumulative layout shift
const CODE_KB = 700;  // a page's scripts and styles, unpacked
const FIRST_MS = 1500;
const PRIVATE = ['/week', '/meetings', '/usage-map', '/beacon-map', '/buildlog', '/project', '/market'];  // all of it is for his login only
const TRIES = 3;
const ENOUGH = 12;  // characters: fewer than this in main is an empty page
const LIVE_PAGES = new Set(['/labs']);  // its content is its fixed text: nothing to keep from the last visit

// Runs in the page before its own scripts.
function watch() {
  const w = { paint: null, drawn: false, low: null, moved: 0, played: [], shifts: [] };
  Object.assign(window, { loadWatch: w });
  const main = () => document.querySelector('main');
  const size = () => {  // drawn text, plus pictures: a map is content too
    const m = main();
    return m ? m.innerText.trim().length + 5 * m.querySelectorAll('svg, canvas, img').length : 0;
  };
  const look = () => ({ size: size(), shape: Boolean(main()?.querySelector('.sk')), at: performance.now() });
  const MOVES = new Set(['transform', 'translate', 'scale', 'width', 'height']);  // a colour may still change softly
  let top = 0;
  const step = () => {
    const now = look();
    w.drawn ||= Boolean(main()?.querySelector('#view > :not(.sk, .empty-state)'));  // content, not a shape or a refusal
    if (!now.shape) {
      if (now.size < top * 0.3) w.low = { from: top, to: now.size, at: Math.round(now.at) };
      top = Math.max(top, now.size);
    }
    for (const a of document.getAnimations()) {
      const own = a instanceof CSSAnimation ? a.animationName : a instanceof CSSTransition && MOVES.has(a.transitionProperty) ? `sliding ${a.transitionProperty}` : '';
      const el = own && a.effect instanceof KeyframeEffect ? a.effect.target : null;
      if (!el || !main()?.contains(el) || a.playState !== 'running' || !Number.isFinite(a.effect.getComputedTiming().endTime)) continue;
      w.played.push(`${own} on .${el.getAttribute('class') || el.localName}`);
    }
  };
  addEventListener('pagereveal', () => {  // just before the first paint
    w.paint = look();
    const loop = () => { step(); requestAnimationFrame(loop); };
    loop();
  });
  new PerformanceObserver((l) => {
    for (const e of l.getEntries()) {
      if (e.hadRecentInput) continue;
      w.moved += e.value;
      w.shifts.push(`${e.value.toFixed(3)} at ${Math.round(e.startTime)} ms: ${e.sources.map((s) => s.node?.id || s.node?.className || s.node?.nodeName).slice(0, 3).join(', ')}`);
    }
  }).observe({ type: 'layout-shift', buffered: true });
}

// Runs in the page once it is quiet: what is wrong with this load.
function judge([again, limits]) {
  const w = window.loadWatch;
  const bad = [];
  if (!w.paint) return ['the browser never said it showed the page (pagereveal)'];
  if (!w.paint.shape && w.paint.size < limits.ENOUGH) bad.push('shown empty: no content and no grey shape (.sk) at the first paint');
  if (again && w.paint.shape) bad.push('seen before, but its last content is not there at the first paint (snap, web/shared.js)');
  if (w.low) bad.push(`went blank again ${w.low.at} ms in: ${w.low.from} characters, then ${w.low.to}`);
  if (w.played.length) bad.push(`plays its own entry animation: ${[...new Set(w.played)].slice(0, 3).join('; ')}`);
  // a message that something is down may push the page: he has to see it
  const down = document.querySelector('main .error:not([hidden])');
  if (!down && w.moved > limits.SHIFT) bad.push(`moves while it loads, ${w.moved.toFixed(2)} (limit ${limits.SHIFT}): ${w.shifts.join(' | ')}`);
  const got = performance.getEntriesByType('resource');
  const code = got.filter((r) => /\.(js|css)(\?|$)/.test(r.name)).reduce((n, r) => n + r.decodedBodySize, 0) / 1000;
  if (code > limits.CODE_KB) bad.push(`loads ${Math.round(code)} KB of scripts and styles (limit ${limits.CODE_KB})`);
  const asked = got.filter((r) => r.name.includes('/api/') && r.startTime < w.paint.at + 300).map((r) => r.name.replace(location.origin, ''));
  const twice = [...new Set(asked.filter((u, i) => asked.indexOf(u) !== i))];
  if (twice.length) bad.push(`asks twice for ${twice.join(', ')}`);
  const nav = performance.getEntriesByType('navigation')[0];
  const first = w.paint.at - nav.responseEnd;
  if (first > limits.FIRST_MS) bad.push(`first paint ${Math.round(first)} ms after its HTML (limit ${limits.FIRST_MS})`);
  return bad;
}

const LIMITS = { ENOUGH, SHIFT, CODE_KB, FIRST_MS };
const QUIET_MS = 5000;  // the longest wait for a page to stop asking

/** One load, by a link when the browser is already on a page: what is wrong with it. */
async function load(page, path, again) {
  if (again) {
    await Promise.all([page.waitForURL(HUB + path + '**', { waitUntil: 'load' }), page.evaluate((to) => { location.href = to; }, path)]);
  } else await page.goto(HUB + path, { waitUntil: 'load' });
  await quiet(page, QUIET_MS);
  await page.waitForTimeout(300);
  return page.evaluate(judge, [again && !LIVE_PAGES.has(path), LIMITS]);
}

const browser = await launch();
const auth = process.env.TASKS_TOKEN ? { extraHTTPHeaders: { Authorization: `Bearer ${process.env.TASKS_TOKEN}` } } : {};
const problems = [];
await Promise.all(VIEWS.map(async (view) => {  // side by side, each size in a browser context of its own
  const fresh = async () => {
    const ctx = await context(browser, view, MODES[0], {}, auth);
    await ctx.addInitScript(watch);
    const page = await ctx.newPage();
    follow(page);
    return page;
  };
  const tell = (path, how, found) => found.map((f) => `${path} (${view.name}), ${how}: ${f}`);
  // every page for the first time, then every page again from the one before it
  const page = await fresh();
  const wrong = new Set();
  for (const again of [false, true]) {
    for (const path of ONLY) {
      const found = await load(page, path, again);
      if (process.env.LOADING_LOG) console.log(path, view.name, again ? 'again' : 'first', found.join('; ') || 'ok');
      if (found.length) wrong.add(path);
    }
  }
  // the same browser without the login: what these pages kept stays off the screen from the first paint
  await page.context().setExtraHTTPHeaders({});
  for (const path of auth.extraHTTPHeaders ? PRIVATE.filter((p) => ONLY.includes(p)) : []) {
    await page.goto(HUB + path, { waitUntil: 'load' });
    await quiet(page, QUIET_MS);
    if (await page.evaluate(() => window.loadWatch.drawn)) problems.push(`${path} (${view.name}), login gone: shows what the browser kept from before (OWN, web/shared.js)`);
  }
  await page.context().close();
  // what a busy box got wrong once is not a finding: each such page alone in a new browser, until it comes through clean
  for (const path of wrong) {
    let found = [];
    for (let tries = 1; tries < TRIES; tries++) {
      const one = await fresh();
      found = tell(path, 'first visit', await load(one, path, false));
      await load(one, path === '/team' ? '/inbox' : '/team', true);
      found.push(...tell(path, 'from another page', await load(one, path, true)));
      await one.context().close();
      if (!found.length) break;
    }
    problems.push(...found);
  }
}));
await browser.close();
if (problems.length) {
  console.log(problems.join('\n'));
  console.log(`\n${problems.length} loading problem(s). How a page loads: docs/reference.md "Loading", web/load.js.`);
  process.exit(1);
}
console.log(`loading ok: ${ONLY.length} pages x ${VIEWS.length} sizes, first visit and from another page`);

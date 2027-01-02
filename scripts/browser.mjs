// What the page checks share: the pages, the sizes and looks they are drawn at, and the browser that draws them.
// Used by scripts/layout_check.mjs (the rules) and scripts/ui_states.mjs (the pictures the AI reviewer reads).
import { execSync } from 'node:child_process';
import { createRequire } from 'node:module';

export const PAGES = ['/team', '/journey', '/factory', '/week', '/tasks', '/decisions', '/inbox', '/outreach', '/knowledge', '/usage', '/machines', '/ai',
  '/power', '/buildlog', '/labs', '/rank', '/usage-map', '/map', '/beacon-map', '/meetings', '/events', '/clients', '/demos', '/today', '/market', '/project'];
export const VIEWS = [
  { name: 'phone', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 },
  { name: 'desktop', viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 },
];
export const MODES = [{ theme: 'night', lang: 'en' }];  // one theme since the 2026-12-21 redesign

function playwright() {
  // Sonar S4036 (NOSONAR below): local dev helper: finds the operator's own global npm on their PATH
  for (const root of [process.cwd() + '/', execSync('npm root -g').toString().trim() + '/']) {  // NOSONAR
    for (const name of ['playwright-core', 'playwright']) {
      try { return createRequire(root)(name); } catch { /* next */ }
    }
  }
  throw new Error('playwright-core is not installed: npm ci --ignore-scripts');
}

/** Google Chrome when the box has it ($CHROME), else Playwright's own Chromium; flat text rendering on every box. */
export function launch() {
  return playwright().chromium.launch({
    executablePath: process.env.CHROME || undefined,
    args: ['--font-render-hinting=none', '--disable-lcd-text', '--hide-scrollbars'],
  });
}

/** A browser context in one size and look, with the hub's own settings already stored. */
export async function context(browser, view, mode, extra = {}, options = {}) {
  const ctx = await browser.newContext({ ...view, locale: 'en-US', ...options });
  await ctx.addInitScript(([, store]) => {
    try {
      for (const [k, v] of Object.entries(store)) localStorage.setItem(k, v);
    } catch { /* blocked */ }
  }, [mode, extra]);
  return ctx;
}

// A request the page keeps open for as long as it is shown (Labs waits on a speaker box's talk): never waited for.
const OPEN_ENDED = ['/api/talk/mirror'];
const RETRIED = new Set([502, 503, 504]);  // web/shared.js ask() asks these again after 1.5 s
const asked = new WeakMap();  // page -> its requests still on their way, and until when the last one keeps it busy

/** Follows what a page asks for, from before its first load: quiet() reads it. */
export function follow(page) {
  if (asked.has(page)) return;
  const w = { going: new Set(), until: 0 };
  const over = (r, still = 500) => { if (w.going.delete(r)) w.until = Math.max(w.until, Date.now() + still); };
  page.on('request', (r) => {
    if (OPEN_ENDED.includes(new URL(r.url()).pathname)) return;
    if (r.isNavigationRequest() && r.frame() === page.mainFrame()) w.going.clear();  // what the page before asked for
    w.going.add(r);
  });
  // an error is over with its headers: Chrome never says "finished" for one whose body the page leaves unread
  page.on('response', (r) => { if (r.status() >= 400) over(r.request(), RETRIED.has(r.status()) ? 2000 : 500); });
  page.on('requestfinished', (r) => over(r));
  page.on('requestfailed', (r) => over(r));
  asked.set(page, w);
}

/**
 * Waits until a followed page has asked for nothing for half a second, `most` ms at the longest. Not Playwright's
 * `networkidle`: that never comes on a page with an open-ended request or an unread error, and it waited its full
 * 20 s on Labs and Power at every look (most of the check's 10 minutes, 2026-12-24).
 */
export async function quiet(page, most = 20000) {
  const w = asked.get(page);
  const end = Date.now() + most;
  while (w.going.size || Date.now() < w.until) {
    if (Date.now() > end) {  // said aloud, so the next page that never goes quiet is not paid for unseen
      const on = [...w.going].map((r) => new URL(r.url()).pathname).join(', ') || 'it keeps asking';
      console.log(`note: ${new URL(page.url()).pathname} was not quiet after ${most / 1000} s: ${on}`);
      return;
    }
    await page.waitForTimeout(50);
  }
}

/** Goes somewhere (`go`: a goto or a reload) and waits until the page is quiet; a slow load is measured as it stands. */
export async function settled(page, go) {
  follow(page);
  const got = await go({ waitUntil: 'load', timeout: 20000 }).catch(() => page.waitForLoadState('load'));
  await quiet(page);
  return got;
}

/** Opens a page and waits until it has settled; a page may reload itself once (a new service worker after a deploy). */
export async function open(page, url) {
  for (let tries = 1; ; tries++) {
    try {
      const resp = await settled(page, (o) => page.goto(url, o));
      // the hub restarting (a deploy at night) answers with an error page: try again rather than raise a false alarm
      if (resp && !resp.ok()) throw new Error(`${url} answered ${resp.status()}`);
      await page.evaluate(() => document.fonts.ready);
      // a picture or a measure taken while something still flies in shows it half-way: the Machines map draws its
      // boxes out from the middle for 2.6 s, and the AI reviewer read that as boxes missing and labels too small
      await page.evaluate(() => Promise.race([
        Promise.all(document.getAnimations().filter((a) => Number.isFinite(a.effect?.getComputedTiming().endTime))
          .map((a) => a.finished.catch(() => null))),
        new Promise((done) => { setTimeout(done, 5000); })]));
      return;
    } catch (e) {
      if (tries === 3) throw e;
      await page.waitForTimeout(4000);
    }
  }
}

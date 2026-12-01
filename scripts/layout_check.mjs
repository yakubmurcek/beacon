// Every page drawn in a real browser, the way the owner sees it, and measured (run by scripts/layout_check.py).
//
// Static tests can't see a layout: the Decisions badge stretched to a wide pill on Inbox only while it carried a
// short-lived class after a new decision arrived (2026-11-24). So this draws each page at phone and desktop width,
// in both themes and both languages, forces those short-lived states, and fails on what a person would notice:
//   - the shared header is a different size or place on one page than on the others
//   - a pill (badge, count) wider or taller than its text needs
//   - the page wider than the screen (sideways scroll)
//   - text drawn in a system font, which differs per device (the Mac, the iPhone, this box), so wrapping does too
//   - a word a program leaks when a value is missing: null, undefined, NaN, [object Object] (Outreach showed
//     "nullnull" where two empty strips were appended, found by the AI UI reviewer, 2026-11-24)
//   - a progress bar that disagrees with the "3 of 9" counter beside it (the Decisions bar sat at 57% on
//     "1 of 9": it counted answered cards while the counter said where he was, 2026-11-24)
//   - the feedback pen's picture drawing a pinned part (the header, the phone's tab bar) somewhere else than the
//     page shows it once he has scrolled (the header was missing from the picture in the night theme, task 1964)
// Usage: node scripts/layout_check.mjs <hub url> [--shots DIR]
import { mkdirSync, readFileSync } from 'node:fs';
import { context, launch, MODES, open, PAGES, VIEWS } from './browser.mjs';

const [, , HUB = 'http://127.0.0.1:4829', flag, SHOTS] = process.argv;
const PEN_PAGE = '/tasks';  // the pen's picture is checked on one page: its copy is made by the shell, the same everywhere
const COUNT = '188';  // a three-digit count: the widest the badge gets
// the classes the shell adds at run time (the badge's pulse after a new decision): forced on, as they happen live
const LIVE = [...readFileSync(new URL('../web/hub.js', import.meta.url), 'utf8')
  .matchAll(/badge\.classList\.add\(\s*['"]([\w-]+)['"]/g)].map((m) => m[1]);

// Runs in the page: the boxes of the shared header, its pills, sideways scroll.
function measure([count, live]) {
  const badge = document.getElementById('hub-decisions-badge');
  if (badge) {
    badge.textContent = count;
    badge.classList.add(...live);  // the pulse after a new decision, the state that broke on Inbox
    for (const a of badge.getAnimations()) a.finish();
  }
  const box = (el) => { const r = el.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]; };
  const header = {};
  const brand = document.querySelector('.top .brand');
  if (brand) header.brand = box(brand);
  for (const a of document.querySelectorAll('.apps .app')) header['tab ' + a.dataset.app] = box(a).slice(2);  // size only: x moves with the page's own tools
  if (badge) header.badge = box(badge).slice(2);
  const pills = [];
  for (const el of document.querySelectorAll('header .badge, header .count')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !el.textContent.trim()) continue;
    const range = document.createRange(); range.selectNodeContents(el);
    const text = range.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const need = Math.max(text.width + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight), parseFloat(cs.minWidth) || 0);
    if (r.width > need + 3 || r.height > text.height + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + 3) {
      pills.push(`"${el.textContent.trim()}" is ${Math.round(r.width)}x${Math.round(r.height)}px, its text needs ${Math.round(need)}px wide`);
    }
  }
  // a bar (one filled child) and the nearest "N of M" / "N z M" before it must say the same thing
  const bars = [];
  for (const bar of document.querySelectorAll('[class*="progress"]')) {
    const fill = bar.children.length === 1 ? bar.firstElementChild : null;
    const full = bar.getBoundingClientRect().width;
    if (!fill || !full) continue;
    let near = bar.previousElementSibling;
    let m = null;
    for (let k = 0; near && k < 2 && !m; k++, near = near.previousElementSibling) {
      const texts = document.createTreeWalker(near, NodeFilter.SHOW_TEXT);  // node by node: a chip's count must not glue on
      while (!m && texts.nextNode()) m = texts.currentNode.nodeValue.match(/^\s*(\d+)\s+(?:of|z)\s+(\d+)/);
    }
    if (!m) continue;
    const said = Number(m[1]) / Number(m[2]);
    const drawn = fill.getBoundingClientRect().width / full;
    if (Math.abs(said - drawn) > 0.04) bars.push(`the bar is ${Math.round(drawn * 100)}% full beside "${m[0]}" (${Math.round(said * 100)}%)`);
  }
  const leaks = [];
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const t = texts.currentNode;
    const el = t.parentElement;
    if (!el || el.closest('script, style, code, pre, textarea') || !el.getClientRects().length) continue;
    const m = t.nodeValue.match(/(?<![A-Za-z])(?:null|undefined|NaN)+(?![a-z])|\[object Object\]/);
    if (m) leaks.push(`"${t.nodeValue.trim().slice(0, 60)}" in ${el.localName}${el.getAttribute('class') ? '.' + el.getAttribute('class').split(' ')[0] : ''}`);
  }
  return { header, pills, bars, leaks, overflow: document.documentElement.scrollWidth - innerWidth };
}

// Runs in the page, scrolled: the pen's copy of the page (web/feedback.js), laid out by itself the way its picture
// is drawn, must hold every pinned part where the window shows it.
async function penCopy(scroll) {
  if (!window.hubFeedback) return ['the feedback pen is not on this page'];
  const room = document.body.appendChild(document.createElement('div'));  // any page scrolls, however little the demo data
  room.style.height = innerHeight + scroll + 'px';
  scrollTo(0, scroll);
  await new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
  const box = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); };
  const pinned = [...document.querySelectorAll('body *')].filter((el) => {
    const cs = getComputedStyle(el);  // a canvas is copied as a picture without its attributes: no way to find it again
    return ['fixed', 'sticky'].includes(cs.position) && el.localName !== 'canvas' && el.getClientRects().length
      && cs.visibility !== 'hidden' && !el.closest('.fb-toggle,.fb,.fb-toast');
  }).filter((el, _, all) => !all.some((o) => o !== el && o.contains(el)));
  const on = pinned.map((el, i) => { el.dataset.lcPin = String(i); return box(el); });
  const frame = document.createElement('iframe');
  const bad = [];
  try {
    if (scrollY !== scroll) return [`the page did not scroll to ${scroll}px`];
    if (!pinned.length) return ['the page has no pinned part (header, tab bar) to check'];
    const svg = await window.hubFeedback.copy();
    frame.style.cssText = `position:fixed;left:0;top:0;width:${innerWidth}px;height:${innerHeight}px;border:0;opacity:0;pointer-events:none`;
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], { type: 'image/svg+xml' }));
    await new Promise((ok, no) => {  // an iframe has no error event: a copy that never loads must not hang the check
      frame.onload = ok; setTimeout(() => no(new Error('the copy did not load in 10 s')), 10000);
      frame.src = url; document.body.appendChild(frame);
    });
    URL.revokeObjectURL(url);
    pinned.forEach((el, i) => {
      const copy = frame.contentDocument.querySelector(`[data-lc-pin="${i}"]`);
      const name = el.localName + (el.classList[0] ? '.' + el.classList[0] : '');
      if (!copy) { bad.push(`${name} is missing`); return; }
      const got = box(copy);
      if (got.some((v, k) => Math.abs(v - on[i][k]) > 2)) bad.push(`${name} is at ${got.join(',')}, on the page at ${on[i].join(',')}`);
    });
  } finally {
    frame.remove(); room.remove();
    pinned.forEach((el) => { delete el.dataset.lcPin; });
    scrollTo(0, 0);
  }
  return bad;
}

async function systemFonts(page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('DOM.enable'); await cdp.send('CSS.enable');
  const { root } = await cdp.send('DOM.getDocument', { depth: -1 });
  const { nodeIds } = await cdp.send('DOM.querySelectorAll', { nodeId: root.nodeId, selector: 'body *' });
  const found = new Map();
  for (const id of nodeIds) {
    let fonts;
    try { ({ fonts } = await cdp.send('CSS.getPlatformFontsForNode', { nodeId: id })); } catch { continue; }
    for (const f of fonts) {
      if (f.isCustomFont || /emoji/i.test(f.familyName)) continue;
      const { node } = await cdp.send('DOM.describeNode', { nodeId: id, depth: 1 });
      const cls = (node.attributes || []).find((_, i, a) => a[i - 1] === 'class') || '';
      const text = (node.children || []).filter((c) => c.nodeType === 3).map((c) => c.nodeValue).join('').trim();
      const odd = [...new Set(text)].filter((c) => c.codePointAt(0) > 0x7e).join('');
      // emoji are drawn by each device's emoji font anyway (Apple there, Noto here); no text: generated or blank
      if (!text || (odd && [...odd].every((c) => /\p{Extended_Pictographic}/u.test(c)))) continue;
      const where = node.localName + (cls ? '.' + cls.trim().split(/\s+/).slice(0, 2).join('.') : '')
        + ` (${f.familyName}: "${odd || text.slice(0, 24)}")`;
      found.set(where, (found.get(where) || 0) + f.glyphCount);
    }
  }
  return found;
}

if (!LIVE.length) throw new Error('no run-time badge class found in web/hub.js: update LIVE in this script');
const browser = await launch();
const problems = [];
if (flag === '--shots') mkdirSync(SHOTS, { recursive: true });
for (const view of VIEWS) {
  for (const mode of MODES) {
    const ctx = await context(browser, view, mode, { 'hub.decisionsOpen': COUNT });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    const seen = [];
    for (const path of PAGES) {
      const label = `${path} (${view.name}, ${mode.theme}, ${mode.lang})`;
      let m;
      for (let tries = 1; !m; tries++) {  // the page may reload itself mid-measure (an app update after a deploy)
        try { await open(page, HUB + path); m = await page.evaluate(measure, [COUNT, LIVE]); } catch (e) {
          if (tries === 3) throw e;
          await page.waitForTimeout(4000);
        }
      }
      seen.push([path, m.header]);
      for (const p of m.pills) problems.push(`${label}: a header pill is stretched: ${p}`);
      for (const l of m.leaks) problems.push(`${label}: a missing value is shown as a word: ${l}`);
      for (const b of m.bars) problems.push(`${label}: a progress bar disagrees with its counter: ${b}`);
      if (m.overflow > 1) problems.push(`${label}: the page is ${m.overflow}px wider than the screen`);
      if (view.name === 'desktop' && mode.theme === 'paper') {
        // a second load, as he sees the page all day: fonts cached, nothing held back by font-display: optional
        await page.reload({ waitUntil: 'networkidle', timeout: 20000 }).catch(() => page.waitForLoadState('load'));
        await page.evaluate(() => document.fonts.ready);
        for (const [where, n] of await systemFonts(page)) {
          problems.push(`${label}: ${n} characters in ${where} fall back to a system font, which differs per device; use a web font or another character`);
        }
      }
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${path.slice(1)}-${view.name}-${mode.theme}.png` });
      if (path === PEN_PAGE) {
        let bad;
        for (let tries = 1; !bad; tries++) {  // as above: a page that reloads itself mid-copy is tried again
          try { bad = await page.evaluate(penCopy, 500); } catch (e) {
            if (tries === 3) throw e;
            await page.waitForTimeout(4000);
            await open(page, HUB + path);
          }
        }
        for (const b of bad) problems.push(`${label}: the feedback picture, scrolled 500px: ${b}`);
      }
    }
    for (const e of errors) problems.push(`(${view.name}, ${mode.theme}, ${mode.lang}): page error: ${e}`);
    // the shared header: the same boxes on every page
    const [refPath, ref] = seen[0];
    for (const [path, header] of seen.slice(1)) {
      for (const [k, v] of Object.entries(ref)) {
        const w = header[k];
        if (!w) { problems.push(`${path} (${view.name}, ${mode.theme}, ${mode.lang}): the header has no ${k}`); continue; }
        if (v.some((x, i) => Math.abs(x - w[i]) > 1)) {
          problems.push(`${path} (${view.name}, ${mode.theme}, ${mode.lang}): header ${k} is ${w.join(',')}, on ${refPath} ${v.join(',')}`);
        }
      }
    }
    await ctx.close();
  }
}
await browser.close();
if (problems.length) {
  console.log([...new Set(problems)].join('\n'));
  console.log(`\n${problems.length} layout problem(s). Fix the page; the header's own look lives in web/hub.css.`);
  process.exit(1);
}
console.log(`layout ok: ${PAGES.length} pages x ${VIEWS.length} sizes x ${MODES.length} looks`);

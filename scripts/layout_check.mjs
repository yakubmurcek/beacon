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
// and what the AI UI reviewer (scripts/ui_review.py) kept finding by eye, each now a rule (task 2000, 2026-11-29):
//   - a header button pushed onto a second row (a header button at 1280 px on the System pages)
//   - a control that stays under another pinned layer wherever he scrolls (the feedback button on Decisions' Next)
//   - a broken sentence: "never ago", a doubled word ("před před"), a line that starts with "of" (its amount missing)
//   - a placeholder longer than its field, text cut with no "…", a drawn label running out of its picture
//   - text drawn smaller than 9 px
//   - a table that shows its header and nothing else: no rows, no word that it is empty
//   - a button with no name: no text, no label for a screen reader
//   - count chips that do not add up to the list they split (Outreach: a lead in a state with no chip)
// and what the /machines polish pass found (2026-12-01):
//   - a picture that leaves most of its height empty (the Machines map: three dots on a line in a 460 px card)
//   - on a phone, a button smaller than a finger with nothing around it that takes the tap either (the LIVE dot was
//     22 px, Sign in 27 px high); checked on the pages in TAPS, a list that only grows
// and what the feedback pen's picture got wrong (task 1964):
//   - a pinned part (the header, the phone's tab bar) drawn somewhere else than the page shows it once he has
//     scrolled (the header was missing from the picture in the night theme)
// and what the header did on wide screens (2026-12-13: buttons on a third row at 1440 px and wider, while 1280 px,
// the one desktop width drawn, was fine; task 2466):
//   - the header measured at every common desktop width (HEADER_WIDTHS), not only 1280: the logo, the main tabs,
//     the main tab's pages and the search pill on one line, two rows at most
// and the kinds the reviewer still found after a month of nights (task 2000, 2026-12-26):
//   - a floating button flush with the window's edge, which reads as half a button (the pen on a small desktop)
//   - a name with "…" after two letters ("de…" beside Sign in on a phone)
//   - green or red on words that say nothing was read, and a chart in a tile whose number was not read
//   - text fainter than 4.5:1 on what is behind it, faded parents counted in (AI Rank's unread tiles, offline boxes)
//   - "1 tasks", "1hh", "last Yesterday"
//   - words that run out of their card into the next one (Usage's Projects tile on a phone, with a long project name)
// Usage: node scripts/layout_check.mjs <hub url> [--shots DIR] [--pages /a,/b] [--state NAME]  (NAME: which data the hub holds, for the report)
import { mkdirSync, readdirSync, readFileSync } from 'node:fs';
import { context, launch, MODES, open, PAGES, settled, VIEWS } from './browser.mjs';
import { signedIn } from './signed_in.mjs';

const [, , HUB = 'http://127.0.0.1:4829', ...flags] = process.argv;
const arg = (name) => { const i = flags.indexOf(name); return i < 0 ? null : flags[i + 1]; };
const SHOTS = arg('--shots') || process.env.LAYOUT_SHOTS || null;  // layout_check.py passes its own in the env
const STATE = arg('--state');
const ONLY = (arg('--pages') || process.env.LAYOUT_PAGES)?.split(',') || PAGES;  // --pages /team,/power: a quick look at one page while fixing it
const PEN_PAGE = '/tasks';  // the pen's picture is checked on one page: its copy is made by the shell, the same everywhere
const COUNT = '188';  // a three-digit count: the widest the badge gets
// desktop widths the header is measured at: both ends of each step in web/hub.css, small laptops to a 1920 screen
const HEADER_WIDTHS = [901, 960, 1024, 1160, 1161, 1240, 1241, 1280, 1366, 1400, 1401, 1440, 1536, 1680, 1920];
const TAPS = ['/machines'];  // pages whose every button takes a finger's tap on a phone (add a page once it passes)
const FINGER = 40;  // px: a tap area at least this wide and high (Apple asks 44, the visible part may be smaller)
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
    const need = Math.max(text.width + Number.parseFloat(cs.paddingLeft) + Number.parseFloat(cs.paddingRight), Number.parseFloat(cs.minWidth) || 0);
    if (r.width > need + 3 || r.height > text.height + Number.parseFloat(cs.paddingTop) + Number.parseFloat(cs.paddingBottom) + 3) {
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

// Runs in the page: the header at this width. The logo, the main tabs, the main tab's pages and the search pill share
// one line; the page's own views and tools may take a second; never a third.
function headerRows() {
  const row = document.querySelector('.top .top-row');
  if (!row) return [];
  const shown = (el) => el.getClientRects().length > 0 && el.checkVisibility({ checkVisibilityCSS: true });
  const mid = (el) => { const r = el.getBoundingClientRect(); return r.top + r.height / 2; };
  const kids = [...row.children].filter((el) => shown(el) && el.getBoundingClientRect().height > 0);
  const name = (el) => (el.getAttribute('class') || el.localName).split(/\s+/)[0];
  const out = [];
  const logo = kids.filter((el) => el.matches('.brand, .apps, .sys, .cmdk-btn'));
  const off = logo.filter((el) => Math.abs(mid(el) - mid(logo[0])) >= 14).map(name);
  if (off.length) out.push(`${off.join(', ')} below the logo's line`);
  const lines = [];
  for (const el of kids) { const y = mid(el); if (!lines.some((l) => Math.abs(l - y) < 14)) lines.push(y); }
  if (lines.length > 2) out.push(`${lines.length} rows`);
  return out;
}

// Runs in the page: what the AI reviewer used to find by eye. Each list holds one line per problem.
function inspect([finger]) {
  const out = { rows: [], covered: [], words: [], twice: [], placeholders: [], clipped: [], tiny: [], tables: [], unnamed: [], sums: [],
    empty: [], taps: [], edge: [], stubs: [], tone: [], faint: [] };
  const shown = (el) => el.getClientRects().length > 0 && el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
  const said = (el) => (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40);
  const cls = (el) => (el.getAttribute('class') || '').trim().split(/\s+/)[0];
  const name = (el) => `${el.localName}${el.id ? '#' + el.id : cls(el) ? '.' + cls(el) : ''}${said(el) ? ` "${said(el)}"` : ''}`;
  const pinned = (el) => {
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      if (['fixed', 'sticky'].includes(getComputedStyle(e).position)) return e;
    }
    return null;
  };

  // the header's round buttons (feedback, theme) sit on the logo's line, or beside the page's own tools
  // when those wrap; never on a row of their own
  if (innerWidth > 900) {
    const mid = (el) => { const r = el.getBoundingClientRect(); return r.top + r.height / 2; };
    const mates = [...document.querySelectorAll('.top .top-row > :is(.brand, .apps, .sys, .tabs, .tools)')].filter(shown).map(mid);
    for (const el of document.querySelectorAll('.top .top-row > button')) {
      if (shown(el) && !mates.some((y) => Math.abs(y - mid(el)) < 14)) out.rows.push(name(el));
    }
  }

  // a control under another pinned layer: three points across its middle, two of them on something else
  const CONTROLS = 'button, a[href], input, select, textarea, [role=button]';
  const under = (el) => {
    const r = el.getBoundingClientRect();
    if (r.bottom <= 0 || r.top >= innerHeight || r.right <= 0 || r.left >= innerWidth) return null;
    const over = [0.25, 0.5, 0.75].map((f) => document.elementFromPoint(r.left + r.width * f, r.top + r.height / 2))
      .filter((top) => top && !el.contains(top) && !top.contains(el) && pinned(top) && pinned(top) !== pinned(el));
    return over.length > 1 ? over[0] : null;
  };
  const stuck = (when, pick, layer = () => true) => {
    for (const el of document.querySelectorAll(CONTROLS)) {
      if (!shown(el) || !pick(el)) continue;
      const top = under(el);
      if (top && layer(pinned(top))) out.covered.push(`${name(el)} sits under ${name(pinned(top))} ${when}`);
    }
  };
  stuck('wherever the page is scrolled', (el) => pinned(el) && getComputedStyle(pinned(el)).position === 'fixed');
  // the feedback pen lies on nothing he could tap before he scrolls (it sat on Journeys' next arrow, 2026-12-23)
  const bubble = document.querySelector('.fb-toggle'), bar = document.querySelector('.apps');
  const spot = bubble?.getBoundingClientRect(), dock = bar?.getBoundingClientRect();
  if (spot && !(dock && getComputedStyle(bar).position === 'fixed' && spot.top >= dock.top)) {
    for (const el of document.querySelectorAll(CONTROLS)) {
      const r = el.getBoundingClientRect();
      if (el !== bubble && shown(el) && !pinned(el) && r.right > spot.left && r.left < spot.right && r.bottom > spot.top && r.top < spot.bottom) {
        out.covered.push(`${name(el)} sits under the feedback pen`);
      }
    }
  }
  // a link's own arrow opens the link: nothing beside it takes the tap (Team's helpers' corner lay on it, 2026-12-26)
  const y1 = scrollY;
  for (const go of document.querySelectorAll('main a[href] .node-go')) {
    if (!shown(go)) continue;
    go.scrollIntoView({ block: 'center', behavior: 'instant' });
    const r = go.getBoundingClientRect(), link = go.closest('a');
    const top = [0.1, 0.5, 0.9].map((f) => document.elementFromPoint(r.left + r.width * f, r.top + r.height / 2))
      .find((el) => el && !link.contains(el));
    if (top) out.covered.push(`the arrow of ${name(link)} sits under ${name(top)}`);
  }
  scrollTo({ top: y1, behavior: 'instant' });
  // a decision's top line: the ⋯ beside the age and 👎, never alone on a second line
  for (const more of document.querySelectorAll('.dtop .qmore-btn')) {
    const age = more.closest('.dtop')?.querySelector('.dage');
    if (age && shown(more) && more.getBoundingClientRect().top >= age.getBoundingClientRect().bottom) out.rows.push(name(more));
  }
  // a floating button keeps a gap to every edge of the window
  for (const el of document.querySelectorAll(CONTROLS)) {
    if (!shown(el) || getComputedStyle(el).position !== 'fixed') continue;
    const r = el.getBoundingClientRect();
    if (Math.min(r.left, r.top, innerWidth - r.right, innerHeight - r.bottom) < 1) out.edge.push(name(el));
  }

  // colours as the screen shows them: [r, g, b, alpha 0-1] of any CSS colour (color-mix() reads back as color(srgb …))
  const dab = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const seenColours = new Map();
  const rgba = (css) => {
    if (!seenColours.has(css)) {
      dab.clearRect(0, 0, 1, 1); dab.fillStyle = css; dab.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = dab.getImageData(0, 0, 1, 1).data;
      seenColours.set(css, [r, g, b, a / 255]);
    }
    return seenColours.get(css);
  };
  const over = (top, under, a = top[3]) => [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a));
  const light = (c) => c.slice(0, 3).map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const token = (n) => rgba(getComputedStyle(document.documentElement).getPropertyValue(n).trim());
  const page = token('--bg'), judged = [token('--good'), token('--bad')].map(String);
  // how far text stands out from what is behind it; null where a picture or gradient is
  const contrast = (el) => {
    const layers = [];
    let fade = 1;
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      fade *= Number(cs.opacity);
      if (layers.at(-1)?.[3] === 1) continue;
      if (e === document.body || e === document.documentElement) continue;  // the sky behind the page counts as its plain colour
      if (cs.backgroundImage !== 'none') return null;
      layers.push(rgba(cs.backgroundColor));
    }
    const ground = layers.reduceRight((under, layer) => over(layer, under), page);
    const [a, b] = [over(rgba(getComputedStyle(el).color), ground), ground].map((c) => light(over(c, page, fade))).sort((x, z) => z - x);
    return (a + 0.05) / (b + 0.05);
  };

  const y = scrollY;
  scrollTo({ top: document.documentElement.scrollHeight, behavior: 'instant' });
  // (a layer pinned to the top lets go of what is under it as soon as he scrolls back up)
  stuck('at the end of the page', (el) => !pinned(el), (top) => top.getBoundingClientRect().top > innerHeight / 2);
  scrollTo({ top: y, behavior: 'instant' });

  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const node = texts.currentNode;
    const el = node.parentElement;
    const t = node.nodeValue.trim().replace(/\s+/g, ' ');
    if (!t || !el || el.closest('script, style, noscript, template, title, desc') || !shown(el)) continue;
    const where = `${el.localName}${cls(el) ? '.' + cls(el) : ''}`;
    const cs = getComputedStyle(el);
    // broken sentences
    const twice = t.match(/(?<![\p{L}\d])(\p{L}{3,}) \1(?![\p{L}\d])/u);
    if (/\bnever ago\b/i.test(t)) out.words.push(`"${t.slice(0, 60)}" in ${where}: no time to count from`);
    const odd = t.match(/(?<![\d.,:$#–-])\b1 (?!(?:was|has|does|needs|asks|waits)\b)[a-z]{2,}(?<![sui])s\b|\d+hh\b|\b[a-z]+ (?:Today|Yesterday)\b/);
    if (odd) out.twice.push([t, `"${t.slice(0, 60)}" in ${where}: "${odd[0]}"`]);
    if (twice) out.twice.push([t, `"${t.slice(0, 60)}" in ${where}: "${twice[1]}" twice`]);
    if (/^(of|z|ze) \S/.test(t)) {
      // "of 9 costs" as a line's first words, and no number in the line before it: the amount it is "of" is missing
      let first = true;
      let block = node;
      for (; first && block.parentElement; block = block.parentElement) {
        for (let p = block.previousSibling; p && first; p = p.previousSibling) if (p.textContent.trim()) first = false;
        if (!/^inline/.test(getComputedStyle(block.parentElement).display)) break;
      }
      // the amount: the nearest thing with words before the line, in its own box or up to three boxes out
      let before = null;
      for (let box = block.parentElement, up = 0; box && !before && up < 3; box = box.parentElement, up++) {
        for (let p = box.previousElementSibling; p && !before; p = p.previousElementSibling) if (shown(p) && p.textContent.trim()) before = p;
      }
      if (first && !/\d/.test(before?.textContent || '')) {
        out.words.push(`"${t.slice(0, 60)}" in ${where}: starts with "${t.split(' ')[0]}", the amount before it is missing`);
      }
    }
    if (cs.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1 && el.textContent.trim().length * el.clientWidth / el.scrollWidth < 7) {
      out.stubs.push(`"${t.slice(0, 40)}" in ${where} has room for ${el.clientWidth}px of ${el.scrollWidth}px`);
    }
    // nothing was read: no green, no red (a failure says so in its own words), and no chart under a number that is a dash
    const blank = /^[–—]$/.test(t);
    if ((blank || /\bnot (read|reported|measured|checked)\b|\bno (data|live check)\b/i.test(t)) && judged.includes(String(rgba(cs.color)))) {
      out.tone.push(`"${t.slice(0, 40)}" in ${where}`);
    }
    const drawn = blank && [...el.closest('article, .tile')?.querySelectorAll('svg rect') || []].some((b) => b.getBoundingClientRect().height > 3);
    if (drawn) out.tone.push(`a chart under "${t}" in ${name(el.closest('article, .tile')).slice(0, 50)}`);
    if (!el.ownerSVGElement && !el.closest(':disabled, [aria-hidden=true]') && /[\p{L}\d]{2}/u.test(t)) {
      const ratio = contrast(el);
      if (ratio && ratio < 4.5) out.faint.push(`"${t.slice(0, 40)}" in ${where} is ${ratio.toFixed(1)}:1`);
    }
    // text cut by a box that hides what does not fit (its own or one around it), with no "…" and no way to scroll to it
    const ink = document.createRange();
    ink.selectNodeContents(node);
    const tr = ink.getBoundingClientRect();
    for (let box = el; tr.width && box && box !== document.documentElement; box = box.parentElement) {
      const b = getComputedStyle(box);
      const r = box.getBoundingClientRect();
      if (b.overflowX === 'visible') {
        if (box.matches('article, .kpi, .tile, .panel') && tr.right > r.right + 1 && tr.left < r.right) {
          out.clipped.push(`"${t.slice(0, 40)}" in ${where} runs ${Math.round(tr.right - r.right)}px out of its card`);
        }
        continue;
      }
      const cut = Math.max(tr.right - (r.right - Number.parseFloat(b.borderRightWidth)), r.left + Number.parseFloat(b.borderLeftWidth) - tr.left);
      // partly in, partly out: a part parked wholly outside (a closed drawer) is not cut text
      // a scroll box whose hidden part is only a sliver: nobody scrolls for the end of one word
      const sliver = box.scrollWidth > box.clientWidth && box.scrollWidth - box.clientWidth < 24;
      if ((['hidden', 'clip'].includes(b.overflowX) || sliver) && (b.textOverflow !== 'ellipsis' || /flex|grid/.test(b.display)) && r.width > 2 && cut > 1.5
        && tr.left < r.right && tr.right > r.left) {
        out.clipped.push(`"${t.slice(0, 40)}" in ${where}: ${Math.round(cut)}px of it is cut off by ${name(box).slice(0, 40)}, with no "…"`);
      }
      break;
    }
    // a drawn label that runs out of its picture
    const svg = el.ownerSVGElement;
    let scale = 1;
    if (svg) {
      const r = el.getBoundingClientRect(), box = svg.getBoundingClientRect();
      const frame = getComputedStyle(svg).overflow === 'visible' ? { left: 0, right: innerWidth } : box;
      if (r.right > frame.right + 1 || r.left < frame.left - 1) {
        out.clipped.push(`"${t.slice(0, 40)}" in ${where} runs ${Math.round(Math.max(r.right - frame.right, frame.left - r.left))}px out of its picture`);
      }
      scale = el.getScreenCTM()?.a || 1;
    }
    const px = Number.parseFloat(cs.fontSize) * scale;
    // (one letter is a mark, like the tier's initial in the rank badge, not text to read)
    if (px >= 1 && px < 9 && /[\p{L}\d]{2}/u.test(t)) out.tiny.push(`"${t.slice(0, 40)}" in ${where} is drawn at ${px.toFixed(1)}px`);
  }

  // a placeholder longer than its field
  const pen = document.createElement('canvas').getContext('2d');
  for (const el of document.querySelectorAll('input[placeholder], textarea[placeholder]')) {
    if (!shown(el) || el.value || el.localName === 'textarea') continue;
    const cs = getComputedStyle(el);
    pen.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    const need = pen.measureText(el.placeholder).width;
    const room = el.clientWidth - Number.parseFloat(cs.paddingLeft) - Number.parseFloat(cs.paddingRight);
    if (need > room + 1) out.placeholders.push(`"${el.placeholder}" needs ${Math.round(need)}px, the field has ${Math.round(room)}px`);
  }

  // a table with a header and nothing under it, not even a word that it is empty
  for (const table of document.querySelectorAll('table')) {
    if (!shown(table) || !table.querySelector('th')) continue;
    const rows = [...table.querySelectorAll('tr')].filter((tr) => tr.querySelector('td') && shown(tr));
    if (!rows.length) out.tables.push(`${name(table.closest('section, .card, .panel') || table)}`.slice(0, 80));
  }

  // count chips that split a list (data-total says how long it is) add up to it
  for (const box of document.querySelectorAll('[data-total]')) {
    if (!shown(box)) continue;
    const sum = [...box.querySelectorAll('b')].reduce((a, b) => a + (Number(b.textContent.replace(/\s/g, '')) || 0), 0);
    if (sum !== Number(box.dataset.total)) out.sums.push(`${name(box).slice(0, 60)}: the chips add up to ${sum}, the list has ${box.dataset.total}`);
  }

  // a button nobody can name
  for (const el of document.querySelectorAll('button, a[href], [role=button]')) {
    if (!shown(el) || said(el) || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.title) continue;
    if (el.querySelector('img[alt]:not([alt=""]), svg title')) continue;
    out.unnamed.push(name(el));
  }

  // a picture that leaves most of its height empty: its labels span under 40 % of it (a chart's axis labels span it all)
  for (const svg of document.querySelectorAll('svg')) {
    const box = svg.getBoundingClientRect();
    if (!shown(svg) || box.height < 160) continue;
    const ys = [...svg.querySelectorAll('text')].filter(shown).map((t) => t.getBoundingClientRect()).filter((r) => r.height);
    if (ys.length < 2) continue;
    const span = Math.max(...ys.map((r) => r.bottom)) - Math.min(...ys.map((r) => r.top));
    if (span < box.height * 0.4) {
      out.empty.push(`${name(svg.closest('section, .panel, .card') || svg).slice(0, 50)}: its picture is ${Math.round(box.height)}px high, what it draws ${Math.round(span)}px`);
    }
  }

  // on a phone: every button in the page's own part takes a finger's tap, on itself or an invisible area around it
  // (a point on a pinned layer over it is the "covered" rule's, not this one's)
  if (finger) {
    const y0 = scrollY;
    for (const el of document.querySelectorAll('main button, main [role=button]')) {
      const r = el.getBoundingClientRect();
      if (!shown(el) || (r.width >= finger && r.height >= finger)) continue;
      el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
      const b = el.getBoundingClientRect();
      const [cx, cy, d] = [b.left + b.width / 2, b.top + b.height / 2, finger / 2 - 1];
      const missed = [[cx - d, cy], [cx + d, cy], [cx, cy - d], [cx, cy + d]].filter(([x, y]) => {
        const top = document.elementFromPoint(x, y);
        return !top || !(el === top || el.contains(top) || (pinned(top) && pinned(top) !== pinned(el)));
      });
      if (missed.length) out.taps.push(`${name(el)} takes taps on ${Math.round(r.width)}x${Math.round(r.height)}px, a finger needs ${finger}x${finger}`);
    }
    scrollTo({ top: y0, behavior: 'instant' });
  }
  return out;
}

// Every string in a script, read the way the language does: comments skipped, and a quote or backtick inside a
// regex (/[`*_#>]/) or a comment (// the agent's) not taken for a string's start.
function jsStrings(src) {
  const found = [];
  let last = '';  // the last character of code: a "/" after one of these starts a regex, not a division
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (c === '/' && src[i + 1] === '/') {
      const eol = src.indexOf('\n', i);
      if (eol < 0) break;
      i = eol + 1;
    } else if (c === '/' && src[i + 1] === '*') {
      const close = src.indexOf('*/', i + 2);
      if (close < 0) break;
      i = close + 2;
    } else if (c === '/' && (!last || '(,=:[!&|?{};+-*<>~^%'.includes(last) || /\b(return|typeof|case)\s*$/.test(src.slice(Math.max(0, i - 8), i)))) {
      i = regexEnd(src, i + 1) + 1;
      last = '/';
    } else if (c === "'" || c === '"' || c === '`') {
      const close = stringEnd(src, i + 1, c);
      found.push(src.slice(i + 1, close));
      i = close + 1;
      last = c;
    } else {
      if (c.trim()) last = c;
      i++;
    }
  }
  return found;
}

// Where a regex literal that starts at `from` ends (its closing "/", or the end of the line).
function regexEnd(src, from) {
  let k = from;
  let set = false;
  while (k < src.length && (set || src[k] !== '/') && src[k] !== '\n') {
    if (src[k] === '\\') k += 2;
    else {
      if (src[k] === '[') set = true;
      else if (src[k] === ']') set = false;
      k++;
    }
  }
  return k;
}

// Where a string that opened with `quote` just before `from` ends; a template's ${...} runs to its closing brace.
function stringEnd(src, from, quote) {
  const template = quote === '`';
  const stops = template ? quote : quote + '\n';  // only a template string runs over line ends
  let k = from;
  while (k < src.length && !stops.includes(src[k])) {
    if (src[k] === '\\') k += 2;
    else if (template && src[k] === '$' && src[k + 1] === '{') k = braceEnd(src, k + 1) + 1;
    else k++;
  }
  return k;
}

// The index of the "}" that closes the "{" at `open`.
function braceEnd(src, open) {
  let depth = 0;
  for (let k = open; k < src.length; k++) {
    if (src[k] === '{') depth++;
    else if (src[k] === '}' && --depth === 0) return k;
  }
  return src.length;
}

// A page's markup without its <script> and <style> blocks (their code is not text a reader sees).
function withoutCode(html) {
  const lower = html.toLowerCase();
  let out = '';
  let k = 0;
  for (;;) {
    const s = lower.indexOf('<script', k), t = lower.indexOf('<style', k);
    const open = s < 0 ? t : t < 0 ? s : Math.min(s, t);
    if (open < 0) return out + html.slice(k);
    out += html.slice(k, open);
    const close = lower.indexOf(open === s ? '</script' : '</style', open);
    if (close < 0) return out;
    const end = lower.indexOf('>', close);
    k = end < 0 ? html.length : end + 1;
  }
}

// Python source without docstrings and comments: what is left holds the strings the hub answers with.
function pythonCode(src) {
  let out = '';
  let k = 0;
  for (;;) {
    const a = src.indexOf('"""', k), b = src.indexOf("'''", k);
    const open = a < 0 ? b : b < 0 ? a : Math.min(a, b);
    if (open < 0) { out += src.slice(k); break; }
    out += src.slice(k, open);
    const close = src.indexOf(src.slice(open, open + 3), open + 3);  // the same three quotes close it
    if (close < 0) break;
    k = close + 3;
  }
  return out.split('\n').filter((line) => !line.trimStart().startsWith('#'))
    .map((line) => { const at = line.search(/\s# /); return at < 0 ? line : line.slice(0, at); }).join('\n');
}

// An f-string's text around its {...} holes.
function fHoles(text) {
  const parts = [];
  let k = 0;
  for (;;) {
    const open = text.indexOf('{', k);
    const close = open < 0 ? -1 : text.indexOf('}', open);
    if (close < 0) { parts.push(text.slice(k)); return parts; }
    parts.push(text.slice(k, open));
    k = close + 1;
  }
}

// A Python file's one-line string literals, each with whether it is an f-string ({...} in it is then a hole).
function pyStrings(code) {
  const found = [];
  let i = 0;
  while (i < code.length) {
    const c = code[i];
    if (c === "'" || c === '"') {
      const close = stringEnd(code, i + 1, c);
      found.push([code.slice(i + 1, close), code[i - 1] === 'f' && !/\w/.test(code[i - 2] || '')]);
      i = close + 1;
    } else i++;
  }
  return found;
}

// The JSON inside a body that may be wrapped (a config.js assigns it): from its first bracket to its last.
function jsonPart(body) {
  const from = body.search(/[[{]/);
  const to = Math.max(body.lastIndexOf(']'), body.lastIndexOf('}'));
  return from < 0 || to < from ? body : body.slice(from, to + 1);
}

// The hub's own English lines: every string the pages' and the hub's sources hold, to tell them from what agents wrote
// (a task title stays as written). A template's ${...} or {...} matches anything, but then three whole words must be
// fixed around it.
function ownLines() {
  const exact = new Set();
  const loose = [];
  const add = (raw, hole = /\$\{[^}]*\}/) => {
    const text = raw.replace(/\\(['"`])/g, '$1').replace(/\\n/g, ' ').replace(/\s+/g, ' ').trim();
    if (!/[A-Za-z]{3}/.test(text) || text.length > 300) return;
    const parts = typeof hole === 'function' ? hole(text) : text.split(new RegExp(hole, 'g'));
    if (parts.length === 1) { exact.add(text); return; }
    if ((parts.join(' ').match(/[A-Za-z]{2,}/g) || []).length < 3) return;  // "{x} so far" would match what agents write
    loose.push(new RegExp('^' + parts.map((part) => part.replace(/[.*+?^$()|[\]{}\\]/g, '\\$&')).join('.+?') + '$'));
  };
  const web = new URL('../web/', import.meta.url);
  for (const file of readdirSync(web)) {
    if (!/\.(js|html)$/.test(file)) continue;
    const src = readFileSync(new URL(file, web), 'utf8');
    if (file.endsWith('.html')) {
      for (const m of withoutCode(src).matchAll(/>([^<>]+)<|(?:placeholder|title|aria-label)="([^"]+)"/g)) add(m[1] || m[2]);
      continue;
    }
    for (const lit of jsStrings(src)) {
      add(lit);
      // a string of markup (`<p class="note">No runs this week.</p>`): the words between its tags are lines too
      if (lit.includes('<')) for (const t of lit.matchAll(/>([^<>]+)</g)) add(t[1]);
    }
  }
  // what the hub itself answers in words ("not read", "the power meter is not answering")
  const hub = new URL('../hub/', import.meta.url);
  for (const file of readdirSync(hub).filter((f) => f.endsWith('.py'))) {
    const code = pythonCode(readFileSync(new URL(file, hub), 'utf8'));
    for (const [text, formatted] of pyStrings(code)) add(text, formatted ? fHoles : (t) => [t]);
  }
  return (text) => exact.has(text) || loose.some((re) => re.test(text));
}

// Part of something the hub's API sent, or holding it: what agents wrote. What the hub sent in its own words
// ("never read") is not an agent's text and stays a suspect.
const ownMemo = new Map();
function fromData(line, data) {
  const text = line.endsWith('…') ? line.slice(0, -1) : line;  // a label the page shortened ("ondejs-macbo…") is still the API's
  for (const s of data) {
    if (!(s.length >= text.length ? s.includes(text) : s.length >= 8 && text.includes(s))) continue;
    if (!ownMemo.has(s)) ownMemo.set(s, own(s));
    if (!ownMemo.get(s)) return true;
  }
  return false;
}
function strings(value, into) {
  if (typeof value === 'string') { if (value.trim().length > 2) into.add(value.trim().replace(/\s+/g, ' ')); }
  else if (value && typeof value === 'object') for (const v of Object.values(value)) strings(v, into);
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

const SAYS = {
  rows: 'the header breaks onto a second row',
  covered: 'a control is covered',
  words: 'a broken sentence',
  placeholders: 'a placeholder is longer than its field',
  clipped: 'text is cut off',
  tiny: 'text too small to read',
  tables: 'a table shows only its header',
  unnamed: 'a button has no name',
  sums: 'count chips do not add up',
  edge: 'a floating button touches the edge of the window',
  stubs: 'a name is cut to a few letters',
  tone: 'good or bad is shown where nothing was read',
  faint: 'text too faint to read (under 4.5:1)',
  empty: 'a picture leaves most of its height empty (fit it to what it draws)',
  taps: 'a button is too small to tap on a phone (give it a bigger tap area)',
};
// The feature map (web/ux-map.json, task 2496): every part it names must still exist on its page. A part that only
// shows in some state (a drawer, a hash view, an empty list) says so in its "when" and is not required here.
const UXMAP = JSON.parse(readFileSync(new URL('../web/ux-map.json', import.meta.url), 'utf8')).parts || [];
const uxFound = new Set();
const uxOn = (path) => UXMAP.filter((p) => p.page === 'shell' || '/' + p.page === path);
const own = ownLines();
if (!LIVE.length) throw new Error('no run-time badge class found in web/hub.js: update LIVE in this script');
const door = await signedIn(HUB);  // pages show what he sees, not "not allowed"
const browser = await launch();
const problems = [];
const took = [];  // [seconds, page and size]: the slowest are named, so a page that eats the night's time limit is seen before it does
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
await Promise.all(VIEWS.map(async (view) => {  // side by side, each size in a browser context of its own
  for (const mode of MODES) {
    const ctx = await context(browser, view, mode, { 'hub.decisionsOpen': COUNT });
    await ctx.addCookies([door.cookie]);
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    const data = new Set();  // every string the hub's API sent this look's pages
    const bodies = [];  // read before the text is judged: a body still on its way would make its words look like the hub's
    page.on('response', (r) => {
      if (/\/api\/|\/config\.js/.test(r.url())) bodies.push(r.text().then((body) => { try { strings(JSON.parse(jsonPart(body)), data); } catch { /* not JSON */ } }, () => {}));
    });
    const seen = [];
    for (const path of ONLY) {
      bodies.length = 0;  // a body that never ends holds up its own page once, not every page after it
      const label = `${path} (${STATE ? STATE + ' data, ' : ''}${view.name}, ${mode.theme}, ${mode.lang})`;
      const since = Date.now();
      let m;
      for (let tries = 1; !m; tries++) {  // the page may reload itself mid-measure (an app update after a deploy)
        try { await open(page, door.url + path); m = await page.evaluate(measure, [COUNT, LIVE]); } catch (e) {
          if (tries === 3) throw e;
          await page.waitForTimeout(4000);
        }
      }
      seen.push([path, m.header]);
      for (const id of await page.evaluate((ps) => ps.filter((p) => { try { return document.querySelector(p.selector); } catch { return false; } })
        .map((p) => p.id), uxOn(path))) uxFound.add(id);
      for (const p of m.pills) problems.push(`${label}: a header pill is stretched: ${p}`);
      for (const l of m.leaks) problems.push(`${label}: a missing value is shown as a word: ${l}`);
      for (const b of m.bars) problems.push(`${label}: a progress bar disagrees with its counter: ${b}`);
      if (m.overflow > 1) problems.push(`${label}: the page is ${m.overflow}px wider than the screen`);
      const seenBy = await page.evaluate(inspect, [view.name === 'phone' && TAPS.includes(path) ? FINGER : 0]);
      await Promise.race([Promise.all(bodies), page.waitForTimeout(5000)]);  // a body that never ends (a stream) cannot stall the run
      for (const [k, list] of Object.entries(seenBy)) {
        for (const x of list) {
          if (k === 'twice') { if (!fromData(x[0], data)) problems.push(`${label}: ${SAYS.words}: ${x[1]}`); }  // "bye bye" in a task title is his
          else problems.push(`${label}: ${SAYS[k]}: ${x}`);
        }
      }
      if (view.name === 'desktop') {
        for (const w of HEADER_WIDTHS) {
          await page.setViewportSize({ width: w, height: view.viewport.height });
          await page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok))));
          for (const x of await page.evaluate(headerRows)) problems.push(`${label} at ${w}px: ${SAYS.rows}: ${x}`);
        }
        await page.setViewportSize(view.viewport);
        // a second load, as he sees the page all day: fonts cached, nothing held back by font-display: optional
        await settled(page, (o) => page.reload(o));
        await page.evaluate(() => document.fonts.ready);
        for (const [where, n] of await systemFonts(page)) {
          problems.push(`${label}: ${n} characters in ${where} fall back to a system font, which differs per device; use a web font or another character`);
        }
      }
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${path.slice(1)}${STATE ? '-' + STATE : ''}-${view.name}-${mode.theme}.png` });
      if (path === PEN_PAGE) {
        let bad;
        for (let tries = 1; !bad; tries++) {  // as above: a page that reloads itself mid-copy is tried again
          try { bad = await page.evaluate(penCopy, 500); } catch (e) {
            if (tries === 3) throw e;
            await page.waitForTimeout(4000);
            await open(page, door.url + path);
          }
        }
        for (const b of bad) problems.push(`${label}: the feedback picture, scrolled 500px: ${b}`);
      }
      took.push([Math.round((Date.now() - since) / 1000), `${path} ${view.name}`]);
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
}));
await browser.close();
door.close();
if (STATE !== 'empty') {  // the full data draws every part a page has; the empty hub may rightly lack lists and cards
  for (const p of UXMAP.filter((x) => !x.when && !uxFound.has(x.id) && (x.page === 'shell' || ONLY.includes('/' + x.page)))) {
    problems.push(`web/ux-map.json: "${p.id}" (${p.label}) matches nothing on its page: its selector ${p.selector} is stale; fix it or say "when" it shows`);
  }
}
console.log(`slowest: ${took.sort((a, b) => b[0] - a[0]).slice(0, 5).map(([s, what]) => `${what} ${s} s`).join(', ')}`);
if (problems.length) {
  console.log([...new Set(problems)].join('\n'));
  console.log(`\n${problems.length} layout problem(s). Fix the page; the header's own look lives in web/hub.css.`);
  process.exit(1);
}
console.log(`layout ok: ${ONLY.length} pages x ${VIEWS.length} sizes x ${MODES.length} looks`);

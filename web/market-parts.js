// What the parts of /market share: icons, the five kinds of firm with their mark and colour, the words for a site's
// state, and small bars. The marks here are the very ones the map draws (market-map.js), so no legend is needed.
import { LOGO } from './logos.js';
import { h, num, s } from './shared.js';

/** The city on the page (its file's name in the brain); every call for a part of the market names it. */
export const at = { city: '' };
/** @param {string} part @param {Record<string, string>} [q] */
export const marketUrl = (part, q = {}) => `/api/market/${part}?${new URLSearchParams({ ...q, city: at.city })}`;

const ICONS = {
  // what a niche is
  tooth: '<path d="M12 5.5C10.5 4 8.7 3.5 7 4 4.6 4.7 4 7.2 4.6 9.8c.5 2.2 1.3 3.4 1.6 5.6.3 2.4.6 5.1 2 5.1 1.7 0 1.3-5.5 3.8-5.5s2.1 5.5 3.8 5.5c1.4 0 1.7-2.7 2-5.1.3-2.2 1.1-3.4 1.6-5.6C20 7.2 19.4 4.7 17 4c-1.7-.5-3.5 0-5 1.5z"/>',
  medical: '<rect x="4" y="4" width="16" height="16" rx="4"/><path d="M12 8v8M8 12h8"/>',
  paw: '<path d="M12 12c-3 0-5.5 3-5.5 5.3 0 1.7 1.4 2.7 3 2.7 1 0 1.6-.5 2.5-.5s1.5.5 2.5.5c1.6 0 3-1 3-2.7C17.5 15 15 12 12 12z"/><circle cx="5.5" cy="11" r="1.6"/><circle cx="9" cy="6.5" r="1.7"/><circle cx="15" cy="6.5" r="1.7"/><circle cx="18.5" cy="11" r="1.6"/>',
  scissors: '<circle cx="6" cy="6.5" r="2.5"/><circle cx="6" cy="17.5" r="2.5"/><path d="M8.2 8 20 18M8.2 16 20 6"/>',
  scale: '<path d="M12 4v16M7 20h10M5 7h14"/><path d="M5 7 2.5 13a2.7 2.7 0 0 0 5 0zM19 7l-2.5 6a2.7 2.7 0 0 0 5 0z"/>',
  coins: '<ellipse cx="12" cy="6.5" rx="7" ry="3"/><path d="M5 6.5v5.5c0 1.7 3.1 3 7 3s7-1.3 7-3V6.5"/><path d="M5 12v5.5c0 1.7 3.1 3 7 3s7-1.3 7-3V12"/>',
  fork: '<path d="M7 3v7a2.5 2.5 0 0 1-5 0M4.5 3v18"/><path d="M17 21v-7h-3V8c0-3 1.5-5 3-5z"/>',
  car: '<path d="M4 16v-4l2-5.5h12L20 12v4z"/><path d="M4 12h16"/><circle cx="7.5" cy="16.5" r="2"/><circle cx="16.5" cy="16.5" r="2"/>',
  wrench: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>',
  home: '<path d="M4 11 12 4l8 7"/><path d="M6 9.5V20h12V9.5"/><path d="M10 20v-6h4v6"/>',
  bed: '<path d="M3 19v-13M3 16h18v3M21 16v-3a3 3 0 0 0-3-3H10v6"/><circle cx="6.5" cy="11.5" r="1.8"/>',
  cap: '<path d="m12 5 10 4.5L12 14 2 9.5z"/><path d="M6 11.5V16c0 1.5 2.7 3 6 3s6-1.5 6-3v-4.5"/>',
  dumbbell: '<path d="M6 7v10M3 9.5v5M18 7v10M21 9.5v5M6 12h12"/>',
  bag: '<path d="M5 8h14l1 12H4z"/><path d="M9 10V7a3 3 0 0 1 6 0v3"/>',
  camera: '<path d="M4 8h3.5L9 5.5h6L16.5 8H20v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  leaf: '<path d="M5 19C4 10 9 5 20 4c0 10-4 16-12 15z"/><path d="M5 20c2-5 5-8 9-10"/>',
  code: '<path d="m8 7-5 5 5 5M16 7l5 5-5 5M13.5 5l-3 14"/>',
  store: '<path d="M4 9.5 5.5 4h13L20 9.5"/><path d="M4 9.5a2.7 2.7 0 0 0 5.3 0 2.7 2.7 0 0 0 5.4 0 2.7 2.7 0 0 0 5.3 0"/><path d="M5.5 12v8h13v-8"/>',
  // what the page says and does
  back: '<path d="m14.5 6-6 6 6 6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  pin: '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  megaphone: '<path d="M4 10v4h3l9 4.5v-13L7 10z"/><path d="M8 14.5 9.5 20M19 9.5a4 4 0 0 1 0 5"/>',
  people: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.6 2.6-6 6-6s6 2.4 6 6"/><path d="M16 5.2a3.2 3.2 0 0 1 0 5.8M17.5 14.4c2.2.8 3.5 2.8 3.5 5.6"/>',
  coin: '<circle cx="12" cy="12" r="9"/><path d="M15 9.5a3 3 0 0 0-3-1.5c-1.7 0-3 .9-3 2s1.3 1.7 3 2 3 .9 3 2-1.3 2-3 2a3 3 0 0 1-3-1.5"/><path d="M12 6v2M12 16v2"/>',
  broken: '<rect x="3" y="4.5" width="18" height="15" rx="2.5"/><path d="M3 9h18"/><path d="m9.5 12 5 5M14.5 12l-5 5"/>',
  bulb: '<path d="M9 17h6M10 20.5h4"/><path d="M8.5 14.5a6 6 0 1 1 7 0c-.6.5-1 1.3-1 2.5h-5c0-1.2-.4-2-1-2.5z"/>',
  shield: '<path d="M12 3.5 5 6v5.5c0 4.3 2.9 7.5 7 9 4.1-1.5 7-4.7 7-9V6z"/><path d="m9 12 2.2 2.2L15 10"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  eye: '<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/>',
  phone: '<path d="M6 3.5h3.5l1.5 4.5-2 1.5a12 12 0 0 0 5.5 5.5l1.5-2 4.5 1.5V18a2.5 2.5 0 0 1-2.7 2.5C10.5 20 4 13.5 3.5 6.2A2.5 2.5 0 0 1 6 3.5z"/>',
  mobile: '<rect x="7" y="3" width="10" height="18" rx="2.5"/><path d="M11 17.500h2"/>',
  tag: '<path d="M4 4h8l8.500 8.500-8 8L4 12z"/><path d="M8.500 8.500h.01"/>',
  cart: '<path d="M3 4h2.5l2.2 11h10l2-8H6.5"/><circle cx="9" cy="19" r="1.5"/><circle cx="16.5" cy="19" r="1.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/><path d="M8 7h7"/>',
  star: '<path d="m12 4 2.5 5.2 5.7.7-4.2 3.9 1.1 5.7L12 16.7 6.9 19.5 8 13.8 3.8 9.9l5.7-.7z"/>',
  calendar: '<rect x="4" y="5" width="16" height="16" rx="2"/><path d="M4 10h16M8 3v4M16 3v4"/>',
  pen: '<path d="M4 20l1-4.5L16 4.5l3.5 3.5-11 11z"/><path d="m13.5 7 3.5 3.5"/>',
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4"/><circle cx="12" cy="3" r="1"/><path d="M9 13h.01M15 13h.01"/><path d="M9.5 17h5"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  cross: '<path d="M6 6l12 12M18 6 6 18"/>',
  out: '<path d="M8 16 17 7"/><path d="M9.5 7H17v7.5"/>',
  down: '<path d="m6 9.5 6 6 6-6"/>',
  up: '<path d="m6 14.5 6-6 6 6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  fit: '<circle cx="12" cy="12" r="6"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
  monitor: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M9 20h6M12 16v4"/>',
  funnel: '<path d="M4 5h16l-6 7.500V19l-4 1.500v-8z"/>',
  bolt: '<path d="M13 3 5 13.500h6L10.500 21 19 10.500h-6z"/>',
  expand: '<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
};
const paths = (name) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.store}</svg>`;
export const ic = (name) => h('span', { class: 'ic', 'aria-hidden': 'true', html: paths(name) });
/** The icon inside an SVG drawing, centred on x, y. */
export function icAt(name, x, y, size) {
  const g = s('g', { transform: `translate(${x - size / 2} ${y - size / 2}) scale(${size / 24})`, class: 'mk-glyph' });
  g.innerHTML = ICONS[name] || ICONS.store;
  return g;
}

/** @type {[RegExp, string][]} the first that fits a niche's name or group gives its icon */
const NICHE_ICONS = [[/dent/, 'tooth'], [/\bvet|animal|pet\b/, 'paw'], [/hair|barber|beaut|nail|cosmet|massage|salon|tattoo/, 'scissors'],
  [/law|notar|legal|attorney/, 'scale'], [/account|tax|financ|insur|mortgage|bookkeep/, 'coins'],
  [/hotel|hostel|guest|accommod|apartment/, 'bed'], [/restaur|caf|food|bar\b|pub\b|baker|cater|wine/, 'fork'],
  [/driving|school|educat|language|kindergarten|course|tutor|child/, 'cap'], [/\bcars?\b|auto|garage|tyre|moto/, 'car'],
  [/gym|fitness|sport|yoga|danc/, 'dumbbell'], [/garden|flor|flower/, 'leaf'], [/photo|event|wedding|galler|video/, 'camera'],
  [/estate|architect|interior|property|home/, 'home'], [/plumb|electric|craft|repair|construct|roof|build|renovat|joiner|carpent|clean|lock|heat/, 'wrench'],
  [/\bit\b|software|agency|marketing|print|design/, 'code'], [/doctor|clinic|health|physio|medic|optic|pharm|psych|care/, 'medical'],
  [/shop|store|retail|fashion|jewel|furnit/, 'bag']];
export function nicheIcon(n) {
  const find = (text) => NICHE_ICONS.find(([re]) => re.test(text.toLowerCase()))?.[1];
  return find(`${n?.id || ''} ${n?.label || ''}`.replaceAll('_', ' ')) || find(n?.group || '') || 'store';
}

/** A colour per group of niches, the same in the bubbles, the rows and the cards; the icon says it without the colour too. */
const GROUPS = { home: '--orange', services: '--blue', health: '--rose', 'food & stay': '--yellow', shops: '--violet',
  'beauty & sport': '--pink', learning: '--lime', cars: '--teal', leisure: '--sky' };
export const hue = (n) => `--c:var(${GROUPS[String(n?.group || '').toLowerCase()] || '--quiet'})`;
/** A niche's icon on its colour. */
export const tile = (n, cls = '') => h('span', { class: `mk-tile ${cls}`, style: hue(n) }, ic(nicheIcon(n)));

// ------------------------------------------------------------------ the kinds of firm

/** Later in this list = drawn on top. `r` is the mark's size on the map at the widest view; `rim` keeps it apart from its neighbours. */
export const KINDS = {
  unknown: { label: 'No site read', shape: 'dot', color: '--dim', r: 1.4 },
  skip: { label: 'Nothing to fix', shape: 'square', color: '--dim', r: 1.6 },
  small: { label: 'Small budget', shape: 'triangle', color: '--orange', r: 2.8, rim: true },
  premium: { label: 'Has money, good site', shape: 'ring', color: '--violet', r: 3, rim: true },
  look: { label: 'Worth a look', shape: 'gem', color: '--cyan', r: 4.4, rim: true },
  first: { label: 'Write first', shape: 'diamond', color: '--green', r: 5.8, rim: true },
};
export const RANK = Object.keys(KINDS);
export const kindOf = (id) => KINDS[id] || KINDS.unknown;

/** A kind's mark, the same shape the map draws. */
export function mark(id) {
  const { shape, color } = kindOf(id), c = `var(${color})`;
  const shapes = {
    dot: () => s('circle', { cx: 8, cy: 8, r: 3, fill: c }),
    square: () => s('rect', { x: 5, y: 5, width: 6, height: 6, rx: 1, fill: c }),
    triangle: () => s('path', { d: 'M8 2.500 14 13H2z', fill: c }),
    ring: () => s('circle', { cx: 8, cy: 8, r: 4.6, fill: 'none', stroke: c, 'stroke-width': 2.8 }),
    gem: () => s('path', { d: 'M8 2.600 13.400 8 8 13.400 2.600 8z', fill: 'none', stroke: c, 'stroke-width': 2.4 }),
    diamond: () => s('path', { d: 'M8 1 15 8l-7 7-7-7z', fill: c }),
  };
  return s('svg', { viewBox: '0 0 16 16', class: 'mk-mark', 'aria-hidden': 'true' }, shapes[shape]());
}

// ------------------------------------------------------------------ words

export const STATES = { works: 'Has a website', dead: 'Site is down', warns: 'Browser warns visitors', none: 'No website found', platform: 'Only a profile page', free: 'Free builder address', unknown: 'Not checked' };
export const AI = { proven: 'Proven', likely: 'Likely', maybe: 'Maybe' };
export const SURE = { high: 'Sure', mid: 'Fairly sure', low: 'A guess' };
export const STALE = { xmas: 'Old holiday hours', closure: 'Old closing notice', covid: 'Covid notice still up' };
export const AGENT = { todo: 'Letter queued', doing: 'Agent is writing', done: 'Letter drafted' };
export const plural = (n, one) => `${num(n)} ${n === 1 ? one : `${one}s`}`;
/** 12.5K, 1.2M: short numbers for tight marks. */
export function compact(n) {
  if (n >= 1e6) return `${num(n / 1e6, 1, 0)}M`;
  return n >= 1e4 ? `${num(n / 1e3)}K` : num(n);
}

/** What a site lacks, in two words with a picture. A wording not listed here shows as it came. @type {Record<string, [string, string]>} */
const LACKS = { 'not made for phones': ['mobile', 'Bad on phones'], 'no tap-to-call': ['phone', 'No call button'], 'no clear prices': ['tag', 'No prices'],
  "doesn't say what happens next": ['right', 'No next step'], 'old technology': ['clock', 'Old tech'], 'no easy way to ask for a quote': ['pen', 'No quote form'],
  "doesn't say who does the work": ['people', 'No faces'], 'no finished jobs shown': ['camera', 'No past jobs'], 'no online booking': ['calendar', 'No booking'],
  'no map': ['pin', 'No map'], 'no opening hours': ['clock', 'No hours'], 'no menu or offer to read': ['book', 'No menu'] };
export function lack(text) {
  const [icon, word] = LACKS[String(text).toLowerCase()] || ['cross', String(text)];
  return h('span', { class: 'mk-tag bad', title: cap(text) }, ic(icon), word);
}

/** What is wrong with a site in a word each, the worst first: what a list row has room for. @returns {[string, string][]} */
export function faults(f) {
  /** @type {[string, string][]} */ const out = [];
  if (f.state !== 'works' && f.state !== 'unknown' && STATES[f.state]) out.push(['broken', STATES[f.state]]);
  const lacks = (f.lacks || []).map((x) => LACKS[String(x).toLowerCase()]).filter(Boolean);
  if (f.looks != null && f.looks < UGLY) out.push(['eye', 'Looks bad']);
  if (f.age >= OLD) out.push(['clock', `Untouched ${num(f.age)} years`]);
  if (f.speed > SLOW) out.push(['bolt', `Slow, ${num(f.speed, 1)}s`]);
  if (STALE[f.stale]) out.push(['clock', STALE[f.stale]]);
  return [...out, ...lacks];
}

/** @type {[RegExp, string, string][]} why a firm can pay: how the reason reads, its icon, its short word ('' = as it came) */
const PAYS = [[/paid ads/, 'megaphone', 'Set up for ads'], [/big tickets/, 'coin', 'Big jobs'], [/\bstaff\b/, 'people', ''], [/studio/, 'pen', 'Paid for a site before'], [/since \d{4}/, 'calendar', '']];
export function pays(text) {
  if (!text) return null;
  const [, icon, word] = PAYS.find(([re]) => re.test(text)) || [null, 'coin', ''];
  return h('span', { class: 'mk-tag gold', title: cap(text) }, ic(icon), word || cap(String(text).replace(/^in business /, '')));
}

/** What a site is built with: the product's own mark where there is one. */
const MADE = { 'next.js': 'nextdotjs', 'asp.net': 'dotnet', typo3: 'typo3' };
export function madeWith(name) {
  const key = String(name || '').toLowerCase(), path = LOGO[MADE[key] || key.replaceAll(/[^a-z0-9]/g, '')];
  return path ? h('span', { class: 'ic mk-logo', 'aria-hidden': 'true', html: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="${path}"/></svg>` }) : ic('code');
}

/** Seconds on a slow phone connection until something shows: up to 1.8 is good, over 3 is slow (web.dev's own lines for a phone). */
export const SLOW = 3;
export const UGLY = 40;   // a looks score under this is a bad-looking site
export const OLD = 6;     // years since anybody touched the footer
const speedTone = (v) => (v > SLOW ? '--bad' : v > 1.8 ? '--orange' : '--good');
/** What a score means, in words: under the first number, under the second, or above both.
 * @param {number} v @param {[number, number]} edges @param {string[]} words */
const level = (v, edges, words) => words[edges.filter((x) => v >= x).length];
const BUDGET = /** @type {[number, number]} */ ([41, 55]);   // half of all firms are under the first, nine in ten under the second
/** What we know of a firm as rings that say it in words; a score itself is only in the hint, for nobody knows what "55 money"
 * is. In speed and age more is worse, so the ring fills with the trouble.
 * @param {{ looks?: number, looksWhy?: string, sells?: number, need?: number, speed?: number, age?: number, money?: number }} x */
export const scores = (x) => [
  x.looks != null ? gauge(level(x.looks, [UGLY, 60], ['Looks bad', 'Looks so-so', 'Looks good']), x.looks, '', { icon: 'eye', title: `${x.looksWhy ? `${cap(x.looksWhy)}. ` : ''}${num(x.looks)} of 100` }) : null,
  x.sells != null ? gauge(level(x.sells, [40, 60], ['Sells badly', 'Sells so-so', 'Sells well']), x.sells, '', { icon: 'bag', title: `How well the site turns a visitor into a customer: ${num(x.sells)} of 100` })
    : x.need != null ? gauge(level(x.need, [27, 60], ['Few faults', 'Some faults', 'Many faults']), x.need, '--rose', { icon: 'wrench', title: `How much is wrong with the site: ${num(x.need)} of 100` }) : null,
  x.speed != null ? gauge(x.speed > SLOW ? 'Loads slowly' : 'Loads fast', 100 * x.speed / 6, speedTone(x.speed), { text: `${num(x.speed, 1)}s`, title: 'Seconds on a slow phone connection until something shows' }) : null,
  x.age != null ? gauge('Untouched', 100 * x.age / 15, x.age >= OLD ? '--bad' : '--orange', { text: `${num(x.age)}y`, title: `The year in its footer is ${num(x.age)} years old` }) : null,
  x.money != null ? gauge(level(x.money, BUDGET, ['Small budget', 'Can pay some', 'Can pay well']), x.money, '--yellow', { icon: 'coins', title: `How much they can likely pay: ${num(x.money)} of 100` }) : null].filter(Boolean);

/** 0-100 as a ring round an icon or a `text`. `tone` is a colour's name; without one, low is red and high is green. */
export function gauge(word, n, tone = '', { text = '', icon = '', title = '' } = {}) {
  const v = Math.max(0, Math.min(100, n || 0)), fair = v < 60 ? '--orange' : '--good', c = tone || (v < 40 ? '--bad' : fair);
  const circle = (cls, more = {}) => s('circle', { cx: 20, cy: 20, r: 16, class: cls, ...more });
  return h('span', { class: 'mk-gauge', style: `--c:var(${c})`, title: title || null },
    h('span', { class: 'mk-ring' }, s('svg', { viewBox: '0 0 40 40', 'aria-hidden': 'true' }, circle('rail'), circle('arc', { pathLength: 100, 'stroke-dasharray': `${v} 100` })), icon ? ic(icon) : h('b', null, text)),
    h('span', null, word));
}

export const outLink = (href, icon, text) => h('a', { class: 'mk-link', href, target: '_blank', rel: 'noopener noreferrer' }, ic(icon), text);
/** A reason from the data starts like a sentence. */
export const cap = (text) => String(text || '').replace(/^\p{Ll}/u, (c) => c.toUpperCase());
export const sum = (list, of) => list.reduce((n, x) => n + (of(x) || 0), 0);

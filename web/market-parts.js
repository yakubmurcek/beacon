// What the parts of /market share: icons, the five kinds of firm with their mark and colour, the words for a site's
// state, and small bars. The marks here are the very ones the map draws (market-map.js), so no legend is needed.
import { LOGO } from './logos.js';
import { h, num, s } from './shared.js';

/** The city on the page (its file's name in the brain); every call for a part of the market names it. */
export const at = { city: '', year: 0 };      // and the year its data was made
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
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  eye: '<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/>',
  phone: '<path d="M6 3.5h3.5l1.5 4.5-2 1.5a12 12 0 0 0 5.5 5.5l1.5-2 4.5 1.5V18a2.5 2.5 0 0 1-2.7 2.5C10.5 20 4 13.5 3.5 6.2A2.5 2.5 0 0 1 6 3.5z"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7.500 9 6 9-6"/>',
  letter: '<path d="M3 10.500 12 4l9 6.500V20H3z"/><path d="m3 10.500 9 6 9-6"/>',
  door: '<path d="M4 21h16M6 21V4h12v17"/><path d="M14.500 12h.01"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.700 5.700 12.600 12.600"/>',
  plane: '<path d="M10.500 13.500 3 11l1.500-1.500 7 .5L16 5.500c1-1 2.500-1.500 3.500-1s0 2.500-1 3.500L14 12.500l.5 7L13 21z"/>',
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
  funnel: '<path d="M4 5h16l-6 7.500V19l-4 1.500v-8z"/>',
  calculator: '<rect x="5" y="3" width="14" height="18" rx="2.500"/><path d="M8.500 7h7M8.500 12h.01M12 12h.01M15.500 12h.01M8.500 16.500h.01M12 16.500h.01M15.500 16.500h.01"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  cube: '<path d="m12 3 8 4.500v9L12 21l-8-4.500v-9z"/><path d="m4 7.500 8 4.500 8-4.500M12 12v9"/>',
  bolt: '<path d="M13 3 5 13.500h6L10.500 21 19 10.500h-6z"/>',
  expand: '<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
};
const paths = (name) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.store}</svg>`;
export const ic = (name) => h('span', { class: 'ic', 'aria-hidden': 'true', html: paths(name) });
/** @type {[RegExp, string][]} the first that fits a niche's name or group gives its icon */
const NICHE_ICONS = [[/dent/, 'tooth'], [/\bvet|animal|\bpet\b|\bdog/, 'paw'], [/theat|cinema|museum/, 'camera'], [/scaffold|plumb|tailor/, 'wrench'], [/hair|barber|beaut|nail|cosmet|massage|salon|tattoo/, 'scissors'],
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
  unknown: { label: 'Not judged', shape: 'dot', color: '--dim', r: 1.4 },
  skip: { label: 'Leave', shape: 'square', color: '--dim', r: 1.6 },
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

export const STATES = { works: 'Has a website', dead: 'Site is down', warns: 'Browser warns', none: 'None found', lost: 'Address lost', hacked: 'Site was hacked', platform: 'Only a profile', free: 'Free address', unknown: 'Not checked' };
/** An old address that is not the firm's any more: who has it now. @type {Record<string, string>} */
export const LOST = { betting: 'Their old address shows betting ads now', parked: 'Their old address is empty or for sale', other: 'Their old address opens another site now' };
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

/** What a site lacks, in two or three words. A wording not listed here shows as it came. @type {Record<string, string>} */
const LACKS = { 'not made for phones': 'Does not fit a phone', 'no tap-to-call': 'No call button', 'no clear prices': 'No prices', "doesn't say what happens next": 'No next step',
  'old technology': 'Old technology', 'no easy way to ask for a quote': 'No quote form', "doesn't say who does the work": 'No faces', 'no finished jobs shown': 'No past jobs',
  'no menu or offer to read': 'No menu', 'built with 2000s web technology': 'Old technology', 'no https': 'Browsers call it “Not secure”', 'no prices on the main pages': 'No prices', 'no phone number to tap on the website': 'No phone number',
  'only a page on a free builder': STATES.free, 'browsers show a security warning instead of the site': STATES.warns };
/** '' for the footer's year: that is told once, by `age`, and only when it is old enough to mean something. */
export const lack = (text) => (/footer still says/i.test(text) ? '' : LACKS[String(text).toLowerCase().split(':')[0]] || cap(text));

/** What is wrong with a site in a few words each, the worst first: a list row has room for one. @returns {string[]} */
export function faults(f) {
  const out = f.state !== 'works' && f.state !== 'unknown' && STATES[f.state] ? [STATES[f.state]] : [];
  if (f.looks != null && f.looks < UGLY) out.push(cap(f.looks_why || 'Looks bad'));
  if (f.age >= OLD) out.push(`Footer still says ${at.year - f.age}`);
  if (f.speed > SLOW) out.push(`${num(f.speed, 1)} s to load`);
  if (STALE[f.stale]) out.push(STALE[f.stale]);
  return [...new Set([...out, ...(f.lacks || []).map(lack).filter(Boolean)])];   // the state and a lack can say the same
}

/** How much room a firm has for more clients, in a few words; '' when it was not measured. */
export function roomy(f) {
  if (f.room != null) return `${f.room}% free online`;
  return f.dead_link || f.demand?.dead_link ? 'Booking link is dead' : '';
}

/** @type {[RegExp, string][]} why a firm can pay: how the reason reads, and shorter words for it */
const PAYS = [[/paid ads/, 'Set up for ads'], [/big tickets/, 'Big jobs'], [/studio/, 'Paid for a site before']];
export const pays = (text) => PAYS.find(([re]) => re.test(text))?.[1] || cap(text);

/** What a site is built with: the product's own mark where there is one. */
const MADE = { 'next.js': 'nextdotjs', 'asp.net': 'dotnet', typo3: 'typo3' };
export function madeWith(name) {
  const key = String(name || '').toLowerCase(), path = LOGO[MADE[key] || key.replaceAll(/[^a-z0-9]/g, '')];
  return path ? h('span', { class: 'ic mk-logo', 'aria-hidden': 'true', html: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="${path}"/></svg>` }) : ic('code');
}

/** What a visitor can play with on a site, by kind (hub/sitetools.py). @type {Record<string, string>} */
export const KIND_ICON = { calculator: 'calculator', configurator: 'sliders', viewer3d: 'cube', tour: 'door', visualizer: 'camera', picker: 'fit' };

/** Seconds on a slow phone connection until something shows: up to 1.8 is good, over 3 is slow (web.dev's own lines for a phone). */
export const SLOW = 3;
export const UGLY = 30;   // under this a site looks bad to anybody: at 40 an independent reviewer disagreed on 5 sites of 15
export const OLD = 6;     // years since anybody touched the footer
export const outLink = (href, icon, text) => h('a', { class: 'mk-link', href, target: '_blank', rel: 'noopener noreferrer' }, ic(icon), text);
/** A reason from the data starts like a sentence. */
export const cap = (text) => String(text || '').replace(/^\p{Ll}/u, (c) => c.toUpperCase());
export const sum = (list, of) => list.reduce((n, x) => n + (of(x) || 0), 0);

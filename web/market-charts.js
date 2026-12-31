// The pictures of /market: the funnel, the niches as bubbles (money across, need up), one niche's panel, and how many
// sites an AI built. Each mark carries its own words; a tap filters the page (market.js).
import { h, num, s } from './shared.js';
import { AI, cap, compact, hue, ic, icAt, mark, nicheIcon, outLink, plural, sum, tile } from './market-parts.js';

// ------------------------------------------------------------------ the funnel

const STEP = 58, WIDE = 400, SLIM = 5;              // the drawing's own units: a step's height, the widest and the thinnest it gets
const CALM = matchMedia('(prefers-reduced-motion: reduce)');

/** The funnel as one shape. Its width follows the square root of the number: on a straight scale the last three steps
 * would be thinner than a hair. Drops run down it, most of them stopping on the way as the firms do. */
export function funnel(steps, tip) {
  const most = Math.max(1, ...steps.map((x) => x.n || 0)), half = steps.map((x) => Math.max(SLIM, WIDE * Math.sqrt((x.n || 0) / most)) / 2), mid = WIDE / 2, tall = STEP * steps.length;
  const edge = (side) => [...half, half[half.length - 1]].map((w, i) => [mid + side * w, i * STEP]), right = edge(1), left = edge(-1).reverse();
  const draw = s('svg', { viewBox: `0 0 ${WIDE} ${tall}`, class: 'mk-fun', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
    s('defs', null, s('linearGradient', { id: 'mk-fun-g', x1: 0, y1: 0, x2: 0, y2: 1 }, ['0', '.35', '.7', '1'].map((offset, i) => s('stop', { offset, class: `g${i}` })))),
    s('path', { d: `M${right[0].join(' ')}${curve(right)}L${left[0].join(' ')}${curve(left)}Z`, class: 'mk-fun-body' }),
    half.slice(1).map((_, i) => s('path', { d: `M${mid - half[i + 1] - 1} ${(i + 1) * STEP}H${mid + half[i + 1] + 1}`, class: 'mk-fun-cut' })), CALM.matches ? null : drops(half, mid),
    s('path', { d: `M${mid} ${tall - 12}l12 12-12 12-12-12z`, class: 'mk-fun-end' }));
  return h('figure', { class: 'mk-funnel', id: 'funnel', 'aria-label': 'From every firm to the ones to go to first' }, draw, h('ol', null, steps.map((x, i) => {
    const pre = x.estimate ? '≈ ' : '', show = (e) => { if (x.note || x.source) tip.show(e, cap(x.note || x.label), [['', x.source || '']]); };
    return h('li', { style: `--i:${i}`, onpointerenter: show, onpointermove: show, onpointerleave: tip.hide }, h('b', { 'data-n': x.n, 'data-pre': pre }, `${pre}${num(x.n)}`), h('span', null, x.label));
  })));
}
/** A smooth line down through the points. */
const curve = (pts) => pts.slice(1).map(([x, y], i) => { const [px, py] = pts[i], my = (py + y) / 2; return `C${px} ${my} ${x} ${my} ${x} ${y}`; }).join('');

/** Forty drops, each on its own way down, squeezed with the walls; every eighth gets through. */
function drops(half, mid) {
  const deep = half.length;
  return Array.from({ length: 40 }, (_, i) => {
    const through = i % 8 === 0, stop = through ? deep : 1 + (i % 5) * .8, at = ((i * 37) % 40) / 40 * 1.7 - .85, secs = 1.5 + stop * .9;
    const way = Array.from({ length: Math.ceil(stop) + 1 }, (__, k) => [mid + at * half[Math.min(k, deep - 1)], Math.min(k, stop) * STEP]);
    const time = { dur: `${secs}s`, begin: `${-((i * .61) % secs)}s`, repeatCount: 'indefinite' };
    return s('circle', { r: through ? 3 : 2, class: `mk-drip${through ? ' through' : ''}` }, s('animateMotion', { path: `M${way[0].join(' ')}${curve(way)}`, ...time }),
      s('animate', { attributeName: 'opacity', values: '0;.9;.9;0', keyTimes: '0;.12;.8;1', ...time }));
  });
}

/** The funnel's numbers count up to what they already say. */
export function countUp(el) {
  if (CALM.matches) return;
  const list = [...el.querySelectorAll('[data-n]')], t0 = performance.now();
  const step = (now) => {
    const t = Math.min(1, Math.max(0, now - t0) / 1100), e = 1 - (1 - t) ** 4;
    for (const b of list) b.textContent = `${b.dataset.pre}${num(Math.round(Number(b.dataset.n) * e))}`;
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// ------------------------------------------------------------------ the niches as bubbles

export const SOLID = 5;                            // firms to go to first that make a niche worth naming
const median = (list) => { const a = [...list].sort((x, y) => x - y); return a.length ? (a[(a.length - 1) >> 1] + a[a.length >> 1]) / 2 : 50; };

/** The niches worth his time: more money and more need than half of the others, or enough firms to go to first already. */
function corner(niches) {
  const money = median(niches.map((n) => n.money || 0)), need = median(niches.map((n) => n.need || 0));
  return { money, need, has: (n) => ((n.money || 0) >= money && (n.need || 0) >= need) || n.first >= SOLID };
}

/** Where a name fits without lying on another one or on a bubble, or null.  @param {any[]} taken */
function place(b, text, taken, w, hgt) {
  const tw = text.length * 6.4 + 6, th = 15;
  const inside = Math.max(4, Math.min(w - tw - 4, b.x - tw / 2));
  const spots = [[b.x + b.r + 4, b.y - th / 2], [b.x - b.r - 4 - tw, b.y - th / 2], [inside, b.y - b.r - th - 2], [inside, b.y + b.r + 2]];
  for (const [x, y] of spots) {
    const free = x > 2 && y > 2 && x + tw < w - 2 && y + th < hgt - 2 && !taken.some((t) => t.own !== b.n.id && x < t.x + t.w && x + tw > t.x && y < t.y + t.h && y + th > t.y);
    if (free) { taken.push({ x, y, w: tw, h: th, own: '' }); return { x: x + 3, y: y + th - 4 }; }
  }
  return null;
}
/** A name that must show: over the bubbles if need be, only never over another name. */
function force(b, text, taken, w, hgt) {
  return place(b, text, taken, w, hgt) || place(b, text, taken.filter((t) => !t.own), w, hgt);
}

/** Bubbles in pixels: the axes fitted to the data, the biggest first so small ones stay on top. */
function layout(niches, counts, w, hgt) {
  const most = Math.max(1, ...counts.values()), big = w < 520 ? 20 : 30, pad = { l: 34 + big * .5, r: big + 10, t: 40, b: 52 };
  const range = (key) => { const v = niches.map((n) => n[key] || 0), lo = Math.min(...v), hi = Math.max(...v); return [lo - 3, Math.max(hi + 3, lo + 10)]; };
  const [x0, x1] = range('money'), [y0, y1] = range('need');
  const X = (v) => pad.l + (v - x0) / (x1 - x0) * (w - pad.l - pad.r), Y = (v) => hgt - pad.b - (v - y0) / (y1 - y0) * (hgt - pad.t - pad.b);
  const all = niches.map((n) => ({ n, count: counts.get(n.id) || 0, x: X(n.money || 0), y: Y(n.need || 0), r: Math.max(6, Math.sqrt((counts.get(n.id) || 0) / most) * big) }));
  const box = { l: pad.l - big * .5 - 6, t: 24, r: w - 4, b: hgt - 28 };
  spread(all, box);
  return { all: all.sort((a, b) => b.r - a.r), X, Y, box };
}

/** Pushes bubbles that lie on each other apart, a little at a time, so every niche can be seen and tapped. */
function spread(all, box) {
  for (let turn = 0; turn < 80; turn++) {
    all.forEach((a, i) => { for (const [k, b] of all.slice(i + 1).entries()) nudge(a, b, k + 1); });
    for (const b of all) {
      b.x = Math.max(box.l + b.r + 3, Math.min(box.r - b.r - 3, b.x));
      b.y = Math.max(box.t + b.r + 22, Math.min(box.b - b.r - 22, b.y));
    }
  }
}
function nudge(a, b, seed) {
  const dx = a.x - b.x || Math.sin(seed), dy = a.y - b.y || Math.cos(seed), d = Math.hypot(dx, dy), over = a.r + b.r + 2 - d;
  if (over <= 0) return;
  const mine = b.r ** 2 / (a.r ** 2 + b.r ** 2), step = over / 2 / d;   // the big one moves less
  a.x += dx * step * mine;
  a.y += dy * step * mine;
  b.x -= dx * step * (1 - mine);
  b.y -= dy * step * (1 - mine);
}

/** @param {{ niches: any[], counts: Map<string, number>, picked: string, w: number, onPick: (id: string) => void, tip: any }} o */
export function bubbles({ niches, counts, picked, w, onPick, tip }) {
  const hgt = w < 520 ? 380 : 500, good = corner(niches), { all, X, Y, box } = layout(niches, counts, w, hgt), mx = X(good.money), my = Y(good.need);
  const word = (x, y, text, cls = '', anchor = 'start') => s('text', { x, y, class: `mk-corner ${cls}`, 'text-anchor': anchor }, text);
  const small = w < 520, taken = all.map((b) => ({ x: b.x - b.r, y: b.y - b.r, w: 2 * b.r, h: 2 * b.r, own: b.n.id }));
  /** @type {[string, number, number, string, string][]} */ const names = [[small ? 'Can pay, weak' : 'Can pay, weak sites', box.r - 10, box.t + 18, 'best', 'end'], [small ? 'Weak, no money' : 'Weak sites, little money', box.l + 10, box.t + 16, '', 'start'],
    [small ? 'Mostly good' : 'Can pay, mostly good sites', box.r - 10, box.b - 10, '', 'end'], ['Leave', box.l + 10, box.b - 10, '', 'start']];
  for (const [text, x, y, , anchor] of names) taken.push({ x: anchor === 'end' ? x - text.length * 6.6 : x, y: y - 13, w: text.length * 6.6, h: 17, own: '' });
  const must = (b) => b.n.id === picked || b.n.first >= SOLID;
  const order = [...all].sort((a, b) => Number(must(b)) - Number(must(a)) || Number(good.has(b.n)) - Number(good.has(a.n)) || (b.n.first || 0) - (a.n.first || 0) || (b.n.appeal || 0) - (a.n.appeal || 0));
  const labels = order.map((b) => {
    const optional = small && !good.has(b.n) ? null : place(b, b.n.label, taken, w, box.b), at = must(b) ? force(b, b.n.label, taken, w, box.b) : optional;
    return at ? s('text', { x: at.x, y: at.y, class: `mk-bname${b.n.id === picked ? ' on' : ''}${good.has(b.n) ? ' best' : ''}` }, b.n.label) : null;
  });
  return s('svg', { viewBox: `0 0 ${w} ${hgt}`, width: w, height: hgt, class: `mk-bubbles${picked ? ' has-pick' : ''}`, role: 'group', 'aria-label': 'Niches by money and need' },
    s('rect', { x: box.l, y: box.t, width: box.r - box.l, height: box.b - box.t, rx: 12, class: 'mk-plot' }),
    s('path', { d: `M${mx} ${box.t}H${box.r - 12}a12 12 0 0 1 12 12V${my}H${mx}z`, class: 'mk-best' }),
    s('path', { d: `M${mx} ${box.t}V${box.b}M${box.l} ${my}H${box.r}`, class: 'mk-cross' }),
    names.map(([text, x, y, cls, anchor]) => word(x, y, text, cls, anchor)),
    word(box.l, hgt - 8, 'Small budgets', 'axis'), word(box.r, hgt - 8, 'Can pay a lot →', 'axis', 'end'),
    s('text', { transform: `translate(14 ${box.b}) rotate(-90)`, class: 'mk-corner axis' }, 'Good sites'),
    s('text', { transform: `translate(14 ${box.t}) rotate(-90)`, class: 'mk-corner axis', 'text-anchor': 'end' }, 'Weak sites →'),
    all.map((b, i) => bubble(b, i, { best: good.has(b.n), on: b.n.id === picked }, onPick, tip)), labels.filter(Boolean));
}

function bubble(b, i, { best, on }, onPick, tip) {
  const { n } = b, show = (e) => (e.pointerType === 'touch' || (e.type === 'focus' && !e.currentTarget.matches(':focus-visible'))) || tip.show(e, n.label, [[num(b.count), b.count === 1 ? 'firm' : 'firms'], [num(n.first), 'to go to first'], [num(n.money), 'money'], [num(n.need), 'need']]);
  return s('g', { class: `mk-bubble${best ? ' best' : ''}${on ? ' on' : ''}${b.count ? '' : ' empty'}`, role: 'button', tabindex: 0, 'aria-pressed': String(on), 'data-k': `niche:${n.id}`, style: `${hue(n)};--i:${i};transform-origin:${b.x}px ${b.y}px`,
    'aria-label': `${n.label}: ${plural(b.count, 'firm')}, money ${num(n.money)}, need ${num(n.need)}`,
    onclick: () => onPick(n.id), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(n.id); } },
    onpointerenter: show, onpointermove: show, onfocus: show, onpointerleave: tip.hide, onblur: tip.hide },
  s('circle', { cx: b.x, cy: b.y, r: Math.max(14, b.r), class: 'hit' }), s('circle', { cx: b.x, cy: b.y, r: b.r }), n.first >= SOLID ? s('circle', { cx: b.x, cy: b.y, r: b.r + 4, class: 'mk-halo' }) : null,
  b.r >= 11 ? icAt(nicheIcon(n), b.x, b.y, Math.min(20, b.r * 1.1)) : null);
}

// ------------------------------------------------------------------ the panel beside the bubbles

const FEW = 6;

/** Most firms to go to first on top; the engine's own order where they tie. */
export const byTargets = (a, b) => (b.first || 0) - (a.first || 0) || (b.appeal || 0) - (a.appeal || 0);
/** No niche picked: the best ones to sell to, each with what a customer brings them and how their sites are. The rest unfolds. */
export function bestNiches(niches, all, currency, { onPick, onAll }) {
  const list = [...niches].sort(byTargets), shown = all ? list : list.slice(0, FEW);
  return h('div', { class: 'mk-side' }, h('h3', null, all ? 'Every niche, best first' : 'Best to sell to'),
    h('div', { class: `mk-nrows${all ? ' all' : ''}` }, shown.map((n, i) => h('button', { type: 'button', class: 'mk-nrow', 'data-k': `row:${n.id}`, style: `--i:${Math.min(i, 9)}`, onclick: () => onPick(n.id) },
      tile(n), h('strong', null, n.label), h('span', { class: 'mk-first', title: `${num(n.first)} to go to first` }, mark('first'), h('b', null, num(n.first))),
      h('span', { class: 'mk-worth', title: 'What one customer brings them' }, n.value_high ? `${brief(n)} ${currency} a customer` : ''), blocks(sites(n), n.label)))),
    list.length > FEW ? h('button', { type: 'button', class: 'mk-more', 'data-k': 'niches:all', onclick: onAll }, all ? 'Show fewer' : `Show all ${num(list.length)}`) : null);
}
/** 600K to 1.8M: what one customer brings, short. */
function brief(n) {
  const one = (v) => (v >= 1e6 ? `${num(v / 1e6, 1, 0)}M` : v >= 1e3 ? `${num(v / 1e3)}K` : num(v)), lo = one(n.value_low ?? n.value_high), hi = one(n.value_high);
  return lo === hi ? hi : `${lo} to ${hi}`;
}
const sites = (n) => [{ name: 'Good', n: n.good, cls: 'good' }, { name: 'OK', n: n.ok, cls: 'ok' }, { name: 'Weak', n: n.weak, cls: 'weak' },
  { name: 'Down', n: n.dead, cls: 'dead' }, { name: 'No site found', n: n.none || 0, cls: 'none' }].filter((p) => p.n > 0);
const said = (parts, label) => `${label}, websites: ${parts.map((p) => `${p.name} ${num(p.n)}`).join(', ')}`;
/** The split alone, thin: its words on hover. */
const blocks = (parts, label) => h('span', { class: 'mk-split thin', role: 'img', 'aria-label': said(parts, label), title: said(parts, label) }, parts.map((p) => h('i', { class: p.cls, style: `flex-grow:${p.n}` })));

/** A whole split into named parts: blocks with their number when it fits, and the names under it in the same order. */
function split(parts, label) {
  const total = sum(parts, (p) => p.n);
  return h('div', { class: 'mk-split', role: 'img', 'aria-label': said(parts, label) },
    h('div', { class: 'mk-blocks' }, parts.map((p) => h('i', { class: p.cls, style: `flex-grow:${p.n}`, title: `${p.name}: ${num(p.n)}` }, p.n / total > .1 ? num(p.n) : null))),
    h('div', { class: 'mk-names' }, parts.map((p) => h('span', null, h('i', { class: p.cls }), p.name, p.n / total > .1 ? null : h('b', null, num(p.n))))));
}

const MARGIN = { high: 'High margin', mid: 'Middling margin', low: 'Thin margin' };
const price = (n, currency) => `${[n.value_low, n.value_high].filter((v) => v != null).map((v) => num(v)).join(' to ')} ${currency}`;

/** One niche: sell here or not, what a customer is worth to them, the state of their sites, and what not to say. */
export function nichePanel(n, currency, { onShow, onClose }) {
  const unread = Math.max(0, (n.listed || 0) - sum(sites(n), (p) => p.n));
  return h('div', { class: 'mk-side mk-niche', id: 'niche' },
    h('header', null, tile(n, 'big'), h('h3', null, n.label),
      h('button', { type: 'button', class: 'mk-x', 'aria-label': 'All niches', 'data-k': 'niche:close', onclick: onClose }, ic('cross'))),
    n.verdict ? h('p', { class: 'mk-verdict' }, n.verdict) : null,
    n.value_low != null || n.value_high != null ? h('div', { class: 'mk-value' }, h('span', { class: 'mk-k' }, 'One customer brings them'), h('b', null, price(n, currency)),
      h('span', null, cap(n.value_note), MARGIN[n.margin] ? h('em', { class: n.margin }, MARGIN[n.margin]) : null), n.value_url ? outLink(n.value_url, 'out', 'Source') : null) : null,
    h('div', null, h('span', { class: 'mk-k' }, 'Their websites'), split([...sites(n), { name: 'Not checked', n: unread, cls: 'rest' }].filter((p) => p.n > 0), n.label)),
    n.limit ? h('p', { class: 'mk-limit' }, ic('alert'), h('span', null, cap(n.limit))) : null,
    h('button', { type: 'button', class: 'primary mk-show', onclick: onShow }, 'Show the firms', ic('down')));
}

// ------------------------------------------------------------------ built with AI

/** How many sites an AI built, by how sure that is, and with which tool. `count(value)`: the firms that filter would show.
 * @param {{ ai: any, value: string, count: (v: string) => number, onPick: (v: string) => void, whole: boolean }} o */
export function aiBlock({ ai, value, count, onPick, whole }) {
  const kinds = Object.keys(AI).map((k) => ({ k, n: count(k) })), most = Math.max(1, ...kinds.map((x) => x.n));
  const tools = (ai.tools || []).map((t) => ({ name: t.name, n: count(`tool:${t.name}`) })).filter((t) => t.n).sort((a, b) => b.n - a.n).slice(0, 8), top = Math.max(1, ...tools.map((t) => t.n));
  const bar = (v, name, n, max, cls, icon) => h('button', { type: 'button', class: `mk-hbar ${cls}${value === v ? ' on' : ''}`, 'aria-pressed': String(value === v), 'data-k': `ai:${v}`, onclick: () => onPick(value === v ? '' : v) },
    h('span', null, icon ? ic(icon) : null, name), h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${100 * n / max}%` })), h('b', null, num(n)));
  return h('div', { class: 'mk-ai' },
    h('div', { class: 'panel' }, h('h3', null, 'How sure we are'), kinds.map((x) => bar(x.k, AI[x.k], x.n, most, x.k, '')),
      whole && ai.read ? h('p', { class: 'mk-small', title: cap(ai.note || '') }, `Out of ${compact(ai.read)} sites`) : null),
    h('div', { class: 'panel' }, h('h3', null, 'Built with'), tools.length ? tools.map((t) => bar(`tool:${t.name}`, t.name, t.n, top, 'tool', '')) : h('p', { class: 'mk-small' }, 'No tool named in this selection.')));
}

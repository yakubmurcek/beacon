// The pictures of /market: the funnel, the niches as bubbles (money across, need up), one niche's panel, and what the
// sites are built with. Each mark carries its own words; a tap filters the page (market.js).
import { h, num, s } from './shared.js';
import { AI, cap, hue, ic, icAt, madeWith, mark, nicheIcon, outLink, plural, sum, tile } from './market-parts.js';

// ------------------------------------------------------------------ the funnel

const CALM = matchMedia('(prefers-reduced-motion: reduce)');
const THIN = 3;                                     // the thinnest a step gets, % of the widest

/** The funnel: a straight bar per step, joined by what gets through. A bar's width follows the square root of its number
 * (on a straight scale the last three would be thinner than a hair). A step under the pointer, the focus or a tap tells
 * what it is and how many made it there; one the page can show has a button for it.
 * @param {any[]} steps  @param {{ shows: Record<string, { word: string, go: () => void }> }} o */
export function funnel(steps, { shows }) {
  const most = Math.max(1, ...steps.map((x) => x.n || 0)), wide = steps.map((x) => Math.max(THIN, 100 * Math.sqrt((x.n || 0) / most)));
  const say = h('div', { class: 'mk-fsay', 'aria-live': 'polite' }), rows = steps.map((x, i) => {
    const next = wide[i + 1], here = wide[i], cut = (w) => [50 - w / 2, 50 + w / 2];
    const beam = next == null ? null : h('u', { style: `clip-path:polygon(${cut(here)[0]}% 0,${cut(here)[1]}% 0,${cut(next)[1]}% 100%,${cut(next)[0]}% 100%)` });
    return h('button', { type: 'button', class: 'mk-fstep', style: `--i:${i};--at:${steps.length > 1 ? 100 * i / (steps.length - 1) : 0}%`, 'data-k': `step:${x.id}`, onpointerenter: () => pick(i), onfocus: () => pick(i), onclick: () => pick(i) },
      h('span', { class: 'mk-fpic', 'aria-hidden': 'true' }, h('i', { style: `width:${here}%` }), beam),
      h('span', { class: 'mk-fword' }, h('b', { 'data-n': x.n, 'data-pre': x.estimate ? '≈ ' : '' }, `${x.estimate ? '≈ ' : ''}${num(x.n)}`), h('span', null, x.label)));
  });
  function pick(at) {
    rows.forEach((r, i) => { r.classList.toggle('on', i === at); r.setAttribute('aria-pressed', String(i === at)); });
    const x = steps[at], before = steps[at - 1], show = shows[x.id];
    say.style.setProperty('--at', `${100 * at / Math.max(1, steps.length - 1)}%`);
    say.replaceChildren(before && x.n ? h('p', { class: 'mk-fshare' }, h('b', null, `1 in ${num(before.n / x.n, before.n / x.n < 10 ? 1 : 0, 0)}`), h('span', null, `of “${before.label}”`)) : h('p', { class: 'mk-fshare' }, h('b', null, 'Everybody'), h('span', null, 'the whole city')),
      h('p', { class: 'mk-fnote' }, cap(x.note || x.label), x.source ? h('small', null, x.url ? outLink(x.url, 'out', x.source) : `Source: ${x.source}`) : null),
      show ? h('button', { type: 'button', class: 'primary', onclick: show.go }, show.word) : '');
  }
  pick(steps.length - 1);
  return h('figure', { class: 'mk-funnel', id: 'funnel', 'aria-label': 'From every firm to the ones to go to first' }, h('div', { class: 'mk-fsteps' }, rows), h('div', { class: 'mk-fside' }, say));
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

/** Where a name fits without lying on another one or on a bubble, or null. `far`: it may stand off, with a line back to
 * its bubble, so a name never seems to belong to the neighbour.  @param {any[]} taken */
function place(b, tw, taken, w, hgt, far = false) {
  const th = 17, free = (x, y) => x > 2 && y > 2 && x + tw < w - 2 && y + th < hgt - 2 && !taken.some((t) => x < t.x + t.w && x + tw > t.x && y < t.y + t.h && y + th > t.y);
  const rim = b.r + (b.n.first >= SOLID ? 7 : 3);
  /** @type {[number, number, boolean][]} */ const spots = [[b.x + rim, b.y - th / 2, false], [b.x - rim - tw, b.y - th / 2, false], [b.x - tw / 2, b.y - rim - th, false], [b.x - tw / 2, b.y + rim, false]];
  if (far) {
    for (const off of [16, 30, 46, 64, 84]) {
      for (let a = 0; a < 16; a++) {
        const dx = Math.cos(a * Math.PI / 8), dy = Math.sin(a * Math.PI / 8), cx = b.x + dx * (rim + off), cy = b.y + dy * (rim + off);
        spots.push([dx > .3 ? cx : dx < -.3 ? cx - tw : cx - tw / 2, cy - th / 2, true]);
      }
    }
  }
  const at = spots.find(([x, y]) => free(x, y));
  if (!at) return null;
  const [x, y, off] = at;
  taken.push({ x, y, w: tw, h: th });
  const ex = Math.max(x, Math.min(x + tw, b.x)), ey = y + th / 2, d = Math.hypot(ex - b.x, ey - b.y) || 1;
  return { x: x + 3, y: y + th - 5, line: off ? `M${b.x + (ex - b.x) / d * b.r} ${b.y + (ey - b.y) / d * b.r}L${ex} ${ey}` : '' };
}

/** 0-1 for each value: half its size, half its place in the order, so a crowd of near-equal niches spreads out and
 * more still always means further. The axes carry words, not numbers, for this reason. @param {number[]} list */
function spreadOut(list) {
  const lo = Math.min(...list), hi = Math.max(...list), order = [...list].sort((a, b) => a - b);
  return (v) => { const at = (order.indexOf(v) + order.lastIndexOf(v)) / 2 / Math.max(1, order.length - 1); return .45 * (v - lo) / Math.max(1, hi - lo) + .55 * at; };
}

/** Bubbles in pixels, the biggest first so small ones stay on top. */
function layout(niches, counts, w, hgt) {
  const small = w < 520, most = Math.max(1, ...counts.values()), big = small ? 20 : 36, box = { l: small ? 26 : 32, t: 4, r: w - 4, b: hgt - 26 };
  const fx = spreadOut(niches.map((n) => n.money || 0)), fy = spreadOut(niches.map((n) => n.need || 0)), in_ = small ? 16 : 34;
  const X = (v) => box.l + in_ + fx(v) * (box.r - box.l - 2 * in_), Y = (v) => box.b - 40 - fy(v) * (box.b - box.t - 40 - 46);
  const all = niches.map((n) => ({ n, count: counts.get(n.id) || 0, x: X(n.money || 0), y: Y(n.need || 0), r: Math.max(small ? 5 : 7, Math.sqrt((counts.get(n.id) || 0) / most) * big) }));
  spread(all, box);
  return { all: all.sort((a, b) => b.r - a.r), X, Y, box };
}

/** Pushes bubbles that lie on each other apart, a little at a time, so every niche can be seen and tapped. */
function spread(all, box) {
  for (let turn = 0; turn < 80; turn++) {
    all.forEach((a, i) => { for (const [k, b] of all.slice(i + 1).entries()) nudge(a, b, k + 1); });
    for (const b of all) {
      b.x = Math.max(box.l + b.r + 3, Math.min(box.r - b.r - 3, b.x));
      b.y = Math.max(box.t + b.r + 30, Math.min(box.b - b.r - 26, b.y));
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

/** Where the line between the two halves runs: midway from the last one under it to the first one over. */
function between(niches, key, line, at) {
  const all = niches.map((n) => n[key] || 0), under = all.filter((v) => v < line), over = all.filter((v) => v >= line);
  return under.length && over.length ? (at(Math.max(...under)) + at(Math.min(...over))) / 2 : at(line);
}

/** @param {{ niches: any[], counts: Map<string, number>, picked: string, w: number, hgt: number, currency: string, onPick: (id: string) => void, tip: any }} o */
export function bubbles({ niches, counts, picked, w, hgt, currency, onPick, tip }) {
  const good = corner(niches), { all, X, Y, box } = layout(niches, counts, w, hgt), small = w < 520;
  const mx = between(niches, 'money', good.money, X), my = between(niches, 'need', good.need, Y);
  const word = (x, y, text, cls = '', anchor = 'start') => s('text', { x, y, class: `mk-corner ${cls}`, 'text-anchor': anchor }, text);
  /** @type {{ x: number, y: number, w: number, h: number }[]} */ const taken = all.map((b) => { const r = b.r + (b.n.first >= SOLID ? 4 : 0); return { x: b.x - r, y: b.y - r, w: 2 * r, h: 2 * r }; });
  /** @type {[string, number, number, string, string][]} */ const names = [[small ? 'Can pay, weak' : 'Can pay, weak sites', box.r - 14, box.t + 24, 'best', 'end'], [small ? 'Weak, no money' : 'Weak sites, little money', box.l + 14, box.t + 23, '', 'start'],
    [small ? 'Mostly good' : 'Can pay, mostly good sites', box.r - 14, box.b - 12, '', 'end'], ['Leave', box.l + 14, box.b - 12, '', 'start']];
  for (const [text, x, y, , anchor] of names) taken.push({ x: anchor === 'end' ? x - text.length * 7.4 : x, y: y - 14, w: text.length * 7.4, h: 19 });
  const must = (b) => b.n.id === picked || b.n.first >= SOLID;
  const order = [...all].sort((a, b) => Number(must(b)) - Number(must(a)) || Number(good.has(b.n)) - Number(good.has(a.n)) || (b.n.first || 0) - (a.n.first || 0) || b.r - a.r);
  const labels = order.map((b) => {
    if (small && !must(b)) return null;
    const count = must(b) && b.n.first ? ` ${num(b.n.first)}` : '', at = place(b, (b.n.label.length + count.length) * 6.7 + 6, taken, w, box.b, must(b));
    return at ? s('g', { class: `mk-bname${b.n.id === picked ? ' on' : ''}${good.has(b.n) ? ' best' : ''}` }, at.line ? s('path', { d: at.line }) : null, s('text', { x: at.x, y: at.y }, b.n.label, count ? s('tspan', null, count) : null)) : null;
  });
  const dots = Array.from({ length: 9 }, (_, i) => Array.from({ length: small ? 6 : 15 }, (__, k) => s('circle', { cx: box.l + (k + .5) * (box.r - box.l) / (small ? 6 : 15), cy: box.t + (i + .5) * (box.b - box.t) / 9, r: 1 })));
  return s('svg', { viewBox: `0 0 ${w} ${hgt}`, width: w, height: hgt, class: `mk-bubbles${picked ? ' has-pick' : ''}`, role: 'group', 'aria-label': 'Niches by money and need' },
    s('defs', null, s('linearGradient', { id: 'mk-best-g', x1: 0, y1: 1, x2: 1, y2: 0 }, s('stop', { offset: 0, class: 'g0' }), s('stop', { offset: 1, class: 'g1' }))),
    s('rect', { x: box.l, y: box.t, width: box.r - box.l, height: box.b - box.t, rx: 16, class: 'mk-plot' }),
    s('path', { d: `M${mx} ${box.t}H${box.r - 16}a16 16 0 0 1 16 16V${my}H${mx}z`, class: 'mk-best' }), s('g', { class: 'mk-dots' }, dots.flat()),
    s('path', { d: `M${mx} ${box.t}V${box.b}M${box.l} ${my}H${box.r}`, class: 'mk-cross' }),
    names.map(([text, x, y, cls, anchor]) => word(x, y, text, cls, anchor)),
    word(box.l, hgt - 6, 'Small budgets', 'axis'), word(box.r, hgt - 6, 'Can pay a lot →', 'axis', 'end'),
    s('text', { transform: `translate(14 ${box.b}) rotate(-90)`, class: 'mk-corner axis' }, 'Good sites'),
    s('text', { transform: `translate(14 ${box.t}) rotate(-90)`, class: 'mk-corner axis', 'text-anchor': 'end' }, 'Weak sites →'),
    all.map((b, i) => bubble(b, i, { best: good.has(b.n), on: b.n.id === picked, currency }, onPick, tip)), labels.filter(Boolean));
}

/** A niche in numbers anyone can read: no score of ours, only firms, sites and money. */
const facts = ({ n, count }, currency) => [[num(count), count === 1 ? 'firm' : 'firms'], ...(n.first ? [[num(n.first), 'to write to first']] : []),
  ...(n.judged ? [[`${num(n.weak || 0)} of ${num(n.judged)}`, 'sites are weak']] : []), ...(n.value_high ? [[`${brief(n)} ${currency}`, 'one customer brings them']] : [])];

function bubble(b, i, { best, on, currency }, onPick, tip) {
  const { n } = b, show = (e) => (e.pointerType === 'touch' || (e.type === 'focus' && !e.currentTarget.matches(':focus-visible'))) || tip.show(e, n.label, facts(b, currency), n.verdict);
  return s('g', { class: `mk-bubble${best ? ' best' : ''}${on ? ' on' : ''}${b.count ? '' : ' empty'}`, role: 'button', tabindex: 0, 'aria-pressed': String(on), 'data-k': `niche:${n.id}`, style: `${hue(n)};--i:${i};transform-origin:${b.x}px ${b.y}px`,
    'aria-label': `${n.label}: ${facts(b, currency).map((x) => x.join(' ')).join(', ')}`,
    onclick: () => onPick(n.id), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(n.id); } },
    onpointerenter: show, onpointermove: show, onfocus: show, onpointerleave: tip.hide, onblur: tip.hide },
  s('circle', { cx: b.x, cy: b.y, r: Math.max(14, b.r), class: 'hit' }), s('circle', { cx: b.x, cy: b.y, r: b.r }), n.first >= SOLID ? s('circle', { cx: b.x, cy: b.y, r: b.r + 4, class: 'mk-halo' }) : null,
  b.r >= 11 ? icAt(nicheIcon(n), b.x, b.y, Math.min(24, b.r * 1.05)) : null);
}

// ------------------------------------------------------------------ the best niches, and one niche's panel

const FEW = 6;

/** Most firms to go to first on top; the engine's own order where they tie. */
export const byTargets = (a, b) => (b.first || 0) - (a.first || 0) || (b.appeal || 0) - (a.appeal || 0);
/** Under the picture: the best niches to sell to, each with its firms to go to first and what one customer brings them. */
export function bestNiches(niches, picked, currency, onPick) {
  return h('div', { class: 'mk-strip', role: 'group', 'aria-label': 'Best to sell to' }, [...niches].sort(byTargets).slice(0, FEW).map((n, i) =>
    h('button', { type: 'button', class: `mk-ncard${n.id === picked ? ' on' : ''}`, 'data-k': `row:${n.id}`, 'aria-pressed': String(n.id === picked), style: `${hue(n)};--i:${i}`, onclick: () => onPick(n.id) }, tile(n),
      h('strong', null, n.label), h('span', { class: 'mk-first' }, mark('first'), h('b', null, num(n.first)), 'to write to first'),
      h('span', { class: 'mk-worth', title: 'What one customer brings them' }, n.value_high ? `A client: ${brief(n)} ${currency}` : ''))));
}
/** 600K to 1.8M: what one customer brings, short. */
function brief(n) {
  const one = (v) => (v >= 1e6 ? `${num(v / 1e6, 1, 0)}M` : v >= 1e3 ? `${num(v / 1e3)}K` : num(v)), lo = one(n.value_low ?? n.value_high), hi = one(n.value_high);
  return lo === hi ? hi : `${lo} to ${hi}`;
}
const sites = (n) => [{ name: 'Good', n: n.good, cls: 'good' }, { name: 'OK', n: n.ok, cls: 'ok' }, { name: 'Weak', n: n.weak, cls: 'weak' },
  { name: 'Down', n: n.dead, cls: 'dead' }, { name: 'No site found', n: n.none || 0, cls: 'none' }].filter((p) => p.n > 0);
const said = (parts, label) => `${label}, websites: ${parts.map((p) => `${p.name} ${num(p.n)}`).join(', ')}`;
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
export function nichePanel(n, currency, { onClose }) {
  const unread = Math.max(0, (n.listed || 0) - sum(sites(n), (p) => p.n));
  return h('div', { class: 'mk-side mk-niche', id: 'niche' },
    h('header', null, tile(n, 'big'), h('h3', null, n.label),
      h('button', { type: 'button', class: 'mk-x', 'aria-label': 'All niches', 'data-k': 'niche:close', onclick: onClose }, ic('cross'))),
    n.verdict ? h('p', { class: 'mk-verdict' }, n.verdict) : null,
    n.value_low != null || n.value_high != null ? h('div', { class: 'mk-value' }, h('span', { class: 'mk-k' }, 'One customer brings them'), h('b', null, price(n, currency)),
      h('span', null, cap(n.value_note), MARGIN[n.margin] ? h('em', { class: n.margin }, MARGIN[n.margin]) : null), n.value_url ? outLink(n.value_url, 'out', 'Source') : null) : null,
    h('div', null, h('span', { class: 'mk-k' }, 'Their websites'), split([...sites(n), { name: 'Not checked', n: unread, cls: 'rest' }].filter((p) => p.n > 0), n.label)),
    n.limit ? h('p', { class: 'mk-limit' }, ic('alert'), h('span', null, cap(n.limit))) : null);
}

// ------------------------------------------------------------------ what the sites are built with

/** Which tool built each site, and how many an AI built. `count(key, value)`: the firms that filter would show.
 * @param {{ builders: [string, number][], unknown: number, ai: any, st: Record<string, string>, count: (key: string, v: string) => number, onPick: (key: string, v: string) => void, whole: boolean }} o */
export function builtBlock({ builders, unknown, ai, st, count, onPick, whole }) {
  const bar = (key, v, name, n, max, cls, icon) => h('button', { type: 'button', class: `mk-hbar ${cls}${st[key] === v ? ' on' : ''}`, 'aria-pressed': String(st[key] === v), 'data-k': `${key}:${v}`, onclick: () => onPick(key, st[key] === v ? '' : v) },
    h('span', null, icon, name), h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${100 * n / max}%` })), h('b', null, num(n)));
  const list = builders.slice(0, 12), top = Math.max(1, ...list.map(([, n]) => n)), sure = Object.keys(AI).map((k) => ({ k, n: count('ai', k) })), most = Math.max(1, ...sure.map((x) => x.n));
  const tools = (ai.tools || []).map((t) => ({ name: t.name, n: count('ai', `tool:${t.name}`) })).filter((t) => t.n).sort((a, b) => b.n - a.n).slice(0, 6), best = Math.max(1, ...tools.map((t) => t.n));
  return h('div', { class: 'mk-ai' },
    h('section', null, h('h3', null, 'Built with'), list.length ? list.map(([name, n]) => bar('builder', name, name, n, top, 'made', madeWith(name))) : h('p', { class: 'mk-small' }, 'No tool recognised in this selection.'),
      unknown ? h('p', { class: 'mk-small' }, `${num(unknown)} more carry no mark we know`) : null),
    h('section', null, h('h3', null, 'Built by an AI: how sure'), sure.map((x) => bar('ai', x.k, AI[x.k], x.n, most, x.k, ic('spark'))),
      whole && ai.read ? h('p', { class: 'mk-small' }, `Out of ${compact(ai.read)} sites. ${cap(ai.note || '')}`) : null,
      tools.length ? [h('h3', { class: 'mk-gap' }, 'With which AI tool'), ...tools.map((t) => bar('ai', `tool:${t.name}`, t.name, t.n, best, 'tool', ic('bot')))] : null));
}

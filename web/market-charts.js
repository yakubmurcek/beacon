// The pictures of /market: the funnel, the niches as bubbles (money across, need up), one niche's panel, and how many
// sites an AI built. Each mark carries its own words; a tap filters the page (market.js).
import { h, num, s } from './shared.js';
import { AI, cap, compact, ic, icAt, meter, nicheIcon, outLink, plural, sum } from './market-parts.js';

// ------------------------------------------------------------------ the funnel

/** Each step as a centred bar, narrower and brighter to the last. Widths follow the size of the number on a log scale:
 * on a true scale the last step would be a hair. */
export function funnel(steps) {
  const most = Math.log(Math.max(...steps.map((x) => x.n || 1), 2)), wide = (n) => Math.max(24, Math.round(100 * Math.log(Math.max(2, n || 0)) ** 2 / most ** 2));
  return h('figure', { class: 'mk-funnel', id: 'funnel', 'aria-label': 'From every firm to the ones to go to first' },
    h('ol', null, steps.map((x, i) => h('li', { class: i === steps.length - 1 ? 'last' : null, style: `--w:${wide(x.n)}%;--next:${wide(steps[i + 1]?.n ?? x.n)}%;--on:${Math.round(18 + 62 * i / Math.max(1, steps.length - 1))}%` },
      h('div', { class: 'mk-step' }, h('b', null, `${x.estimate ? '≈ ' : ''}${num(x.n)}`)),
      h('div', { class: 'mk-step-t' }, h('strong', null, x.label), x.estimate ? h('em', null, 'estimate') : null,
        x.note ? h('span', null, cap(x.note)) : null,
        x.source ? sourceOf(x) : null)))),
    h('figcaption', null, 'Bars show the order, not true proportions.'));
}
const sourceOf = (x) => (x.url ? h('a', { class: 'mk-src', href: x.url, target: '_blank', rel: 'noopener noreferrer' }, x.source, ic('out')) : h('small', { class: 'mk-src' }, x.source));

// ------------------------------------------------------------------ the niches as bubbles

const median = (list) => { const a = [...list].sort((x, y) => x - y); return a.length ? (a[(a.length - 1) >> 1] + a[a.length >> 1]) / 2 : 50; };

/** The niches with more money and more need than half of the others: the corner to sell in. */
export function corner(niches) {
  const money = median(niches.map((n) => n.money || 0)), need = median(niches.map((n) => n.need || 0));
  return { money, need, has: (n) => (n.money || 0) >= money && (n.need || 0) >= need };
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

/** Bubbles in pixels: the axes fitted to the data, the biggest first so small ones stay on top. */
function layout(niches, counts, w, hgt) {
  const most = Math.max(1, ...counts.values()), big = w < 520 ? 20 : 30, pad = { l: 34 + big * .5, r: big + 10, t: 40, b: 52 };
  const range = (key) => { const v = niches.map((n) => n[key] || 0), lo = Math.min(...v), hi = Math.max(...v); return [lo - 3, Math.max(hi + 3, lo + 10)]; };
  const [x0, x1] = range('money'), [y0, y1] = range('need');
  const X = (v) => pad.l + (v - x0) / (x1 - x0) * (w - pad.l - pad.r), Y = (v) => hgt - pad.b - (v - y0) / (y1 - y0) * (hgt - pad.t - pad.b);
  const all = niches.map((n) => ({ n, count: counts.get(n.id) || 0, x: X(n.money || 0), y: Y(n.need || 0), r: Math.max(6, Math.sqrt((counts.get(n.id) || 0) / most) * big) }));
  return { all: all.sort((a, b) => b.r - a.r), X, Y, box: { l: pad.l - big * .5 - 6, t: 24, r: w - 4, b: hgt - 28 } };
}

/** @param {{ niches: any[], counts: Map<string, number>, picked: string, w: number, onPick: (id: string) => void, tip: any }} o */
export function bubbles({ niches, counts, picked, w, onPick, tip }) {
  const hgt = w < 520 ? 380 : 460, good = corner(niches), { all, X, Y, box } = layout(niches, counts, w, hgt), mx = X(good.money), my = Y(good.need);
  const word = (x, y, text, cls = '', anchor = 'start') => s('text', { x, y, class: `mk-corner ${cls}`, 'text-anchor': anchor }, text);
  const small = w < 520, taken = all.map((b) => ({ x: b.x - b.r, y: b.y - b.r, w: 2 * b.r, h: 2 * b.r, own: b.n.id }));
  /** @type {[string, number, number, string, string][]} */ const names = [['Sell here', box.r - 10, box.t + 16, 'best', 'end'], [small ? 'Weak sites, no money' : 'Weak sites, little money', box.l + 10, box.t + 16, '', 'start'],
    [small ? 'Rich, good sites' : 'Money, but good sites already', box.r - 10, box.b - 10, '', 'end'], ['Leave', box.l + 10, box.b - 10, '', 'start']];
  for (const [text, x, y, , anchor] of names) taken.push({ x: anchor === 'end' ? x - text.length * 6.6 : x, y: y - 13, w: text.length * 6.6, h: 17, own: '' });
  const order = [...all].sort((a, b) => Number(b.n.id === picked) - Number(a.n.id === picked) || Number(good.has(b.n)) - Number(good.has(a.n)) || (b.n.appeal || 0) - (a.n.appeal || 0));
  const labels = order.map((b) => {
    const at = small && !good.has(b.n) && b.n.id !== picked ? null : place(b, b.n.label, taken, w, box.b);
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
    all.map((b) => bubble(b, good.has(b.n), b.n.id === picked, onPick, tip)), labels.filter(Boolean));
}

function bubble(b, best, on, onPick, tip) {
  const { n } = b, show = (e) => (e.pointerType === 'touch' || (e.type === 'focus' && !e.currentTarget.matches(':focus-visible'))) || tip.show(e, n.label, [[plural(b.count, 'firm'), ''], [num(n.money), 'money'], [num(n.need), 'need'], [num(n.first), 'to go to first']]);
  return s('g', { class: `mk-bubble${best ? ' best' : ''}${on ? ' on' : ''}${b.count ? '' : ' empty'}`, role: 'button', tabindex: 0, 'aria-pressed': String(on), 'data-k': `niche:${n.id}`,
    'aria-label': `${n.label}: ${plural(b.count, 'firm')}, money ${num(n.money)}, need ${num(n.need)}`,
    onclick: () => onPick(n.id), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(n.id); } },
    onpointerenter: show, onpointermove: show, onfocus: show, onpointerleave: tip.hide, onblur: tip.hide },
  s('circle', { cx: b.x, cy: b.y, r: Math.max(14, b.r), class: 'hit' }), s('circle', { cx: b.x, cy: b.y, r: b.r }),
  b.r >= 11 ? icAt(nicheIcon(n), b.x, b.y, Math.min(20, b.r * 1.1)) : null);
}

// ------------------------------------------------------------------ the panel beside the bubbles

const FEW = 6;

/** No niche picked: the best ones to sell to, as rows with their two bars. The rest unfolds: the chart in rows. */
export function bestNiches(niches, all, onPick, onAll) {
  const list = [...niches].sort((a, b) => (b.appeal || 0) - (a.appeal || 0)), shown = all ? list : list.slice(0, FEW);
  return h('div', { class: 'mk-side' }, h('h3', null, all ? 'Every niche, best first' : 'Best niches to sell to'),
    h('div', { class: `mk-nrows${all ? ' all' : ''}` }, shown.map((n) => h('button', { type: 'button', class: 'mk-nrow', 'data-k': `row:${n.id}`, onclick: () => onPick(n.id) },
      h('span', { class: 'mk-tile' }, ic(nicheIcon(n))), h('span', { class: 'mk-nname' }, h('strong', null, n.label), h('span', { class: 'mk-first' }, h('b', null, num(n.first)), ' to go to first')),
      meter('coin', 'Money', n.money), meter('broken', 'Need', n.need)))),
    list.length > FEW ? h('button', { type: 'button', class: 'mk-more', 'data-k': 'niches:all', onclick: onAll }, all ? 'Show fewer' : `Show all ${num(list.length)}`) : null);
}

/** A whole split into named parts: blocks with their number when it fits, and the names under it in the same order. */
export function split(parts, label) {
  const total = sum(parts, (p) => p.n), live = parts.filter((p) => p.n > 0);
  return h('div', { class: 'mk-split', role: 'img', 'aria-label': `${label}: ${live.map((p) => `${p.name} ${num(p.n)}`).join(', ')}` },
    h('div', { class: 'mk-blocks' }, live.map((p) => h('i', { class: p.cls, style: `flex-grow:${p.n}`, title: `${p.name}: ${num(p.n)}` }, p.n / total > .1 ? num(p.n) : null))),
    h('div', { class: 'mk-names' }, live.map((p) => h('span', null, h('i', { class: p.cls }), p.name, p.n / total > .1 ? null : h('b', null, num(p.n))))));
}

const MARGIN = { high: 'High margin', mid: 'Middling margin', low: 'Thin margin' };
const price = (n, currency) => `${[n.value_low, n.value_high].filter((v) => v != null).map((v) => num(v)).join(' to ')} ${currency}`;

/** One niche: sell here or not, what a customer is worth to them, the state of their sites, and what not to say. */
export function nichePanel(n, currency, { onShow, onClose }) {
  const parts = [{ name: 'Good', n: n.good, cls: 'good' }, { name: 'OK', n: n.ok, cls: 'ok' }, { name: 'Weak', n: n.weak, cls: 'weak' },
    { name: 'Down', n: n.dead, cls: 'dead' }, { name: 'No site found', n: n.none || 0, cls: 'none' }],
    unread = Math.max(0, (n.listed || 0) - sum(parts, (p) => p.n));
  return h('div', { class: 'mk-side mk-niche', id: 'niche' },
    h('header', null, h('span', { class: 'mk-tile big' }, ic(nicheIcon(n))), h('h3', null, n.label),
      h('button', { type: 'button', class: 'mk-x', 'aria-label': 'All niches', 'data-k': 'niche:close', onclick: onClose }, ic('cross'))),
    n.verdict ? h('p', { class: 'mk-verdict' }, n.verdict) : null,
    h('div', { class: 'mk-meters' }, meter('coin', 'Money', n.money), meter('broken', 'Need', n.need)),
    n.value_low != null || n.value_high != null ? h('div', { class: 'mk-value' }, h('span', { class: 'mk-k' }, 'One customer brings them'), h('b', null, price(n, currency)),
      h('span', null, cap(n.value_note), MARGIN[n.margin] ? h('em', null, MARGIN[n.margin]) : null), n.value_url ? outLink(n.value_url, 'out', 'Source') : null) : null,
    h('div', null, h('span', { class: 'mk-k' }, 'Their websites now'), split(parts, `${n.label}, websites`),
      unread ? h('p', { class: 'mk-small' }, `${num(unread)} more not checked`) : null),
    h('ul', { class: 'mk-facts' },
      h('li', null, ic('spark'), h('span', null, h('b', null, num(n.ai)), ' built with AI, of ', num(n.read), ' read')),
      n.web_why ? h('li', null, ic('globe'), h('span', null, cap(n.web_why))) : null,
      n.limit ? h('li', { class: 'warn' }, ic('alert'), h('span', null, cap(n.limit))) : null),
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
      h('p', { class: 'mk-small' }, [whole && ai.read ? `Out of ${compact(ai.read)} sites read.` : '', ai.note ? `${cap(ai.note)}.`.replace(/\.\.$/, '.') : ''].filter(Boolean).join(' '))),
    h('div', { class: 'panel' }, h('h3', null, 'Built with'), tools.length ? tools.map((t) => bar(`tool:${t.name}`, t.name, t.n, top, 'tool', '')) : h('p', { class: 'mk-small' }, 'No tool named in this selection.')));
}

// What more than a website to sell, on /market: a price calculator, a configurator, live 3D. First the trades it fits best,
// each with a picture of a working one, how many of their sites have one already, and how many firms could be offered one;
// then the kinds with their price and proof, everything else people customise, and what to keep away from. A trade opens
// here and filters the list. The words come from hub/sitetools.py (research in the brain), the counts from the saved sites.
import { h, num, picture } from './shared.js';
import { cap, hue, ic, KIND_ICON, marketUrl, nicheIcon, outLink, plural } from './market-parts.js';

const CARDS = 12;
/** How sure it is that the tool brings work, in words. @type {Record<string, string>} */
const PROOF = { strong: 'Proven', medium: 'Some proof, in online shops', weak: 'Weak proof', none: 'No proof yet' };
/** @type {Record<string, string>} */ const TAKEN = { crowded: 'Crowded', some: 'Some have it', 'none found': 'None found' };
const kindName = (tools, k) => tools.kinds[k]?.label || cap(k);
/** Inside a sentence: “live 3D”. */
const low = (s) => s.charAt(0).toLowerCase() + s.slice(1);
export const toolShot = (trade) => marketUrl('shot', { id: trade, view: 'tool' });

/** Of the sites read, how many have a tool of the kind this trade wants: a bar with its number. */
function have({ read, have: n }) {
  return read ? h('span', { class: 'mk-have' }, h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${Math.max(2, 100 * n / read)}%` })), n ? `${num(n)} of ${num(read)} sites have one` : `None seen on ${num(read)} sites`) : null;
}
const NONE = { read: 0, have: 0, open: 0, asks: 0 };
function card({ id, t, n, c }, tools, i, onPick) {
  return h('button', { type: 'button', class: 'mk-tool', 'data-k': `tool:${id}`, style: `--i:${i}`, onclick: () => onPick(id) },
    h('span', { class: 'mk-site', style: hue(n) }, ic(nicheIcon(n)), t.shot ? picture({ src: toolShot(id), alt: `${kindName(tools, t.tool)} of ${t.examples[0]?.firm || n.label}`, loading: 'lazy' }) : null),
    h('span', { class: 'mk-tool-h' }, h('strong', null, n.label), h('b', { class: 'mk-leads' }, plural(c.open, 'firm'))),
    h('span', { class: 'mk-tool-k' }, ic(KIND_ICON[t.tool]), kindName(tools, t.tool)), h('span', { class: 'mk-line' }, t.why), have(c));
}

/** One kind: what it is, what others charge, how well it is proven. */
function kindBox([k, x], open) {
  const line = (icon, text, url) => (text ? h('p', null, ic(icon), h('span', null, text, url ? [' ', outLink(url, 'out', 'Source')] : null)) : null);
  return h('section', { class: 'mk-kindbox' }, h('h4', null, ic(KIND_ICON[k]), x.label), open ? h('b', { class: 'mk-leads' }, plural(open, 'firm')) : null, h('p', { class: 'what' }, x.what),
    line('coins', x.price, x.price_url), line('calendar', x.rent, x.rent_url), h('p', { class: `proof ${x.proof}` }, ic(x.proof === 'strong' || x.proof === 'medium' ? 'check' : 'search'), h('span', null, h('b', null, PROOF[x.proof] || 'Proof unknown'), x.proof_says ? `: ${x.proof_says} ` : ' ', x.proof_url ? outLink(x.proof_url, 'out', 'Source') : null)), line('alert', x.trap));
}

/** The trades with somebody to offer a tool to here, the best first. */
function ready(tools, niches) {
  return Object.entries(tools.trades).filter(([id]) => niches.has(id)).map(([id, t]) => ({ id, t, n: niches.get(id), c: tools.counts[id] || NONE })).filter((x) => x.c.open);
}

/** What else people customise, by set: each with its price, whether somebody sells it already, and why or why not. */
function productSets(list) {
  const full = (p) => h('div', { class: p.taken.replace(' ', '-') }, ic(KIND_ICON[p.kind]), h('b', null, p.group), h('em', null, TAKEN[p.taken] || ''), h('span', null, p.order ? h('strong', null, cap(p.order), '. ') : null, p.why, ' ', p.url ? outLink(p.url, 'out', p.see || 'See one') : null));
  const short = (p) => h('span', { class: `mk-product ${p.taken.replace(' ', '-')}` }, ic(KIND_ICON[p.kind]), p.group, h('em', null, TAKEN[p.taken] || ''));
  return [...new Set(list.map((p) => p.set))].map((set) => { const mine = list.filter((p) => p.set === set), told = mine.filter((p) => p.why), rest = mine.filter((p) => !p.why);
    return h('section', null, h('h3', null, set || 'What else people customise'), told.length ? h('div', { class: 'mk-products' }, told.map(full)) : null, rest.length ? h('div', { class: 'mk-smalls' }, rest.map(short)) : null); });
}

/** The whole view. @param {any} tools @param {Map<string, any>} niches @param {(id: string) => void} onPick */
export function toolBoard(tools, niches, onPick) {
  const all = ready(tools, niches), total = all.reduce((n, x) => n + x.c.open, 0), asks = all.reduce((n, x) => n + x.c.asks, 0);
  const by = (k) => all.reduce((n, x) => n + (x.t.tool === k ? x.c.open : 0), 0);
  const small = (x) => h('button', { type: 'button', class: 'mk-nb', 'data-k': `tool:${x.id}`, title: kindName(tools, x.t.tool), onclick: () => onPick(x.id) }, ic(KIND_ICON[x.t.tool]), x.n.label, h('b', null, num(x.c.open)));
  return h('div', { class: 'mk-toolview' },
    h('header', null, h('h3', null, `${plural(total, 'firm')} can pay and may want more than a website`), h('p', { class: 'mk-small' }, `Picked by what their own pages say, so read the site before you write. None showed the tool named for their trade on the pages we saved. ${num(asks)} of them offer a quote or a price by writing in.`)),
    tools.verdict.length ? h('ul', { class: 'mk-verdicts' }, tools.verdict.map((x) => h('li', null, ic(x.icon), h('span', null, x.says)))) : null,
    h('div', { class: 'mk-toolgrid' }, all.slice(0, CARDS).map((x, i) => card(x, tools, i, onPick))),
    all.length > CARDS ? h('section', null, h('h3', null, 'It fits these too'), h('div', { class: 'mk-smalls' }, all.slice(CARDS).map(small))) : null,
    h('section', null, h('h3', null, 'What to build, and what others charge'), h('div', { class: 'mk-kindgrid' }, Object.entries(tools.kinds).map((x) => kindBox(x, by(x[0]))))),
    ...productSets(tools.products),
    tools.avoid.length ? h('section', { class: 'mk-ev bad' }, h('h3', null, 'Tempting, but leave it'), h('ul', null, tools.avoid.map((x) => h('li', null, h('b', null, x.what), `: ${x.why}`)))) : null,
    tools.ours ? h('p', { class: 'mk-now' }, ic('star'), h('span', null, h('b', null, 'Show them yours: '), tools.ours.says), outLink(tools.ours.url, 'out', 'Open it')) : null,
    tools.limits.length ? h('section', null, h('h3', null, 'What it can’t say'), h('ul', { class: 'mk-limits' }, tools.limits.map((x) => h('li', null, x)))) : null);
}

/** The firms that have such a tool, to look at and to show. */
const examples = (list) => h('ul', { class: 'mk-examples' }, list.map((e) => h('li', null, outLink(e.url, 'out', e.firm), h('span', null, e.does))));

/** One trade, opened: the tool, why they need it, who has one, what to ask. */
export function tradeView(id, tools, niches, { onClose }) {
  const t = tools.trades[id], n = niches.get(id), c = tools.counts[id] || NONE, k = tools.kinds[t.tool];
  return h('div', { class: 'mk-one', id: 'tooltrade' },
    h('header', null, h('button', { type: 'button', class: 'mk-back', 'data-k': 'tool:close', onclick: onClose }, ic('back'), 'All trades'), h('h3', null, n.label), h('b', { class: 'mk-leads' }, plural(c.open, 'firm'))),
    h('div', { class: 'mk-trade' }, t.shot ? h('a', { class: 'mk-site', href: t.examples[0]?.url, target: '_blank', rel: 'noopener noreferrer' }, picture({ src: toolShot(id), alt: `The tool of ${t.examples[0]?.firm}` })) : null,
      h('div', null, h('p', { class: 'mk-tool-k' }, ic(KIND_ICON[t.tool]), h('b', null, k.label), t.second ? `or ${low(kindName(tools, t.second))}` : ''), h('p', null, t.why), have(c),
        c.asks ? h('p', { class: 'mk-small' }, `${num(c.asks)} of the ${num(c.open)} offer a quote or a price by writing in`) : null)),
    t.ask ? h('section', { class: 'mk-ev' }, h('h3', null, 'Ask them first'), h('ul', null, h('li', null, t.ask))) : null,
    t.show ? h('section', { class: 'mk-ev' }, h('h3', null, 'Show the owner first'), h('ul', null, h('li', null, t.show))) : null,
    t.examples.length ? h('section', null, h('h3', null, 'Who has one'), examples(t.examples)) : null, h('div', { class: 'mk-kindgrid' }, kindBox([t.tool, k], 0)));
}

/** On a niche: what more than a website to sell this trade, and the way to it. */
export function toolNote(id, tools, onOpen) {
  const t = tools?.trades[id], c = tools?.counts[id];
  return t && c?.open ? h('div', { class: 'mk-now mk-toolnote' }, ic(KIND_ICON[t.tool]), h('span', null, h('b', null, `More than a website: ${low(kindName(tools, t.tool))}. `), t.why), h('button', { type: 'button', class: 'mk-back', 'data-k': 'niche:tool', onclick: onOpen }, plural(c.open, 'firm'))) : null;
}

/** On a firm: the tool to offer it, or the one it has. @param {any} f the whole firm @param {any} tools */
export function toolLine(f, tools) {
  const site = f.tool || {}, t = tools?.trades[f.niche], own = (site.has || []).filter((x) => !x.away);
  if (own.length && !site.offer) return h('section', { class: 'mk-offer has' }, ic(KIND_ICON[own[0].kind]), h('div', null, h('h3', null, 'They already have'), h('ul', null, own.map((x) => h('li', null, kindName(tools || { kinds: {} }, x.kind), x.says ? `: “${x.says}” ` : ' ', x.url && f.url ? outLink(x.url, 'out', 'See it') : null)))));
  if (!site.offer || !t) return null;
  const e = t.examples[0], price = tools.kinds[site.offer].price;
  return h('section', { class: 'mk-offer' }, t.shot ? h('a', { class: 'mk-site', href: e.url, target: '_blank', rel: 'noopener noreferrer' }, picture({ src: toolShot(f.niche), alt: `The tool of ${e.firm}`, loading: 'lazy' })) : ic(KIND_ICON[site.offer]),
    h('div', null, h('h3', null, `Offer them: ${low(kindName(tools, site.offer))}`), h('p', null, t.why), site.asks ? h('p', null, ic('mail'), 'Their site offers a quote or a price by writing in') : null,
      price ? h('p', null, ic('coins'), price) : null, h('p', { class: 'mk-small' }, `None seen on ${plural(site.pages, 'page')} of their site. `, own.length ? `They do have: ${own.map((x) => low(kindName(tools, x.kind))).join(', ')}. ` : null, e ? outLink(e.url, 'out', `Like ${e.firm}`) : null)));
}

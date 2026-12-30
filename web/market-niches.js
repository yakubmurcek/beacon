// The niches on /market as cards: whom to sell to, told in firms, real websites and Kč. No axes and no scores: a card shows
// the sites themselves. A tap on a niche filters the list and opens that niche here, with a wall of its sites.
import { h, num, picture } from './shared.js';
import { cap, ic, marketUrl, nicheIcon, outLink, plural, sum } from './market-parts.js';

const CARD = 3;                                    // firms to write to first that earn a niche a picture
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

/** The first of the fixes the research lists, "1) ...; 2) ...". */
const firstFix = (text) => cap(String(text).replace(/^1\)\s*/, '').split(/;|(?<=\.)\s/)[0].replace(/\.$/, ''));
/** What troubles the owners of this trade, the worst first, each with its first fix and what to ask them. */
const troubles = (list) => (list?.length ? h('section', null, h('h3', null, 'What troubles the owners'), h('div', { class: 'mk-troubles' }, list.map((p) =>
  h('div', null, h('b', null, p.problem), h('p', null, `Try: ${firstFix(p.fix)}`), p.ask[0] ? h('p', { class: 'ask' }, `Ask: “${p.ask[0]}”`) : null,
    p.sources[0] ? outLink(p.sources[0], 'out', 'Source') : h('small', null, 'No public source'))))) : null);

const site = (f, onFirm, cls = '') => h('a', { class: `mk-site ${cls}`, href: `?firm=${encodeURIComponent(f.id)}`, title: f.name, 'data-k': `site:${f.id}`, onclick: (e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); onFirm(f.id); } },
  picture({ src: marketUrl('shot', { id: f.id, view: 'desk' }), alt: `The website of ${f.name}`, loading: 'lazy' }));
const leads = (n) => h('b', { class: 'mk-leads' }, plural(n, 'lead'));
const target = (f) => f.segment === 'first' || f.segment === 'look';
/** The sites with a picture: the firms to write to first, then the ugliest. */
const shown = (list) => list.filter((f) => f.screens).sort((a, b) => Number(target(b)) - Number(target(a)) || (a.looks ?? 101) - (b.looks ?? 101));

/** Each niche with its firms that fit the filters, told apart by what can be done with it. */
function sorted(niches, list) {
  /** @type {Map<string, any[]>} */ const by = new Map();
  for (const f of list) { const its = by.get(f.niche); if (its) its.push(f); else by.set(f.niche, [f]); }
  const all = niches.map((n) => {
    const its = by.get(n.id) || [], count = (k) => its.filter((f) => f.segment === k).length;
    return { n, its, first: count('first'), look: count('look'), rich: count('premium'), small: count('small') };
  }).filter((x) => x.its.length).sort((a, b) => b.first - a.first || b.look - a.look || b.its.length - a.its.length);
  const rest = all.filter((x) => x.first < CARD), cold = rest.filter((x) => !x.first && !x.look);
  return { cards: all.filter((x) => x.first >= CARD), some: rest.filter((x) => x.first || x.look), rich: cold.filter((x) => x.rich > x.small), small: cold.filter((x) => x.small && x.rich <= x.small), rest: cold.filter((x) => !x.rich && !x.small) };
}

function card({ n, its, first }, currency, i, { onPick, onFirm }) {
  const pic = shown(its)[0];
  return h('article', { class: 'mk-card', style: `--i:${i}` }, pic ? site(pic, onFirm) : h('span', { class: 'mk-site none' }, ic(nicheIcon(n))),
    h('button', { type: 'button', class: 'mk-card-b', 'data-k': `niche:${n.id}`, onclick: () => onPick(n.id) }, h('strong', null, n.label), leads(first),
      n.value_high ? h('span', { class: 'mk-line' }, `One job: ${brief(n)} ${currency}`) : null));
}
/** The number is only the firms the group's title speaks of. */
const told = ({ its, first, look, rich, small: low }) => first || look || Math.max(rich, low) || its.length;
const small = (x, onPick) => h('button', { type: 'button', class: 'mk-nb', 'data-k': `niche:${x.n.id}`, onclick: () => onPick(x.n.id) }, x.n.label, h('b', null, num(told(x))));

/** Every niche, the best with one of their websites on the card.
 * @param {any[]} niches @param {any[]} list the firms that fit @param {string} currency @param {{ onPick: (id: string) => void, onFirm: (id: string) => void }} on */
export function board(niches, list, currency, on) {
  const { cards, some, rich, small: low, rest } = sorted(niches, list);
  const group = (title, what, all) => (all.length ? h('section', { class: 'mk-group' }, h('h3', null, title, h('small', null, what)), h('div', { class: 'mk-smalls' }, [...all].sort((x, y) => told(y) - told(x)).map((x) => small(x, on.onPick)))) : null);
  return h('div', { class: 'mk-board' }, cards.length ? h('div', { class: 'mk-cards' }, cards.map((x, i) => card(x, currency, i, on))) : null,
    group('Smaller niches', 'a few firms worth a look', some), group('Good websites already', 'they have money; offer something else', rich), group('Small budgets', 'only a cheap, fast site', low), group('Not judged', 'too little known about these firms', rest));
}

/** One niche, opened: what a client pays them, how their sites do, what not to say, and a wall of the sites. */
export function nicheView(n, list, currency, { onClose, onFirm }) {
  const unread = Math.max(0, (n.listed || 0) - sum(sites(n), (p) => p.n)), wall = shown(list).slice(0, 18);
  return h('div', { class: 'mk-one', id: 'niche' },
    h('header', null, h('button', { type: 'button', class: 'mk-back', 'data-k': 'niche:close', onclick: onClose }, ic('back'), 'All niches'), h('h3', null, n.label), leads(list.filter((f) => f.segment === 'first').length)),
    h('div', { class: 'mk-one-facts' },
      n.value_high != null ? h('div', { class: 'mk-value' }, h('span', { class: 'mk-k' }, 'One job brings them'), h('b', null, price(n, currency)),
        h('span', null, cap(n.value_note), MARGIN[n.margin] ? h('em', { class: n.margin }, MARGIN[n.margin]) : null), n.value_url ? outLink(n.value_url, 'out', 'Source') : null) : null,
      h('div', null, h('span', { class: 'mk-k' }, 'Their websites'), split([...sites(n), { name: 'Not checked', n: unread, cls: 'rest' }].filter((p) => p.n > 0), n.label))),
    troubles(n.problems),
    n.limit ? h('p', { class: 'mk-limit' }, ic('alert'), h('span', null, cap(n.limit))) : null,
    wall.length ? h('div', { class: 'mk-wall' }, wall.map((f) => h('figure', null, site(f, onFirm), h('figcaption', null, f.name)))) : h('p', { class: 'mk-small' }, 'No pictures of these sites yet. The firms are in the list.'));
}

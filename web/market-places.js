// Where to sell next, on /market: countries and cities told in words, money and firms. First the picks, then the rest best
// first as cards, and last, a name each, the ones the law or the language rules out. A tap opens one place here: every
// answer with its source and year, and where it stands among all the others. The words and numbers come from hub/places.py.
import { flag } from './flags.js';
import { cap, compact, ic, outLink } from './market-parts.js';
import { api, dayMonth, h, num, showError } from './shared.js';

/** What to ask of a place: its icon, its words, and whether a place fits. @type {Record<string, [string, string, (p: any) => boolean]>} */
const ASKS = { mail: ['mail', 'E-mail allowed', (p) => p.contact.email === 'yes'], call: ['phone', 'Calls allowed', (p) => p.contact.phone === 'yes'],
  likely: ['check', 'Likely to answer', (p) => p.likely], english: ['globe', 'Shared language', (p) => p.english], near: ['car', 'By car', (p) => p.how.startsWith('car')] };
/** What stands first: a word, its number, and whether the lowest does. @type {Record<string, { word: string, by?: (p: any) => number | null, low?: boolean }>} */
const SORTS = { best: { word: 'Best' }, price: { word: 'Pays most', by: (p) => p.price }, firms: { word: 'Most firms', by: (p) => p.firms }, hours: { word: 'Closest', by: (p) => p.hours, low: true } };
const CHANNELS = [['email', 'mail', 'E-mail to firms'], ['email_sole_trader', 'pen', 'E-mail to sole traders'], ['phone', 'phone', 'Calls'], ['post', 'letter', 'Letters'], ['visit', 'door', 'Visits']];
/** @type {Record<string, string>} */ const SAID = { yes: 'Yes', no: 'No', unclear: 'Not clear' };
/** @type {Record<string, [string, string]>} */
const FACTS = { answers: ['check', 'Will they answer you?'], speaks: ['globe', 'Do they speak English?'], price: ['coins', 'What a website sells for'], firms: ['people', 'How many firms'],
  sites: ['store', 'Who has a website'], pays: ['clock', 'Do they pay on time?'], rivals: ['code', 'Who sells there already'], register: ['book', 'A free list of firms'], invoicing: ['calendar', 'Invoices'] };
const euro = (n) => `€${num(Math.round(n / 50) * 50)}`;
/** The answers with a number worth a place on a line with all the others. @type {Record<string, (n: number) => string>} */
const LINES = { price: euro, firms: compact, sites: (n) => `${num(n)}%`, pays: (n) => `${num(n)}%`, rivals: (n) => num(n) };
const ordinal = (n) => `${num(n)}${(n % 100 > 10 && n % 100 < 14 ? '' : ['', 'st', 'nd', 'rd'][n % 10]) || 'th'}`;

/** How far it is, in words. */
export function way(p) {
  if (p.hours == null) return 'Overseas';
  return p.hours < .3 ? 'At home' : `${num(p.hours, p.hours < 3 && p.hours % 1 ? 1 : 0)} h by ${p.how.split(',')[0]}`;
}
/** Their nine in the morning on his clock. @param {number} ahead hours they are ahead of him */
export const nine = (ahead) => `${(9 - ahead + 24) % 24}:00`;
const pic = (p) => flag(p.country) || ic('globe');
const pill = (v) => h('span', { class: `mk-verdict ${v.tone}` }, v.word);
const says = (icon, text, cls) => (text ? h('span', { class: `mk-because ${cls}` }, ic(icon), text) : null);

/** A number with a bar under it: how much that is next to the most of all. */
const stat = (icon, text, share) => h('span', { class: 'mk-stat' }, h('b', null, ic(icon), text), h('i', { 'aria-hidden': 'true' }, share ? h('u', { style: `width:${Math.max(3, 100 * share)}%` }) : null));
const may = (p, k, icon, word) => h('span', { class: `mk-may ${p.contact[k]}` }, ic(p.contact[k] === 'no' ? 'ban' : icon), `${word}: ${String(SAID[p.contact[k]]).toLowerCase()}`);

function card(p, most, i, open) {
  return h('button', { type: 'button', class: 'mk-place', 'data-k': `go:${p.id}`, style: `--i:${i}`, onclick: () => open(p.id) },
    h('span', { class: 'mk-place-h' }, pic(p), h('strong', null, p.name), pill(p.verdict)),
    h('span', { class: 'mk-stats' }, stat('coins', p.price ? `${euro(p.price)} a site` : 'Price unknown', p.price / most.price),
      stat('people', p.firms ? `${compact(p.firms)} firms` : 'Firms unknown', Math.sqrt(p.firms / most.firms)), stat(p.how.startsWith('car') ? 'car' : 'plane', way(p), p.hours / most.hours)),
    says('check', p.why, 'for'), says('alert', p.against, 'against'),
    h('span', { class: 'mk-place-f' }, may(p, 'email', 'mail', 'E-mail'), may(p, 'phone', 'phone', 'Calls'), maybe(p.contact.unsure.split(':')[0]), p.years.length ? h('small', null, `Data ${[...new Set(p.years)].join(' to ')}`) : null));
}
const small = (p, open) => h('button', { type: 'button', class: 'mk-nb', 'data-k': `go:${p.id}`, title: p.against, onclick: () => open(p.id) }, pic(p), p.name);

/** Where a place stands among all: a tick for each of them, this one lit, and the two ends by name.
 * @param {{ name: string, n: number, me: boolean }[]} all @param {(n: number) => string} word @param {boolean} wide the numbers span orders of size */
export function strip(all, word, wide) {
  const on = (n) => (wide ? Math.log(n) : n), sorted = [...all].sort((a, b) => a.n - b.n), lo = sorted[0], hi = sorted.at(-1);
  if (!lo || !hi || lo.n === hi.n) return null;
  const x = (n) => 100 * (on(n) - on(lo.n)) / (on(hi.n) - on(lo.n)), end = (p) => h('span', null, `${p.name} `, h('b', null, word(p.n)));
  return h('div', { class: 'mk-strip', role: 'img', 'aria-label': `From ${lo.name}, ${word(lo.n)}, to ${hi.name}, ${word(hi.n)}` },
    h('div', null, sorted.map((p) => h('i', { class: p.me ? 'me' : null, style: `left:${x(p.n)}%` }))), h('p', null, end(lo), end(hi)));
}

/** What nobody knows about any of the places: the few doubts that change what he does. */
const DOUBTS = [['email', 'mail'], ['answers', 'people'], ['price', 'coins']];
const maybe = (text) => (text ? h('span', { class: 'mk-unsure' }, ic('alert'), text) : null);
function source(f) {
  if (f.url) return outLink(f.url, 'out', f.year ? `Source, ${f.year}` : 'Source');
  return f.text && f.year ? h('small', null, String(f.year)) : null;
}
function factBox(f, p, all) {
  const [icon, ask] = FACTS[f.id] || ['book', f.id], word = LINES[f.id], of = (x) => x.facts.find((y) => y.id === f.id)?.value;
  const same = word && f.value ? all.filter(of).map((x) => ({ name: x.name, n: of(x), me: x.id === p.id })) : [];
  return h('section', { class: `mk-fact${f.text ? '' : ' none'}` }, h('h4', null, ic(icon), ask), h('b', null, f.text || 'Not found'),
    f.id === 'firms' && f.text ? h('small', null, cap(p.firms_what)) : null, f.more ? h('small', null, f.more) : null, word && same.length > 2 ? strip(same, word, f.id === 'firms') : null,
    h('div', { class: 'mk-from' }, maybe(f.unsure), source(f)));
}

function law(p, warn) {
  const c = p.contact;
  return h('section', { class: 'mk-law' }, h('h3', null, 'May you contact a firm that never asked?'),
    h('div', { class: 'mk-channels' }, CHANNELS.map(([k, icon, word]) => h('div', { class: c[k] }, ic(c[k] === 'no' ? 'ban' : icon), h('span', null, word), h('b', null, SAID[c[k]])))),
    c.how ? h('p', null, c.how) : null, c.email === 'yes' ? says('alert', warn, 'against') : null,
    h('div', { class: 'mk-from' }, maybe(c.unsure), h('span', { class: 'mk-small' }, [c.law, c.fine && `Fine: ${c.fine}`, cap(c.basis), c.read && `Checked ${dayMonth(c.read)}`].filter(Boolean).join(' · ')), c.url ? outLink(c.url, 'out', 'The law') : null));
}

/** The cheapest way to find out, and when to stop. */
function trial(t) {
  if (!t) return null;
  const parts = [['check', 'Go on', t.go, 'yes'], ['ban', 'Stop', t.stop, 'no'], ['star', 'It works if', t.wins_if, ''], ['alert', 'What can kill it', t.killed_by, '']].filter(([, , text]) => text);
  return h('section', { class: 'mk-trial' }, h('h3', null, t.how_many ? `The cheapest test: ${num(t.how_many)} firms` : 'The cheapest test'), h('p', null, cap(t.what)),
    h('div', null, parts.map(([icon, word, text, cls]) => h('div', { class: cls }, h('b', null, ic(icon), word), h('span', null, cap(text))))));
}

function trades({ list, estimate }) {
  const most = list[0]?.[1];
  return list.length ? h('section', null, h('h3', null, 'Firms by trade'), list.map(([name, n]) => h('div', { class: 'mk-hbar' }, h('span', null, name), h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${100 * n / most}%` })), h('b', null, compact(n)))),
    estimate ? maybe('An estimate from the whole country') : null) : null;
}

/** How sure the order is, in words. @param {any} p @param {number} of */
export function standing(p, of) {
  const [lo, hi] = p.range || [], here = `${ordinal(p.place)} of ${num(of)}`;
  if (!p.range) return here;
  return lo === hi ? `${here}, whatever counts more` : `${here}, ${ordinal(lo)} to ${ordinal(hi)} when other things count more`;
}

/** One place, open. @param {any} p @param {any} data @param {(id: string) => void} open */
function placeView(p, data, open) {
  const city = p.kind === 'city', all = city ? data.cities : data.countries, near = data.cities.filter((x) => x.country === p.country && x !== p);
  const facts = [city ? p.country_name : `Start in ${p.best}`, standing(p, all.length), way(p), p.fare ? `Flights from €${num(p.fare)}, cheapest day, one airline` : '', p.clock ? `Their 9:00 is your ${nine(p.clock)}` : ''];
  return h('div', { class: 'mk-one', id: 'place' },
    h('header', null, h('button', { type: 'button', class: 'mk-back', 'data-k': 'place:close', onclick: () => open('') }, ic('back'), 'All places'), pic(p), h('h3', null, p.name), pill(p.verdict)),
    h('div', { class: 'mk-sum' }, h('p', { class: 'mk-small' }, facts.filter(Boolean).join(' · ')), h('p', { class: 'mk-say' }, p.why), says('star', p.pick, 'for'), says('alert', p.against, 'against'),
      says('ban', p.cut.replace(/^Dropped: /, 'Left out: '), 'against')),
    law(p, data.warn.email), h('div', { class: 'mk-factgrid' }, p.facts.map((f) => factBox(f, p, all))), trial(p.test),
    h('div', { class: 'mk-two' }, trades(p.trades), near.length ? h('section', null, h('h3', null, city ? `Also in ${p.country_name}` : 'Its cities, best first'), h('div', { class: 'mk-smalls' }, near.map((x) => small(x, open)))) : null),
    p.missing.length ? h('p', { class: 'mk-small' }, `Not found here: ${p.missing.join(', ')}. Each counts as average.`) : null);
}

/** The places by one number, those without it last. @param {any[]} list @param {(p: any) => number | null} by @param {boolean} [low] the lowest first */
function ordered(list, by, low) {
  const at = (p) => by(p) ?? (low ? Infinity : -Infinity);
  return [...list].sort((a, b) => (at(a) === at(b) ? 0 : (at(a) - at(b)) * (low ? 1 : -1)));
}

/** The tab: every place, or the open one. @param {{ onPlace: (id: string) => void }} opts */
export function placesBoard({ onPlace }) {
  const el = h('div', { class: 'mk-view-scroll mk-placesview' });
  /** @type {any} */ let data = null;
  let kind = 'countries', sort = 'best', now = '', asking = false, back = 0;
  /** @type {Set<string>} */ const asks = new Set();
  const button = (cls, on, key, change, ...kids) => h('button', { type: 'button', class: `${cls}${on ? ' on set' : ''}`, 'aria-pressed': String(on), 'data-k': key, onclick: () => { change(); paint(); } }, ...kids);
  const open = (id) => { if (id && !now) back = el.scrollTop; now = id; onPlace(id); paint(); el.scrollTop = id ? 0 : back; };
  /** The places that fit what was asked; `but` leaves one question out, for the count on its own chip. */
  const fitting = (but = '') => data[kind].filter((p) => [...asks].every((k) => k === but || ASKS[k]?.[2](p)));

  function bar() {
    return h('div', { class: 'mk-places-bar' },
      h('div', { class: 'mk-seg' }, [['countries', 'Countries'], ['cities', 'Cities']].map(([k, word]) => button('mk-segb', kind === k, `places:${k}`, () => { kind = String(k); }, word, h('b', null, num(data[String(k)].length))))),
      h('div', { class: 'mk-sorts', role: 'group', 'aria-label': 'What stands first' }, Object.entries(SORTS).map(([k, { word }]) => button('', k === sort, `places-sort:${k}`, () => { sort = k; }, word))),
      h('div', { class: 'mk-pills' }, Object.entries(ASKS).map(([k, [icon, word, fit]]) => button('mk-pill', asks.has(k), `ask:${k}`, () => { if (!asks.delete(k)) asks.add(k); }, ic(icon), word, h('b', null, num(fitting(k).filter(fit).length))))));
  }

  function board() {
    const list = fitting(), { by, low } = SORTS[sort] || {}, most = Object.fromEntries(['price', 'firms', 'hours'].map((k) => [k, Math.max(1, ...data[kind].map((p) => p[k] || 0))]));
    const grid = (some) => h('div', { class: 'mk-placegrid' }, some.map((p, i) => card(p, most, Math.min(i, 12), open)));
    if (!list.length) return [h('p', { class: 'mk-small' }, 'No place fits all of that.')];
    if (by || asks.size) return [grid(by ? ordered(list, by, low) : list)];   // asked for something: everything that fits, in one order
    const picks = list.filter((p) => p.next).sort((a, b) => a.next - b.next), good = list.filter((p) => !p.next && ['good', 'ok'].includes(p.verdict.tone));
    /** @type {Map<string, any[]>} */ const rest = new Map();
    for (const p of list) if (!picks.includes(p) && !good.includes(p)) rest.set(p.verdict.word, [...(rest.get(p.verdict.word) || []), p]);
    const part = (title, some) => (some.length ? h('section', null, h('h3', null, title), grid(some)) : null);
    return [part('Go here next, in this order', picks), part(picks.length ? 'After that, best first' : 'Best first', good),
      h('div', { class: 'mk-areas' }, [...rest].map(([word, some]) => h('section', { class: 'mk-area' }, h('h3', null, word), h('div', { class: 'mk-smalls' }, some.map((p) => small(p, open)))))),
      h('section', null, h('h3', null, 'Not sure anywhere'), h('div', { class: 'mk-doubts' }, DOUBTS.filter(([k]) => data.warn[k]).map(([k, icon]) => h('p', { class: 'mk-doubt' }, ic(icon), data.warn[k]))),
        h('p', { class: 'mk-small' }, `Compared ${dayMonth(data.made)}`))];
  }

  function paint() {
    const key = document.activeElement?.getAttribute('data-k'), p = [...data.cities, ...data.countries].find((x) => x.id === now);
    const parts = p ? [placeView(p, data, open)] : [bar(), ...board()];
    el.replaceChildren(...(data.cities.length ? parts.filter((x) => x != null) : [h('p', { class: 'mk-idle' }, 'No places compared yet.')]));
    if (key) /** @type {HTMLElement | null} */ (el.querySelector(`[data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
  }
  return {
    el,
    /** Shows a place ('' all of them); the file is asked for the first time the tab opens. @param {string} id */
    async show(id) {
      now = id;
      if (data) { paint(); return; }
      if (asking) return;
      asking = true;
      try { data = await api('/api/market/places'); paint(); } catch (e) { showError(e); }
      asking = false;
    },
  };
}

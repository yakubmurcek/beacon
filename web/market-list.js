// The firms on /market as a list that never goes away: the left column. A row says who, what trade and where, what is
// wrong with the site, and how it looks. A tap opens the firm on the right; the arrow keys walk the list.
import { h, num, picture } from './shared.js';
import { AGENT, faults, hue, ic, kindOf, mark, marketUrl, nicheIcon, roomy } from './market-parts.js';

const STEP = 40;                                   // rows drawn at once; the rest as he scrolls
/** What stands first. A firm without the number goes last. @type {Record<string, { name: string, icon: string, by?: (f: any) => number | undefined, low?: boolean }>} */
export const SORTS = { best: { name: 'Best', icon: 'star' }, looks: { name: 'Ugliest', icon: 'eye', by: (f) => f.looks, low: true },
  speed: { name: 'Slowest', icon: 'bolt', by: (f) => f.speed }, age: { name: 'Oldest', icon: 'clock', by: (f) => f.age },
  room: { name: 'Emptiest', icon: 'calendar', by: (f) => f.room ?? (f.dead_link ? 0 : undefined) } };
const PLACE = { first: 0, look: 1, small: 2, premium: 3, skip: 4, unknown: 5 };
const order = (f) => (f.wants === 'no' ? 6 : PLACE[f.segment]);

/** Best first: the kind, then the engine's own order; last the ones that want no customers now. Sorted once, for all of them:
 * a filter keeps the order, and nineteen thousand names take a while to compare. */
export const best = (list) => [...list].sort((a, b) => order(a) - order(b) || (b.priority || 0) - (a.priority || 0) || a.name.localeCompare(b.name));
/** A list that is already best first, or by one measured thing. */
function ranked(list, sort) {
  const { by, low } = SORTS[sort] || SORTS.best;
  if (!by) return list;
  const at = (f) => by(f) ?? (low ? Infinity : -Infinity);
  return [...list].sort((a, b) => (at(a) === at(b) ? 0 : (at(a) - at(b)) * (low ? 1 : -1)));
}

/** @param {any} f @param {any} niche @param {string} agent @param {{ refused: boolean, href: string, on: boolean, i: number, mixed: boolean, open: () => void }} o */
function row(f, niche, agent, { refused, href, on, i, mixed, open }) {
  const asks = f.offer && f.asks, free = f.state === 'hacked' ? '' : roomy(f), wrong = [...(free ? [free] : []), ...(asks ? ['Quote or price by writing in'] : []), ...faults(f)], said = f.wants === 'no' ? 'Takes no new customers' : AGENT[agent];
  return h('a', { class: `mk-row k-${f.segment}${on ? ' on' : ''}${f.wants === 'no' ? ' no' : ''}`, href, 'data-k': `firm:${f.id}`, 'data-id': f.id, 'aria-current': on ? 'true' : null, style: `--i:${i % STEP}`,
    onclick: (e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); open(); } },
  h('span', { class: 'mk-thumb', style: hue(niche) }, ic(nicheIcon(niche)), f.screens ? picture({ src: marketUrl('shot', { id: f.id, view: 'desk' }), alt: '', loading: 'lazy' }) : null),
  h('span', { class: 'mk-row-b' }, h('strong', null, f.name), h('small', null, refused ? h('b', { class: 'mk-nocall' }, 'Don’t call') : null, [niche?.label || 'Other', f.district].filter(Boolean).join(' · ')),
    said ? h('em', { class: 'said' }, ic(f.wants === 'no' ? 'cross' : 'pen'), said) : wrong.length ? h('em', null, wrong[0]) : null),
  mixed ? h('span', { class: 'mk-row-r', title: kindOf(f.segment).label }, mark(f.segment)) : null);
}

/** @param {{ onOpen: (id: string) => void, onSort: (key: string) => void, href: (id: string) => string, niche: (id: string) => any, agent: (id: string) => string, refused: (id: string) => boolean, bar: HTMLElement, empty: () => HTMLElement }} o */
export function firmList({ onOpen, onSort, href, niche, agent, refused, bar, empty }) {
  const rows = h('div', { class: 'mk-rows' }), end = h('div', { class: 'mk-rows-end', 'aria-hidden': 'true' }), scroll = h('div', { class: 'mk-scroll', tabindex: -1 }, rows, end), head = h('div', { class: 'mk-list-head' });
  const el = h('section', { class: 'mk-listcol', id: 'list', 'aria-label': 'Firms' }, bar, head, scroll);
  /** @type {any[]} */ let list = [];
  let shown = 0, now = '', mixed = false;
  const more = (to = shown + STEP) => {
    const from = shown;
    shown = Math.min(list.length, to);
    rows.append(...list.slice(from, shown).map((f, i) => row(f, niche(f.niche), agent(f.id), { refused: refused(f.id), href: href(f.id), on: f.id === now, i, mixed, open: () => onOpen(f.id) })));
    end.hidden = shown >= list.length;
  };
  /** Scrolls the list, and only the list, until the row shows. @param {HTMLElement} r */
  const reveal = (r) => {
    const y = r.offsetTop - scroll.offsetTop, room = scroll.clientHeight;
    if (scroll.scrollHeight > room + 4 && (y < scroll.scrollTop || y + r.offsetHeight > scroll.scrollTop + room)) scroll.scrollTop = y - room / 3;
  };
  new IntersectionObserver((all) => { if (all.some((x) => x.isIntersecting) && shown < list.length) more(); }, { rootMargin: '600px 0px' }).observe(end);
  return {
    el,
    /** @param {any[]} firms already filtered  @param {string} sort  @param {boolean} kinds more than one kind of firm in it */
    show(firms, sort, kinds) {
      mixed = kinds;
      list = ranked(firms, sort);
      shown = 0;
      const sorts = Object.entries(SORTS).filter(([k, { by }]) => !by || k === sort || list.some((f) => by(f) != null));   // only what is measured here
      head.replaceChildren(h('p', { class: 'mk-count', role: 'status' }, h('b', null, num(list.length)), list.length === 1 ? ' firm' : ' firms'),
        h('div', { class: 'mk-sorts', role: 'group', 'aria-label': 'What stands first', hidden: sorts.length < 2 }, sorts.map(([k, x]) =>
          h('button', { type: 'button', class: k === sort ? 'on' : '', 'aria-pressed': String(k === sort), 'data-k': `sort:${k}`, onclick: () => onSort(k) }, x.name))));
      rows.replaceChildren(...(list.length ? [] : [empty()]));
      scroll.scrollTop = 0;
      more();
    },
    /** Marks the open firm and brings its row into view. @param {string} id */
    mark(id) {
      now = id;
      const at = list.findIndex((f) => f.id === id);
      if (at >= shown && at - shown < STEP * 10) more(at + STEP);   // a jump far down is marked once he gets there
      for (const r of /** @type {NodeListOf<HTMLElement>} */ (rows.querySelectorAll('.mk-row'))) {
        const on = r.dataset.id === id;
        r.classList.toggle('on', on);
        if (on && r !== document.activeElement && rows.contains(document.activeElement)) r.focus({ preventScroll: true });   // the arrow keys take the focus along
        if (on) r.setAttribute('aria-current', 'true'); else r.removeAttribute('aria-current');
        if (on) reveal(r);
      }
    },
    /** The firm `by` rows away from the open one. */
    next: (by) => list[Math.max(0, Math.min(list.length - 1, list.findIndex((f) => f.id === now) + by))]?.id || '',
    first: () => list[0]?.id || '',
    where: () => ({ at: list.findIndex((f) => f.id === now) + 1, of: list.length }),
  };
}

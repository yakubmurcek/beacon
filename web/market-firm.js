// One firm on /market, opened from the list or the map: its site as people see it on a computer and on a phone, how it does
// (looks, sells, loads, how old), whether they can pay, and one tap that files the approach letter for the agent. All of
// it open, nothing folded. Nothing here writes to a firm.
import { $, api, dayMonth, h, num, picture, toast } from './shared.js';
import { AGENT, AI, at, cap, hue, ic, kindOf, lack, madeWith, mark, marketUrl, outLink, pays, scores, STALE, STATES, SURE, tile } from './market-parts.js';

const PHONE = '(max-width: 1000px)';               // there the panel is a sheet over the page
const shot = (f, view) => marketUrl('shot', { id: f.id, view });

/** Its site in a browser window and in a phone, each with its name under it; without pictures, nothing. No address of a
 * firm is loaded by this page: the pictures are ours. */
function screens(f) {
  if (!f.screens) return null;
  const link = (cls, ...kids) => (f.url ? h('a', { class: cls, href: f.url, target: '_blank', rel: 'noopener noreferrer', 'aria-label': `Open the website of ${f.name}` }, ...kids) : h('div', { class: cls }, ...kids));
  return h('div', { class: 'mk-screens' },
    h('figure', { class: 'mk-desk' }, link('mk-window', h('span', { class: 'mk-urlbar' }, h('i'), h('i'), h('i'), h('b', null, f.host || ''), ic('out')), picture({ src: shot(f, 'desk'), alt: `Website of ${f.name} on a computer` })),
      h('figcaption', null, ic('monitor'), 'On a computer')),
    h('figure', { class: 'mk-phone' }, h('div', { class: 'mk-handset' }, picture({ src: shot(f, 'phone'), alt: `Website of ${f.name} on a phone` })), h('figcaption', null, ic('mobile'), 'On a phone')));
}

/** Its site still shows hours or a notice from another time: the words, and the picture of them. */
function staleLine(f, stale) {
  if (!stale.kind) return null;
  return h('div', { class: 'mk-stale' }, f.stale_shot ? picture({ src: marketUrl('shot', { id: f.id, view: 'stale' }), alt: `Outdated notice on the site of ${f.name}`, loading: 'lazy' }) : null,
    h('p', null, h('b', null, ic('clock'), STALE[stale.kind] || 'Outdated hours'), stale.says ? h('span', null, cap(stale.says)) : null));
}
const nicheChip = (niche) => h('span', { class: 'mk-niche-chip', style: hue(niche) }, tile(niche, 'tiny'), niche?.label || 'Other');
const noWant = (why) => h('p', { class: 'mk-nowant' }, ic('cross'), h('span', null, `Not now: ${why || 'takes no new customers'}`));

const kindChip = (id) => h('span', { class: `mk-kind k-${id}` }, mark(id), kindOf(id).label);

const tags = (title, items) => (items.length ? h('section', { class: 'mk-reasons' }, h('h4', null, title), h('div', { class: 'mk-tags' }, items)) : null);
const list = (title, icon, items, cls) => (items?.length ? h('section', { class: `mk-reasons ${cls}` }, h('h4', null, ic(icon), title), h('ul', null, items.map((x) => h('li', null, cap(x))))) : null);

/** The company register's own page of this firm (the Czech one: the number is an IČO). */
const registerLink = (ico) => `https://ares.gov.cz/ekonomicke-subjekty?ico=${encodeURIComponent(String(ico).replaceAll(/\D/g, '').padStart(8, '0'))}`;
const mapsLink = (f, city) => `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query: [f.name, f.street, f.district || city].filter(Boolean).join(', ') })}`;

/** The plain facts in two groups: the firm, and its site. What is already said above is not said again. */
function facts(f) {
  const one = (icon, name, value) => (value ? h('div', null, typeof icon === 'string' ? ic(icon) : icon, h('span', null, name), h('b', null, value)) : null);
  const group = (title, rows) => (rows.some(Boolean) ? h('section', { class: 'mk-facts' }, h('h4', null, title), h('div', { class: 'mk-grid' }, rows)) : null);
  const made = f.builder ? [f.builder, f.builder_with].filter(Boolean).join(' + ') : '', left = f.age != null ? `${f.year}, ${num(f.age)} years ago` : '';
  return [group('Their website', [one(f.builder ? madeWith(f.builder) : 'code', 'Built with', made), one('spark', 'Built by AI', AI[f.ai] ? `${AI[f.ai]}${f.ai_why ? `, ${f.ai_why}` : ''}` : ''),
    one('pen', 'Made by', f.studio), one('clock', 'Last touched', left), one('bolt', 'All of it loaded', f.speed?.main ? `${num(f.speed.main, 1)} s on a slow phone` : ''),
    f.state !== 'works' ? one('globe', 'State', STATES[f.state]) : null, one('megaphone', 'Ads', f.ads ? 'Set up for ads' : ''), one('eye', 'Checked', f.checked ? dayMonth(String(f.checked)) : '')]),
  group('The firm', [one('calendar', 'In business since', f.since && String(f.since)), one('people', 'Staff', String(f.staff || '').replace(/ staff$/, '')),
    one('star', 'Google reviews', f.reviews ? `${f.rating ? `${num(f.rating, 1)} from ` : ''}${num(f.reviews)}` : ''), one('pin', f.place === 'seat' ? 'Registered at' : 'Address', [f.street, f.district].filter(Boolean).join(', '))])];
}

/** The next move: the button, or the agent already on it. */
function nextMove(f, reload) {
  if (!f.letter || (f.wants === 'no' && !f.agent)) return null;
  const a = f.agent;
  if (a && (a.status !== 'done' || a.fresh)) {
    return h('a', { class: `mk-next ${a.status}`, href: `/tasks#/task/${a.task}` }, ic(a.waiting ? 'alert' : 'bot'),
      h('span', null, h('b', null, a.waiting ? 'The agent needs you' : AGENT[a.status] || a.title), h('small', null, 'Open its task')), ic('right'));
  }
  const go = /** @type {HTMLButtonElement} */ (h('button', { type: 'button', class: 'primary mk-letter', onclick: async () => {
    go.disabled = true;
    try {
      await api('/api/market/letter', { id: f.id, city: at.city });
      toast('An agent writes the draft. Nothing is sent.');
      reload();
    } catch (e) {
      go.disabled = false;
      toast(e.message);
    }
  } }, ic('pen'), 'Draft the letter'));
  return h('div', { class: 'mk-next-row' }, go, h('small', null, 'Nothing is sent.'));
}

function staleSection(f) {
  const x = f.stale || {}, line = staleLine(f, { kind: 'other', ...x });
  if (!f.stale) return null;
  return h('section', { class: 'mk-reasons wide' }, line, typeof x.google === 'string' && x.google ? h('p', null, `Google: ${x.google}`) : null,
    h('p', { class: 'mk-small' }, x.seen_at ? `Seen ${dayMonth(String(x.seen_at).slice(0, 10))} ` : '', x.url ? outLink(x.url, 'out', 'See it on their site') : null));
}

/** Newer data only: does the site sell, does the firm want customers, is something outdated on it. */
const extras = (f) => [staleSection(f),
  f.wants === 'yes' ? list('They want customers', 'check', [f.wants_why || 'Their site says so'], 'money') : null];

/** Where else to look, as tiles of one size: a picture and a word. */
function links(f, city) {
  const go = (href, icon, word, own = {}) => (href ? h('a', { class: 'mk-go-tile', href, ...own }, ic(icon), h('span', null, word)) : null), out = { target: '_blank', rel: 'noopener noreferrer' };
  return h('nav', { class: 'mk-links', 'aria-label': 'Look them up' }, go(f.url, 'globe', 'Website', out), go(mapsLink(f, city), 'pin', 'Maps', out), go(f.ico && registerLink(f.ico), 'book', 'Register', out),
    go(f.phone && `tel:${String(f.phone).replaceAll(/[^\d+]/g, '')}`, 'phone', 'Call', { title: f.phone }));
}

function body(f, niche, city) {
  const rings = scores({ looks: f.looks?.score, looksWhy: f.looks?.why, sells: f.sells?.score, need: f.need, speed: f.speed?.shown, age: f.age, money: f.money });
  const lacks = [...new Set(f.sells?.missing || f.why_need || [])], seen = [f.looks?.why, f.eye].filter(Boolean);
  return [screens(f), h('div', { class: 'mk-d-head' }, screens(f) ? null : tile(niche, 'big'), h('div', null, h('h2', null, f.name), h('p', { class: 'mk-meta' }, kindChip(f.segment || 'unknown'), nicheChip(niche),
    f.sure === 'high' || !SURE[f.sure] ? null : h('span', null, ic('shield'), SURE[f.sure])))),
    links(f, city),
    rings.length ? h('div', { class: 'mk-gauges' }, rings) : h('p', { class: 'mk-small' }, 'Not judged yet: only its place and site are known.'),
    f.pitch ? h('p', { class: 'mk-pitch' }, ic('bulb'), h('span', null, h('b', null, 'Show the owner first'), cap(f.pitch))) : null,
    f.wants === 'no' ? noWant(f.wants_why) : null, ...extras(f),
    tags('What the site lacks', lacks.map(lack)), tags('Why they can pay', (f.why_money || []).map(pays)),
    list('Seen on the site', 'eye', seen, 'seen'), list('Watch out', 'alert', [...(f.watch || []), ...(niche?.limit ? [niche.limit] : [])], 'watch'), ...facts(f)].filter(Boolean);
}

/** The panel over the right of the stage; on a phone a sheet over the page, and only there it holds the focus.
 * @param {{ onClose: () => void, onStep: (by: number) => void, where: () => { at: number, of: number } }} opts */
export function firmPanel({ onClose, onStep, where }) {
  const inside = h('div', { class: 'mk-d-body' }), close = h('button', { type: 'button', class: 'mk-x', 'aria-label': 'Close', onclick: onClose }, ic('cross')), count = h('span', { class: 'mk-small' });
  const back = h('button', { type: 'button', class: 'mk-x', 'aria-label': 'The firm before', onclick: () => onStep(-1) }, ic('up')), on = h('button', { type: 'button', class: 'mk-x', 'aria-label': 'The next firm', onclick: () => onStep(1) }, ic('down'));
  const foot = h('footer', { class: 'mk-d-foot', hidden: true }), scroll = h('div', { class: 'mk-d-scroll' }, inside), el = h('aside', { class: 'mk-d', id: 'mk-drawer', 'aria-label': 'Firm', hidden: true }, h('div', { class: 'mk-d-bar' }, back, on, count, close), scroll, foot);
  const act = (move) => { foot.hidden = !move; foot.replaceChildren(...(move ? [move] : [])); };
  let now = '';
  /** @type {any} */ let opener = null;
  document.addEventListener('keydown', (e) => {
    if (el.hidden || /** @type {Element} */ (e.target).matches?.('input, canvas')) return;
    if (e.key === 'Escape') { e.stopPropagation(); onClose(); }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); onStep(e.key === 'ArrowDown' ? 1 : -1); }
    if (e.key === 'Tab' && matchMedia(PHONE).matches) stay(e);
  }, true);
  /** The sheet covers the page on a phone, so Tab goes round inside it. */
  function stay(e) {
    const stops = /** @type {HTMLElement[]} */ ([...el.querySelectorAll('a[href], button:not(:disabled)')]), edge = e.shiftKey ? stops[0] : stops.at(-1);
    if (document.activeElement === edge || !el.contains(document.activeElement)) { e.preventDefault(); (e.shiftKey ? stops.at(-1) : stops[0])?.focus(); }
  }
  async function load(id, niche, city) {
    try {
      const f = await api(marketUrl('firm', { id }));
      if (now === id) inside.replaceChildren(...body(f, niche, city)); if (now === id) act(nextMove(f, () => void load(id, niche, city)));
    } catch (e) {
      if (now === id) inside.replaceChildren(h('p', { class: 'error' }, e.message));
    }
  }
  return {
    el,
    /** How much of the stage it covers. */
    width: () => (el.hidden || matchMedia(PHONE).matches ? 0 : el.offsetWidth),
    /** @param {any} f its light row: drawn at once, the rest follows */
    open(f, niche, city) {
      const n = where();
      count.textContent = n.at ? `${num(n.at)} of ${num(n.of)}` : '';
      if (now === f.id) return;
      if (el.hidden) opener = document.activeElement;
      now = f.id;
      if (el.hidden) inside.replaceChildren(h('div', { class: 'mk-d-head' }, tile(niche, 'big'), h('h2', null, f.name)));   // stepping keeps the last one until the next is here: no blink
      el.hidden = false;
      scroll.scrollTop = 0;
      if (matchMedia(PHONE).matches) { document.documentElement.classList.add('mk-locked'); close.focus({ preventScroll: true }); }
      void load(f.id, niche, city);
    },
    close() {
      if (el.hidden) return;
      now = '';
      el.hidden = true;
      if (!document.querySelector('.mk-map.full')) document.documentElement.classList.remove('mk-locked');
      const to = opener?.isConnected ? opener : opener?.dataset?.k && $('main').querySelector(`[data-k="${CSS.escape(opener.dataset.k)}"]`);
      to?.focus?.({ preventScroll: true });
    },
  };
}

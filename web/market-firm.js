// One firm on /market: who they are, why write to them in one sentence, their site as people see it on a computer and on a
// phone, what is wrong with it and why they can pay, and one tap that files the approach letter for the agent. All of it
// open, nothing folded. Nothing here writes to a firm.
import { $, api, dayMonth, h, num, picture, toast } from './shared.js';
import { toolLine } from './market-tools.js';
import { AGENT, AI, at, cap, ic, lack, LOST, madeWith, marketUrl, OLD, outLink, pays, plural, SLOW, STALE, STATES, SURE, UGLY } from './market-parts.js';

export const PHONE = '(max-width: 1000px)';        // there the panel is a sheet over the page
const shot = (f, view) => marketUrl('shot', { id: f.id, view });

/** Its site in a browser window and in a phone, each with its name under it; without pictures, nothing. No address of a
 * firm is loaded by this page: the pictures are ours. */
function screens(f) {
  if (!f.screens) return null;
  const link = (cls, ...kids) => (f.url ? h('a', { class: cls, href: f.url, target: '_blank', rel: 'noopener noreferrer', 'aria-label': `Open the website of ${f.name}` }, ...kids) : h('div', { class: cls }, ...kids));
  return h('div', { class: 'mk-screens' },
    h('figure', { class: 'mk-desk' }, link('mk-window', picture({ src: shot(f, 'desk'), alt: `Website of ${f.name} on a computer` })),
      h('figcaption', null, 'On a computer')),
    h('figure', { class: 'mk-phone' }, h('div', { class: 'mk-handset' }, picture({ src: shot(f, 'phone'), alt: `Website of ${f.name} on a phone` })), h('figcaption', null, 'On a phone')));
}

/** Its site still shows hours or a notice from another time: the words, and the picture of them. */
function staleLine(f, stale) {
  if (!stale.kind) return null;
  return h('div', { class: 'mk-stale' }, f.stale_shot ? picture({ src: marketUrl('shot', { id: f.id, view: 'stale' }), alt: `Outdated notice on the site of ${f.name}`, loading: 'lazy' }) : null,
    h('p', null, h('b', null, ic('clock'), STALE[stale.kind] || 'Outdated hours'), stale.says ? h('span', null, cap(stale.says)) : null));
}
const noWant = (why) => h('p', { class: 'mk-say' }, `Not now: ${why || 'takes no new customers'}`);
const list = (title, items, cls) => (items.length ? h('section', { class: `mk-ev ${cls}` }, h('h3', null, title), h('ul', null, items.map((x) => h('li', null, x)))) : null);

/** The company register's own page of this firm (the Czech one: the number is an IČO). */
const registerLink = (ico) => `https://ares.gov.cz/ekonomicke-subjekty?ico=${encodeURIComponent(String(ico).replaceAll(/\D/g, '').padStart(8, '0'))}`;
const mapsLink = (f, city) => `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query: [f.name, f.street, f.district || city].filter(Boolean).join(', ') })}`;

/** The plain facts in two groups: the firm, and its site. What is already said above is not said again. */
function facts(f) {
  const one = (icon, name, value) => (value ? h('div', null, typeof icon === 'string' ? ic(icon) : icon, h('span', null, name), h('b', null, value)) : null);
  const group = (title, rows) => (rows.some(Boolean) ? h('section', { class: 'mk-facts' }, h('h4', null, title), h('div', { class: 'mk-grid' }, rows)) : null);
  const made = f.builder ? [f.builder, f.builder_with].filter(Boolean).join(' + ') : '', left = f.age != null ? f.age ? `${f.year}, ${plural(f.age, 'year')} ago` : String(f.year) : '';
  return [group('The website', [one(f.builder ? madeWith(f.builder) : 'code', 'Built with', made), one('spark', 'Built by AI', AI[f.ai] ? `${AI[f.ai]}${f.ai_why ? `, ${f.ai_why}` : ''}` : ''),
    one('pen', 'Made by', f.studio), one('clock', 'Year in the footer', left), one('bolt', 'All of it loaded', f.speed?.main ? `${num(f.speed.main, 1)} s on a slow phone` : ''),
    f.state !== 'works' ? one('globe', 'State', STATES[f.state]) : null, one('megaphone', 'Ads', f.ads ? 'Set up for ads' : ''), one('check', 'Checked', f.checked ? dayMonth(String(f.checked)) : '')]),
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
  return h('section', { class: 'mk-reasons' }, line, typeof x.google === 'string' && x.google ? h('p', null, `Google: ${x.google}`) : null,
    h('p', { class: 'mk-small' }, x.seen_at ? `Seen ${dayMonth(String(x.seen_at).slice(0, 10))} ` : '', x.url ? outLink(x.url, 'out', 'See it on their site') : null));
}

const lacking = (f) => [...(f.sells?.missing || []), ...(f.why_need || [])];
/** What is wrong with their site, measured things first with their number. */
function wrong(f) {
  const out = f.state !== 'works' && f.state !== 'unknown' && STATES[f.state] ? [(f.state === 'lost' && LOST[f.lost?.kind]) || (f.state === 'hacked' && cap(f.hacked?.says)) || STATES[f.state]] : [], looks = f.looks?.score, speed = f.speed?.shown;
  if (looks != null && looks < UGLY) out.push(f.looks.why ? `Looks bad: ${String(f.looks.why).replace(/^\p{Lu}(?=\p{Ll})/u, (c) => c.toLowerCase())}` : 'Looks bad');
  if (speed > SLOW) out.push(`${num(speed, 1)} s before anything shows, on a phone with a slow connection`);
  if (f.age >= OLD) out.push(`The footer still says ${f.year}`);
  return [...new Set([...out, ...lacking(f).map(lack), cap(f.eye)])].filter(Boolean);
}
/** Whether they have room for more clients: what was counted, a booking link that leads nowhere, or their own words. */
function space(f) {
  const x = f.demand || {}, seen = x.seen ? ` (seen ${dayMonth(String(x.seen))})` : '';
  return [x.says ? `${cap(x.says)}${seen}` : '', x.dead_link ? 'The booking link on their site leads nowhere' : ''].filter(Boolean);
}
const wealth = (f) => [...new Set((f.why_money || []).filter(Boolean).map(pays))];

/** Why them, in one sentence: what says they have money, and the two worst things about the site. '' when either is missing. */
export function reason(f) {
  const staff = String(f.staff || '').replace(/ staff$/, ''), speed = f.speed?.shown, phone = lacking(f).some((x) => /not made for phones/i.test(x));
  const firm = [f.since ? `in business since ${f.since}` : '', /^\d/.test(staff) ? `${staff} people` : ''].filter(Boolean).join(', ');
  const site = [f.state === 'dead' ? 'is down' : '', f.state === 'lost' ? 'is gone' : '', f.state === 'hacked' ? 'was hacked' : '', f.state === 'warns' ? 'makes the browser warn' : '', f.looks?.score != null && f.looks.score < UGLY ? 'looks bad' : '', phone ? 'does not fit a phone' : '',
    speed > SLOW ? `takes ${num(speed, 1)} s to show anything on a slow connection` : '', f.age >= OLD ? `has a footer from ${f.year}` : ''].filter(Boolean).slice(0, 2).join(' and ');
  return firm && site ? `${cap(firm)}, but the website ${site}.` : '';
}

/** May he call them, and why (hub/callrules.py, the same answer as on Leads), with the numbers. A number is a link only
 * when it may be dialled: after a no there is none on the page. */
export function callLine(f) {
  const c = f.call, list = f.phones || [];
  if (!c && !list.length) return null;
  const from = c?.from ? `Number from: ${c.from.toLowerCase()}` : '', said = c?.said ? `Noted ${dayMonth(c.at)}${c.note ? `: ${c.note}` : ''}` : '';
  return h('section', { class: `mk-call ${c?.state || 'check'}`, 'aria-label': 'Calling them with an offer' }, ic(c?.state === 'no' ? 'ban' : 'phone'), h('div', null,
    h('p', null, h('b', null, c?.word || 'Can’t check'), list.map((n) => (n.url ? h('a', { href: n.url }, n.text) : h('span', null, n.text)))),
    h('p', { class: 'why' }, c?.why || 'This number can’t be looked up among the firms that said no.'),
    h('p', { class: 'mk-small' }, [from, said].filter(Boolean).join(' · '), c ? outLink(c.rules, 'out', 'The rules (Czech)') : null)));
}

/** Who they are and where else to look, as words. */
function head(f, niche, city) {
  const out = { target: '_blank', rel: 'noopener noreferrer' }, link = (href, word, own = {}) => (href ? h('a', { href, ...own }, word) : null);
  return h('header', { class: 'mk-d-head' }, h('h2', null, f.name),
    h('p', { class: 'mk-meta' }, h('span', null, [niche?.label || 'Other', f.district].filter(Boolean).join(' · ')), link(f.url, f.host || 'Website', out), link(mapsLink(f, city), 'Maps', out),
      link(f.ico && registerLink(f.ico), 'Register', out)));
}

/** No fault and no money to tell of: how closely we looked. Only the firms to write to had their whole site read. */
function nothing(f) {
  if (f.need == null && !f.sells) return 'Not judged yet: only its place and site are known.';
  return ['first', 'look'].includes(f.segment) ? 'We found nothing wrong with the site.' : 'We only skimmed this site: look at it before you write.';
}

function body(f, niche, city, tools) {
  const bad = wrong(f), money = wealth(f), trade = (niche?.problems || []).slice(0, 3), say = reason(f), watch = [f.sure === 'high' || !SURE[f.sure] ? '' : `Site matched to the firm: ${SURE[f.sure].toLowerCase()}`, f.rebuilding?.says ? 'Their site says a new one is on its way: ask before you offer one' : '', ...(f.watch || []), niche?.limit].filter(Boolean).map(cap).filter((x, i, all) => all.indexOf(x) === i);
  return [head(f, niche, city), callLine(f), f.wants === 'no' ? noWant(f.wants_why) : say ? h('p', { class: 'mk-say' }, say) : null, screens(f), toolLine(f, tools),
    list(f.demand?.busy === 'full' ? 'Looks full now' : 'Room for more clients', space(f), 'show'),
    bad.length || money.length ? h('div', { class: 'mk-evs' }, list('What often troubles this trade', trade.map((p) => p.problem), ''), list('What is wrong with the site', bad, 'bad'), list('Why they can pay', money, 'gold')) : h('p', { class: 'mk-small' }, nothing(f)),
    f.wants === 'yes' ? list('They want customers', [cap(f.wants_why || 'Their site says so')], 'show') : null,
    list('Ask them first', trade.map((p) => p.ask[0]).filter(Boolean), ''),
    f.pitch ? list('Show the owner first', [cap(f.pitch)], 'show') : null, staleSection(f), list('Watch out', watch, 'watch'), ...facts(f)].filter(Boolean);
}

/** The firm on the stage; on a phone a sheet over the page, and only there it closes and holds the focus.
 * @param {{ onClose: () => void, onStep: (by: number) => void, where: () => { at: number, of: number }, tools?: () => any }} opts */
export function firmPanel({ onClose, onStep, where, tools = () => null }) {
  const inside = h('div', { class: 'mk-d-body' }), close = h('button', { type: 'button', class: 'mk-x', 'aria-label': 'Close', onclick: onClose }, ic('cross')), count = h('span', { class: 'mk-small' });
  const back = h('button', { type: 'button', class: 'mk-x', title: 'The firm before (arrow up)', 'aria-label': 'The firm before', onclick: () => onStep(-1) }, ic('up')), on = h('button', { type: 'button', class: 'mk-x', title: 'The next firm (arrow down)', 'aria-label': 'The next firm', onclick: () => onStep(1) }, ic('down'));
  const foot = h('footer', { class: 'mk-d-foot', hidden: true }), scroll = h('div', { class: 'mk-d-scroll' }, inside), el = h('aside', { class: 'mk-d', id: 'mk-drawer', 'aria-label': 'Firm', hidden: true }, h('div', { class: 'mk-d-bar' }, close, count, back, on), scroll, foot);
  const act = (move) => { foot.inert = false; foot.hidden = !move; foot.replaceChildren(...(move ? [move] : [])); };
  let now = '';
  /** @type {any} */ let opener = null;
  document.addEventListener('keydown', (e) => {
    if (el.hidden || !el.offsetWidth || /** @type {Element} */ (e.target).matches?.('input, textarea, select, canvas, [contenteditable]')) return;
    if (e.key === 'Escape' && matchMedia(PHONE).matches) { e.stopPropagation(); onClose(); }
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !(e.metaKey || e.ctrlKey || e.altKey || e.shiftKey)) { e.preventDefault(); onStep(e.key === 'ArrowDown' ? 1 : -1); }
    if (e.key === 'Tab' && matchMedia(PHONE).matches) stay(e);
  }, true);
  /** The sheet covers the page on a phone, so Tab goes round inside it. */
  function stay(e) {
    const stops = /** @type {HTMLElement[]} */ ([...el.querySelectorAll('a[href], button:not(:disabled)')]), edge = e.shiftKey ? stops[0] : stops.at(-1);
    if (document.activeElement === edge || !el.contains(document.activeElement)) { e.preventDefault(); (e.shiftKey ? stops.at(-1) : stops[0])?.focus(); }
  }
  let again = () => {};
  addEventListener('visibilitychange', () => { if (!document.hidden && now) again(); });   // a no written down on Leads meanwhile
  async function load(id, niche, city) {
    again = () => void load(id, niche, city);
    try {
      const f = await api(marketUrl('firm', { id }));
      if (now === id) inside.replaceChildren(...body(f, niche, city, tools())); if (now === id) act(nextMove(f, () => void load(id, niche, city)));
    } catch (e) {
      if (now === id) { inside.replaceChildren(h('p', { class: 'error' }, e.message)); act(null); }
    }
  }
  return {
    el,
    /** @param {any} f its light row: drawn at once, the rest follows */
    open(f, niche, city) {
      const n = where();
      count.textContent = n.at ? `${num(n.at)} of ${num(n.of)}` : '';
      if (now === f.id) return;
      const opening = el.hidden;
      if (opening) opener = document.activeElement;
      now = f.id;
      foot.inert = true;                                  // the last firm's letter button: dead until this one's is here
      if (opening) inside.replaceChildren(h('header', { class: 'mk-d-head' }, h('h2', null, f.name)));   // stepping keeps the last one until the next is here: no blink
      el.hidden = false;
      scroll.scrollTop = 0;
      if (matchMedia(PHONE).matches) { document.documentElement.classList.add('mk-locked'); if (opening) close.focus({ preventScroll: true }); }   // stepping leaves the focus on the arrow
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

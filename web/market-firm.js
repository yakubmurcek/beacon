// One firm on /market: its card in the list and the panel a tap opens, with why it can pay, why its site lets it down,
// and one tap that files the approach letter for the agent. Nothing here writes to a firm.
import { $, api, dayMonth, h, num, picture, toast } from './shared.js';
import { AGENT, AI, cap, gauge, hue, ic, kindOf, lack, mark, nicheIcon, outLink, pays, STALE, STATES, SURE, tile } from './market-parts.js';

/** Its site as it looks, else its niche's icon. No logo is fetched: opening this page asks no firm's server for anything. */
function face(f, niche, big = false) {
  return h('span', { class: `mk-face${f.shot ? ' shot' : ''}${big ? ' big' : ''}`, style: hue(niche) }, ic(nicheIcon(niche)),
    f.shot ? picture({ src: `/api/market/shot?id=${encodeURIComponent(f.id)}`, alt: `Website of ${f.name}`, loading: 'lazy' }) : null);
}

/** Its site still shows hours or a notice from another time: the words, and the picture of them. */
function staleLine(f, stale) {
  if (!stale.kind) return null;
  return h('div', { class: 'mk-stale' }, f.stale_shot ? picture({ src: `/api/market/shot?id=${encodeURIComponent(f.id)}&stale=1`, alt: `Outdated notice on the site of ${f.name}`, loading: 'lazy' }) : null,
    h('p', null, h('b', null, ic('clock'), STALE[stale.kind] || 'Outdated hours'), stale.says ? h('span', null, cap(stale.says)) : null));
}
/** Money beside how well the site sells; the need itself only where nobody scored the site, or it says the same twice. */
const gauges = (f, sells) => h('div', { class: 'mk-gauges' }, sells != null ? gauge('Site sells', sells) : gauge('Need', f.need, '--rose'), gauge('Money', f.money, '--yellow'));
const nicheChip = (niche) => h('span', { class: 'mk-niche-chip', style: hue(niche) }, tile(niche, 'tiny'), niche?.label || 'Other');
const noWant = (why) => h('p', { class: 'mk-nowant' }, ic('cross'), h('span', null, `Not now: ${why || 'takes no new customers'}`));

const kindChip = (id) => h('span', { class: `mk-kind k-${id}` }, mark(id), kindOf(id).label);
const agentChip = (status) => (AGENT[status] ? h('span', { class: `mk-agent ${status}` }, ic('pen'), AGENT[status]) : null);

/** Only what decides: how it looks, how it sells, whether they can pay, what is wrong. The rest is one tap away.
 * @param {any} f a light row  @param {any} niche  @param {string} agent the letter's task state  @param {{ href: string, open: () => void, i: number }} o */
export function firmCard(f, niche, agent, { href, open, i }) {
  const wrong = f.lacks?.length ? f.lacks.slice(0, 2).map(lack) : [f.state !== 'works' && STATES[f.state] ? h('span', { class: 'mk-tag bad' }, ic('broken'), STATES[f.state]) : null];
  return h('a', { class: `mk-card k-${f.segment}${f.wants === 'no' ? ' no' : ''}`, href, 'data-k': `firm:${f.id}`, style: `--i:${i % 12}`, onclick: (e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); open(); } },
    face(f, niche),
    h('div', { class: 'mk-card-b' },
      h('h3', null, mark(f.segment), h('span', null, f.name)),
      h('p', { class: 'mk-meta' }, nicheChip(niche), f.district ? h('span', null, ic('pin'), f.district) : null),
      f.money != null || f.need != null ? gauges(f, f.sells) : null,
      f.wants === 'no' ? noWant(f.wants_why) : h('div', { class: 'mk-tags' }, pays(f.money_why), wrong, STALE[f.stale] ? h('span', { class: 'mk-tag warn' }, ic('clock'), STALE[f.stale]) : null,
        f.ai ? h('span', { class: 'mk-tag ai' }, ic('spark'), 'AI-built') : null, agentChip(agent))));
}

// ------------------------------------------------------------------ the panel

const tags = (title, items) => (items.length ? h('section', { class: 'mk-reasons' }, h('h4', null, title), h('div', { class: 'mk-tags' }, items)) : null);
/** The rest, folded: what was seen on the site beyond the tags above, and the plain facts. */
function more(f) {
  const seen = [f.eye, ...(f.sells?.missing ? (f.why_need || []).filter((x) => !f.sells.missing.includes(x)) : [])].filter(Boolean);
  return h('details', { class: 'mk-how mk-more-facts' }, h('summary', null, ic('right'), 'More about them'),
    seen.length ? h('ul', { class: 'mk-seen' }, seen.map((x) => h('li', null, cap(x)))) : null, factsOf(f));
}

const list = (title, icon, items, cls) => (items?.length ? h('section', { class: `mk-reasons ${cls}` }, h('h4', null, ic(icon), title), h('ul', null, items.map((x) => h('li', null, cap(x))))) : null);

/** The company register's own page of this firm (the Czech one: the number is an IČO). */
const registerLink = (ico) => `https://ares.gov.cz/ekonomicke-subjekty?ico=${encodeURIComponent(String(ico).replaceAll(/\D/g, '').padStart(8, '0'))}`;
const mapsLink = (f, city) => `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query: [f.name, f.street, f.district || city].filter(Boolean).join(', ') })}`;

function factsOf(f) {
  const one = (icon, name, value) => (value ? h('div', null, ic(icon), h('span', null, name), h('b', null, value)) : null);
  return h('div', { class: 'mk-grid' }, [
    one('calendar', 'Since', f.since && String(f.since)), one('people', 'Staff', f.staff),
    one('star', 'Reviews', f.reviews ? `${f.rating ? `${num(f.rating, 1)} from ` : ''}${num(f.reviews)}` : ''),
    one('megaphone', 'Ads', f.ads ? 'Set up for ads' : ''), one('globe', 'Site', STATES[f.state]), one('wrench', 'Built on', f.builder), one('pen', 'Made by', f.studio),
    one('calendar', 'Site from', f.year && String(f.year)), one('spark', 'AI-built', AI[f.ai] ? `${AI[f.ai]}${f.ai_why ? `, ${f.ai_why}` : ''}` : ''),
    one('pin', f.place === 'seat' ? 'Registered at' : 'Address', [f.street, f.district].filter(Boolean).join(', ')), one('eye', 'Checked', f.checked)].filter(Boolean));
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
      await api('/api/market/letter', { id: f.id });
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

function body(f, niche, city, reload) {
  const links = [f.url ? outLink(f.url, 'globe', 'Website') : null, outLink(mapsLink(f, city), 'pin', 'Google Maps'), f.ico ? outLink(registerLink(f.ico), 'book', 'Company register') : null,
    f.phone ? h('a', { class: 'mk-link', href: `tel:${String(f.phone).replaceAll(/[^\d+]/g, '')}` }, ic('phone'), f.phone) : null];
  return [face(f, niche, true),
    h('div', { class: 'mk-d-head' }, h('h2', null, f.name), h('p', { class: 'mk-meta' }, kindChip(f.segment || 'unknown'), nicheChip(niche),
      f.sure === 'high' || !SURE[f.sure] ? null : h('span', null, ic('shield'), SURE[f.sure]))),
    h('div', { class: 'mk-links' }, links.filter(Boolean)),
    f.pitch ? h('p', { class: 'mk-pitch big' }, ic('bulb'), h('span', null, h('b', null, 'Show the owner first'), cap(f.pitch))) : null,
    f.wants === 'no' ? noWant(f.wants_why) : null, nextMove(f, reload),
    f.money != null || f.need != null ? gauges(f, f.sells?.score) : h('p', { class: 'mk-small' }, 'Not judged yet: only its place and site are known.'),
    ...extras(f), tags('Why they can pay', (f.why_money || []).map(pays)), tags('What the site lacks', [...new Set(f.sells?.missing || f.why_need || [])].map(lack)),
    list('Watch out', 'alert', [...(f.watch || []), ...(niche?.limit ? [niche.limit] : [])], 'watch'), more(f)].filter(Boolean);
}

/** The panel over the page. @param {{ onClose: () => void }} opts */
export function firmDrawer({ onClose }) {
  const inside = h('div', { class: 'mk-d-body' }), close = h('button', { type: 'button', class: 'mk-x mk-d-x', 'aria-label': 'Close', onclick: onClose }, ic('cross'));
  const panel = h('div', { class: 'drawer-panel mk-d', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Firm' }, close, inside);
  const el = h('div', { class: 'drawer', id: 'mk-drawer', hidden: true }, h('div', { class: 'drawer-backdrop', onclick: onClose }), panel);
  let now = '';
  /** @type {any} */ let opener = null;
  document.addEventListener('keydown', (e) => {
    if (el.hidden) return;
    if (e.key === 'Escape') { e.stopPropagation(); onClose(); }
    if (e.key !== 'Tab') return;                           // the focus stays in the panel while it is open
    const stops = /** @type {HTMLElement[]} */ ([...panel.querySelectorAll('a[href], button:not(:disabled)')]), edge = e.shiftKey ? stops[0] : stops.at(-1);
    if (document.activeElement === edge || !panel.contains(document.activeElement)) { e.preventDefault(); (e.shiftKey ? stops.at(-1) : stops[0])?.focus(); }
  }, true);
  async function load(id, niche, city) {
    try {
      const f = await api(`/api/market/firm?id=${encodeURIComponent(id)}`);
      if (now === id) inside.replaceChildren(...body(f, niche, city, () => void load(id, niche, city)));
    } catch (e) {
      if (now === id) inside.replaceChildren(h('p', { class: 'error' }, e.message));
    }
  }
  return {
    el,
    /** @param {any} f its light row: drawn at once, the rest follows */
    open(f, niche, city) {
      if (now === f.id) return;
      if (el.hidden) opener = document.activeElement;
      now = f.id;
      inside.replaceChildren(face(f, niche, true), h('div', { class: 'mk-d-head' }, h('h2', null, f.name)));
      el.hidden = false;
      panel.scrollTop = 0;
      document.documentElement.classList.add('mk-locked');
      close.focus({ preventScroll: true });
      void load(f.id, niche, city);
    },
    close() {
      if (el.hidden) return;
      now = '';
      el.hidden = true;
      if (!document.querySelector('.mk-map.full')) document.documentElement.classList.remove('mk-locked');
      const back = opener?.isConnected ? opener : opener?.dataset?.k && $('main').querySelector(`[data-k="${CSS.escape(opener.dataset.k)}"]`);
      back?.focus?.({ preventScroll: true });
    },
  };
}

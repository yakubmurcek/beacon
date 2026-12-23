// Inbox: what needs him now, apart from what is broken and what is only news (hub/inbox.py makes the entries, one per
// trouble). A tap on an entry opens all of it; each entry has one action or none, and what needs him also has Done.
import { $, ago, api, copyText, DAY, dateTime, dayName, emptyState, h, showError, snap, toast } from './shared.js';

const st = { tab: 'needs', data: null, open: 0, shown: 30 };
let painted = '';

const ICONS = {
  open: '<path d="M7 17 17 7"/><path d="M8 7h9v9"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9"/><path d="m16 7 3 3"/>',
  lead: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/>',
  answer: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/>',
  task: '<rect x="3" y="3" width="18" height="18" rx="5"/><path d="m8 12 3 3 5-6"/>',
  pull: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="18" r="3"/><path d="M6 9v6"/><path d="M12 6h3a3 3 0 0 1 3 3v6"/>',
  job: '<circle cx="5" cy="12" r="3"/><circle cx="19" cy="5" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="m8 11 8.5-5"/><path d="m8 13 8.5 5"/>',
  machine: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8"/><path d="M12 16v4"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="3"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  list: '<path d="M8 6h12"/><path d="M8 12h12"/><path d="M8 18h12"/><path d="M4 6h.01"/><path d="M4 12h.01"/><path d="M4 18h.01"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  close: '<path d="M6 6l12 12"/><path d="M18 6 6 18"/>',
  bell: '<path d="M6 9a6 6 0 0 1 12 0c0 6 2 7 2 7H4s2-1 2-7"/><path d="M10 20a2 2 0 0 0 4 0"/>',
};
const icon = (name) => h('svg', { svg: true, class: 'in-ic', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '2',
  'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', html: ICONS[name] || ICONS.open });

/** The four piles: [id, its word on the tab, icon, the empty state's line].
 * @type {[string, string, string, string][]} */
const TABS = [
  ['needs', 'Needs you', '🙋', 'All clear.'],
  ['broken', 'Broken', '🔧', 'Nothing is broken.'],
  ['news', 'News', '📰', 'No news in the last three days.'],
  ['earlier', 'Earlier', '🗂️', 'Nothing earlier in the last two weeks.'],
];
const OVER = { fixed: ['✅', 'Fixed'], done: ['✔️', 'Done'], closed: ['✅', 'Closed'], quiet: ['💤', 'Not reported again'] };

const all = () => st.data?.threads || [];
const inTab = (tab) => all().filter((t) => t.group === tab);
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
function lasting(since) {
  const s = Date.now() / 1000 - since;
  if (s < 3600) return `for ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 2 * DAY) return `for ${Math.round(s / 3600)} h`;
  if (s > 12.5 * DAY) return 'for 2 weeks or more';  // the inbox reads two weeks back
  return `for ${Math.round(s / DAY)} days`;
}

async function load() {
  try {
    const d = await api('/api/notify');
    const json = JSON.stringify([d.threads, d.days, d.channel]);
    st.data = d;
    showError(null);
    if (json !== painted) {
      painted = json;
      snap.set('inbox', { threads: d.threads, days: d.days, rules: d.rules, channel: d.channel });
      render();
    }
  } catch (e) { showError(e); }
}

/** Marks an entry's notices read (or takes it back); on a trouble of his, read means done. */
async function read(ids, back = false) {
  if (!ids.length) return;
  try { await api('/api/notify/read', { ids, back }); } catch (e) { showError(e); }
}

async function done(t) {
  const { ids } = t;
  close();
  await read(ids);
  toast(`Done: ${t.title}`, async () => { await read(ids, true); await load(); });
  await load();
}

async function clearNews() {
  await read(inTab('news').flatMap((t) => t.ids));
  await load();
}

// ------------------------------------------------------------ one entry

const act = (cls, name, word, onclick) => h('button', { type: 'button', class: `in-btn ${cls}`,
  onclick: (e) => { e.stopPropagation(); void onclick(); } }, icon(name), h('span', null, word));

/** The entry's one action: a link, a command to copy, or the list of a pile. */
function action(t, cls = '') {
  const a = t.action;
  if (t.items && !a) return st.open ? null : act(cls, 'list', `See all ${t.items.length}`, () => { location.hash = `#/n/${t.id}`; });
  if (!a) return null;
  if (a.copy) return act(cls, 'copy', a.label, async () => toast((await copyText(a.copy)) ? 'Copied: paste it in a terminal' : a.copy));
  return h('a', { class: `in-btn ${cls}`, href: a.href, onclick: (e) => { e.stopPropagation(); if (t.group === 'news') void read(t.ids); } },
    icon(a.icon), h('span', null, a.label));
}

/** The line under a title: his step first, else why, else the first line the sender wrote. */
function under(t) {
  if (t.step || t.why) return t.step || t.why;
  if (t.items) return t.items.map((x) => x.title).join(' · ');
  return t.group === 'broken' ? '' : t.detail.split('\n').find((x) => x.trim()) || '';  // what a program printed waits inside
}

function meta(t) {
  const over = OVER[t.over];
  const open = t.group === 'needs' || t.group === 'broken';
  return h('div', { class: 'in-meta' },
    over ? h('span', { class: 'chip' }, h('span', { 'aria-hidden': 'true' }, over[0]), over[1]) : null,
    t.from ? h('span', { class: 'from' }, t.from) : null,
    / for \d+ \w+$/.test(t.title) ? null : h('span', { title: dateTime(open ? t.since : t.at) }, open ? lasting(t.since) : ago(t.at)));
}

function row(t, box = '') {
  const line = under(t);
  const open = () => { location.hash = `#/n/${t.id}`; };
  return h('article', { class: `in-row g-${t.group}${t.urgent ? ' urgent' : ''}${t.unread && t.group === 'news' ? ' fresh' : ''}`, onclick: open },
    h('span', { class: 'in-icon', 'aria-hidden': 'true' }, t.icon),
    h('div', { class: 'in-text' },
      h('button', { type: 'button', class: 'in-title', onclick: (e) => { e.stopPropagation(); open(); } }, box ? t.title.replace(` on ${box}`, '') : t.title),
      line ? h('p', { class: 'in-line' }, line) : null,
      t.tried && t.group === 'needs' ? h('p', { class: 'in-line tried' }, '🔧 Tried: ', t.tried) : null,
      meta(t)),
    h('div', { class: 'in-acts' }, action(t, t.group === 'needs' ? 'main' : ''),
      t.group === 'needs' ? act('', 'check', 'Done', () => done(t)) : null));
}

/** Broken things by machine: one glance says which box has the trouble. A sender with one entry goes under "Other". */
function byBox(rows) {
  /** @type {Map<string, any[]>} */
  const boxes = new Map();
  for (const t of rows) boxes.set(t.from, [...(boxes.get(t.from) || []), t]);
  const named = [...boxes].filter(([box, ts]) => box && ts.length > 1).sort((a, b) => b[1].length - a[1].length);
  const other = [...boxes].filter(([box, ts]) => !box || ts.length === 1).flatMap(([, ts]) => ts);
  /** @type {[string, any[]][]} */
  const cards = other.length ? [...named, ['Other', other]] : named;
  return cards.map(([box, ts]) => h('section', { class: `in-box${box === 'Other' ? ' other' : ''}` },
    h('h2', null, box, h('b', null, ts.length)), ts.map((t) => row(t, box))));
}

// ------------------------------------------------------------ the whole entry, from the side

const PARTS = [['step', '👉', 'Your step'], ['why', '❓', 'Why'], ['tried', '🔧', 'Tried'], ['what', '🎯', 'What it is for']];

function drawer() {
  const box = $('drawer');
  const t = st.open ? all().find((x) => x.id === st.open || x.all.includes(st.open)) : null;
  box.hidden = !t;
  document.documentElement.classList.toggle('in-lock', Boolean(t));
  if (!t) { box.replaceChildren(); return; }
  const part = (mark, word, text, cls = '') => h('div', { class: `in-part ${cls}` },
    word ? h('b', null, h('span', { 'aria-hidden': 'true' }, mark), word) : null, h('p', null, text));
  const story = [`First ${dateTime(t.since)}`, t.at - t.since > 60 ? `last ${dateTime(t.at)}` : '', t.times > 1 ? `reported ${t.times}×` : '',
    t.pinged ? 'pinged your phone' : t.waits ? 'goes out with the next ping' : ''].filter(Boolean).join(' · ');
  const printed = t.group === 'broken';
  box.replaceChildren(h('div', { class: 'drawer-backdrop', onclick: close }),
    h('div', { class: 'drawer-panel in-panel', role: 'dialog', 'aria-modal': 'true', 'aria-label': t.title },
      h('div', { class: 'in-phead' }, h('span', { class: 'in-icon', 'aria-hidden': 'true' }, t.icon), meta(t), act('close', 'close', 'Close', close)),
      h('h2', null, t.title),
      PARTS.filter(([k]) => t[k]).map(([k, mark, word]) => part(mark, word, t[k])),
      t.items ? h('ul', { class: 'in-items' }, t.items.map((x) => h('li', null, x.href ? h('a', { href: x.href }, x.title) : x.title))) : null,
      t.detail ? part('📄', printed ? 'What it printed' : '', t.detail, printed ? 'printed' : '') : null,
      h('p', { class: 'in-story' }, story),
      h('div', { class: 'in-acts' }, action(t, 'main'), t.group === 'needs' ? act('', 'check', 'Done', () => done(t)) : null)));
  /** @type {HTMLElement | null} */ (box.querySelector('.close'))?.focus();
  if (t.group === 'news' && t.unread) { t.unread = false; void read(t.ids).then(load); }
}

function close() { if (st.open) location.hash = `#/${st.tab}`; }

// ------------------------------------------------------------ this phone's pings (web/sw.js, hub/webpush.py)

const ping = { state: 'unknown', note: '', https: '' };
const b64u = (s) => Uint8Array.from(atob((s + '='.repeat((4 - (s.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')),
  (c) => c.charCodeAt(0));

async function pingState() {
  const https = (window.BEACON?.hub?.https || '').replace(/\/$/, '');
  if (location.protocol !== 'https:') ping.state = https ? 'http' : 'nohttps';
  else if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
    ping.state = /iPhone|iPad/.test(navigator.userAgent) && !navigator.standalone ? 'install' : 'unsupported';
  } else {
    const reg = await navigator.serviceWorker.getRegistration('/');
    const sub = reg && (await reg.pushManager.getSubscription());
    ping.state = sub && Notification.permission === 'granted' ? 'on' : Notification.permission === 'denied' ? 'denied' : 'off';
  }
  ping.https = https;
}

async function turnOn() {
  ping.note = '';
  try {
    if ((await Notification.requestPermission()) !== 'granted') { ping.state = 'denied'; render(); return; }
    const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    await navigator.serviceWorker.ready;
    const { key } = await api('/api/notify/vapid');
    if (!key) throw new Error('The hub has no push key yet');
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64u(key) });
    await api('/api/notify/subscribe', { subscription: sub.toJSON(), device: navigator.userAgent.slice(0, 120) });
    ping.state = 'on';
    await test();
  } catch (e) { ping.note = e.message; }
  render();
}

async function test() {
  try {
    await api('/api/notify/test', { urgent: true });
    ping.note = 'Test sent: it shows in a few seconds.';
  } catch (e) { ping.note = e.message; }
  render();
}

/** [what is so on this device, what to do about it], or undefined where pings can't be had. */
function pingWords() {
  const tip = (text) => h('span', { class: 'muted' }, text);
  switch (ping.state) {
    case 'on': return ['Pings are on here', act('', 'bell', 'Send a test', test)];
    case 'off': return ['Pings are off here', act('main', 'bell', 'Turn on', turnOn)];
    case 'http': return ['Turn pings on', h('a', { class: 'in-btn', href: `${ping.https}/inbox` }, icon('open'), h('span', null, 'Open securely'))];
    case 'install': return ['Add Beacon to the Home Screen first', tip('Share, then Add to Home Screen')];
    case 'denied': return ['Pings are blocked here', tip('Settings, Notifications, Beacon, Allow')];
    default: return undefined;
  }
}

function phone(d) {
  const max = Math.max(1, ...d.days.map((x) => x.pushes));
  const words = pingWords();
  const today = d.days.at(-1)?.pushes || 0;
  const [from, to] = d.rules.wake;
  const day = (x) => h('div', { class: 'in-day' }, h('b', null, x.pushes || ''),
    h('i', { class: x.pushes ? '' : 'zero', style: `--h:${(x.pushes / max).toFixed(3)}` }), h('span', null, dayName(x.day)));
  return h('aside', { class: 'panel in-phone' },
    h('h2', null, `📱 ${plural(today, 'ping', 'pings')} today`),
    h('div', { class: 'in-days' }, d.days.map(day)),
    h('ul', { class: 'in-rules' }, [
      ['🌙', `Silent ${to}:00 to ${from}:00`],
      ['🙋', 'Urgent: at once'],
      ['📬', `The rest: together, every ${d.rules.digest_gap_h} h`],
      ['☝️', 'Same trouble: once a day'],
      ['🔁', `Fixed, then back: ${d.rules.reping_h} h apart`],
    ].map(([i, t]) => h('li', null, h('span', { 'aria-hidden': 'true' }, i), t))),
    words ? h('div', { class: 'in-here' }, h('span', null, words[0]), words[1]) : null,
    ping.note ? h('p', { class: 'note' }, ping.note) : null);
}

// ------------------------------------------------------------ the page

function list(tab) {
  const rows = inTab(tab);
  if (!rows.length) return emptyState(tab === 'needs' ? '🌤️' : '✅', TABS.find(([k]) => k === tab)?.[3] || '');
  if (tab === 'broken') return h('div', { class: 'in-boxes' }, byBox(rows));
  return h('div', { class: 'in-list' }, rows.slice(0, st.shown).map((t) => row(t)),
    rows.length > st.shown ? act('more', 'list', `Show ${rows.length - st.shown} more`, () => { st.shown = rows.length; render(); }) : null);
}

function render() {
  const d = st.data;
  if (!d?.threads) return;
  const need = inTab('needs').length;
  const tab = (/** @type {string[]} */ [k, word, mark]) => h('a', { href: `#/${k}`, class: st.tab === k ? 'on' : '', 'aria-current': st.tab === k ? 'page' : null },
    h('span', { 'aria-hidden': 'true' }, mark), h('span', null, word), h('b', null, k === 'earlier' ? '' : inTab(k).length || ''));
  $('view').replaceChildren(
    h('div', { class: 'in-main' },
      h('h1', null, need ? `${plural(need, 'thing needs', 'things need')} you` : 'Nothing needs you'),
      h('nav', { class: 'seg in-tabs', 'aria-label': 'Inbox' }, TABS.map(tab)),
      st.tab === 'broken' && inTab('broken').length ? h('p', { class: 'in-say' }, 'Each one closes when its machine reports it works again.') : '',
      st.tab === 'news' && inTab('news').some((t) => t.unread) ? h('div', { class: 'in-say' }, act('', 'check', 'Mark news read', clearNews)) : '',
      list(st.tab)),
    phone(d));
}

function route() {
  const [tab, id] = location.hash.replace(/^#\/?/, '').split('/');
  st.open = tab === 'n' ? Number(id) || 0 : 0;
  if (TABS.some(([k]) => k === tab) && st.tab !== tab) Object.assign(st, { tab, shown: 30 });
  render();
  drawer();
}

addEventListener('hashchange', route);
addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
st.data = snap.get('inbox');
try { route(); } catch { st.data = null; }  // an old shape: wait for the hub
pingState().then(render, () => {});
void load().then(drawer);
setInterval(() => { if (!document.hidden) void load(); }, 30000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) void load(); });

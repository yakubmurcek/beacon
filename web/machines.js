// Machines: every tailnet box, how it reaches the hub, its health and its background jobs.
// Reads GET /api/machines (contract in hub/machines.py). Lighthouse's wall TV draws the same data.
// The map is Lighthouse's TailnetScene on paper: the hub in the middle, every box a spoke.
import { backupList } from './backups-rows.js';
import { setupView } from './setup-view.js';
import { storageView } from './storage-view.js';
import { $, api, DAY, date, dayName, emptyState, h, keepFresh, s, shape, showError, snap } from './shared.js';
import { flowsList, flowView } from './flows.js';
import { mountMoves } from './moves.js';
import { jobName, osOf, reason, span } from './machines-words.js';
import { broken, brokenRow, dayState, dayTitle, groupRow, groups, icon, jobLine, logo } from './machines-panel.js';
import { Network } from './network.js';

mountMoves('machines');  // the page's next moves, one tap away (hub/moves.py)

const HUB = window.BEACON.hub.machine;
// a job whose description is only its machine's name ("devbox: …") says nothing more than the card does
const MACHINE_PREFIX = new RegExp(`^(${window.BEACON.machines.join('|')})\\b(:|$)`);
const REFRESH_MS = 30000;
let data = snap.get('machines');
let names = snap.get('names');
let storage = null;  // GET /api/storage: the hand-measured disk map (hub/storage.py), read with the map and its own tab

/** The Storage tab's map: measured by hand, but with each disk's live room and whether it is plugged in (hub/storage.py).
 * The same answer keeps the same object, so the tab keeps its open folds (storage-view.js). */
async function loadStorage() {
  const got = await api('/api/storage').catch((e) => (storage?.map ? storage : { map: null, error: String(e.message || e) }));
  if (JSON.stringify(got) !== JSON.stringify(storage)) storage = got;
}

let backups = snap.get('backups');  // GET /api/backups: the verdict and one row per kind of data (hub/backups.py)  // GET /api/names: every tailnet name, from scripts/tailnet_check.py
let query = '';

// ------------------------------------------------------------------ formatting

const now = () => (data?.now ? data.now + (Date.now() / 1000 - data.fetchedAt) : Date.now() / 1000);
const since = (ts) => (ts ? `${span(now() - ts)} ago` : '');

function matches(...parts) {
  if (!query) return true;
  return parts.some((p) => String(p || '').toLowerCase().includes(query));
}

// ------------------------------------------------------------------ the map (web/network.js)

let net = null;  // the Network map, built once and updated in place

function network(list) {
  if (!net) {
    net = new Network({ hub: HUB, home: window.BEACON.hub.agent_home || null, now, refresh: () => load(),
      onSelect: (name) => {
        if (route().view !== 'map') return;  // closed because another tab opened: its hash stays
        const want = name ? `#/m/${encodeURIComponent(name)}` : '#/';
        if (location.hash !== want && !(want === '#/' && !location.hash)) history.replaceState(null, '', want);
      } });
  }
  const unplugged = ((storage?.map?.disks) || []).filter((d) => d && /not plugged/i.test(d.live_note || ''));
  net.update(list, data.flows?.links, unplugged, query);
  return net.el;
}

// ------------------------------------------------------------------ Claude sign-ins (hub/logins.py)

let logins = snap.get('logins');  // GET /api/logins: each box's Claude sign-in and a sign-in going on
const codes = {};  // box -> the code he is typing, kept across redraws
/** @type {Set<string>} */
const codeSent = new Set();  // boxes whose code went in while the box still says 'waiting' (it reads the code within ~1 s)
const FLOW_ON = new Set(['starting', 'waiting', 'checking']);
const LOGIN_ST = { out: 'bad', soon: 'warn', ok: 'ok', unknown: 'offline' };
const LOGIN_DAYS = 30;  // a sign-in lasts about this long: the ring on its tile starts full (hub/logins.py)
let autoLogin = null;  // the box a notice's link (#/login/<box>) already started

/** How long a sign-in still lasts, short: "24 d left", "9 h left" once it is near (the exact time is on hover). */
function daysLeft(ts) {
  const left = ts - now();
  return left >= 2 * DAY ? `${Math.floor(left / DAY)} d left` : left > 0 ? `${span(left)} left` : 'Ended';
}

function loginText(b, off) {
  const f = b.flow;
  if (loginWorking(b)) return f.state === 'starting' ? 'Getting the link…' : 'Signing in…';
  if (f?.state === 'failed') return 'Sign-in failed';
  if (b.state === 'out') return 'Signed out';
  if (b.state === 'unknown') return off ? 'Machine is off' : 'Not checked yet';
  return daysLeft(f?.state === 'done' && f.ends_at ? f.ends_at : b.ends_at);
}

async function startLogin(box) {
  try {
    await api(`/api/logins/${encodeURIComponent(box)}/start`, {});
  } catch (e) { showError(e); }
  void pollLogins();
}

async function sendCode(box) {
  try {
    await api(`/api/logins/${encodeURIComponent(box)}/code`, { code: codes[box] || '' });
    delete codes[box];
    codeSent.add(box);
  } catch (e) { showError(e); }
  void pollLogins();
}

/** @param {any} b a box from /api/logins */
function loginWorking(b) {
  return ['starting', 'checking'].includes(b.flow?.state) || (b.flow?.state === 'waiting' && codeSent.has(b.machine));
}

/** A redraw while he types a sign-in code would take the field from under him. */
const typingCode = () => !!document.activeElement?.classList.contains('login-code');

async function pollLogins() {
  try {
    logins = await api('/api/logins');
    snap.set('logins', logins);
  } catch (e) {
    showError(e);
    if ((logins?.boxes || []).some(loginWorking)) setTimeout(pollLogins, 5000);  // a blip mustn't leave it on 'Signing in…'
    return;
  }
  for (const b of logins.boxes || []) if (b.flow?.state !== 'waiting') codeSent.delete(b.machine);
  if (!typingCode()) render();
  // the page asks again while the box works (getting the link, checking the code), not while he copies the code;
  // right after his code goes in the box still says 'waiting' for a moment, so that counts as working too
  if ((logins.boxes || []).some(loginWorking)) setTimeout(pollLogins, 1500);
}

/** The two moves of a sign-in under way: open Claude's page, paste the code it shows. */
function flowBlock(b) {
  const f = b.flow;
  if (f?.state === 'failed') return h('p', { class: 'lg-err', title: f.error || null }, f.error || 'No reason given');
  if (f?.state !== 'waiting' || codeSent.has(b.machine)) return null;
  if (!f.url) return h('p', { class: 'lg-err' }, 'Open this page on your own login');
  const input = /** @type {HTMLInputElement} */ (h('input', { class: 'login-code', type: 'text', autocomplete: 'off', spellcheck: 'false',
    placeholder: 'Paste the code', 'aria-label': `The sign-in code for ${b.machine}`, value: codes[b.machine] || '' }));
  input.addEventListener('input', () => { codes[b.machine] = input.value.trim(); });
  return h('form', { class: 'lg-flow', onsubmit: (e) => { e.preventDefault(); void sendCode(b.machine); } },
    h('a', { class: 'lg-btn pri', href: f.url, target: '_blank', rel: 'noopener' }, icon('open', 13), 'Get a code'),
    input, h('button', { type: 'submit', class: 'lg-btn' }, 'Sign in'));
}

/** How much of a sign-in is left, as a ring around the machine's logo. */
function ring(part) {
  const len = 2 * Math.PI * 16;
  return s('svg', { viewBox: '0 0 36 36', width: 36, height: 36, 'aria-hidden': 'true' }, s('circle', { cx: 18, cy: 18, r: 16, class: 'lg-track' }),
    part > 0 ? s('circle', { cx: 18, cy: 18, r: 16, class: 'lg-left', 'stroke-dasharray': `${len * part} ${len}`, transform: 'rotate(-90 18 18)' }) : null);
}

/** One machine's Claude sign-in as a tile: its logo in a ring of the days left, when it ends, and the button. */
function loginTile(b) {
  const m = (data?.machines || []).find((x) => x.machine === b.machine);
  const off = !!m && !m.online;
  const st = b.flow?.state === 'done' ? 'ok' : b.flow?.state === 'failed' ? 'bad' : LOGIN_ST[b.state] || 'offline';
  const left = b.state === 'out' || !b.ends_at ? 0 : Math.min(1, Math.max(0.04, (b.ends_at - now()) / (LOGIN_DAYS * DAY)));
  const busy = FLOW_ON.has(b.flow?.state), flow = flowBlock(b);
  const again = st === 'ok';
  return h('li', { class: `lg st-${st}${flow ? ' open' : ''}`, id: `login-${b.machine}` },
    h('span', { class: 'lg-ring' }, ring(left), logo(osOf(m || {}), 15)),
    h('span', { class: 'lg-txt' }, h('b', { translate: 'no', title: b.machine }, b.machine), h('small', { title: b.ends_at ? `Ends ${date(b.ends_at, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}` : null }, loginText(b, off))),
    busy || (off && b.state === 'unknown') ? null : h('button', { type: 'button', class: `lg-btn tap${again ? ' quiet' : ' pri'}`, onclick: () => startLogin(b.machine),
      'aria-label': `Sign in again on ${b.machine}`, title: again ? 'Sign in again' : null }, again ? icon('sync', 14) : 'Sign in'),
    flow);
}

function openLogin(box) {  // a notice's link (#/login/<box>): straight to that box's sign-in, started once
  document.getElementById(`login-${box}`)?.scrollIntoView({ block: 'center' });
  const b = (logins?.boxes || []).find((x) => x.machine === box);
  if (!b || autoLogin === box || FLOW_ON.has(b.flow?.state)) return;
  autoLogin = box;
  void startLogin(box);
}

/** The sign-ins, one slim row of tiles over the map: every box, always, so the next one to end is seen in time. */
function showLogins(view) {
  const boxes = view === 'map' ? logins?.boxes || [] : [];
  $('logins-slot').replaceChildren(...(boxes.length ? [h('section', { class: 'logins', id: 'logins', 'aria-label': 'Claude sign-ins' },
    h('h2', {}, 'Claude sign-ins'), h('ul', {}, boxes.map(loginTile)))] : []));
}

// ------------------------------------------------------------------ desk

// The button box on his desk (hub/desk.py): what waits on his hands, and one switch per feature it may use.
let desk = snap.get('desk');  // GET /api/desk: bundles, features, desk answers per day
let deskQueue = snap.get('deskQueue');  // GET /api/desk/queue: oldest first
const KIND_ICON = { card: '🗳️', session: '🤖' };

async function loadDesk() {
  try {
    const [d, q] = await Promise.all([api('/api/desk'), api('/api/desk/queue')]);
    desk = d;
    deskQueue = q;
    snap.set('desk', d);
    snap.set('deskQueue', q);
  } catch (e) {
    showError(e);
  }
}

async function flip(f) {
  f.on = !f.on;  // at once on the page; the hub's answer settles it
  render();
  try {
    Object.assign(f, await api('/api/desk/features', { key: f.key, on: f.on }));
  } catch (e) {
    f.on = !f.on;
    showError(e);
  }
  render();
}

function featureRow(f) {
  return h('li', { class: `desk-f${f.on ? ' on' : ''}` },
    h('span', { class: 'desk-emoji', 'aria-hidden': 'true' }, f.emoji),
    h('div', { class: 'desk-txt' }, h('strong', {}, f.title), h('span', { class: 'muted' }, f.what)),
    h('button', { class: `switch${f.on ? ' on' : ''}`, type: 'button', role: 'switch', 'aria-checked': String(f.on),
      'aria-label': f.title, onclick: () => flip(f) }, h('span', { class: 'knob' }), h('span', { class: 'slabel' }, f.on ? 'On' : 'Off')));
}

function queueRow(i) {
  return h('li', { class: `desk-q k-${i.kind}` },
    h('span', { class: 'desk-emoji', 'aria-hidden': 'true' }, KIND_ICON[i.kind] || '•'),
    h('div', { class: 'desk-txt' }, h('strong', {}, i.say),
      h('span', { class: 'muted' }, `waits ${span(i.age_s)}`)),
    i.kind === 'card' ? h('a', { class: 'job-m', href: '/decisions' }, 'Decide →')
      : h('a', { class: 'job-m', href: `#/m/${encodeURIComponent(i.machine)}`, translate: 'no' }, i.machine));
}

function deskView() {
  if (!desk) return shape('rows', 5);
  const items = deskQueue?.items || [];
  const feats = desk.features || [];
  const week = desk.answers?.days || [];
  const top = Math.max(1, ...week.map((d) => d.n));
  const tiles = [['warn', items.length, 'waiting on your hands'], ['ok', desk.answers?.total || 0, 'answered from the desk this week'],
    ['run', feats.filter((f) => f.on).length, `of ${feats.length} features on`]]
    .map(([st, nr, label]) => h('div', { class: `nm-tile st-${st}` }, h('span', { class: 'dot' }), h('strong', {}, String(nr)), h('span', {}, label)));
  return [
    h('section', { class: 'panel desk-head' },
      h('div', { class: 'panel-head' }, h('h2', {}, '🔘 Desk button'),
        h('span', { class: 'sum' }, 'The box on your desk reads this queue; a switch here changes it within a minute')),
      h('div', { class: 'nm-tiles' }, tiles),
      week.length ? h('div', { class: 'desk-week', 'aria-label': 'Desk answers per day' }, week.map((d) =>
        h('div', { class: 'desk-day' }, h('span', { class: 'desk-n' }, String(d.n)),
          h('span', { class: 'desk-bar', style: `height:${Math.round((d.n / top) * 100)}%` }),
          h('span', { class: 'muted' }, dayName(d.date))))) : null),
    h('section', { class: 'panel' },
      h('div', { class: 'panel-head' }, h('h2', {}, `🧾 Waiting on your hands · ${items.length}`)),
      items.length ? h('ul', { class: 'desk-list' }, items.slice(0, 8).map(queueRow))
        : emptyState('☕', 'Nothing waits on you. The agents have what they need.', h('a', { href: '/decisions' }, 'Open decisions →')),
      items.length > 8 ? h('p', { class: 'muted' }, `and ${items.length - 8} more, oldest first`) : null),
    ...(desk.bundles || []).map((b) => {
      const mine = feats.filter((f) => f.bundle === b.key);
      return h('section', { class: 'panel desk-bundle' },
        h('div', { class: 'panel-head' }, h('h2', {}, `${b.emoji} `, b.title),
          h('span', { class: 'sum' }, h('strong', {}, String(mine.filter((f) => f.on).length)), ` of ${mine.length} on`)),
        h('ul', { class: 'desk-list' }, mine.map(featureRow)));
    }),
  ];
}

// ------------------------------------------------------------------ views

function overview(list) {
  return [network(list), uptimeStrip(list)];
}

/** Every always-on box's last 30 days in one glance under the map, so an outage shows without opening each machine
 * (hub/uptime.py, read live from the box that probes it). Its outages list sits in the machine's detail. */
function uptimeStrip(list) {
  const rows = list.filter((m) => m.uptime && !m.uptime.error && (m.uptime.days || []).length && matches(m.machine));
  if (!rows.length) return null;
  return h('section', { class: 'panel up-strip' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'Uptime · 30 days'),
      h('span', { class: 'np-key' }, [['good', 'Up'], ['warn', 'Under 1 h down'], ['bad', 'Down'], ['planned', 'Planned']]
        .map(([c, w]) => h('span', {}, h('i', { class: `st-${c}` }), w)))),
    rows.map((m) => {
      const u = m.uptime;
      const low = Number(u.uptime['30d']) < 99;
      return h('a', { class: 'up-row', href: `#/m/${encodeURIComponent(m.machine)}` },
        h('strong', { class: 'up-name', translate: 'no' }, m.machine),
        h('span', { class: 'up-bar', role: 'img', 'aria-label': `${m.machine}: ${u.uptime['30d']}% up` },
          u.days.map((d) => h('i', { class: `st-${dayState(d)}`, title: dayTitle(d) }))),
        h('span', { class: `up-pct${u.down_now ? ' bad-t' : low ? ' warn-t' : ''}` }, u.down_now ? downWords(m) : `${u.uptime['30d']}%`));
    }),
    h('div', { class: 'up-row up-axis', 'aria-hidden': 'true' }, h('span'), h('span', {}, h('span', {}, '30 days ago'), h('span', {}, 'Today')), h('span')));
}

/** "Down 19 d" for a watched box that does not answer, or "Down now" when nothing says since when. @param {any} m */
function downWords(m) {
  const seen = (m.tailscale?.last_seen > 0 && m.tailscale.last_seen) || m.seen_at;
  return seen && !m.online ? `Down ${span(now() - seen)}` : 'Down now';
}

// When each job may act and how much (merge hours, daily caps, quiet hours), read live from the job's own files
// (hub/limits.py): a quiet night or a held merge then reads as a rule working, not as something broken.
const LIMIT_ST = { open: 'ok', closed: 'asleep', info: 'quiet', broken: 'bad' };

const openLimits = new Set();  // the rules he tapped to read whole, kept across the 30 s refresh

/** One rule as a card: what it is, its state now, its main clause on one line; a tap shows the rest. */
function limitCard(l) {
  const [nowWord, ...nowRest] = String(l.now || '').split(' · ');
  const [first, ...rest] = String(l.rule || '').split(' · ');
  const open = openLimits.has(l.title);
  return h('li', {}, h('button', { type: 'button', class: `limit st-${LIMIT_ST[l.state] || 'quiet'}${open ? ' open' : ''}`, title: l.source || null, 'aria-expanded': String(open),
    onclick: () => { if (open) openLimits.delete(l.title); else openLimits.add(l.title); render(); } },
  h('span', { class: 'limit-icon', 'aria-hidden': 'true' }, l.icon),
  h('span', { class: 'limit-body' }, h('strong', {}, l.title), (open ? [first, ...rest, ...nowRest] : [first]).filter(Boolean).map((x) => h('small', {}, x))),
  nowWord ? h('span', { class: 'limit-now' }, h('span', { class: 'dot' }), nowWord) : null));
}

function limitsPanel(list) {
  if (!list || !list.length) return null;
  return h('section', { class: 'panel limits', id: 'limits' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'When the jobs may act')), h('ul', { class: 'limit-list' }, list.map(limitCard)));
}

/** @type {import('./machines-panel.js').Sub} */
let nextSub = null;  // the job a tap on the Jobs tab opens in its machine's panel
let openGroup = '';  // the purpose whose jobs are listed on the Jobs tab ('' = the first one)

/** The Jobs tab: what is broken, one line each; then every other job as a dot by what it is for, one purpose listed. */
function jobsView(list) {
  const pairs = list.flatMap((m) => (m.jobs || []).map((j) => ({ j, m: m.machine })));
  if (!pairs.length) {  // the rules still show: an idle page is exactly when "is it even running?" comes up
    return [limitsPanel(data?.limits), h('section', { class: 'panel' }, emptyState('⏱️', 'No machine reported any jobs yet.',
      'A box lists its jobs a minute after its collector first reports. ', h('a', { href: '#/' }, 'See the boxes →')))];
  }
  const shown = pairs.filter(({ j, m }) => matches(m, j.name, j.desc, j.why, jobName(j), reason(j)));
  const names = new Set(shown.map(({ j }) => j));
  const bad = broken(...list).filter((x) => x.all.some(({ j }) => names.has(j)))
    .sort((a, b) => (b.j.bad_since || 0) - (a.j.bad_since || 0));  // the newest break first
  const rest = groups(shown);
  const open = rest.find(([key]) => key === openGroup) || rest[0];
  const see = (x) => { nextSub = { kind: 'job', id: x.j.name }; location.hash = `#/m/${encodeURIComponent(x.m)}`; };
  if (!bad.length && !rest.length) return h('section', { class: 'panel' }, emptyState('🔎', 'No job matches.', clearSearch()));
  const lines = query ? rest : open ? [open] : [];
  return [
    bad.length ? h('section', { class: 'panel jobs' }, h('div', { class: 'panel-head' }, h('h2', {}, 'Needs a look')),
      h('div', { class: 'mp-rows wide' }, bad.map((x) => brokenRow(x, now(), { where: true, onclick: () => see(x) })))) : null,
    rest.length ? h('section', { class: 'panel jobs' }, h('div', { class: 'panel-head' }, h('h2', {}, bad.length ? 'Other jobs' : 'Jobs')),
      h('div', { class: 'mp-groups wide' }, rest.map((g) => groupRow(g, () => { openGroup = g[0]; render(); }, !query && g === open))),
      lines.map((g) => h('div', { class: 'mp-lines wide' }, g[2].map((x) => jobLine(x, now(), () => see(x), true))))) : null,
    limitsPanel(data?.limits)];
}

// ------------------------------------------------------------------ names

const NAME_LABEL = { ok: 'Opens', api: 'No page', down: 'Down', dead: 'Dead', idle: 'Unused', off: 'Box off' };
const NAME_ST = { ok: 'ok', api: 'warn', down: 'bad', dead: 'offline', idle: 'warn', off: 'asleep' };
const KIND_LABEL = { app: 'app', preview: 'preview', policy: 'policy only' };

function used(n) {
  if (n.last_used) return now() - n.last_used < 120 ? 'in use now' : `used ${since(n.last_used)}`;
  if (n.kind === 'policy' || !n.served_by.length) return '';
  return n.used_known ? `no use seen in ${span(now() - n.first_seen)}` : 'use not tracked';
}

function nameRow(n) {
  const where = n.served_by.length ? n.served_by.map((s) => s.machine) : n.ready_on.length ? n.ready_on : n.hosts;
  const port = n.served_by.flatMap((s) => s.backends).map((b) => b.replace(/^https?:\/\/(127\.0\.0\.1|localhost)/, '')).join(', ');
  const link = n.kind === 'policy' ? h('span', { class: 'job-name', translate: 'no' }, n.name)
    : h('a', { class: 'job-name nm-link', href: `http://${n.name}/`, target: '_blank', rel: 'noopener', translate: 'no' }, n.name);
  return h('li', { class: `job nm st-${NAME_ST[n.state]}`, title: port ? `served on port ${port}` : null },
    h('div', { class: 'job-top' }, h('span', { class: 'dot' }), link,
      h('span', { class: 'nm-kind' }, KIND_LABEL[n.kind] || n.kind),
      where.map((w) => h('a', { class: 'job-m', href: `#/m/${encodeURIComponent(w)}`, translate: 'no' }, w)),
      h('span', { class: 'job-when' }, used(n))),
    h('div', { class: 'job-desc' }, [n.what && n.what !== n.name && !MACHINE_PREFIX.test(n.what) ? n.what : null, n.why].filter(Boolean).join(' · ')));
}

function namesView() {
  if (!names || !names.at) {
    const home = window.BEACON.hub.agent_home || HUB;
    return h('section', { class: 'panel' }, emptyState('🏷️', 'The names check has not reported yet.',
      `It runs on ${home} and lists every tailnet name here after its first run. `,
      h('a', { href: `#/m/${encodeURIComponent(home)}` }, `See ${home} and its jobs →`)));
  }
  const all = (names.names || []).filter((n) => matches(n.name, n.what, n.why, ...n.hosts));
  const count = (st) => (names.names || []).filter((n) => n.state === st).length;
  const flags = (names.flags || []).filter((f) => !f.decided);  // answered: done, off the list
  const tiles = [['ok', 'open'], ['down', 'down'], ['dead', 'dead'], ['idle', 'unused']]
    .map(([st, label]) => h('div', { class: `nm-tile st-${NAME_ST[st]}` }, h('span', { class: 'dot' }),
      h('strong', {}, String(count(st))), h('span', {}, label)));
  const order = ['down', 'dead', 'idle', 'off', 'api', 'ok'];
  const groups = order.map((st) => [st, all.filter((n) => n.state === st)]).filter(([, g]) => g.length);
  return [
    h('section', { class: 'panel' },
      h('div', { class: 'panel-head' }, h('h2', {}, 'Tailnet names'),
        h('span', { class: 'sum' }, h('strong', {}, String((names.names || []).length)), ' names · checked ', since(names.at))),
      names.error ? h('p', { class: 'problems' }, `The last check failed ${since(names.error_at)}: ${names.error}`) : null,
      h('div', { class: 'nm-tiles' }, tiles),
      h('p', { class: 'nm-legend muted' }, 'Opens: the link works now. No page: the app runs, but it is an API for an app, with nothing to open in a browser. ',
        'Down: set up, but nothing answers. Dead: no box serves it any more. Unused: a preview nobody opened for two weeks. Box off: its box is switched off.'),
      flags.length ? h('div', { class: 'nm-flags' }, h('h3', {}, `To decide · ${flags.length}`),
        h('ul', {}, flags.map((f) => h('li', {}, h('span', {}, f.text),
          f.question_id ? h('a', { class: 'job-m', href: '/decisions' }, 'Decide →') : null)))) : null),
    ...groups.map(([st, g]) => h('section', { class: 'panel jobgroup' },
      h('div', { class: 'panel-head' }, h('h2', {}, `${NAME_LABEL[st]} · ${g.length}`)), h('ul', { class: 'job-list' }, g.map(nameRow)))),
  ];
}

// ------------------------------------------------------------------ backups

const VERDICT_ICON = { good: '✅', warn: '⚠️', bad: '⛔' };

/** Is everything backed up: the verdict big, then one row per kind of data with where its copies live. */
function backupsView() {
  if (!backups) return emptyState('🛡️', 'Reading the backup jobs…');
  const v = backups.verdict || {};
  return [
    h('section', { class: `panel bk-verdict tone-${v.tone || 'none'}` },
      h('span', { class: 'bk-verdict-i' }, VERDICT_ICON[v.tone] || '•'),
      h('div', {}, h('div', { class: 'bk-verdict-v' }, v.value || ''), h('div', { class: 'bk-verdict-n' }, v.next || ''))),
    h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', {}, 'What is backed up, and where')),
      backupList(backups.items)),
  ];
}

function backupsToCheck() {
  return backups ? (backups.items || []).filter((x) => x.tone === 'warn' || x.tone === 'bad').length : 0;
}

function route() {
  const hash = location.hash.replace(/^#\/?/, '');
  if (hash.startsWith('login/')) return { view: 'map', machine: null, login: decodeURIComponent(hash.slice(6)) };
  if (hash.startsWith('desk')) return { view: 'desk' };
  if (hash.startsWith('backups')) return { view: 'backups' };
  if (hash.startsWith('storage')) return { view: 'storage' };
  if (hash.startsWith('setup')) return { view: 'setup', machine: decodeURIComponent(hash.slice(6)) };
  if (hash.startsWith('flow/')) return { view: 'flows', flow: decodeURIComponent(hash.slice(5)) };
  if (hash.startsWith('flows')) return { view: 'flows' };
  return hash.startsWith('jobs') ? { view: 'jobs' } : hash.startsWith('names') ? { view: 'names' } : { view: 'map', machine: hash.startsWith('m/') ? decodeURIComponent(hash.slice(2)) : null };
}

/** The next move when a search hides everything: clear it. */
function clearSearch() {
  return h('button', { type: 'button', class: 'tap', onclick: () => {
    /** @type {HTMLInputElement} */ ($('search')).value = '';
    query = '';
    render();
  } }, 'Clear the search');
}

/** The tab's content for a route. */
function viewFor(r, list) {
  const views = { jobs: () => jobsView(list), names: namesView, desk: deskView, backups: backupsView, storage: () => storageView(storage),
    setup: () => setupView(data.setup || [], r.machine, query),
    flows: () => (r.flow ? flowView(data.flows, r.flow, now()) : flowsList(data.flows)) };
  return (views[r.view] || (() => overview(list)))();
}

/** Fills the view. A refresh (`keep`) must not throw a keyboard back to the top: the same control gets the focus again. */
function redraw(view, parts, keep) {
  const controls = () => /** @type {NodeListOf<HTMLElement>} */ (view.querySelectorAll('button, a, summary'));
  const held = keep ? [...controls()].indexOf(/** @type {HTMLElement} */ (document.activeElement)) : -1;
  view.replaceChildren(...parts);
  if (held >= 0) controls()[held]?.focus({ preventScroll: true });
}

/** A tab's count, with what it counts on hover and for a screen reader. @param {string} id @param {number} n @param {string} what */
function count(id, n, what) {
  const el = $(id);
  el.textContent = n ? String(n) : '';
  el.title = n ? `${n} ${what}` : '';
}

function render(scroll) {
  const r = route();
  for (const a of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('#tabs a'))) a.classList.toggle('on', a.dataset.view === r.view);
  const on = /** @type {HTMLElement | null} */ (document.querySelector('#tabs a.on'));  // a phone's tab row scrolls: keep the open tab in sight
  const row = on?.parentElement;
  if (on && row && (on.offsetLeft < row.scrollLeft || on.offsetLeft + on.offsetWidth > row.scrollLeft + row.clientWidth)) {
    row.scrollLeft = on.offsetLeft - (row.clientWidth - on.offsetWidth) / 2;
  }
  showLogins(r.view);
  document.body.classList.toggle('net-view', r.view === 'map');
  if (r.view !== 'map' && net?.sel) net.select(null);  // a phone's sheet hangs off the body: it must not stay over another tab
  if (!data) return;
  const list = data.machines || [];
  const bad = broken(...list).length;
  count('bad-count', bad, bad === 1 ? 'job is failing' : 'jobs are failing');
  const flagged = names?.flags ? names.flags.filter((f) => !f.decided).length : 0;
  count('names-count', flagged, flagged === 1 ? 'name to check' : 'names to check');
  const toCheck = backupsToCheck();
  count('backups-count', toCheck, toCheck === 1 ? 'backup to check' : 'backups to check');
  const parts = [viewFor(r, list)].flat().filter(Boolean);
  const view = $('view');
  if (r.view === 'map' && view.firstChild === parts[0]) {  // the live map stays put: only what follows it is redrawn
    while (parts[0].nextSibling) parts[0].nextSibling.remove();
    view.append(...parts.slice(1));
  } else redraw(view, parts, !scroll);
  if (scroll) jumpTo(r);
}

function jumpTo(r) {  // a link into the page: one machine's detail, or one box's Claude sign-in
  if (r.login) openLogin(r.login);
  if (r.view === 'map' && net && r.machine && net.sel !== r.machine && (data?.machines || []).some((m) => m.machine === r.machine)) {
    net.select(r.machine, nextSub);
    nextSub = null;
    if (net.el.getBoundingClientRect().top < 0) net.el.scrollIntoView();  // tapped from the uptime list under the map
  }
  if (r.view === 'map' && net && !r.machine && net.sel && net.sel !== '#devices') net.select(null);
}

let scrolled = false;
async function load() {
  try {
    const [d, n, l, b] = await Promise.all([api('/api/machines'), api('/api/names').catch(() => names), api('/api/logins').catch(() => logins),
      api('/api/backups').catch(() => backups), route().view === 'desk' ? loadDesk() : null,
      ['storage', 'map'].includes(route().view) ? loadStorage() : null]);
    d.fetchedAt = Date.now() / 1000;
    names = n;
    logins = l;
    backups = b;
    snap.set('logins', l);
    snap.set('backups', b);
    snap.set('names', n);
    data = d;
    snap.set('machines', d);
    showError(null);
  } catch (e) {
    showError(e);
  }
  if (!typingCode()) render(!scrolled);
  if (data) scrolled = true;  // the hub was down: the link still has to open its machine once it answers
}

if (data) data.fetchedAt = data.fetchedAt || Date.now() / 1000;
render();  // last data first, no blank page
keepFresh(load, REFRESH_MS);
void load();
window.addEventListener('hashchange', () => { render(true); if (route().view === 'desk') void loadDesk().then(() => render());
  if (route().view === 'storage') void loadStorage().then(() => render()); });
let resizeTimer, lastWidth = innerWidth;  // phones fire resize on scroll (the address bar): redraw only on a new width
window.addEventListener('resize', () => {
  if (innerWidth === lastWidth) return;
  lastWidth = innerWidth;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => render(), 150);
});
$('search').addEventListener('input', (e) => { query = /** @type {HTMLInputElement} */ (e.target).value.trim().toLowerCase(); render(); });

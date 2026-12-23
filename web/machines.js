// Machines: every tailnet box, how it reaches the hub, its health and its background jobs.
// Reads GET /api/machines (contract in hub/machines.py). Lighthouse's wall TV draws the same data.
// The map is Lighthouse's TailnetScene on paper: the hub in the middle, every box a spoke.
import { backupList } from './backups-rows.js';
import { storageView } from './storage-view.js';
import { $, api, DAY, date, dateTime, dayMonth, dayName, emptyState, h, showError, snap } from './shared.js';
import { flowsList, flowView } from './flows.js';
import { mountMoves } from './moves.js';
import { keyWords, PURPOSE, purpose, routeWords, seenWords, span, versionRows } from './machines-words.js';
import { dayState, Network } from './network.js';
import { repairSwitch } from './repair-switch.js';

mountMoves('machines');  // the page's next moves, one tap away (hub/moves.py)

const HUB = window.BEACON.hub.machine;
// a job whose description is only its machine's name ("devbox: …") says nothing more than the card does
const MACHINE_PREFIX = new RegExp(`^(${window.BEACON.machines.join('|')})\\b(:|$)`);
const REFRESH_MS = 30000;
const BAD_JOB = new Set(['failed', 'overdue', 'gone']);
const JOB_LABEL = { failed: 'Failed', overdue: 'Overdue', gone: 'Gone', running: 'Running', ok: 'OK', never: 'Never ran', unknown: 'Unknown', moved: 'Moved' };
// the hub pages whose app a machine runs, found from its own report (hub/routes.py)
const PAGE_LABEL = { power: 'Power', budget: 'Budget', lighthouse: 'Lighthouse', buildlog: 'Build log' };
const KEY_WARN_SEC = 30 * DAY;

let data = snap.get('machines');
let names = snap.get('names');
let storage = null;  // GET /api/storage: the hand-measured disk map (hub/storage.py), read when its tab opens

/** The Storage tab's map: read once a page load (it changes by hand, not every 30 s). */
async function loadStorage() {
  if (storage && !storage.error) return;
  storage = await api('/api/storage').catch((e) => ({ map: null, error: String(e.message || e) }));
}

let backups = snap.get('backups');  // GET /api/backups: the verdict and one row per kind of data (hub/backups.py)  // GET /api/names: every tailnet name, from scripts/tailnet_check.py
let query = '';

// ------------------------------------------------------------------ formatting

const GB = 1e9;
const gb = (b) => `${b >= 100 * GB ? Math.round(b / GB) : (b / GB).toFixed(1)} GB`;
const pct = (used, total) => (total > 0 ? Math.round((used / total) * 100) : 0);

const now = () => (data?.now ? data.now + (Date.now() / 1000 - data.fetchedAt) : Date.now() / 1000);
const since = (ts) => (ts ? `${span(now() - ts)} ago` : '');

// a disk as the hub words it (hub/machines.py plain_disks): one per pool, a plain label, the % its alarm reads
// (a snapshot saved before the hub sent them draws once without: the old mount and a % of its own)
const disks = (stats) => (stats.disks || []).map((d) => (d.label ? d : { ...d, label: `Disk ${d.mount}` }));

function badJobs(m) { return (m.jobs || []).filter((j) => j.own && BAD_JOB.has(j.status)); }  // only his jobs alarm


function matches(...parts) {
  if (!query) return true;
  return parts.some((p) => String(p || '').toLowerCase().includes(query));
}

// ------------------------------------------------------------------ the map (web/network.js)

let net = null;  // the Network map, built once and updated in place

function network(list) {
  if (!net) {
    net = new Network({ hub: HUB, home: window.BEACON.hub.agent_home || null, now, title, more, refresh: () => load(),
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

/** What the detail panel keeps below the board's tiles: everything the old machine card had. */
function more(m) {
  const st = m.stats;
  return [
    servesLine(m),
    loginFor(m.machine),
    st ? h('div', { class: 'meters' }, ...disks(st).map((d) => meter(d.label, d.size - d.free, d.size, `${gb(d.free)} free of ${gb(d.size)}`, d))) : null,
    st ? h('p', { class: 'facts' }, [st.cpu_pct != null ? `CPU ${st.cpu_pct}%` : null, st.load ? `load ${st.load[0]}` : null,
      st.cpus ? `${st.cpus} cores` : null, st.temp_c != null ? `${st.temp_c} °C` : null, st.uptime_s ? `up ${span(st.uptime_s)}` : null,
      m.seen_at ? `reported ${since(m.seen_at)}` : null].filter(Boolean).join(' · ')) : null,
    connection(m, (data.machines || []).some((x) => x.tailscale)),
    outages(m),
    versions(m),
    jobsBlock(m),
  ].filter(Boolean);
}

/** Outage kinds in plain words (uptime-watch on the box that probes it). */
const OUTAGE_KIND = { unreachable: 'not answering', reboot: 'rebooted', planned: 'planned', 'down now': 'still down' };

/** The outages of the last 30 days, read live from the box that probes it (hub/uptime.py). */
function outages(m) {
  const u = m.uptime;
  if (!u || u.error || !(u.outages || []).length) return null;
  return h('details', { class: 'up-list' }, h('summary', {}, h('span', {}, 'Outages'), ` · ${u.outages_30d}`,
    u.uptime_unplanned['30d'] !== u.uptime['30d'] ? ` · ${u.uptime_unplanned['30d']}% without planned shutdowns` : ''),
  h('ul', { class: 'outages' }, u.outages.map((o) => h('li', { class: o.kind === 'planned' ? 'planned' : '' },
    dateTime(o.start), ' · ', o.end ? span(o.minutes * 60) : h('span', {}, 'still down'), ' · ',
    h('span', {}, OUTAGE_KIND[o.kind] || o.kind), o.note ? ` · ${o.note}` : ''))));
}

/** "Hub pages from here: Power, Budget": what this box serves the hub now, from its own report, never typed in. */
function servesLine(m) {
  const pages = (m.pages || []).filter((p) => PAGE_LABEL[p]);
  if (!pages.length) return null;
  return h('p', { class: 'role serves' }, h('span', {}, 'Hub pages from here:'), ' ',
    pages.flatMap((p, i) => [i ? ', ' : '', h('a', { href: `/${p}` }, PAGE_LABEL[p])]));
}

// ------------------------------------------------------------------ cards


/** RAM from its numbers; a disk with the hub's own % and state (hub/machines.py plain_disks), so the bar and the
 * problem line under the name never disagree. */
function meter(label, used, total, extra, hub) {
  const p = hub?.pct ?? pct(used, total);
  const tone = hub?.state ?? (p >= 90 ? 'bad' : p >= 80 ? 'warn' : 'ok');
  return h('div', { class: 'meter' },
    h('div', { class: 'meter-top' }, h('span', { class: 'meter-label' }, label), h('span', { class: 'meter-val' }, `${p}%`)),
    h('div', { class: 'bar' }, h('i', { class: `fill t-${tone}`, style: `width:${p}%` })),
    h('div', { class: 'meter-sub' }, extra || `${gb(used)} of ${gb(total)}`));
}

/** How the box reaches the hub. Each phrase is its own text, with the dots between, so the Czech switch finds it.
 * "Not on the tailnet list" only where there is a list: a hub with no tailscale would say it on every card. */
function connection(m, tailnet) {
  const ts = m.tailscale;
  if (!ts) return tailnet ? h('p', { class: 'conn muted' }, 'Not on the tailnet list') : null;
  const key = keyWords(ts, now(), KEY_WARN_SEC);
  const bits = [ts.online ? h('strong', { class: 'on' }, 'Online') : h('strong', { class: 'off' }, 'Offline'),
    ts.online ? null : seenWords(ts, now()), routeWords(m, HUB), ts.ip ? h('code', {}, ts.ip) : null,
    key ? h('span', { class: 'warn-t' }, key) : null].filter(Boolean);
  return h('p', { class: 'conn' }, h('span', { class: 'k' }, 'Tailscale '), ...bits.flatMap((b, i) => (i ? [' · ', b] : [b])));
}

function versions(m) {
  const rows = versionRows(m.versions);
  if (!rows.length) return null;
  return h('dl', { class: 'versions' }, rows.flatMap(([k, x]) => [h('dt', {}, k), h('dd', {}, x)]));
}

// ---- jobs, in plain words: grouped by what they do, one row per job however many boxes or folders run it

const JOB_ORDER = { failed: 0, overdue: 1, gone: 2, running: 3, ok: 4, never: 5, unknown: 6, moved: 7 };
const COMMAND = /^["']|\\|\.exe\b|^(conhost|powershell|pwsh|\/usr|\/opt|\/bin)/i;  // a Windows task's "description" is often its command line
const SCHEDULE = /^(every (\d+) s|always on|calendar|on demand)$/;  // a launchd agent's "description" is its schedule
const PURPOSE_HINT = { always: 'always on', chore: 'tidy up after agents', watch: 'tell you when it breaks',
  ai: 'call a model', sync: 'keep boxes in step', other: 'numbers and small helpers' };

const isBad = (j) => BAD_JOB.has(j.status);
const jobKey = (name) => name.replace(/^com\.(yakub|lightdrop)\./, '').replace(/@.*/, '').replace(/^claude remote control\b.*/i, 'claude-remote-control')
  .toLowerCase().replace(/[\s_.]+/g, '-');
function folder(name) {  // claude-remote-control@beacon -> beacon; "Claude remote control snow" -> snow
  const i = name.indexOf('@');
  if (i >= 0 && i < name.length - 1) return name.slice(i + 1);
  const rc = name.match(/^claude remote control\s+(\S.*)$/i);
  return rc ? rc[1] : null;
}
const upper = (t) => t.charAt(0).toUpperCase() + t.slice(1);
function title(j) {
  const d = (j.desc || '').trim();
  if (!d || COMMAND.test(d) || SCHEDULE.test(d)) {
    return upper(j.name.replace(/^com\.(yakub|lightdrop|google|adobe)\./, '').replace(/@.*/, '').replace(/[-_.]+/g, ' ').trim());
  }
  const lead = d.match(/^([^:]{2,40}):\s+(\S.*)$/);  // "tasks-sweep: close open tasks…": the unit's own name says nothing
  if (lead && jobKey(lead[1]) === jobKey(j.name)) return upper(lead[2]);
  return d;
}
function cadence(j) {
  if (j.kind === 'daemon' || j.desc === 'always on') return 'always on';
  const every = (j.desc || '').match(SCHEDULE);
  if (every?.[2]) return often(+every[2]);
  if (j.next_run && j.last_run && j.next_run > j.last_run) return often(j.next_run - j.last_run);
  return '';
}
function often(sec) {  // timers drift a little: 3590 s reads "hourly", not "every 60 min"
  if (Math.abs(sec - DAY) < 1800) return 'daily';
  if (Math.abs(sec - 3600) < 120) return 'hourly';
  return `every ${sec >= 3300 && sec < 2 * DAY ? `${Math.round(sec / 3600)} h` : span(sec)}`;
}

/** One row per job key: the same job on four boxes, or the same server for seven folders. */
function merge(pairs) {
  const by = new Map();
  for (const p of pairs) {
    const k = jobKey(p.j.name);
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(p);
  }
  return [...by.values()].map((ps) => {
    // the clearest description wins: a real sentence over a command line or a schedule
    const best = ps.find(({ j }) => j.desc && !COMMAND.test(j.desc) && !SCHEDULE.test(j.desc) && !folder(j.name)) ||
      ps.find(({ j }) => j.desc && !COMMAND.test(j.desc) && !SCHEDULE.test(j.desc)) || ps[0];
    const worst = ps.reduce((a, b) => (JOB_ORDER[b.j.status] < JOB_ORDER[a.j.status] ? b : a));
    return { ps, j: best.j, status: worst.j.status, title: title(best.j),
      machines: [...new Set(ps.map((p) => p.m))], folders: [...new Set(ps.map((p) => folder(p.j.name)).filter(Boolean))],
      last: Math.max(...ps.map((p) => p.j.last_run || 0)) || null };
  }).sort((a, b) => JOB_ORDER[a.status] - JOB_ORDER[b.status] || a.title.localeCompare(b.title));
}

function jobRow(item, showMachines) {
  const { j, status } = item;
  const bad = BAD_JOB.has(status);
  const when = bad ? (status === 'failed' && item.ps[0].j.bad_since ? `failing for ${span(now() - item.ps[0].j.bad_since)}` : JOB_LABEL[status])
    : status === 'running' ? 'running now' : cadence(j) || (item.last ? `ran ${since(item.last)}` : JOB_LABEL[status]);
  const sub = [];
  if (item.folders.length > 1) sub.push(`${item.folders.length} folders: ${item.folders.join(', ')}`);
  else if (item.ps.length > item.machines.length) sub.push(`${item.ps.length} copies`);
  const names = [...new Set(item.ps.map((p) => p.j.name))];
  return h('li', { class: `job js-${status}`, title: `${names.join(', ')}${item.last ? ` · last ran ${since(item.last)}` : ''}` },
    h('div', { class: 'job-top' },
      h('span', { class: `jdot ${bad ? 'bad' : status}` }),
      h('span', { class: 'job-name' }, item.title),
      h('span', { class: `job-when${bad ? ' bad-t' : ''}` }, when)),
    showMachines || sub.length ? h('div', { class: 'job-sub' },
      showMachines ? item.machines.map((m) => h('a', { class: 'job-m', href: `#/m/${encodeURIComponent(m)}` }, m)) : null,
      sub.length ? h('span', {}, sub.join(' · ')) : null) : null,
    bad && item.ps.find((p) => p.j.why) ? h('div', { class: 'job-why' }, item.ps.find((p) => p.j.why).j.why) : null);
}

function fold(id, summary, items, showMachines, openByDefault) {
  const open = query || (openMore.has(id) ? true : openByDefault && !openMore.has(`-${id}`));
  return h('details', { class: 'jfold', open: open ? true : null,
    ontoggle: (e) => { openMore.delete(id); openMore.delete(`-${id}`); openMore.add((e.target.open ? '' : '-') + id); } },
    h('summary', {}, summary),
    h('ul', { class: 'job-list' }, items.map((it) => jobRow(it, showMachines))));
}

/** The jobs of some machines: what needs a look first, then his jobs by purpose, then the system's own, folded. */
function jobGroups(pairs, id, showMachines) {
  const shown = pairs.filter(({ j, m }) => matches(m, j.name, j.desc, j.why, title(j)));
  const own = shown.filter((p) => p.j.own), builtin = shown.filter((p) => !p.j.own);
  const broken = merge(own.filter((p) => isBad(p.j)));
  const fine = merge(own.filter((p) => !isBad(p.j)));
  const out = [];
  if (broken.length) out.push(h('div', { class: 'jneeds' }, h('h3', {}, `Needs a look · ${broken.length}`),
    h('ul', { class: 'job-list' }, broken.map((it) => jobRow(it, showMachines)))));
  for (const [key, label] of PURPOSE) {
    const items = fine.filter((it) => purpose(it.j) === key);
    if (!items.length) continue;
    const running = items.filter((it) => it.status === 'running').length;
    out.push(fold(`${id}:${key}`, [h('strong', {}, label), h('span', { class: 'jcount' }, String(items.length)),
      h('span', { class: 'jhint' }, running ? `${running} running now` : PURPOSE_HINT[key])], items, showMachines, false));
  }
  if (builtin.length) {
    const items = merge(builtin);
    const stopped = items.filter((it) => BAD_JOB.has(it.status)).length;
    out.push(fold(`${id}:builtin`, [h('strong', {}, 'Built into the system'), h('span', { class: 'jcount' }, String(items.length)),
      h('span', { class: 'jhint' }, stopped ? `${stopped} stopped · not yours, no alarm` : 'updates, disk checks')],
    items, showMachines, false));
  }
  return out;
}

function jobsBlock(m) {
  const pairs = (m.jobs || []).map((j) => ({ j, m: m.machine }));
  if (!pairs.length) return null;
  const own = merge(pairs.filter((p) => p.j.own));
  const broken = own.filter((it) => BAD_JOB.has(it.status)).length;
  const groups = jobGroups(pairs, m.machine, false);
  if (!groups.length) return null;
  return h('div', { class: 'jobs' },
    h('h3', {}, `${own.length} jobs of yours`, broken ? h('span', { class: 'bad-t' }, ` · ${broken} need${broken === 1 ? 's' : ''} a look`) : h('span', { class: 'good-t' }, ' · all fine')),
    groups);
}

// ------------------------------------------------------------------ Claude sign-ins (hub/logins.py)

let logins = snap.get('logins');  // GET /api/logins: each box's Claude sign-in and a sign-in going on
const codes = {};  // box -> the code he is typing, kept across redraws
/** @type {Set<string>} */
const codeSent = new Set();  // boxes whose code went in while the box still says 'waiting' (it reads the code within ~1 s)
const FLOW_ON = new Set(['starting', 'waiting', 'checking']);
const LOGIN_ST = { out: 'bad', soon: 'warn', ok: 'ok', unknown: 'offline' };
let autoLogin = null;  // the box a notice's link (#/login/<box>) already started

function daysLeft(ts) {
  const d = Math.floor((ts - now()) / DAY);
  if (d >= 3) return `${d} days left`;
  return `ends ${date(ts, { weekday: 'short', hour: '2-digit', minute: '2-digit' })}`;
}

function loginText(b) {
  const f = b.flow;
  if (f?.state === 'done') return `✅ Signed in · ${daysLeft(f.ends_at)}`;
  if (b.state === 'out') return 'signed out';
  return b.ends_at ? daysLeft(b.ends_at) : 'not checked yet';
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
  render();
  // the page asks again while the box works (getting the link, checking the code), not while he copies the code;
  // right after his code goes in the box still says 'waiting' for a moment, so that counts as working too
  if ((logins.boxes || []).some(loginWorking)) setTimeout(pollLogins, 1500);
}

function flowBlock(b) {
  const f = b.flow;
  if (!f) return null;
  if (f.state === 'starting') return h('p', { class: 'login-step' }, 'Getting the sign-in link…');
  if (f.state === 'checking' || (f.state === 'waiting' && codeSent.has(b.machine))) return h('p', { class: 'login-step' }, 'Signing in…');
  if (f.state === 'failed') return h('p', { class: 'login-step bad-t' }, `Didn't work: ${f.error || 'unknown'}`);
  if (f.state !== 'waiting') return null;
  if (!f.url) return h('p', { class: 'login-step' }, 'Open this page on your own login to see the link.');
  const input = /** @type {HTMLInputElement} */ (h('input', { class: 'login-code', type: 'text', autocomplete: 'off', spellcheck: 'false',
    placeholder: 'Paste the code', value: codes[b.machine] || '' }));
  input.addEventListener('input', () => { codes[b.machine] = input.value.trim(); });
  return h('ol', { class: 'login-steps' },
    h('li', {}, h('a', { href: f.url, target: '_blank', rel: 'noopener' }, 'Open the sign-in page ↗')),
    h('li', {}, 'Approve, then copy the code it shows'),
    h('li', {}, h('form', { class: 'login-form', onsubmit: (e) => { e.preventDefault(); void sendCode(b.machine); } },
      input, h('button', { type: 'submit', class: 'primary' }, 'Sign in'))));
}

function loginRow(b, own = true) {
  const busy = FLOW_ON.has(b.flow?.state);
  const st = b.flow?.state === 'done' ? 'ok' : LOGIN_ST[b.state] || 'offline';
  return h('li', { class: `login st-${st}`, id: own ? `login-${b.machine}` : null },
    h('div', { class: 'login-head' }, h('span', { class: 'dot' }), h('strong', { translate: 'no' }, b.machine),
      h('span', { class: 'muted' }, loginText(b)),
      busy ? null : h('button', { type: 'button', class: st === 'ok' ? 'login-go tap' : 'login-go tap primary', onclick: () => startLogin(b.machine) }, 'Sign in')),
    flowBlock(b));
}

function openLogin(box) {  // a notice's link (#/login/<box>): straight to that box's sign-in, started once
  document.getElementById(`login-${box}`)?.scrollIntoView({ block: 'center' });
  const b = (logins?.boxes || []).find((x) => x.machine === box);
  if (!b || autoLogin === box || FLOW_ON.has(b.flow?.state)) return;
  autoLogin = box;
  void startLogin(box);
}

function showLogins(view, login) {  // above the map, only while a sign-in needs his hands (each box's own is in its detail)
  const needs = (logins?.boxes || []).some((b) => ['out', 'soon'].includes(b.state) || FLOW_ON.has(b.flow?.state) || b.flow?.state === 'failed');
  $('logins-slot').replaceChildren(...(view === 'map' && (needs || login) ? [loginsPanel()].filter(Boolean) : []));
}

function loginFor(machine) {  // the box's own Claude sign-in, on its card and its map popup
  const b = (logins?.boxes || []).find((x) => x.machine === machine);
  return b ? h('ul', { class: 'login-one' }, loginRow(b, false)) : null;
}

function loginsPanel() {
  const boxes = logins?.boxes || [];
  if (!boxes.length) return null;
  return h('section', { class: 'panel logins', id: 'logins' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'Claude sign-ins')),
    h('ul', {}, boxes.map(loginRow)));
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
  if (!desk) return h('p', { class: 'muted empty' }, 'Loading…');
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
      h('span', { class: 'np-key' }, [['good', 'Up'], ['warn', 'Down < 1 h'], ['bad', 'Down 1 h+'], ['planned', 'Planned'], ['none', 'Not watched']]
        .map(([c, w]) => h('span', {}, h('i', { class: `st-${c}` }), w)))),
    rows.map((m) => {
      const u = m.uptime;
      const low = Number(u.uptime['30d']) < 99;
      return h('a', { class: 'up-row', href: `#/m/${encodeURIComponent(m.machine)}` },
        h('strong', { class: 'up-name', translate: 'no' }, m.machine),
        h('span', { class: 'up-bar', role: 'img', 'aria-label': `${m.machine}: ${u.uptime['30d']}% up` },
          u.days.map((d) => h('i', { class: `st-${dayState(d)}`, title: dayTitle(d) }))),
        h('span', { class: `up-pct${u.down_now ? ' bad-t' : low ? ' warn-t' : ''}` }, u.down_now ? 'Down now' : `${u.uptime['30d']}%`));
    }));
}

function dayTitle(d) {
  if (!d.known) return `${dayMonth(d.day)}: not watched yet`;
  const parts = [d.down ? `down ${span(d.down * 60)}` : 'up all day', d.planned ? `planned ${span(d.planned * 60)}` : ''];
  return `${dayMonth(d.day)}: ${parts.filter(Boolean).join(', ')}`;
}

// When each job may act and how much (merge hours, daily caps, quiet hours), read live from the job's own files
// (hub/limits.py): a quiet night or a held merge then reads as a rule working, not as something broken.
const LIMIT_ST = { open: 'ok', closed: 'asleep', info: 'quiet', broken: 'bad' };

function limitsPanel(list) {
  if (!list || !list.length) return null;
  return h('section', { class: 'panel limits', id: 'limits' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'When the jobs may act'),
      h('span', { class: 'sum' }, 'read live from each job\'s own files')),
    h('ul', { class: 'limit-list' }, list.map((l) => h('li', { class: `limit st-${LIMIT_ST[l.state] || 'quiet'}`, title: l.source || null },
      h('span', { class: 'limit-icon', 'aria-hidden': 'true' }, l.icon),
      h('div', { class: 'limit-body' },
        h('div', { class: 'limit-top' }, h('strong', {}, l.title),
          l.now ? h('span', { class: 'limit-now' }, h('span', { class: 'dot' }), l.now) : null),
        h('div', { class: 'limit-rule' }, l.rule))))), repairSwitch(list, () => void load()));
}

function jobsView(list) {
  const pairs = list.flatMap((m) => (m.jobs || []).map((j) => ({ j, m: m.machine })));
  if (!pairs.length) {  // the rules still show: an idle page is exactly when "is it even running?" comes up
    return [limitsPanel(data?.limits), h('section', { class: 'panel' }, emptyState('⏱️', 'No machine reported any jobs yet.',
      'A box lists its jobs a minute after its collector first reports. ', h('a', { href: '#/' }, 'See the boxes →')))];
  }
  const own = merge(pairs.filter((p) => p.j.own));
  const count = (f) => own.filter((it) => f(it)).length;
  const tiles = [['bad', count((it) => BAD_JOB.has(it.status)), 'need a look'], ['run', count((it) => it.status === 'running'), 'running now'],
    ['ok', count((it) => !BAD_JOB.has(it.status) && it.status !== 'running'), 'fine, waiting'],
    ['quiet', merge(pairs.filter((p) => !p.j.own)).length, 'built into the system']]
    .map(([st, nr, label]) => h('div', { class: `nm-tile st-${st}` }, h('span', { class: 'dot' }), h('strong', {}, String(nr)), h('span', {}, label)));
  const groups = jobGroups(pairs, 'all', true);
  return [limitsPanel(data?.limits), h('section', { class: 'panel jobs' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'Jobs that run by themselves'),
      h('span', { class: 'sum' }, h('strong', {}, String(own.length)), ` of yours on ${new Set(pairs.filter((p) => p.j.own).map((p) => p.m)).size} machines`)),
    h('div', { class: 'nm-tiles' }, tiles),
    groups.length ? groups : emptyState('🔎', 'No job matches.', clearSearch()))];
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
      st === 'dead' && !query  // long and already on the deck to decide: folded
        ? h('details', { class: 'more' }, h('summary', { class: 'nm-sum' }, `${NAME_LABEL[st]} · ${g.length} · tap to see`),
          h('ul', { class: 'job-list' }, g.map(nameRow)))
        : [h('div', { class: 'panel-head' }, h('h2', {}, `${NAME_LABEL[st]} · ${g.length}`)),
          h('ul', { class: 'job-list' }, g.map(nameRow))])),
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
    flows: () => (r.flow ? flowView(data.flows, r.flow, now()) : flowsList(data.flows)) };
  return (views[r.view] || (() => overview(list)))();
}

const openMore = new Set();  // folds he opened (id) or closed (-id) stay so across the 30 s refresh

function render(scroll) {
  const r = route();
  for (const a of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('#tabs a'))) a.classList.toggle('on', a.dataset.view === r.view);
  const on = /** @type {HTMLElement | null} */ (document.querySelector('#tabs a.on'));  // a phone's tab row scrolls: keep the open tab in sight
  const row = on?.parentElement;
  if (on && row && (on.offsetLeft < row.scrollLeft || on.offsetLeft + on.offsetWidth > row.scrollLeft + row.clientWidth)) {
    row.scrollLeft = on.offsetLeft - (row.clientWidth - on.offsetWidth) / 2;
  }
  showLogins(r.view, r.login);
  document.body.classList.toggle('net-view', r.view === 'map');
  if (r.view !== 'map' && net?.sel) net.select(null);  // a phone's sheet hangs off the body: it must not stay over another tab
  if (!data) return;
  const list = data.machines || [];
  const bad = list.reduce((sum, m) => sum + badJobs(m).length, 0);
  $('bad-count').textContent = bad ? String(bad) : '';
  const flagged = names?.flags ? names.flags.filter((f) => !f.decided).length : 0;
  $('names-count').textContent = flagged ? String(flagged) : '';
  const toCheck = backupsToCheck();
  $('backups-count').textContent = toCheck ? String(toCheck) : '';
  const parts = [viewFor(r, list)].flat().filter(Boolean);
  const view = $('view');
  if (r.view === 'map' && view.firstChild === parts[0]) {  // the live map stays put: only what follows it is redrawn
    while (parts[0].nextSibling) parts[0].nextSibling.remove();
    view.append(...parts.slice(1));
  } else view.replaceChildren(...parts);
  if (scroll) jumpTo(r);
}

function jumpTo(r) {  // a link into the page: one machine's detail, or one box's Claude sign-in
  if (r.login) openLogin(r.login);
  if (r.view === 'map' && net && r.machine && net.sel !== r.machine && (data?.machines || []).some((m) => m.machine === r.machine)) net.select(r.machine);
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
  const typing = document.activeElement?.classList.contains('login-code');
  if (!typing) render(!scrolled);
  scrolled = true;
}

if (data) data.fetchedAt = data.fetchedAt || Date.now() / 1000;
render();  // last data first, no blank page
void load();
setInterval(() => { if (!document.hidden) void load(); }, REFRESH_MS);
document.addEventListener('visibilitychange', () => { if (!document.hidden) void load(); });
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
document.addEventListener('keydown', (e) => {
  if (e.key === '/' && document.activeElement !== $('search')) { e.preventDefault(); $('search').focus(); }
});

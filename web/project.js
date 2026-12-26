// One project's own page (/project?k=<key>): what it earns, what went live, its AI use by model, his time and a diary,
// day by day. Without a key, every project to pick from. Reads GET /api/project (hub/project.py); his login or the token
// only. A part no source covers says so; it is never drawn as a 0.
import { $, api, dayLong, dayShort, emptyState, h, keepFresh, num, pragueToday, showError, snap, usd } from './shared.js';
import { pname, projectColor } from './names.js';
import { face, projectHref, STAGE } from './project-parts.js';

const KEY = new URLSearchParams(location.search).get('k') || '';
const SNAP_KEY = KEY || 'all';
const OPEN_DAYS = 3;  // diary days that stand open; older ones fold
const LINES = 5;      // a day's lines before "more"
const NO_DATA = '—';

/** @type {any} */
let data = snap.get(`project.${SNAP_KEY}`);
let shown = '';

// ------------------------------------------------------------------ words

const plural = (n, one, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;
/** 25 min, 3 h 5 min; whole hours from 100 h on. */
function hm(min) {
  if (min == null) return NO_DATA;
  const m = Math.round(min);
  if (m < 60) return `${m} min`;
  if (m >= 6000) return `${num(m / 60)} h`;
  return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} h`;
}
const money = (v) => (v == null ? NO_DATA : usd(v));
function amount(v, unit) {
  if (v == null) return NO_DATA;
  return unit === 'kc' ? `${num(v)} Kč` : num(v);
}
function dayWord(d) {
  if (d === pragueToday()) return 'Today';
  return d === pragueToday(-1) ? 'Yesterday' : dayLong(d);
}

// ------------------------------------------------------------------ pictures

/**
 * One bar per day; a day nobody reported is a dashed stub, a real zero a thin line.
 * @param {(number | null)[]} vals
 * @param {string} [cls]
 * @param {(v: number | null, i: number) => string} [tip]
 */
function bars(vals, cls = '', tip) {
  const max = Math.max(...vals.map((v) => v || 0), 0) || 1;
  const bar = (v, i) => {
    const state = v == null ? 'none' : 'zero';
    return h('i', { class: v ? null : state, style: v ? `height:${Math.max(6, (v / max) * 100)}%` : null, title: tip ? tip(v, i) : null });
  };
  return h('div', { class: `pj-bars ${cls}`, 'aria-hidden': 'true' }, vals.map((v, i) => bar(v, i)));
}

const FAMILY = { Opus: 'violet', Sonnet: 'cyan', Haiku: 'green', Fable: 'yellow' };  // a model family keeps its colour
const modelColor = (m) => (FAMILY[m.family] ? `var(--${FAMILY[m.family]})` : 'var(--other)');

// ------------------------------------------------------------------ the top: who, and four numbers

function head(x) {
  const tags = [x.state === 'working' ? h('span', { class: 'tag live' }, '● Working now') : null,
    STAGE[x.stage] ? h('span', { class: 'tag' }, STAGE[x.stage]) : null].filter(Boolean);
  return h('header', { class: 'pj-head' },
    face(x),
    h('div', { class: 'pj-id' },
      h('p', { class: 'pj-crumb' }, h('a', { href: '/team' }, 'Team'), ' › ', h('a', { href: '/project' }, 'Projects')),
      h('h1', null, x.name || pname(x.key)),
      x.what ? h('p', { class: 'pj-what' }, x.what) : null,
      tags.length ? h('div', { class: 'pj-tags' }, tags) : null),
    x.doing ? h('p', { class: 'pj-doing' }, x.doing) : null);
}

/** The repos inside the tools card, each with a page of its own. */
function repos(x) {
  if (!x.folders.length) return null;
  return h('nav', { class: 'pj-repos', 'aria-label': 'Inside' }, x.folders.map((f) =>
    h('a', { href: projectHref(f), style: `--c:${projectColor(f)}` }, h('i', { 'aria-hidden': 'true' }), pname(f))));
}

function tile(id, [icon, label], value, under, chart) {
  return h('a', { class: `pj-tile${value === NO_DATA ? ' none' : ''}`, href: `#${id}` },
    h('span', { class: 'pj-k' }, h('i', { 'aria-hidden': 'true' }, icon), label),
    h('b', null, value), h('small', null, under), chart);
}

function moneyUnder(m) {
  if (!m.wired) return 'no money source';
  if (m.kc == null) return 'not reported';
  return m.locked ? `+ ${amount(m.locked, 'kc')} in Robux you cannot cash out yet` : 'store earnings';
}

const doneTasks = (x) => `${plural(x.tasks_done, 'task')} finished`;

function numbers(x) {
  const kc = x.money.parts.filter((p) => p.card === 'money' && p.counted !== false && p.days.length);
  const live = Object.fromEntries(x.days.map((d) => [d.date, 0]));
  for (const i of x.shipped.items) live[i.day] += 1;
  return h('section', { class: 'pj-tiles', id: 'pj-numbers', 'aria-label': `Last ${x.days.length} days` },
    tile('pj-money', ['💰', 'Money in'], amount(x.money.kc, 'kc'), moneyUnder(x.money), kc.length === 1 ? bars(kc[0].days) : null),
    tile('pj-live', ['🚀', 'Went live'], x.shipped.count == null ? NO_DATA : num(x.shipped.count), doneTasks(x),
      x.shipped.count != null ? bars(Object.values(live)) : null),
    tile('pj-models', ['🤖', 'AI work value'], money(x.ai.cost), 'at list price, not spent', bars(x.days.map((d) => d.cost))),
    tile('pj-days', ['🙋', 'Your time'], hm(x.time.minutes), x.time.ok ? `agents ${hm(x.ai.active_min)}` : 'no transcripts here',
      x.time.ok ? bars(x.days.map((d) => d.mine), 'mine') : null));
}

// ------------------------------------------------------------------ his time over the agents', day by day

function dayRow(label, total, vals, cls, days) {
  const top = Math.max(...vals.map((v) => v || 0), 0);
  return h('div', { class: 'pj-row' },
    h('div', { class: 'pj-row-k' }, h('b', null, label), h('span', null, total), top ? h('small', null, `most in a day: ${hm(top)}`) : null),
    bars(vals, `tall ${cls}`, (v, i) => `${dayLong(days[i].date)}: ${v == null ? 'not reported' : hm(v)}`));
}

function dayChart(x) {
  const days = x.days, last = days.length - 1;
  const gap = x.ai.through && days[last].active_min == null;
  return h('section', { class: 'pj-card', id: 'pj-days' },
    h('h2', null, '⏱️ Your time and theirs'),
    x.time.ok ? dayRow('You', hm(x.time.minutes), days.map((d) => d.mine), 'mine', days)
      : h('p', { class: 'pj-none' }, 'Your time is missing: the hub cannot read the session transcripts.'),
    dayRow('Agents', hm(x.ai.active_min), days.map((d) => d.active_min), '', days),
    h('div', { class: 'pj-axis', 'aria-hidden': 'true' }, [0, Math.round(last / 2), last].map((i) => h('span', null, dayShort(days[i].date)))),
    h('p', { class: 'pj-src' }, `Your time: from your messages in the sessions, a little low. Agents: from the usage collectors${gap ? `, last report ${dayShort(x.ai.through)}` : ''}.`));
}

// ------------------------------------------------------------------ the diary

const MARK = { live: '🚀', done: '✅', needs: '❓', stuck: '⚠️', none: '💬' };

function lineHref(r) {
  if (r.task) return `/tasks#/task/${r.task}`;
  return r.kind === 'session' ? `/usage#/session/${encodeURIComponent(`Claude Code:${r.id}`)}` : null;
}

function line(r) {
  const href = lineHref(r);
  const text = r.kind === 'shipped' ? `Went live: ${r.text}` : r.text;
  return h('li', { class: r.state }, h('i', { 'aria-hidden': 'true' }, MARK[r.state] || MARK.none),
    href ? h('a', { href }, text) : h('span', null, text));
}

function dayFacts(day) {
  if (!day) return [];
  return [day.mine ? `🙋 you ${hm(day.mine)}` : null, day.active_min ? `🤖 agents ${hm(day.active_min)}` : null,
    day.cost ? `${usd(day.cost)} AI value` : null].filter(Boolean);
}

function diaryDay(d, day) {
  const rest = d.lines.slice(LINES);
  return h('article', { class: 'pj-day' },
    h('div', { class: 'pj-day-h' }, h('h3', null, dayWord(d.date)), dayFacts(day).map((f) => h('span', null, f))),
    h('ul', null, d.lines.slice(0, LINES).map(line)),
    rest.length ? h('details', { 'data-k': d.date }, h('summary', null, `${num(rest.length)} more`), h('ul', null, rest.map(line))) : null);
}

function diary(x) {
  const by = Object.fromEntries(x.days.map((d) => [d.date, d]));
  const all = x.diary.days.map((d) => diaryDay(d, by[d.date]));
  const older = all.slice(OPEN_DAYS);
  return h('section', { class: 'pj-card', id: 'pj-diary' },
    h('h2', null, '📖 Diary'),
    x.diary.ok ? null : h('p', { class: 'pj-none' }, 'Session endings are missing: the hub cannot read the transcripts. Closed tasks and releases still show.'),
    all.length ? all.slice(0, OPEN_DAYS) : emptyState('🌙', `Nothing ended here in the last ${x.diary.span} days.`),
    older.length ? h('details', { class: 'pj-older', 'data-k': 'older' }, h('summary', null, `Show ${plural(older.length, 'earlier day')}`), older) : null,
    h('p', { class: 'pj-src' }, `Last ${x.diary.span} days: how each session you typed in ended, tasks closed, what went live.`));
}

// ------------------------------------------------------------------ money and people

function part(p) {
  return h('li', null,
    h('span', { class: 'pj-k' }, p.label), h('b', { class: p.ok ? null : 'none' }, amount(p.value, p.unit)),
    p.days.length ? bars(p.days) : null,
    h('small', null, p.link ? h('a', { href: p.link, target: '_blank', rel: 'noopener' }, `${p.source} ↗`) : p.source, ` ${p.age}`));
}

function moneyCard(x) {
  const m = x.money;
  return h('section', { class: 'pj-card', id: 'pj-money' },
    h('h2', null, m.wired ? '💰 Money and people' : '💰 Money'),
    m.wired ? h('ul', { class: 'pj-parts' }, [...m.parts].reverse().map(part))
      : h('p', { class: 'pj-none' }, 'No store reports earnings for this project.'),
    h('p', { class: 'pj-src' }, 'Bank income and invoices come in as one total, so no project shows them.'));
}

// ------------------------------------------------------------------ what went live

const LIVE_ICON = { web: '🌐', roblox: '🎮', appstore: '📱' };

/** The same thing released on several days is one row with its days. */
function releases(items) {
  /** @type {Map<string, {kind: string, what: string, days: string[]}>} */
  const by = new Map();
  for (const i of items) {
    const row = by.get(i.what) || { kind: i.kind, what: i.what, days: [] };
    row.days.push(i.day);
    by.set(i.what, row);
  }
  return [...by.values()];
}

/** "1 Dec ×2 · 24 Nov": each day once, at most four. */
function releaseDays(days) {
  const each = [...new Set(days)];
  const said = each.slice(0, 4).map((d) => {
    const n = days.filter((o) => o === d).length;
    return dayShort(d) + (n > 1 ? ` ×${n}` : '');
  });
  return said.join(' · ') + (each.length > 4 ? ` · ${num(each.length - 4)} more` : '');
}

function liveCard(x) {
  const got = x.shipped;
  const rows = releases(got.items);
  const none = got.known ? `Nothing ${got.down.length ? 'seen' : 'went live'} in these ${x.days.length} days.`
    : 'No release source names this project. Beacon sees App Store versions, Roblox updates and site deploys.';
  return h('section', { class: 'pj-card', id: 'pj-live' },
    h('h2', null, '🚀 Went live'),
    rows.length ? h('ul', { class: 'pj-ships' }, rows.map((r) => h('li', null,
      h('i', { 'aria-hidden': 'true' }, LIVE_ICON[r.kind] || '🚀'), h('b', null, r.what), h('span', null, releaseDays(r.days)))))
      : h('p', { class: 'pj-none' }, none),
    got.daily.length ? h('p', { class: 'pj-src' }, `Deployed by a timer nearly every day, so not counted: ${got.daily.join(', ')}.`) : null,
    got.down.length ? h('p', { class: 'pj-warn' }, `Not read right now: ${got.down.join(', ')}. Something may be missing.`) : null,
    h('p', { class: 'pj-src' }, `${doneTasks(x)} in the same ${x.days.length} days.`));
}

// ------------------------------------------------------------------ AI use by model

function modelsCard(x) {
  const ai = x.ai, all = ai.models.reduce((a, m) => a + (m.cost || 0), 0);
  const share = (m) => (all && m.cost ? (m.cost / all) * 100 : 0);
  return h('section', { class: 'pj-card', id: 'pj-models' },
    h('h2', null, '🤖 AI use by model'),
    ai.models.length ? [
      h('p', { class: 'pj-sum' }, h('b', null, money(ai.cost)), ` ${plural(ai.sessions, 'session')} · ${plural(ai.prompts, 'message')}`),
      h('div', { class: 'pj-stack', 'aria-hidden': 'true' }, ai.models.filter((m) => share(m) >= 1).map((m) =>
        h('i', { style: `flex:${share(m)} 1 0;background:${modelColor(m)}` }))),
      h('ul', { class: 'pj-models' }, ai.models.map((m) => h('li', null,
        h('i', { style: `background:${modelColor(m)}`, 'aria-hidden': 'true' }), h('b', null, m.name),
        h('span', null, plural(m.calls, 'call')), h('em', null, m.cost == null ? 'no list price' : usd(m.cost))))),
    ] : h('p', { class: 'pj-none' }, ai.through ? `No agent worked here in these ${x.days.length} days.` : 'No collector has reported yet.'),
    h('p', { class: 'pj-src' }, 'Value at API list price, not money spent. ', h('a', { href: '/usage' }, 'Usage'), ' has every project.'));
}

// ------------------------------------------------------------------ every project

const colorOf = (p) => projectColor(p.key === 'hq' ? 'beacon' : p.key);

function pick(p, max) {
  const time = p.mine ? hm(p.mine) : 'no time';
  return h('a', { class: 'pj-pick', href: projectHref(p.key), style: `--c:${colorOf(p)}` },
    face(p), h('div', null, h('b', null, p.name), h('span', null, p.what || '')),
    h('em', null, p.mine == null ? NO_DATA : time),
    h('i', { class: 'pj-meter', 'aria-hidden': 'true' }, h('i', { style: `width:${((p.mine || 0) / max) * 100}%` })));
}

function index(x) {
  const max = Math.max(...x.projects.map((p) => p.mine || 0), 1);
  return [h('header', { class: 'pj-top' }, h('h1', null, 'Projects'), h('p', null, `Your time in the last ${x.days} days. Tap one to open it.`)),
    h('section', { class: 'pj-list', id: 'pj-list' }, x.projects.map((p) => pick(p, max)))];
}

// ------------------------------------------------------------------ page

function page(x) {
  document.title = `Beacon · ${x.name || pname(x.key)}`;
  return [h('div', { class: 'pj', style: `--c:${colorOf(x)}` },
    head(x), repos(x),
    h('p', { class: 'pj-span' }, `Last ${x.days.length} days, ${dayShort(x.from)} to ${dayShort(x.to)}`),
    numbers(x),
    h('div', { class: 'pj-cols' },
      h('div', null, dayChart(x), diary(x)),
      h('div', null, moneyCard(x), liveCard(x), modelsCard(x))))];
}

function render() {
  if (!data) return;
  const folds = () => /** @type {NodeListOf<HTMLDetailsElement>} */ (document.querySelectorAll('.pj details'));
  const open = new Set([...folds()].filter((d) => d.open).map((d) => d.dataset.k));
  $('view').replaceChildren(...(KEY ? page(data) : index(data)));
  for (const d of folds()) d.open = open.has(d.dataset.k);  // fresh numbers never close what he opened
}

async function load() {
  try {
    const x = await api(`/api/project${KEY ? `?k=${encodeURIComponent(KEY)}` : ''}`);
    showError(null);
    snap.set(`project.${SNAP_KEY}`, x);
    const sig = JSON.stringify({ ...x, at: 0 });
    if (sig === shown) return;  // nothing new: no repaint
    shown = sig;
    data = x;
    render();
  } catch (e) {
    showError(e);
    if (!data) $('view').replaceChildren(emptyState('🧭', 'This project did not open.', h('a', { href: '/project' }, 'See every project')));
  }
}

render();
addEventListener('hub:colors', render);
keepFresh(load, 60000);
void load();

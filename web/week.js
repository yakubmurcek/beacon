// Week: what got done, what is still open and what waits on him, on every machine and project, for this week or the
// week before. Built from the sessions themselves (their last reply's ✅ / ⚠️ / ❓ line), Beacon's tasks, the usage
// numbers and the machine checks. Reads GET /api/week?back=0|1 (hub/week.py); his login or the token only.
import { $, api, dayName, dayShort, emptyState, h, keepFresh, num, pragueToday, showError, snap, usd } from './shared.js';
import { pname, projectColor } from './names.js';
import { projectLink } from './project-parts.js';

const SHOWN = 2;        // done and open lines a project card shows; the rest fold under More
const CARDS = 9;        // project cards before "Show all"
const STATE_ICON = { done: '✅', stuck: '⚠️', needs: '❓', none: '💬' };

let back = 0;
let allProjects = false;
/** @type {any} */
let data = snap.get('week0');
let shown = '';

// ------------------------------------------------------------------ helpers

const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;
const icon = (m) => window.BEACON.machine_icons?.[m] || '🖥️';
const proj = (p) => pname(p) || 'No project';
const hue = (p) => `--pc:${projectColor(p)}`;
const taskLink = (id) => (id ? `/tasks#/task/${id}` : null);
// a row's text as a link to its task when it has one, else plain
const LINE = 70;        // a project line's characters before "…"; the whole sentence is one tap away
const NEED_LINE = 90;   // the same for a row of "Then these"
// Cut to n characters at a word end, with an ellipsis. By hand, not /\s+\S*$/: that regex backtracks on long runs of spaces.
const clip = (t, n) => {
  if (t.length <= n) return t;
  const s = t.slice(0, n - 1);
  let end = s.length;
  while (end > 0 && s[end - 1].trim() !== '') end--;  // back over the last, cut word
  return (end === 0 ? s : s.slice(0, end).trimEnd()) + '…';  // one long word stays cut mid-word
};
// a row's text as a link to its task when it has one, else plain; cut to `n` characters, the full text on tap
const rowText = (r, n = 0) => {
  const id = r.kind === 'task' ? r.id : r.task;
  const short = n ? clip(r.text, n) : r.text;
  const el = id ? h('a', { href: taskLink(id), title: r.text }, short) : h('span', { title: r.text }, short);
  if (short !== r.text) {
    el.classList.add('wk-cut');
    if (!id) el.addEventListener('click', () => { el.textContent = el.textContent === short ? r.text : short; });
  }
  return el;
};
// one line per project row, cut with "…" where the card is narrower than LINE; a tap opens the whole row
const oneLine = (r) => {
  const el = rowText(r, LINE);
  el.classList.add('wk-one');
  if (el.tagName !== 'A') el.addEventListener('click', () => el.parentElement?.classList.toggle('wk-full'));
  return el;
};

// against the week before: which way, and what it was then
function pill(cur, prev, what = '') {
  if (prev == null || (!cur && !prev)) return null;
  if (cur === prev) return h('span', { class: 'wk-pill' }, `= ${num(prev)}${what}, as the week before`);
  return h('span', { class: 'wk-pill ' + (cur > prev ? 'up' : 'down') }, `${cur > prev ? '▲' : '▼'} from ${num(prev)}${what}`);
}

// ------------------------------------------------------------------ hero

const tasksWord = (/** @type {number} */ n) => (n === 1 ? ' task' : ' tasks');

function headline(x) {
  const left = x.on_him || 0;  // the header's number (hub/questions.py on_him); what stopped is counted in its own list
  return h('h1', { class: 'wk-h1' },
    h('span', null, `${num(x.hero.tasks_done)}${tasksWord(x.hero.tasks_done)} finished ${back ? 'the week before' : 'this week'}.`),
    ' ',
    h('span', { class: left ? 'wk-h1-warn' : null }, left ? `${num(left)} ${left === 1 ? 'question waits' : 'questions wait'} on you.` : 'No question waits on you.'));
}

function periodSwitch() {
  const b = (n, label) => h('button', { type: 'button', class: back === n ? 'on' : null, 'aria-pressed': String(back === n),
    onclick: () => { if (back !== n) { back = n; data = snap.get('week' + n); shown = ''; render(); void load(); } } }, label);
  return h('div', { class: 'wk-period', role: 'group', 'aria-label': 'Which week' }, b(0, 'This week'), b(1, 'The week before'));
}

function kpi(value, label, ...extra) {
  return h('div', { class: 'wk-kpi' }, h('b', null, value), h('span', null, label), extra);
}

// the sessions he typed in, one chip per machine with its count, widest first
function machineChips(byMachine) {
  return h('div', { class: 'wk-split' }, byMachine.map(([m, n], i) =>
    h('span', { class: 'wk-seg', style: `--c:var(--s${(i % 8) + 1})` }, `${icon(m)} ${m} ${num(n)}`)));
}

function kpis(x) {
  const hero = x.hero;
  const money = hero.money, users = hero.users;
  const worked = hero.days.reduce((a, d) => a + d.hours, 0);
  return h('div', { class: 'wk-kpis' },
    kpi(`${num(worked, 0)} h`, 'agents worked', h('small', null, `${num(hero.tasks_done / Math.max(1, hero.days.length), 1)} tasks finished a day`)),
    kpi(x.corpus.ok ? num(hero.sessions) : '—', 'sessions you typed in',
      x.corpus.ok ? null : h('small', null, 'not read on this box'),
      hero.by_machine.length ? machineChips(hero.by_machine) : null,
      hero.agent_runs ? h('small', null, `+ ${num(hero.agent_runs)} agent runs on their own`) : null),
    kpi(users ? num(users.total) : '—', 'new users', users ? pill(users.total, users.prev) : null,
      users ? h('small', null, `counted through ${dayShort(users.through)}`) : h('small', null, 'not reported yet')),
    kpi(money ? `${num(money.total)} Kč` : '—', 'money earned', money ? pill(Math.round(money.total), money.prev == null ? null : Math.round(money.prev), ' Kč') : null,
      money ? h('small', null, `counted through ${dayShort(money.through)}`) : h('small', null, 'not reported yet')));
}

// agent hours per day: one bar each, the hours on top, the day and its work value under it
function weekStrip(days) {
  const max = Math.max(...days.map((d) => d.hours), 1);
  const today = pragueToday();
  return h('figure', { class: 'wk-strip' },
    h('div', { class: 'wk-bars' }, days.map((d) => h('div', { class: 'wk-day' + (d.date === today ? ' today' : '') },
      h('small', null, `${num(d.hours, 1)} h`),
      h('i', { style: `height:${Math.max(3, (d.hours / max) * 100)}%` })))),
    h('div', { class: 'wk-days' }, days.map((d) => h('div', null, h('b', null, dayName(d.date)), h('span', null, usd(d.value))))),
    h('figcaption', null, 'Hours agents worked each day. Under each day: its work value at API list price, not money spent.'));
}

// how the sessions he typed in ended, from their last reply's first line
function endings(states) {
  const parts = [['done', 'done'], ['stuck', 'not yet'], ['needs', 'need you'], ['none', 'no outcome line']]
    .filter(([k]) => states[k]);
  const total = parts.reduce((a, [k]) => a + states[k], 0);
  if (!total) return null;
  // a narrow segment keeps its mark and count; the words need a quarter of the bar
  return h('div', { class: 'wk-ends' },
    h('span', { class: 'wk-ends-k' }, 'How the sessions ended'),
    h('div', { class: 'wk-ends-bar' }, parts.map(([k, w]) => h('span', { class: `wk-end ${k}${states[k] / total < 0.25 ? ' few' : ''}`, style: `flex:${states[k]} 1 0`, title: w },
      states[k] / total >= 0.25 ? `${STATE_ICON[k]} ${num(states[k])} ${w}` : `${STATE_ICON[k]} ${num(states[k])}`))));
}

function hero(x) {
  return h('section', { class: 'wk-hero' },
    h('div', { class: 'wk-hero-l' },
      periodSwitch(),
      headline(x),
      h('p', { class: 'wk-sub' }, `${dayShort(x.period.from)} – ${dayShort(x.period.to)}, every machine and project`, pill(x.hero.tasks_done, x.hero.tasks_done_prev, tasksWord(x.hero.tasks_done_prev))),
      kpis(x)),
    h('div', { class: 'wk-hero-r' }, weekStrip(x.hero.days), endings(x.hero.states)));
}

// ------------------------------------------------------------------ then these

function dueChip(r) {
  if (r.now) return h('span', { class: 'wk-when late' }, r.late ? 'overdue' : 'today');
  return h('span', { class: 'wk-when' }, r.due === pragueToday(1) ? 'tomorrow' : `${dayName(r.due)} ${dayShort(r.due)}`);
}

function needRow(r, chip) {
  return h('li', null,
    h('span', { class: 'wk-ic', 'aria-hidden': 'true' }, r.kind === 'task' ? (r.due ? '📅' : '✋') : '❓'),
    h('div', { class: 'wk-need-t' }, h('b', null, rowText(r, NEED_LINE)),
      h('em', null, h('span', null, proj(r.project)), r.machine ? h('span', { class: 'wk-mtag' }, r.machine) : null)),
    chip);
}

function needList(title, rows, more, chip) {
  if (!rows.length && !more) return null;
  return h('div', { class: 'wk-need-col' },
    h('h3', null, title),
    h('ul', { class: 'wk-list' }, rows.map((r) => needRow(r, chip(r)))),
    more ? h('p', { class: 'wk-more-line' }, `+ ${num(more)} more`) : null);
}

// the rest of what needs him: the one in "Do now" above is not said twice, a side with nothing is not drawn
function needs(x) {
  const one = x.now && JSON.stringify([x.now.kind, x.now.id, x.now.text]);
  const rest = (rows) => rows.filter((r) => JSON.stringify([r.kind, r.id, r.text]) !== one);
  const waiting = rest(x.needs.waiting);
  const lists = [needList('📅 Dates', rest(x.needs.dates), x.needs.dates_more, dueChip),
    needList(`🙋 Stopped for you · ${num(waiting.length + x.needs.waiting_more)}`, waiting, x.needs.waiting_more, () => null)].filter(Boolean);
  return lists.length ? h('section', { class: 'wk-need' }, h('h2', null, '⏰ Then these'), h('div', { class: 'wk-cols' }, lists)) : null;
}

// ------------------------------------------------------------------ machines

function machines(x) {
  if (!x.machines.length) return null;
  const word = { ok: 'All fine', warn: 'Needs a look', bad: 'Broken', offline: 'Offline', asleep: 'Asleep' };
  // a tile only for a machine with something to say; the fine ones share one line
  const fine = x.machines.filter((m) => m.state === 'ok' && !m.problems.length), rest = x.machines.filter((m) => !fine.includes(m));
  return h('section', { class: 'wk-sec' },
    h('h2', null, '🖥️ Machines now'),
    fine.length ? h('a', { class: 'wk-fine', href: '/machines' }, h('span', { class: 'wk-dot', 'aria-hidden': 'true' }),
      h('b', null, rest.length ? `${num(fine.length)} fine` : `All ${num(fine.length)} fine`), h('span', null, fine.map((m) => m.machine).join(' · '))) : null,
    h('div', { class: 'wk-mach' }, rest.map((m) => h('a', { class: 'wk-m ' + m.state, href: '/machines' },
      h('span', { class: 'wk-dot', 'aria-hidden': 'true' }),
      h('div', null,
        h('b', null, `${m.icon || icon(m.machine)} ${m.machine}`),
        h('span', { class: 'wk-m-state' }, word[m.state] || m.state),
        m.problems.map((p) => h('span', { class: 'wk-m-p' }, p)))))));
}

// ------------------------------------------------------------------ projects

// finished vs open tasks as a ring, the finished count written in it; dashed when Beacon has no tasks there
function ring(p) {
  const r = 22, L = 2 * Math.PI * r;
  const svg = (...kids) => h('svg', { svg: true, class: 'wk-ring', width: 58, height: 58, viewBox: '0 0 58 58', 'aria-hidden': 'true' }, ...kids);
  const circle = (attrs) => h('circle', { svg: true, cx: 29, cy: 29, r, fill: 'none', 'stroke-width': 8, ...attrs });
  if (!p.tracked) return svg(circle({ class: 'wk-ring-c', 'stroke-dasharray': '4 6' }));
  const f = p.done_n + p.open_n ? (p.done_n / (p.done_n + p.open_n)) * L : 0;
  return svg(circle({ class: 'wk-ring-bg' }),
    circle({ class: 'wk-ring-c', 'stroke-dasharray': `${f} ${L}`, transform: 'rotate(-90 29 29)', 'stroke-linecap': 'round' }),
    h('text', { svg: true, x: 29, y: 34, 'text-anchor': 'middle' }, String(p.done_n)));
}

function line(r, open) {
  return h('li', { class: open ? 'open' : null }, oneLine(r),
    r.kind === 'session' && r.state === 'needs' ? h('span', { class: 'wk-tag needs' }, 'needs you') : null,
    r.kind === 'session' && r.state === 'stuck' ? h('span', { class: 'wk-tag' }, 'not yet') : null,
    r.kind === 'session' && r.state === 'none' ? h('span', { class: 'wk-tag quiet' }, 'no outcome line') : null,
    r.stale ? h('span', { class: 'wk-tag' }, 'its session says done') : null);
}

function lines(rows, open, label) {
  return rows.length ? h('div', { class: 'wk-lines' }, h('span', { class: 'wk-k' }, label),
    h('ul', { class: 'wk-wins' + (open ? ' open' : '') }, rows.map((r) => line(r, open)))) : null;
}

function projectCard(p) {
  const counts = p.tracked ? `${num(p.done_n)} finished · ${num(p.open_n)} open` : 'no tasks in Beacon';
  const where = p.sessions || p.machines.length ? h('p', { class: 'wk-where' }, p.sessions ? h('span', null, plural(p.sessions, 'session', 'sessions')) : null,
    p.machines.map((m) => h('span', { class: 'wk-mtag' }, m))) : null;
  const rest = [...p.done.slice(SHOWN), ...p.open.slice(SHOWN)];
  return h('article', { class: 'wk-p', style: hue(p.key) },
    h('div', { class: 'wk-ph' }, ring(p), h('div', null, h('h3', null, projectLink(p.key, proj(p.key))), h('p', null, counts), where)),
    lines(p.done.slice(0, SHOWN), false, 'Done'),
    lines(p.open.slice(0, SHOWN), true, 'Still open'),
    rest.length ? h('details', null, h('summary', null, `More (${num(p.more)})`),
      lines(p.done.slice(SHOWN), false, 'Done'), lines(p.open.slice(SHOWN), true, 'Still open')) : null);
}

function expandAll() {
  const btn = h('button', { type: 'button', class: 'wk-btn' }, 'Expand all');
  btn.addEventListener('click', () => {
    const ds = [...document.querySelectorAll('.wk-p details')];
    const open = !ds.every((d) => /** @type {HTMLDetailsElement} */ (d).open);
    for (const d of ds) /** @type {HTMLDetailsElement} */ (d).open = open;
    btn.textContent = open ? 'Collapse all' : 'Expand all';
  });
  return btn;
}

function projects(x) {
  if (!x.projects.length) return h('section', { class: 'wk-sec' }, h('h2', null, '🗺️ Projects'),
    emptyState('🌙', 'No project was worked on in this week.'));
  const cards = allProjects ? x.projects : x.projects.slice(0, CARDS);
  const hidden = x.projects.length - cards.length;
  return h('section', { class: 'wk-sec' },
    h('div', { class: 'wk-tools' }, h('h2', null, '🗺️ Projects'), expandAll()),
    h('div', { class: 'wk-grid' }, cards.map(projectCard)),
    hidden ? h('button', { type: 'button', class: 'wk-btn wk-all', onclick: () => { allProjects = true; render(); } },
      `Show all ${num(x.projects.length)} projects`) : null);
}

// ------------------------------------------------------------------ do now, what Beacon misses

function doNow(x) {
  const r = x.now;
  if (!r) return h('section', { class: 'wk-now' }, h('span', { class: 'wk-now-ic', 'aria-hidden': 'true' }, '🎉'),
    h('div', null, h('b', null, 'No task or session waits on you right now.'), h('span', null, 'The agents carry on with the open work.')));
  const why = r.kind !== 'task' ? 'A session stopped and waits for you.'
    : r.due ? (r.now ? 'Its date has come.' : 'Its date is coming up.') : 'This task waits on you.';
  const step = r.next ? { ...r, text: r.next } : r;  // a session's own suggested next step, its last line
  return h('section', { class: 'wk-now' }, h('span', { class: 'wk-now-ic', 'aria-hidden': 'true' }, '👉'),
    h('div', null, h('b', null, 'Do now'), h('p', { class: 'wk-now-t' }, rowText(step)),
      r.next ? h('p', { class: 'wk-now-ctx' }, r.text) : null,
      h('p', { class: 'wk-now-why' }, h('span', { class: 'wk-now-proj' }, proj(r.project)),
        r.machine ? h('span', { class: 'wk-mtag' }, r.machine) : null, h('span', null, why), r.due ? dueChip(r) : null)));
}

function gaps(x) {
  const parts = x.gaps.untracked.map(([m, n]) => `${num(n)} ${m} ${n === 1 ? 'session has' : 'sessions have'} no task`);
  if (x.gaps.stale_doing) parts.push(`${num(x.gaps.stale_doing)} ${x.gaps.stale_doing === 1 ? 'task still says' : 'tasks still say'} doing after its session finished`);
  return h('footer', { class: 'wk-foot' },
    parts.length ? h('p', { class: 'wk-gap' }, h('span', null, '🔎 What Beacon\'s tasks miss:'), parts.map((p) => h('span', { class: 'wk-gap-p' }, p))) : null,
    h('p', { class: 'wk-src' }, 'From the last reply of every session you typed in (two or more messages, not a script), Beacon\'s tasks, the usage numbers and the machine checks. No AI writes this page.'));
}

// ------------------------------------------------------------------ page

function page(x) {
  const noCorpus = !x.corpus.ok ? h('p', { class: 'wk-warn' }, '🗂️ ', h('b', null, 'No session transcripts on this box.'),
    ' Sessions and how they ended show once the hub can read them (settings: week.corpus_db).') : null;
  return [hero(x), doNow(x), needs(x), machines(x), projects(x), noCorpus, gaps(x)];
}

function render() {
  if (data) $('view').replaceChildren(...page(data).filter(Boolean));
}

async function load() {
  const want = back;
  try {
    const x = await api(`/api/week?back=${want}`);
    if (want !== back) return;
    showError(null);
    snap.set('week' + want, x);
    const sig = JSON.stringify(x);
    if (sig === shown) return;  // nothing new: no repaint, open folds stay
    shown = sig;
    data = x;
    render();
  } catch (e) {
    showError(e);
  }
}

render();
keepFresh(load, 60000);
void load();

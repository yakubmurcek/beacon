// Tasks: the hub's task list (docs/specs/2026-10-06-tasks-design.md). Plain JS, no build.
// Views by hash: #/now (home), #/backlog[/<project>], #/triage[/stale|high], #/task/<id>, #/search/<q>.
// Old links (#/projects, #/project/<name>, #/stale) land on their new homes.
import { $, ago, api, closeMenu, DAY, dayLong, h, isoDay, markdown, openMenu, pragueToday, setDecisionsBadge, showError, snap, toast } from './shared.js';
import { pname, projChip, shortTitle } from './names.js';
import { qCard, slideshow } from './qcards.js';
import './viewer.js';
import { mountMoves } from './moves.js';

mountMoves('tasks');  // the page's next moves, one tap away (hub/moves.py)

const PRIORITY = { 1: 'urgent', 2: 'high', 3: 'normal', 4: 'low' };
const STALE_DAYS = 14;

const state = { tasks: [], live: [], projects: [], questions: [], agentPickup: null, loaded: false };
/** @type {Promise<void> | null} the page's first load of the list */
let listLoad = null;

// The agent: a task tagged `claude` (his go-ahead) waits for the task agent on its home machine
// (client/task-agent), which claims it, links its session and works it to a PR.
const AGENT_TAG = 'claude';
const AGENT_HOME = window.BEACON.hub.agent_home;
const PR_URL = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+/;
const DONE_TEST = /^#{1,4}\s*done[- ]test/im;

// ------------------------------------------------------------------ helpers (the shared ones: shared.js)

function dueLabel(due) {
  if (!due) return null;
  const day = due.slice(0, 10), time = due.slice(11);
  const today = pragueToday();
  let word;
  if (day < today) word = `overdue · ${day.slice(5).replace('-', '/')}`;
  else if (day === today) word = 'today';
  else if (day === pragueToday(1)) word = 'tomorrow';
  else word = dayLong(day);
  return { text: time ? `${word} ${time}` : word, overdue: day < today, today: day === today };
}

function sourceLink(source) {
  if (!source) return null;
  const [kind, ...rest] = source.split(':');
  const id = rest.join(':');
  if (kind === 'clickup') return h('a', { href: `https://app.clickup.com/t/${encodeURIComponent(id)}`, target: '_blank', rel: 'noopener' }, 'from ClickUp');
  if (kind === 'session') return h('span', {}, `from session ${id.split(':').pop().slice(0, 8)}`);
  return h('span', {}, `from ${source}`);
}

// ------------------------------------------------------------------ load + save

function take([t, live, p, q, out, done]) {
  state.tasks = t.tasks;
  state.outcomes = out || null;
  state.done = done ? done.tasks : [];
  state.agentPickup = t.agent_pickup ?? null;
  state.questions = q ? q.questions : [];
  state.live = live ? live.machines.flatMap((m) => m.sessions) : [];
  state.projects = p.projects;
  state.loaded = true;
}

async function load() {
  try {
    const got = await Promise.all([api('/api/tasks?status=open&limit=2000&brief=1'), api('/api/live').catch(() => null),
      api('/api/tasks/projects'), api('/api/questions?status=open&limit=200').catch(() => null),
      api('/api/outcomes').catch(() => null), api('/api/tasks?status=done&limit=300&brief=1').catch(() => null)]);
    take(got);
    snap.set('tasks', got);
    if (got[3]) setDecisionsBadge(got[3].questions.filter((q) => !(q.later_until > Date.now() / 1000)).length);
    showError(null);
  } catch (e) {
    showError(e);
  }
  // A poll that brought nothing new leaves the page alone: open folds, scroll and focus stay (no blink).
  const sig = JSON.stringify([state.tasks, state.projects, state.outcomes?.collected_at, state.done.length, state.agentPickup, state.questions.map((q) => [q.id, q.updated_at]),
    state.live.map((x) => [x.id, x.state, x.project]), Math.floor(Date.now() / 60000)]);  // "touched 5 min ago" moves once a minute
  if (sig === state.sig) return;
  state.sig = sig;
  renderProjects();
  // never under an open editor or a half-typed answer
  if (current().view !== 'task' && !document.activeElement?.matches('.answer-own input')) void render();
  else state.sig = null;
}

async function save(id, fields, undo) {
  try {
    const t = listed(await api(`/api/tasks/${id}`, fields));
    const i = state.tasks.findIndex((x) => x.id === id);
    if (t.status === 'todo' || t.status === 'doing') {
      if (i >= 0) state.tasks[i] = t; else state.tasks.unshift(t);
    } else if (i >= 0) state.tasks.splice(i, 1);
    if (undo) toast(undo.text, () => save(id, undo.fields));
    // The task page updates its own fields; rebuilding it would throw away a half-typed edit.
    if (current().view !== 'task') void render();
    return t;
  } catch (e) {
    showError(e);
  }
}

// One task as the list API gives it: session ids and the latest note (a single task comes
// with its sessions as objects and every comment).
function listed(t) {
  const last = t.comments && t.comments[t.comments.length - 1];
  return { ...t, sessions: (t.sessions || []).map((s) => s.session_id || s),
    last_note: t.comments ? (last ? { author: last.author, at: last.at, text: last.text } : null) : t.last_note };
}

// ------------------------------------------------------------------ the agent

const withAgent = (t) => t.tags.includes(AGENT_TAG) && !t.tags.includes('parked');
const agentAsks = (t) => !withAgent(t) && t.last_note && t.last_note.author !== window.BEACON.owner.id && t.last_note.text.startsWith('⏳');
const readyToHand = (t) => t.status === 'todo' && !withAgent(t) && (t.has_done_test ?? DONE_TEST.test(t.body));

// What the agent is doing with a task: from its linked sessions that are live right now
// (`live`: session objects with state, machine, doing) and its latest note.
function agentStatus(t, live) {
  // a run working it wins over a later one waiting, so this line agrees with the page's State (task 2407)
  const s = live.find((x) => x.state === 'working') || [...live].sort((a, b) => (b.last || 0) - (a.last || 0))[0];
  const pr = t.last_note && (t.last_note.text.match(PR_URL) || [])[0];
  if (t.status === 'todo') return stuck(t) ? { cls: 'queued stuck', text: stuckText(t) } : { cls: 'queued', text: `Queued: the agent on ${AGENT_HOME} picks it up within a minute` };
  if (s && s.state === 'working') return { cls: 'working', text: `Working on ${s.machine}${s.doing ? ` · ${s.doing}` : ''}` };
  if (pr) return { cls: 'review', text: 'PR open: yours to review', link: pr };
  if (s && s.state === 'waiting') return { cls: 'waiting', text: `Waiting on ${s.machine}${s.doing ? ` · ${s.doing}` : ''}` };
  return { cls: 'doing', text: 'On it' };
}
const liveFor = (t) => state.live.filter((s) => (t.sessions || []).includes(s.id));
// The task agent can be paused, off, at its weekly limit or have every worker busy; the hub only sees its
// pickup notes. A task that has waited over QUEUE_GRACE while the agent started nothing in that time:
// "within a minute" would be a lie. (A quiet day with nothing queued says nothing about the agent.)
const QUEUE_GRACE = 15 * 60;
const stuck = (t) => withAgent(t) && t.status === 'todo' && Date.now() / 1000 - t.updated_at > QUEUE_GRACE
  && Date.now() / 1000 - (state.agentPickup || 0) > QUEUE_GRACE;
const stuckText = (t) => `Queued ${ago(t.updated_at)}, not picked up: `
  + (state.agentPickup ? `the agent last started a task ${ago(state.agentPickup)}` : 'the agent has not started a task yet')
  + ' (paused, busy or at its limit)';
const AGENT_ORDER = { working: 0, waiting: 1, review: 2, queued: 3, doing: 4 };

const handToAgent = (t) => save(t.id, { tags: [...new Set([...t.tags, AGENT_TAG])], status: 'todo' },
  { text: `Handed to the agent: ${t.title}`, fields: { tags: t.tags, status: t.status } });
const takeBack = (t) => save(t.id, { tags: t.tags.filter((x) => x !== AGENT_TAG) },
  { text: `Back with you: ${t.title}`, fields: { tags: t.tags } });

// ------------------------------------------------------------------ rows

function taskMenu(t) {
  const items = [
    withAgent(t) ? ['Take back from the agent', () => takeBack(t)] : ['Hand to the agent', () => handToAgent(t)],
    '-',
    [t.status === 'doing' ? 'Back to to do' : 'Start (doing)', () => save(t.id, { status: t.status === 'doing' ? 'todo' : 'doing' })],
    ['Snooze to tomorrow', () => save(t.id, { due: pragueToday(1) }, { text: 'Snoozed to tomorrow', fields: { due: t.due } })],
    ['Snooze a week', () => save(t.id, { due: pragueToday(7) }, { text: 'Snoozed a week', fields: { due: t.due } })],
    t.due && ['Clear due date', () => save(t.id, { due: null })],
    '-',
    ...[1, 2, 3, 4].map((p) => [`Priority: ${PRIORITY[p]}${t.priority === p ? ' ✓' : ''}`, () => save(t.id, { priority: p })]),
    t.priority && ['No priority', () => save(t.id, { priority: null })],
    '-',
    ['Drop', () => save(t.id, { status: 'dropped' }, { text: `Dropped: ${t.title}`, fields: { status: t.status } })],
  ].filter(Boolean).map((x) => x === '-' ? ['-'] : x);
  return items;
}

function row(t, opts = {}) {
  const due = dueLabel(t.due);
  return h('li', { class: `task p${t.priority || 0}${t.status === 'doing' ? ' doing' : ''}` },
    h('button', {
      class: 'check', title: 'Done', 'aria-label': `Done: ${t.title}`,
      onclick: () => save(t.id, { status: 'done' }, { text: `Done: ${t.title}`, fields: { status: t.status } }),
    }),
    h('a', { class: 'body', href: `#/task/${t.id}` },
      // The task is the headline, his step under it: a step cut to a few words ("Startup or larger firm") means
      // nothing above a task it doesn't name (2026-11-28, his correction of the step-first rows).
      h('span', { class: 'title' }, opts.noProject ? t.title : shortTitle(t)),
      opts.mine && moveText(t) !== shortTitle(t) && h('span', { class: 'for' }, `👤 ${moveText(t)}`),
      h('span', { class: 'meta' },
        !opts.noProject && projChip(t.project),
        !opts.mine && whose(t) === 'agents' && h('span', { class: 'tpill doing' }, withAgent(t) && t.status === 'todo' ? (stuck(t) ? '⏸ Queued, not picked up' : '🤖 Queued') : '🤖 Agent on it'),
        !opts.mine && whose(t) === 'mine' && h('span', { class: 'tpill mine' }, '👤 Yours'),
        duePill(due),
        t.priority && t.priority <= 2 && h('span', { class: `prio prio${t.priority}` }, PRIORITY[t.priority]),
        ...t.tags.filter((x) => !(opts.agent && x === AGENT_TAG)).map((x) => h('span', { class: `tag${x === AGENT_TAG ? ' claude' : ''}` }, x)),
        opts.age && h('span', {}, `touched ${ago(t.updated_at)}`)),
      opts.agent && agentLine(agentStatus(t, liveFor(t))),
      ),
    opts.actions ? opts.actions(t) : moreButton(t));
}

const moreButton = (t) => h('button', { class: 'more', 'aria-label': 'More', onclick: (e) => { e.stopPropagation(); openMenu(e.currentTarget, taskMenu(t)); } }, '···');

function agentLine(st) {
  return h('span', { class: `agent-line ${st.cls}` }, h('span', { class: `state ${st.cls}` }), h('span', {}, st.text),
    st.link && h('a', { href: st.link, target: '_blank', rel: 'noopener', onclick: (e) => e.stopPropagation() }, 'Open PR'));
}

function section(title, tasks, opts = {}) {
  if (!tasks.length && !opts.always) return null;
  let shown = Math.min(tasks.length, opts.limit ?? Infinity);
  const list = h('ul', { class: 'tasks' }, tasks.slice(0, shown).map((t) => row(t, opts)));
  const label = () => opts.step ? `Show ${Math.min(opts.step, tasks.length - shown)} more` : `${tasks.length - shown} ${opts.more || 'more'} →`;
  // A capped list either links to where the rest live, or grows in steps, or opens fully.
  const more = tasks.length > shown && (opts.moreHref ? h('a', { class: 'more-link', href: opts.moreHref }, label()) :
    h('button', { class: 'show-all', onclick: (e) => {
      const to = opts.step ? shown + opts.step : tasks.length;
      list.append(...tasks.slice(shown, to).map((t) => row(t, opts)));
      shown = Math.min(to, tasks.length);
      if (shown >= tasks.length) e.currentTarget.remove(); else e.currentTarget.textContent = label();
    } }, label()));
  return h('section', { class: 'group' }, title && h('h2', {}, title, !opts.noCount && h('span', { class: 'n' }, tasks.length)),
    tasks.length ? list : h('p', { class: 'muted empty' }, opts.empty || 'Nothing here.'), more);
}

// What each agent is doing, as one list he reads at a glance (2026-11-24: "Agents are on it" and "Agent sessions
// here now" told the same story twice, "beacon-7c" rows, and every row said "waiting"). One row per piece of work:
// a task with its live session, or a session that has no task. Its state comes from the session and Decisions,
// never from a tag: a card waiting on him is "Asks you" and opens that card.
const WORK = {
  asks: { icon: '❓', label: 'Asks you' },
  working: { icon: '🟢', label: 'Working now' },
  finished: { icon: '✓', label: 'Finished its turn' },
  queued: { icon: '⏳', label: 'Queued, no agent yet' },
  idle: { icon: '💤', label: 'No agent running' },
};
const WORK_RANK = { asks: 0, working: 1, finished: 2, queued: 3, idle: 4 };
const LOOSE_FOR = 12 * 3600;  // a session with no task drops off this long after its last turn

/** @param {any} t @param {any[]} sessions */
function workState(t, sessions) {
  const q = state.questions.find((x) => (t && x.task_id === t.id) || sessions.some((s) => s.id === x.session_id));
  const latest = [...sessions].sort((a, b) => (b.last || 0) - (a.last || 0))[0];
  if (q) return { key: 'asks', q, s: latest };
  const busy = sessions.find((x) => x.state === 'working');
  if (busy) return { key: 'working', s: busy };
  if (latest) return { key: 'finished', s: latest };
  if (t && t.status === 'todo') return { key: 'queued' };
  return { key: 'idle' };
}

/** The work in a project: its agents' tasks, then every live session no task holds. */
function workIn(project, tasks) {
  const held = new Set(state.tasks.flatMap((t) => t.sessions || []));
  const now = Date.now() / 1000;
  const loose = liveIn(project).filter((s) => !held.has(s.id) && (s.state === 'working' || now - (s.last || 0) < LOOSE_FOR
    || state.questions.some((q) => q.session_id === s.id)));
  return [...tasks.map((t) => ({ t, st: workState(t, liveFor(t)) })),
    ...loose.map((s) => ({ t: null, st: workState(null, [s]) }))]
    .sort((a, b) => WORK_RANK[a.st.key] - WORK_RANK[b.st.key] || (b.st.s?.last || b.t?.updated_at || 0) - (a.st.s?.last || a.t?.updated_at || 0));
}

function workRow({ t, st }) {
  const w = WORK[st.key];
  const detail = st.key === 'asks' ? st.q.question
    : st.key === 'working' ? st.s.now || ''
    : st.key === 'finished' ? ago(st.s.last)
    : st.key === 'idle' ? `last touched ${ago(t.updated_at)}` : '';
  const body = [h('span', { class: 'title' }, t ? t.title : st.s.title || 'New session, no name yet'),
    h('span', { class: 'meta' }, h('span', { class: `tpill work is-${st.key}` }, h('span', { 'aria-hidden': 'true' }, w.icon), h('span', {}, w.label)),
      !t && h('span', {}, 'no task'), detail && h('span', { class: 'work-detail' }, detail))];
  const href = st.key === 'asks' ? `/decisions#/q/${st.q.id}` : t ? `#/task/${t.id}` : null;
  return h('li', { class: `task work is-${st.key}` }, h('span', { class: `state is-${st.key}` }),
    href ? h('a', { class: 'body', href }, ...body) : h('span', { class: 'body' }, ...body), t && moreButton(t));
}

function workSection(rows, opts = {}) {
  if (!rows.length) return null;
  const n = (k) => rows.filter((r) => r.st.key === k).length;
  const shown = rows.filter((r, i) => r.st.key === 'asks' || r.st.key === 'working' || i < (opts.limit ?? 12));
  const list = h('ul', { class: 'tasks' }, shown.map(workRow));
  const rest = rows.slice(shown.length);
  return h('section', { class: 'group work-list' }, h('h2', {}, opts.title || 'Agents', h('span', { class: 'n' }, rows.length)),
    h('div', { class: 'work-sum' }, Object.keys(WORK).filter(n).map((k) => k === 'asks'
      ? h('a', { class: `tpill work is-${k}`, href: '/decisions' }, h('span', { 'aria-hidden': 'true' }, WORK[k].icon), h('span', {}, `${n(k)} ${n(k) === 1 ? 'asks you' : 'ask you'}`))
      : h('span', { class: `tpill work is-${k}` }, h('span', { 'aria-hidden': 'true' }, WORK[k].icon), h('span', {}, `${n(k)} ${WORK[k].label.toLowerCase()}`)))),
    list,
    rest.length > 0 && h('button', { class: 'show-all', onclick: (e) => { list.append(...rest.map(workRow)); e.currentTarget.remove(); } },
      `Show ${rest.length} more`));
}

// ------------------------------------------------------------------ views

const byUrgency = (a, b) => (a.priority || 5) - (b.priority || 5) || (a.due || '9').localeCompare(b.due || '9') || b.updated_at - a.updated_at;

// Home shows what is alive. Parked tasks wait in the backlog; ones untouched for STALE_DAYS wait in Clean up
// until kept (which touches them) or dropped, so months-old dates don't bury today.
const isParked = (t) => t.tags.includes('parked');
// An agent's own follow-up is an idea, not a task (2026-12-13): out of every live list, in Ideas until he picks it
// (adds claude) or it expires after 14 days into dropped + expired-idea, never deleted.
const isIdea = (t) => t.tags.includes('auto') && !t.tags.includes('claude') && t.status !== 'doing';
const isAside = (t) => isParked(t) || isIdea(t);
// The day's one goal (2026-12-13: "one goal a day", measured by what reaches clients and users, never PRs or tokens):
// an open task tagged goal, on top of Today until it is done; an older one stays until done or dropped.
const isGoal = (t) => t.tags.includes('goal');
const isStale = (t) => !isAside(t) && t.updated_at < Date.now() / 1000 - STALE_DAYS * DAY;
const NEXT_CAP = 4, MINE_CAP = 8;

const snooze = (t, days, text) => save(t.id, { due: pragueToday(days) }, { text, fields: { due: t.due } });
const done = (t) => save(t.id, { status: 'done' }, { text: `Done: ${t.title}`, fields: { status: t.status } });
const drop = (t) => save(t.id, { status: 'dropped' }, { text: `Dropped: ${t.title}`, fields: { status: t.status } });

// Whose move a task waits on (2026-11-24: "very unclear when I wake up"; 70 of 75 started tasks were agent
// work, and they flooded Today). His: an agent asks him, a blocking card, his own (👤) step, or a dated task
// nobody else holds. Agents: everything started or handed over. Later: the rest.
const dueBy = (t, day) => t.due && t.due.slice(0, 10) <= day;
function whose(t, today = pragueToday()) {
  if (isGoal(t)) return 'goal';
  if (isIdea(t)) return 'idea';
  if (isParked(t)) return 'parked';
  // A decision is never a task here (2026-11-24: "you mix decisions with tasks"): a blocking card, an agent's
  // question, a step that says to answer on Decisions or a "Decide:" task all live on Decisions alone.
  if (isDecision(t)) return 'decision';
  if (t.next_step && t.next_step.mine) return 'mine';
  if (withAgent(t) || t.status === 'doing' || t.next_step) return 'agents';
  if (t.due && t.due.slice(0, 10) === today) return 'mine';
  if (dueBy(t, today)) return 'late';  // its day passed: Clean up > Overdue gives it a new one, Today stays today's
  return isStale(t) ? 'stale' : 'later';
}
// His say, not his hands: an OK, a pick, an answer, a question mark.
const SAYS = /decisions|\b(OKs?|approves?|decides?|answers?|says?|picks?|confirms?)\b|(?:\?\s*$)/i;
const isDecision = (t) => t.waiting_on_him || agentAsks(t) || /^decide\b/i.test(t.title) || /\?\s*$/.test(t.title)
  || (t.next_step && t.next_step.mine && SAYS.test(t.next_step.label));
// The words he acts on: his step, else the task itself.
const moveText = (t) => t.next_step && t.next_step.mine ? t.next_step.label : shortTitle(t);
const mineOrder = (a, b) => (a.due || '9').localeCompare(b.due || '9') || byUrgency(a, b);

// The home screen, read on waking: how much is his today in three numbers, then his moves (the step as the
// headline), then the agents' work as one line per project, then a short Up next.
function viewHome() {
  const today = pragueToday();
  const pile = { mine: [], agents: [], later: [], late: [] };
  for (const t of state.tasks) { const w = whose(t, today); if (pile[w]) pile[w].push(t); }
  const mine = pile.mine.sort(mineOrder);
  const later = pile.later.sort(byUrgency);
  const hero = mine[0];
  const lateN = pile.late.length;
  const working = state.live.filter((s) => s.state === 'working').length;

  const goal = state.tasks.filter(isGoal).sort((a, b) => (a.due || '9').localeCompare(b.due || '9') || a.id - b.id)[0];
  const stats = h('nav', { class: 'day-stats', 'aria-label': 'Today in numbers' },
    stat('#/now', mine.length, mine.length === 1 ? 'move for you' : 'moves for you', mine.length ? 'hot' : ''),
    stat('#/backlog', pile.agents.length, working ? `agent tasks · ${working} ${working === 1 ? 'session' : 'sessions'} live` : 'agent tasks', ''));

  return [
    goal ? goalCard(goal, today) : goalForm(today),
    weekResults(),
    stats,
    hero ? heroCard(hero) : h('section', { class: 'allclear' }, h('div', { class: 'tick', 'aria-hidden': 'true' }, '✓'),
      h('h2', {}, 'Nothing on you'), // the hint names Up next only when that section is on the page
      h('p', {}, later.length ? 'The agents have it. Pick something from Up next if you want.' : 'The agents have it.')),
    mine.length > 1 && section('Then', mine.slice(1), { mine: true, limit: MINE_CAP, step: 10, noCount: true }),
    lateN > 0 && h('nav', { class: 'jump' }, jump('#/triage/late', `${lateN} late`, 'their day passed: give each a new day or drop it')),
    section('Up next', later, { limit: NEXT_CAP, moreHref: '#/backlog', more: 'in Projects' }),
    agentsOnIt(pile.agents),
    footJumps(),
  ];
}

function goalCard(t, today) {
  const late = t.due && t.due.slice(0, 10) < today;  // yesterday's goal not done: it stays, with its day in red
  return h('section', { class: 'hero now goal' }, h('span', { class: 'kicker hero-tab' }, "🎯 Today's goal"),
    h('div', { class: 'hero-top' }, projChip(t.project), late && duePill(dueLabel(t.due))),
    h('a', { class: 'hero-title', href: `#/task/${t.id}` }, shortTitle(t)),
    h('div', { class: 'hero-actions' },
      h('button', { class: 'primary', onclick: () => done(t) }, '✓ Done'),
      h('button', { class: 'more', 'aria-label': 'More', onclick: (e) => { e.stopPropagation(); openMenu(e.currentTarget, taskMenu(t)); } }, '···')));
}

function goalForm(today) {
  const input = h('input', { type: 'text', name: 'goal', 'aria-label': "Today's goal", autocomplete: 'off',
    placeholder: 'What will a user or client get?' });
  const submit = async (e) => {
    e.preventDefault();
    const p = parseCapture(/** @type {HTMLInputElement} */ (input).value.trim());
    if (!p.text) return;
    try {
      const due = p.day ? `${p.day}${p.time ? `T${p.time}` : ''}` : today;  // "… friday" sets its own day, as in Add a task
      state.tasks.unshift(listed(await api('/api/tasks', { body: p.text, project: p.project || undefined, tags: ['goal'], due,
        ...(p.priority ? { priority: p.priority } : {}) })));
      showError(null);
      void render();
    } catch (err) { showError(err); }
  };
  return h('form', { class: 'hero now goal', onsubmit: submit }, h('span', { class: 'kicker hero-tab' }, "🎯 Today's goal"),
    h('p', { class: 'hero-for' }, 'One thing for today. Add #project if you like.'),
    h('div', { class: 'goal-row' }, input, h('button', { class: 'primary', type: 'submit' }, 'Set goal')));
}

// This week in what reached people (hub/outcomes.py, the same numbers as the Team page) and the goals he finished.
const WEEK_KEYS = [['users', 'new users'], ['paying', 'paying'], ['money', 'Kč in'], ['shipped', 'shipped'], ['emails', 'emails']];  // calls stay on Team: recordings, not only client ones
const kc = (v) => (v >= 10000 ? `${Math.round(v / 1000)}k` : v >= 1000 ? `${(v / 1000).toFixed(1).replace(/\.0$/, '')}k` : String(v));
function weekResults() {
  const week = state.outcomes?.periods?.week;
  if (!week) return null;
  // days in the hub's timezone (isoDay), like week.from: a browser elsewhere moves no goal across Monday
  const goals = state.done.filter((t) => isGoal(t) && t.closed_at && isoDay(new Date(t.closed_at * 1000)) >= week.from).length;
  const cards = new Map(week.cards.map((c) => [c.key, c]));
  return h('section', { class: 'group week-results' }, h('h2', {}, h('a', { href: '/team' }, 'This week →')),
    h('nav', { class: 'day-stats week', 'aria-label': 'This week in results' },
      stat('#/now', goals, goals === 1 ? 'goal done' : 'goals done', goals ? 'hot' : ''),
      WEEK_KEYS.filter(([k]) => cards.has(k)).map(([k, label]) => {
        const v = cards.get(k).value;
        return stat('/team', v == null ? '—' : k === 'money' ? kc(v) : v, label, v ? 'hot' : '');
      })));
}

const stat = (href, num, label, cls) => h('a', { class: `day-stat ${cls}`, href },
  h('strong', {}, String(num)), h('span', {}, label));

function footJumps() {
  const stale = state.tasks.filter((t) => isStale(t) && !isIdea(t) && !withAgent(t) && !agentAsks(t)).length;
  const ideas = state.tasks.filter(isIdea).length;
  const working = state.live.filter((s) => s.state === 'working').length;
  return h('nav', { class: 'jump' },
    jump('#/backlog', 'All by project', `${state.tasks.filter((t) => !isAside(t)).length} open`),
    ideas > 0 && jump('#/backlog', 'Ideas', `${ideas} from agents, expire in 14 days`),
    stale > 0 && jump('#/triage', 'Clean up', `${stale} untouched for ${STALE_DAYS}+ days`),
    working > 0 && jump('/usage', 'Agent sessions', `${working} ${working === 1 ? 'session' : 'sessions'} working now`));
}

// What the agents hold, one row per task (2026-12-11, task 2407: a project line with a green dot and a bare count
// opened a project list, and he could not tell what was worked on or whether it finished). Each row says the task,
// its state in words, and opens that task's own page; the running ones come first.
const AGENT_ROWS = 6;
function agentsOnIt(tasks) {
  if (!tasks.length) return null;
  const rank = { ...WORK_RANK, working: -1 };  // the running ones first: that is what the green dot promises
  const rows = tasks.map((t) => ({ t, st: workState(t, liveFor(t)) }))
    .sort((a, b) => rank[a.st.key] - rank[b.st.key] || (b.st.s?.last || b.t.updated_at) - (a.st.s?.last || a.t.updated_at));
  const live = rows.filter((r) => r.st.key === 'working').length;
  return h('section', { class: 'group agents-by' }, h('h2', {}, 'Agents are on it'),
    h('p', { class: 'agents-sum' }, `${tasks.length} ${tasks.length === 1 ? 'task with an agent' : 'tasks with an agent'}`,
      live ? h('span', { class: 'tpill work is-working' }, h('span', { 'aria-hidden': 'true' }, WORK.working.icon), h('span', {}, `${live} working now`)) : null),
    h('ul', { class: 'proj-lines' }, rows.slice(0, AGENT_ROWS).map(({ t, st }) => h('li', {},
      h('a', { href: `#/task/${t.id}` },
        projChip(t.project),
        h('span', { class: 'pl-top' }, shortTitle(t)),
        h('span', { class: `tpill work is-${st.key}` }, h('span', { 'aria-hidden': 'true' }, WORK[st.key].icon), h('span', {}, WORK[st.key].label)))))),
    rows.length > AGENT_ROWS && h('a', { class: 'more-link', href: '#/backlog' }, `All ${rows.length} agent tasks by project →`));
}

const jump = (href, title, sub) => h('a', { href }, h('strong', {}, title), h('span', {}, sub), h('span', { class: 'arrow', 'aria-hidden': 'true' }, '→'));

// Due as a pill with an icon, red when late, so the line reads at a glance, not as three plain words.
const duePill = (due) => due && h('span', { class: `tpill due${due.overdue ? ' overdue' : due.today ? ' today' : ''}` },
  `${due.overdue ? '⚠️' : '📅'} ${due.text.charAt(0).toUpperCase() + due.text.slice(1)}`);

// His first move, big: the task as the headline, the step he does underneath (a cut step alone reads as
// nonsense, 2026-11-28), and the three moves that matter. "Do now" sits on the card's top edge as a tab (2026-11-22).
function heroCard(t) {
  const due = dueLabel(t.due);
  const head = moveText(t), title = shortTitle(t);
  return h('section', { class: 'hero now' }, h('span', { class: 'kicker hero-tab' }, 'Your move'),
    h('div', { class: 'hero-top' }, projChip(t.project), duePill(due)),
    h('a', { class: 'hero-title', href: `#/task/${t.id}` }, title),
    // Only the step's few words, never the plan's inner words (paths, kill criteria) on the first screen.
    head !== title && h('p', { class: 'hero-for' }, `👤 ${head}`),
    h('div', { class: 'hero-actions' },
      h('button', { class: 'primary', onclick: () => done(t) }, '✓ Done'),
      h('button', { onclick: () => snooze(t, 1, 'Moved to tomorrow') }, 'Tomorrow'),
      h('button', { class: 'more', 'aria-label': 'More', onclick: (e) => { e.stopPropagation(); openMenu(e.currentTarget, taskMenu(t)); } }, '···')));
}

// Every open task by project, sorted the way he picks (remembered on this device). All: one block per project,
// his moves first; a project: its tasks split by whose move it is, parked ones folded at the bottom.
const WHOSE_RANK = { goal: 0, mine: 0, late: 1, agents: 2, later: 3, stale: 4, decision: 5, parked: 6, idea: 7 };
const SORTS = {
  whose: { label: 'Yours first', cmp: (a, b) => WHOSE_RANK[whose(a)] - WHOSE_RANK[whose(b)] || mineOrder(a, b) },
  due: { label: 'Due date', cmp: (a, b) => (a.due || '9').localeCompare(b.due || '9') || byUrgency(a, b) },
  touched: { label: 'Last touched', cmp: (a, b) => b.updated_at - a.updated_at },
  new: { label: 'Newest', cmp: (a, b) => b.created_at - a.created_at },
  priority: { label: 'Priority', cmp: byUrgency },
};
const PER_PROJECT = 3;
let sortKey = (() => { try { return localStorage.getItem('tasks.sort') || 'whose'; } catch { return 'whose'; } })();
if (!SORTS[sortKey]) sortKey = 'whose';

function sortSwitch() {
  return h('label', { class: 'sort' }, h('span', {}, 'Sort'),
    h('select', { 'aria-label': 'Sort tasks', onchange: (e) => {
      sortKey = e.target.value;
      try { localStorage.setItem('tasks.sort', sortKey); } catch { /* private window: sort just isn't kept */ }
      void render();
    } }, Object.entries(SORTS).map(([k, d]) => h('option', { value: k, selected: k === sortKey }, d.label))));
}

function viewBacklog(project) {
  const cmp = SORTS[sortKey].cmp;
  const by = new Map();
  for (const t of state.tasks) (by.get(t.project) || by.set(t.project, []).get(t.project)).push(t);
  const count = (ts, w) => ts.filter((t) => whose(t) === w).length;
  const projects = [...by].map(([p, ts]) => ({ p, ts, live: ts.filter((t) => !isAside(t)).sort(cmp), mine: count(ts, 'mine') }))
    .filter((x) => x.live.length || x.ts.some(isIdea) || x.p === project);
  // Blocks follow the sort (a project's best row decides its place); "Yours first" puts the most of his first.
  const blocks = [...projects].sort((a, b) => sortKey === 'whose' ? b.mine - a.mine || b.live.length - a.live.length
    : Number(!a.live.length) - Number(!b.live.length) || (a.live.length && b.live.length ? cmp(a.live[0], b.live[0]) : 0));
  projects.sort((a, b) => b.live.length - a.live.length);
  const chips = h('div', { class: 'chips', role: 'list' },
    h('a', { class: `pchip${project ? '' : ' on'}`, href: '#/backlog' }, 'All ', h('span', {}, projects.reduce((n, x) => n + x.live.length, 0))),
    projects.map(({ p, live, mine }) => h('a', { class: `pchip${p === project ? ' on' : ''}${mine ? ' has-mine' : ''}`, href: `#/backlog/${encodeURIComponent(p)}` },
      pname(p) || p, ' ', h('span', {}, live.length))));
  const bar = h('div', { class: 'backlog-bar' }, chips, sortSwitch());

  if (!project) {
    return [bar, blocks.filter((x) => x.live.length).map(({ p, live, mine }) => {
      const ts = live;
      const agents = count(live, 'agents');
      return h('section', { class: 'group proj-block' },
        h('a', { class: 'proj-head', href: `#/backlog/${encodeURIComponent(p)}` }, projChip(p),
          h('span', { class: 'proj-counts' }, mine > 0 && h('b', {}, `${mine} yours`), agents > 0 && h('span', {}, `${agents} with agents`),
            h('span', {}, `${live.length} open`)), h('span', { class: 'arrow', 'aria-hidden': 'true' }, '→')),
        h('ul', { class: 'tasks' }, ts.slice(0, PER_PROJECT).map((t) => row(t, { noProject: true }))),
        ts.length > PER_PROJECT && h('a', { class: 'more-link', href: `#/backlog/${encodeURIComponent(p)}` }, `${ts.length - PER_PROJECT} more →`));
    }), section('Ideas', state.tasks.filter(isIdea).sort(cmp), { limit: 0, step: 20 })];
  }

  const all = (by.get(project) || []);
  const live = all.filter((t) => !isAside(t)).sort(cmp);
  const parked = all.filter((t) => isParked(t) && !isIdea(t)).sort(cmp);
  const ideas = all.filter(isIdea).sort(cmp);
  const split = sortKey === 'whose';
  const pick = (w) => live.filter((t) => whose(t) === w);
  return [
    bar,
    split ? [
      section('Yours', [...pick('goal'), ...pick('mine')], { noProject: true, mine: true }),
      // the agents' tasks, the cards they wait on him with, and sessions no task holds: one list
      workSection(workIn(project, [...pick('agents'), ...pick('decision')])),
      section('Overdue', pick('late'), { noProject: true, limit: 5, step: 20 }),
      section('Backlog', [...pick('later'), ...pick('stale')], { noProject: true, limit: 15, step: 30 }),
    ] : [section(pname(project) || project, live, { noProject: true, always: true, limit: 40, step: 40, empty: 'No open tasks.' }),
      workSection(workIn(project, []), { title: 'Sessions with no task' })],
    !live.length && split && h('p', { class: 'muted empty' }, 'Nothing open here.'),
    section('Ideas', ideas, { noProject: true, limit: 0, step: 20 }),
    section('Parked', parked, { noProject: true, limit: 0, step: 20 }),
  ];
}

// Clean up, one card at a time: keep it, push it a week, or drop it. Two piles: untouched for
// weeks, and "high" priority (most of which isn't, so a list of them helps nobody).
const triageSeen = new Set();
const TRIAGE = {
  stale: { label: 'Untouched', pick: (t) => isStale(t), sort: (a, b) => a.updated_at - b.updated_at,
    why: `Open but nobody touched it for ${STALE_DAYS}+ days.` },
  late: { label: 'Overdue', pick: (t) => whose(t) === 'late', sort: (a, b) => a.due.localeCompare(b.due),
    why: 'Its day passed. Give it a real day, or let it go.' },
  high: { label: 'Marked high', pick: (t) => t.priority && t.priority <= 2 && !isStale(t), sort: (a, b) => a.created_at - b.created_at,
    why: 'Is it really urgent? Keep it high only if it is.' },
};

function viewTriage(pile) {
  triageKeys = {};  // an empty pile must not leave the last card's keys live
  const kind = TRIAGE[pile] ? pile : 'stale';
  const def = TRIAGE[kind];
  const pool = state.tasks.filter((t) => !withAgent(t) && !agentAsks(t) && def.pick(t));
  const left = pool.filter((t) => !triageSeen.has(t.id)).sort(def.sort);
  const t = left[0];
  const tabs = h('div', { class: 'chips' }, Object.entries(TRIAGE).map(([k, d]) =>
    h('a', { class: `pchip${k === kind ? ' on' : ''}`, href: `#/triage/${k}` }, d.label, ' ',
      h('span', {}, state.tasks.filter((x) => !withAgent(x) && !agentAsks(x) && d.pick(x) && !triageSeen.has(x.id)).length))));
  if (!t) return [tabs, h('section', { class: 'allclear' }, h('div', { class: 'tick', 'aria-hidden': 'true' }, '✓'),
    h('h2', {}, 'Pile cleared'), h('p', {}, h('a', { href: '#/now' }, 'Back to Today')))];
  const seen = () => { triageSeen.add(t.id); };
  const act = (fn) => async () => { if (await fn() !== undefined) seen(); void render(); };
  const due = dueLabel(t.due);
  /** @type {[string, string, () => Promise<void>, string?][]} */
  const actions = kind === 'late' ? [
    ['Today', 't', act(() => save(t.id, { due: pragueToday() }, { text: 'Moved to today', fields: { due: t.due } })), 'primary'],
    ['In a week', 'w', act(() => save(t.id, { due: pragueToday(7) }, { text: 'Back in a week', fields: { due: t.due } }))],
    ['No date', 'n', act(() => save(t.id, { due: null }, { text: 'Date cleared', fields: { due: t.due } }))],
  ] : kind === 'high' ? [
    ['Not urgent', 'n', act(() => save(t.id, { priority: 3 }, { text: `Normal priority: ${t.title}`, fields: { priority: t.priority } })), 'primary'],
    ['Yes, urgent', 'k', act(() => save(t.id, {}))],
  ] : [
    ['Keep', 'k', act(() => save(t.id, t.tags.includes('parked') ? { tags: t.tags.filter((x) => x !== 'parked') } : {}, { text: `Kept: ${t.title}`, fields: {} })), 'primary'],
    ['In a week', 'w', act(() => save(t.id, { due: pragueToday(7) }, { text: 'Back in a week', fields: { due: t.due } }))],
  ];
  actions.push(['Drop', 'd', act(() => drop(t)), 'danger'], ['Agent', 'a', act(() => handToAgent(t))], ['Skip', 's', act(() => true)]);
  triageKeys = Object.fromEntries(actions.map(([, key, fn]) => [key, fn]));
  return [
    tabs,
    h('p', { class: 'muted intro' }, def.why, ' ', h('strong', {}, `${left.length} left.`)),
    h('article', { class: 'hero triage' },
      h('div', { class: 'hero-top' }, projChip(t.project), h('span', {}, `touched ${ago(t.updated_at)}`), duePill(due),
        t.priority && t.priority <= 2 && h('span', { class: `prio${t.priority}` }, PRIORITY[t.priority])),
      h('a', { class: 'hero-title', href: `#/task/${t.id}` }, shortTitle(t)),
      t.body && h('div', { class: 'md triage-body', html: markdown(t.body.slice(0, 600)) }),
      t.last_note && h('p', { class: 'meta' }, `Last note, ${t.last_note.author}: ${t.last_note.text.slice(0, 160)}`),
      h('div', { class: 'hero-actions' }, actions.map(([label, key, fn, cls]) =>
        h('button', { class: cls || '', onclick: fn, title: `Key: ${key}` }, label)))),
    h('p', { class: 'muted keys' }, 'Keys: ', actions.map(([label, key]) => h('span', {}, h('kbd', {}, key), ` ${label.toLowerCase()}  `))),
    kind === 'stale' && staleByProject(pool),
  ];
}

// Hundreds of untouched tasks one card at a time is a pile nobody finishes: under the card, the same pile by
// project, the biggest first, each with one Drop all (one Undo puts every one of them back).
const STALE_PROJECTS = 6;
function staleByProject(pool) {
  const by = new Map();
  for (const t of pool) (by.get(t.project) || by.set(t.project, []).get(t.project)).push(t);
  const groups = [...by].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  const line = ([project, tasks]) => h('li', {},
    h('a', { href: `#/backlog/${encodeURIComponent(project)}` }, projChip(project),
      h('span', { class: 'pl-top' }, `oldest touched ${ago(Math.min(...tasks.map((t) => t.updated_at)))}`)),
    h('button', { class: 'danger', disabled: bulk.running, onclick: (e) => dropAll(project, tasks, e.currentTarget) }, `🗑 Drop all ${tasks.length}`));
  const list = h('ul', { class: 'proj-lines stale-projects' }, groups.slice(0, STALE_PROJECTS).map(line));
  return h('section', { class: 'group' }, h('h2', {}, 'Or clear a whole project', h('span', { class: 'n' }, groups.length)),
    list,
    groups.length > STALE_PROJECTS && h('button', { class: 'show-all', onclick: (e) => {
      list.append(...groups.slice(STALE_PROJECTS).map(line)); e.currentTarget.remove();
    } }, `Show ${groups.length - STALE_PROJECTS} more`));
}

// One write per task, one at a time (the hub is a small box). Neither the drop nor the undo touches a task
// (`touch: false`), so an undo puts each back with its old date: still in this pile, not all at once on Today.
// Dropping a task withdraws its open decision cards (hub); the undo opens those again. One project at a time
// (a repaint mid-run must not offer the button again), and a second project's Undo also holds the first's.
const BULK_UNDO_MS = 20000;
/** @type {{ running: boolean, gone: any[], cards: number[], n: number }} */
const bulk = { running: false, gone: [], cards: [], n: 0 };
async function dropAll(project, tasks, btn) {
  if (bulk.running) return;
  bulk.running = true;
  for (const b of document.querySelectorAll('.stale-projects button')) /** @type {HTMLButtonElement} */ (b).disabled = true;
  const gone = [];
  for (const t of tasks) {
    try { await api(`/api/tasks/${t.id}`, { status: 'dropped', touch: false }); } catch (e) { showError(e); break; }
    gone.push(t);
    if (btn.isConnected) btn.textContent = `Dropping ${gone.length} of ${tasks.length}…`;
  }
  const ids = new Set(gone.map((t) => t.id));
  bulk.gone.push(...gone);
  bulk.cards.push(...state.questions.filter((q) => ids.has(q.task_id)).map((q) => q.id));
  state.tasks = state.tasks.filter((t) => !ids.has(t.id));
  state.sig = null;
  bulk.running = false;
  void render();
  if (!gone.length) return;
  const run = ++bulk.n;
  setTimeout(() => { if (run === bulk.n) { bulk.gone = []; bulk.cards = []; } }, BULK_UNDO_MS);  // the offer is over
  const all = bulk.gone.length;
  toast(all > gone.length ? `Dropped ${gone.length} in ${pname(project) || project}, ${all} in all` : `Dropped ${gone.length} in ${pname(project) || project}`, async () => {
    const back = bulk.gone, cards = bulk.cards;
    bulk.gone = []; bulk.cards = [];
    for (const t of back) {
      try { await api(`/api/tasks/${t.id}`, { status: t.status, touch: false }); } catch (e) { showError(e); }
    }
    for (const id of cards) {
      try { await api(`/api/questions/${id}/reopen`, {}); } catch (e) { showError(e); }
    }
    void load();
  }, BULK_UNDO_MS);
}
let triageKeys = {};

const liveIn = (project) => state.live.filter((s) => s.project === project && s.state !== 'done');

async function viewSearch(q) {
  const res = await api(`/api/tasks?status=all&q=${encodeURIComponent(q)}&limit=200`).catch((e) => { showError(e); return { tasks: [] }; });
  const open = res.tasks.filter((t) => t.status === 'todo' || t.status === 'doing');
  const closed = res.tasks.filter((t) => !open.includes(t));
  return [
    section(`Open matching “${q}”`, open, { always: true, empty: 'No open task matches.' }),
    closed.length && h('section', { class: 'group closed' }, h('h2', {}, 'Closed', h('span', { class: 'n' }, closed.length)),
      h('ul', { class: 'tasks' }, closed.slice(0, 50).map((t) => h('li', { class: 'task closed' },
        h('button', { class: 'check on', title: 'Reopen', onclick: () => save(t.id, { status: 'todo' }).then(() => route()) }),
        h('a', { class: 'body', href: `#/task/${t.id}` }, h('span', { class: 'title' }, shortTitle(t)),
          h('span', { class: 'meta' }, projChip(t.project), h('span', {}, `${t.status} ${ago(t.closed_at || t.updated_at)}`))))))),
  ];
}

async function viewTask(id) {
  let t;
  try {
    // the open cards come fresh with it: a session row reads 'waiting on your answer' from them, never from a stale snapshot
    [t] = await Promise.all([api(`/api/tasks/${id}`), freshQuestions()]);
  } catch (e) {
    return h('p', { class: 'muted' }, e.message === 'not found' ? 'No such task.' : e.message);
  }
  // Opened straight from a link: the header's state (a question waiting on him, a live run, whether the agent is
  // picking anything up) comes with the list.
  if (!state.loaded && listLoad !== null) await listLoad.catch(() => {});
  const field = (name, input) => h('label', { class: 'field' }, h('span', {}, name), input);
  const status = h('div', { class: 'seg' }, ['todo', 'doing', 'done', 'dropped'].map((s) =>
    h('button', { class: t.status === s ? 'on' : '', onclick: async () => { await save(t.id, { status: s }); route(); } }, s)));
  const title = h('textarea', { class: 'edit-title', rows: 1, 'aria-label': 'Title' });
  title.value = t.title;
  title.addEventListener('change', () => save(t.id, { title: title.value }));
  title.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); title.blur(); } });
  const prio = h('select', { onchange: (e) => save(t.id, { priority: e.target.value ? Number(e.target.value) : null }) },
    h('option', { value: '' }, '—'), [1, 2, 3, 4].map((p) => h('option', { value: p, selected: t.priority === p }, PRIORITY[p])));
  const dueDay = h('input', { type: 'date', value: t.due ? t.due.slice(0, 10) : '' });
  const dueTime = h('input', { type: 'time', value: t.due && t.due.length > 10 ? t.due.slice(11) : '' });
  const saveDue = () => save(t.id, { due: dueDay.value ? dueDay.value + (dueTime.value ? 'T' + dueTime.value : '') : null });
  dueDay.addEventListener('change', saveDue);
  dueTime.addEventListener('change', saveDue);
  const project = h('input', { list: 'project-list', value: t.project, spellcheck: 'false' });
  project.addEventListener('change', () => project.value.trim() && save(t.id, { project: project.value.trim() }));
  const tags = h('input', { value: t.tags.join(', '), placeholder: 'claude, marketing', spellcheck: 'false' });
  tags.addEventListener('change', () => save(t.id, { tags: tags.value.split(',').map((x) => x.trim()).filter(Boolean) }));

  const rendered = h('div', { class: 'md', html: markdown(t.body) || '<p class="muted">No details. Click Edit to add some.</p>' });
  let media = taskMedia(t.body);
  const editor = h('textarea', { class: 'edit-body', rows: 12, hidden: true });
  editor.value = t.body;
  const editBtn = h('button', { onclick: async () => {
    if (editor.hidden) { editor.hidden = false; rendered.hidden = true; editBtn.textContent = 'Save'; editor.focus(); return; }
    const saved = await save(t.id, { body: editor.value });
    if (saved) {
      const fresh = taskMedia(saved.body);
      media.replaceWith(fresh); media = fresh;
      rendered.innerHTML = markdown(saved.body); editor.hidden = true; rendered.hidden = false; editBtn.textContent = 'Edit';
    }
  } }, 'Edit');

  const comment = h('textarea', { rows: 2, placeholder: 'Add a note' });
  const comments = h('ul', { class: 'comments' }, t.comments.map(noteItem));
  const notesCount = h('span', { class: 'n' }, t.comments.length);
  const addComment = h('button', { onclick: async () => {
    if (!comment.value.trim()) return;
    try {
      const c = await api(`/api/tasks/${t.id}/comments`, { text: comment.value });
      comments.append(noteItem(c));
      notesCount.textContent = comments.children.length;
      comment.value = '';
    } catch (e) { showError(e); }
  } }, 'Add note');

  let agent = agentBar(t), sessions = sessionsSection(t) || h('span', { hidden: true }), live = liveCard(t), top = glance(t);
  // answering a card on this page turns its session's row from waiting to its own state at once
  afterAnswer = async () => {
    await freshQuestions();
    const s = sessionsSection(t) || h('span', { hidden: true });
    sessions.replaceWith(s); sessions = s;
  };
  // While the agent has it, its state, sessions and notes follow along (the rest of the page
  // is left alone, so a half-typed edit survives).
  clearInterval(taskPoll);
  // a run working it without the agent tag (an answer carried out on its own) is followed live too
  if (withAgent(t) || t.sessions.some((s) => s.state)) taskPoll = setInterval(async () => {
    if (document.hidden || current().view !== 'task' || current().arg !== String(t.id)) return;
    const [fresh] = await Promise.all([api(`/api/tasks/${t.id}`).catch(() => null), freshQuestions()]);
    if (!fresh) return;
    const a = agentBar(fresh), s = sessionsSection(fresh) || h('span', { hidden: true });
    const l = liveCard(fresh), g = glance(fresh);
    agent.replaceWith(a); sessions.replaceWith(s); live.replaceWith(l); top.replaceWith(g); agent = a; sessions = s; live = l; top = g;
    if (fresh.comments.length !== comments.children.length) {
      comments.replaceChildren(...fresh.comments.map(noteItem));
      notesCount.textContent = fresh.comments.length;
    }
  }, 15000);

  setTimeout(() => autoGrow(title), 0);
  return [
    h('p', { class: 'crumb' }, h('a', { href: '#/now' }, '← Today'), ' · ', h('a', { href: `#/backlog/${encodeURIComponent(t.project)}` }, pname(t.project))),
    h('article', { class: 'detail' },
      title,
      top,
      live,
      h('div', { class: 'fields' },
        field('Status', status), field('Priority', prio), field('Due', h('span', { class: 'due-in' }, dueDay, dueTime)),
        field('Project', project), field('Tags', tags)),
      agent,
      media,
      h('div', { class: 'body-head' }, h('h2', {}, 'Details'), editBtn),
      rendered, editor),
    taskDecisions(t.id),
    // the sessions on it and the notes show open, no fold to tap (2026-12-15, task 2547: "I don't like it at all that
    // I need to open some drop down"); each session row opens that session
    sessions,
    h('section', { class: 'group' }, h('h2', {}, 'Notes ', notesCount),
      h('p', { class: 'meta' }, `created ${ago(t.created_at)} · updated ${ago(t.updated_at)}`,
        t.source ? ' · ' : '', sourceLink(t.source)),
      comments,
      h('div', { class: 'add-note' }, comment, addComment)),
  ];
}

// The top of a task in plain words (2026-12-11, task 2407: "I don't know what's happening"): why he asked, where
// it stands (working / waiting on you / done) and, once closed, what came out; while open, the latest news.
const GLANCE = {
  done: { icon: '✅', label: 'Done' },
  dropped: { icon: '✖️', label: 'Dropped' },
  waiting: { icon: '❓', label: 'Waiting on you' },
  mine: { icon: '👤', label: 'Yours, not started' },
};
/** The first sentence of the body's Goal section, else of its first paragraph. @param {string} body */
function whyLine(body) {
  const lines = String(body || '').split('\n');
  // line scans, not one regex: a lazy section match backtracks on long bodies
  const heading = (line) => line.startsWith('##') && /^##\s/.test(line);
  const start = lines.findIndex((line) => /^##\s*Goal\s*$/.test(line));
  const section = start >= 0 ? lines.slice(start + 1) : lines.filter((line) => !line.startsWith('#') || heading(line));
  const end = section.findIndex(heading);
  const block = (end >= 0 ? section.slice(0, end) : section).join('\n').trim();
  // no Goal and nothing before the first section: the first paragraph under any heading
  const text = block || (start < 0 ? lines.filter((line) => !line.startsWith('#')).join('\n').trim() : '');
  const para = text.split(/\n\s*\n/)[0].replace(/\s+/g, ' ').trim();
  return clip(firstSentence(para).replace(/^[-*]\s+/, ''), 220);
}
/** Up to the first . ! or ? that ends the text or comes before a space and a capital (not "e.g. 2026"). @param {string} text */
function firstSentence(text) {
  for (let i = 0; i < text.length; i++) {
    if ('.!?'.includes(text[i]) && (i === text.length - 1 || (text[i + 1] === ' ' && /\p{Lu}/u.test(text[i + 2] || '')))) {
      return text.slice(0, i + 1);
    }
  }
  return text;
}
const clip = (text, max) => (text.length > max ? `${text.slice(0, max - 1).replace(/\s+\S*$/, '')}…` : text);
/** @param {any} t the task as /api/tasks/ID returns it */
function glanceState(t) {
  if (t.status === 'done' || t.status === 'dropped') return { key: t.status, ...GLANCE[t.status] };
  const l = listed(t);
  if (t.waiting_on_him || agentAsks(l)) return { key: 'asks', ...GLANCE.waiting };
  const st = workState(l, t.sessions.filter((s) => s.state).map((s) => ({ ...s, id: s.session_id })));
  if (st.key === 'asks') return { key: 'asks', ...GLANCE.waiting };
  // next_step comes only with the list, not /api/tasks/ID: read it from the list copy, as the home row does
  const step = t.next_step || state.tasks.find((x) => x.id === t.id)?.next_step;
  if (t.status === 'todo' && !withAgent(t) && !(step && !step.mine) && st.key === 'queued') return { key: 'idle', ...GLANCE.mine };
  return { key: st.key, ...WORK[st.key] };
}
/** The note that closed it: the last one written as it closed, else the last note. @param {any} t */
function resultNote(t) {
  const c = t.comments;
  if (!c.length) return null;
  // `tasks done -m` writes its note just before closing: the last one around that moment
  const near = t.closed_at ? c.filter((x) => x.at >= t.closed_at - 120 && x.at <= t.closed_at + 5) : [];
  return near[near.length - 1] || c[c.length - 1];
}
const firstLine = (text) => clip(String(text || '').trim().split('\n')[0], 240);
/** @param {any} t */
function glance(t) {
  const st = glanceState(t);
  const why = whyLine(t.body);
  const closed = t.status === 'done' || t.status === 'dropped';
  const note = closed ? resultNote(t) : t.comments[t.comments.length - 1];
  const line = (label, ...value) => h('div', { class: 'glance-row' }, h('dt', {}, label), h('dd', {}, ...value));
  return h('dl', { class: `glance is-${st.key}` },
    why && line('Why', h('div', { class: 'md', html: markdown(why) })),
    line('State', h('span', { class: `tpill work is-${st.key}` }, h('span', { 'aria-hidden': 'true' }, st.icon), h('span', {}, st.label)),
      closed && t.closed_at ? h('span', { class: 'muted' }, ` ${ago(t.closed_at)}`) : null),
    note && line(closed ? 'Result' : `Latest · ${ago(note.at)}`, h('div', { class: 'md', html: markdown(firstLine(note.text)) })));
}

// Pictures, videos and sounds named in the details show on the task itself, the way a decision card shows
// them (2026-11-24: "why don't I see the screenshot image?"): pictures as a slideshow a tap opens full size,
// videos and sounds play in place.
const MEDIA_URL = /https?:\/\/[^\s<>"'()]+|\/api\/questions\/file\/[\w.-]+/g;
const AUDIO_EXT = /\.(mp3|m4a|wav|ogg|oga|opus|aac|flac)$/i, VIDEO_EXT = /\.(mp4|webm|mov|m4v)$/i;
const IMAGE_EXT = /\.(png|jpe?g|webp|gif|avif)$/i;
function taskMedia(body) {
  const pics = [], videos = [], sounds = [];
  for (const raw of new Set(String(body || '').match(MEDIA_URL) || [])) {
    let end = raw.length;  // without its closing punctuation (a /[.,;:!?]+$/ replace backtracks)
    while (end && '.,;:!?'.includes(raw[end - 1])) end--;
    const url = raw.slice(0, end);
    let path;
    try { path = new URL(url, location.href).pathname; } catch { continue; }
    if (AUDIO_EXT.test(path)) sounds.push(url);
    else if (VIDEO_EXT.test(path)) videos.push(url);
    else if (IMAGE_EXT.test(path) || path.startsWith('/api/questions/file/')) pics.push({ picture: url });
  }
  if (!pics.length && !videos.length && !sounds.length) return h('span', { hidden: true });
  return h('div', { class: 'task-media' },
    pics.length > 0 && h('div', { class: 'see-pics' }, slideshow(pics)),
    ...videos.map((src) => h('video', { class: 'task-video', controls: true, preload: 'metadata', playsinline: true, src })),
    ...sounds.map((src) => h('div', { class: 'see-audio' }, h('audio', { controls: true, preload: 'metadata', src }))));
}

// The decisions this task asked for, open ones answerable right here, the rest one line each.
function taskDecisions(id) {
  const box = h('section', { class: 'group', hidden: true });
  // answering refreshes this section only: the rest of the page may hold a half-typed note or edit
  const fill = () => api(`/api/questions?status=all&limit=50&task=${id}`).then(({ questions }) => {
    if (!questions.length) return;
    const open = questions.filter((q) => q.status === 'open'), done = questions.filter((q) => q.status !== 'open');
    box.replaceChildren(h('h2', {}, 'Decisions ', h('span', { class: 'n' }, questions.length)),
      ...open.map((q) => qCard(q, { onChange: () => { void fill(); void afterAnswer(); }, href: `/decisions#/q/${q.id}` })),
      // replaceChildren prints a bare `false` as text: no answered ones adds nothing
      ...(done.length ? [h('ul', { class: 'linked-list' }, done.map((q) => h('li', {},
        h('a', { href: `/decisions#/q/${q.id}` }, q.question),
        h('span', { class: 'muted' }, q.status === 'answered' ? ` · ✓ ${q.answer}` : ' · no longer needed'))))] : []));
    box.hidden = false;
  }).catch(() => {});
  void fill();
  return box;
}

let taskPoll;
/** Rebuilds the open task's session rows after he answers one of its cards. @type {() => Promise<void>} */
let afterAnswer = async () => {};
/** The open decision cards, fetched now (a failed fetch keeps what is there). */
async function freshQuestions() {
  const q = await api('/api/questions?status=open&limit=200').catch(() => null);
  if (q) state.questions = q.questions;
}

const noteItem = (c) => h('li', {}, h('span', { class: 'meta' }, `${c.author} · ${ago(c.at)}`), h('div', { class: 'md', html: markdown(c.text) }));

function agentBar(t) {
  const handed = withAgent(t);
  const closed = t.status === 'done' || t.status === 'dropped';
  // a run carrying out his answer is working it: the live card says so, no hand-off offer under it
  if ((closed || liveRun(t)) && !handed) return h('span', { hidden: true });
  const st = handed ? agentStatus(listed(t), t.sessions.filter((s) => s.state)) : null;
  const flip = h('button', { class: handed ? '' : 'primary', onclick: async () => {
    flip.disabled = true;
    await (handed ? takeBack(listed(t)) : handToAgent(listed(t)));
    route();
  } }, handed ? 'Take back' : 'Hand to agent');
  return h('div', { class: `agent-bar${handed ? ' on' : ''}` },
    handed ? agentLine(st) : h('span', { class: 'muted' }, `Yours. Hand it to the agent and it works it on ${AGENT_HOME}: a branch and a PR, or a note when it needs you.`),
    !closed && flip);
}

// A session's row on its task: what it is doing in plain words. A card it asked him on Decisions wins over the
// collector's state, so a session waiting on his OK never reads green (2026-12-15, task 2547).
const SESSION_ORDER = { asks: 0, working: 1, waiting: 2 };
/** @param {any} s a linked session as /api/tasks/ID gives it */
function sessionState(s) {
  const q = state.questions.find((x) => x.session_id === s.session_id);
  if (q) return { key: 'asks', cls: 'waiting', text: `Waiting on your answer: ${clip(q.question || '', 90)}` };
  if (s.state === 'working') return { key: 'working', cls: 'working', text: `Working now on ${s.machine}` };
  if (s.state) return { key: 'waiting', cls: 'idle', text: `Paused on ${s.machine}` };
  return { key: 'closed', cls: 'closed', text: 'Closed' };
}
function sessionsSection(t) {
  if (!t.sessions.length) return null;
  const rows = t.sessions.map((s) => ({ s, st: sessionState(s) }))
    .sort((a, b) => (SESSION_ORDER[a.st.key] ?? 3) - (SESSION_ORDER[b.st.key] ?? 3));
  return h('section', { class: 'group' }, h('h2', {}, 'Sessions on it'),
    h('ul', { class: 'tasks sessions' }, rows.map(({ s, st }) => h('li', { class: 'agent' },
      h('a', { class: 'session-link', href: `/usage#/session/${encodeURIComponent(s.session_id)}` },
        h('span', { class: `state ${st.cls}` }),
        h('span', { class: 'body' }, h('span', { class: 'title' }, s.title || 'Agent run'),
          h('span', { class: 'meta' }, h('span', {}, st.text), st.key === 'working' && s.doing && h('span', {}, plainStep(s.doing).label))),
        h('span', { class: 'open', 'aria-hidden': 'true' }, 'Open ›'))))));
}

// A step the collector sent, in plain words with an icon: never a raw command, path or link.
/** @type {[RegExp, string, string][]} */
const COMMANDS = [
  [/\b(unittest|pytest|ruff|tsc|npm (run )?(test|check|lint)|scripts\/check)\b/, '🧪', 'Running the checks'],
  [/\bshot\b|screenshot/, '📸', 'Taking a screenshot'],
  [/\bgit (commit|push)\b/, '📦', 'Saving the work'],
  [/\bgit\b/, '🌿', 'Looking at the code history'],
  [/\btasks\b/, '🗂️', 'Updating the task'],
  [/\bssh\b|systemctl/, '🖥️', 'Working on a server'],
  [/\bcurl\b/, '🌐', 'Asking a service'],
  [/./, '🔍', 'Looking through the code'],
];
/** @type {[RegExp, string][]} */
const SAID_ICONS = [
  [/screenshot|shot\b/i, '📸'], [/\btests?\b|check/i, '🧪'], [/commit|push|merge/i, '📦'], [/deploy|restart|live/i, '🚀'],
];
function plainStep(text, said = false) {
  const t = String(text || '').trim();
  if (said) return { icon: '💬', label: t, said: true };
  if (t.startsWith('$ ')) { const [, icon, label] = COMMANDS.find(([re]) => re.test(t)); return { icon, label }; }
  if (t === 'Reading your message') return { icon: '📨', label: 'Reading your answer' };
  if (/^(Editing|Writing) /.test(t)) return { icon: '✏️', label: 'Changing the code' };
  if (/^Reading \S+\.\w{1,5}$|^Reading a file$/.test(t)) return { icon: '📖', label: 'Reading the code' };
  if (/^Reading /.test(t)) return { icon: '🌐', label: 'Reading a web page' };
  if (/^Searching the web/.test(t)) return { icon: '🌐', label: 'Searching the web' };
  if (/^(Searching for|Looking for) /.test(t)) return { icon: '🔍', label: 'Looking through the code' };
  if (/^Delegating/.test(t)) return { icon: '🤝', label: 'Handing a part to a helper' };
  if (/^Planning/.test(t)) return { icon: '🗒️', label: 'Planning the next steps' };
  if (/^Using /.test(t)) return { icon: '🧰', label: t };
  // the agent's own words for a command (its description)
  const hit = SAID_ICONS.find(([re]) => re.test(t));
  return { icon: hit ? hit[1] : '⚙️', label: t };
}

// The run working this task right now, on top of the page: which step of the plan it is on, what it does
// this moment in plain words, and what it did before (each kind once, with a count), so a run nobody
// started by hand can be watched as it works.
const liveRun = (t) => t.sessions.filter((x) => x.state === 'working').sort((a, b) => (b.last || 0) - (a.last || 0))[0];
function liveCard(t) {
  // a closed task has no run on it: its linked session may be busy with other work (a "Decide:" task showed it)
  const s = t.status === 'done' || t.status === 'dropped' ? undefined : liveRun(t);
  if (!s) return h('span', { hidden: true });
  const [now, ...before] = [...(s.steps || [])].reverse().map((x) => ({ ...plainStep(x.text, x.said), at: x.at }));
  const head = now || plainStep(s.doing || 'Working');
  const past = [];
  for (const x of before) {
    const seen = past.find((p) => p.label === x.label);
    if (seen) seen.n += 1; else past.push({ ...x, n: 1 });
  }
  const step = t.step && t.plan && t.plan[t.step - 1];
  return h('section', { class: 'live-run' },
    h('div', { class: 'live-head' }, h('span', { class: 'pulse' }), h('b', {}, 'Working on it now'),
      step && h('span', { class: 'live-where' }, `Step ${t.step} of ${t.plan.length}`)),
    step && h('p', { class: 'live-plan' }, step.label),
    h('div', { class: 'live-now' }, h('span', { class: 'live-ico' }, head.icon), h('span', {}, head.label)),
    past.length > 0 && h('ol', { class: 'live-steps' }, h('li', { class: 'live-before' }, 'Before that'),
      past.slice(0, 4).map((x) => h('li', {},
        h('span', { class: 'live-ico' }, x.icon), h('span', { class: 'live-label' }, x.label),
        x.n > 1 && h('span', { class: 'live-n' }, `×${x.n}`),
        x.at && h('span', { class: 'live-ago' }, ago(x.at))))));
}

// ------------------------------------------------------------------ routing + render

function current() {
  const [, view, ...rest] = (location.hash || '#/now').slice(1).split('/');
  return { view: view || 'now', arg: decodeURIComponent(rest.join('/')) };
}

let renderSeq = 0;
async function render() {
  const { view, arg } = current();
  for (const a of document.querySelectorAll('#tabs a')) a.classList.toggle('on', /** @type {HTMLElement} */ (a).dataset.view === view);
  document.body.classList.toggle('on-task', view === 'task' || view === 'triage');
  const stale = state.tasks.filter((t) => isStale(t) && !withAgent(t) && !agentAsks(t)).length;
  $('stale-count').textContent = stale ? String(stale) : '';
  document.title = 'Beacon · Tasks';
  if (view !== 'triage') triageKeys = {};
  if (!state.loaded && !['task', 'search'].includes(view)) return;
  const seq = ++renderSeq;
  let nodes;
  if (view === 'backlog') nodes = viewBacklog(arg);
  else if (view === 'triage') nodes = viewTriage(arg);
  else if (view === 'task') nodes = await viewTask(Number(arg));
  else if (view === 'search') nodes = await viewSearch(arg);
  else nodes = viewHome();
  if (seq !== renderSeq) return;  // a newer render started while this one waited
  $('view').replaceChildren(...[nodes].flat(3).filter(Boolean));
}

const OLD_LINKS = { projects: '#/backlog', project: '#/backlog/', stale: '#/triage', now: null };

function route() {
  const old = current();
  if (OLD_LINKS[old.view] !== undefined && OLD_LINKS[old.view]) {
    history.replaceState(null, '', OLD_LINKS[old.view] + (old.view === 'project' ? encodeURIComponent(old.arg) : ''));
  }
  const { view, arg } = current();
  if (view === 'search') {
    if (document.activeElement !== $('search')) /** @type {HTMLInputElement} */ ($('search')).value = arg;
  } else /** @type {HTMLInputElement} */ ($('search')).value = '';
  if (view === 'new') { history.replaceState(null, '', '#/now'); $('capture-text').focus(); }
  window.scrollTo(0, 0);
  void render();
}

function renderProjects() {
  $('project-list').replaceChildren(...state.projects.map((p) => h('option', { value: p.project })));
}

// ------------------------------------------------------------------ capture

function autoGrow(el) {
  el.style.height = 'auto';
  el.style.height = `${Math.min(el.scrollHeight, 320)}px`;
}

function remembered(key, fallback) {
  try { return localStorage.getItem(key) || fallback; } catch { return fallback; }
}
function remember(key, value) {
  try { localStorage.setItem(key, value); } catch { /* private mode: just not remembered */ }
}

// One line does it all: "Call the plumber #house-cleanup !1 tomorrow 14:00". The words for
// project, priority and day come out of the title and show as chips while he types.
// Full day names only: "po", "ne", "so", "sun" are everyday words in a title.
const WEEKDAYS = [['sunday', 'neděle', 'nedele', 'v neděli'], ['monday', 'mon', 'pondělí', 'pondeli'], ['tuesday', 'tue', 'úterý', 'utery'],
  ['wednesday', 'wed', 'středa', 'streda', 've středu'], ['thursday', 'thu', 'čtvrtek', 'ctvrtek'], ['friday', 'fri', 'pátek', 'patek'],
  ['saturday', 'sobota', 'v sobotu']];
const DAY_WORDS = { today: 0, dnes: 0, tomorrow: 1, tmrw: 1, zítra: 1, zitra: 1, 'next week': 7, 'příští týden': 7, 'pristi tyden': 7 };

function dayFor(word) {
  const w = word.toLowerCase();
  if (w in DAY_WORDS) return pragueToday(DAY_WORDS[w]);
  const wd = WEEKDAYS.findIndex((names) => names.includes(w));
  if (wd >= 0) {
    const now = new Date(pragueToday() + 'T12:00Z').getUTCDay();
    return pragueToday(((wd - now + 7) % 7) || 7);
  }
  let m = w.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (m) return w;
  m = w.match(/^(\d{1,2})\.\s?(\d{1,2})\.(\d{4})?$/);  // 24.12. or 24.12.2026
  if (m && +m[1] >= 1 && +m[1] <= 31 && +m[2] >= 1 && +m[2] <= 12) {
    const today = pragueToday();
    let iso = `${m[3] || today.slice(0, 4)}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`;
    if (!m[3] && iso < today) iso = `${Number(today.slice(0, 4)) + 1}${iso.slice(4)}`;
    return iso;
  }
  return null;
}

function parseCapture(text) {
  const [first, ...rest] = text.split('\n');
  const out = { project: null, priority: null, day: null, time: null };
  let title = ' ' + first + ' ';
  // two-word day phrases first, then single tokens
  title = title.replace(/\s(next week|příští týden|pristi tyden|v neděli|v nedeli|v sobotu|ve středu|ve stredu)(?=\s)/i, (all, w) => { out.day = dayFor(w); return ' '; });
  title = title.replace(/\s(\S+)(?=\s)/g, (all, w) => {
    let m;
    if ((m = w.match(/^#([\w.-]+)$/u)) && !out.project) {
      const known = state.projects.find((p) => p.project.toLowerCase() === m[1].toLowerCase());
      out.project = known ? known.project : m[1];
      return ' ';
    }
    if ((m = w.match(/^!([1-4])$/)) && !out.priority) { out.priority = Number(m[1]); return ' '; }
    if (/^\d{1,2}:\d{2}$/.test(w) && !out.time) { out.time = w.padStart(5, '0'); return ' '; }
    const d = !out.day && dayFor(w);
    if (d) { out.day = d; return ' '; }
    return all;
  });
  out.text = [title.replace(/\s+/g, ' ').trim(), ...rest].join('\n').trim();
  out.project = out.project || (current().view === 'backlog' && current().arg) || null;
  return out;
}

function renderParsed() {
  const text = /** @type {HTMLInputElement} */ ($('capture-text')).value;
  const p = parseCapture(text);
  const due = p.day && dueLabel(p.day + (p.time ? 'T' + p.time : ''));
  $('capture-chips').replaceChildren(...(text.trim() ? [
    h('span', { class: 'cchip' }, 'in ', h('b', {}, p.project || 'personal')),
    due && h('span', { class: 'cchip' }, 'due ', h('b', {}, due.text)),
    p.priority && h('span', { class: `cchip prio${p.priority}` }, h('b', {}, PRIORITY[p.priority])),
  ] : [h('span', { class: 'hint' }, 'Type, then add ', h('code', {}, '#project'), ' ', h('code', {}, '!1'), ' ', h('code', {}, 'tomorrow'), ' if you like')]).filter(Boolean));
}

async function capture(e) {
  e.preventDefault();
  const p = parseCapture(/** @type {HTMLInputElement} */ ($('capture-text')).value.trim());
  if (!p.text) return;
  const body = { body: p.text, project: p.project || undefined };
  if (p.priority) body.priority = p.priority;
  if (p.day) body.due = p.day + (p.time ? 'T' + p.time : '');
  const btn = e.target.querySelector('button[type=submit]');
  btn.disabled = true;
  try {
    const t = listed(await api('/api/tasks', body));
    /** @type {HTMLInputElement} */ ($('capture-text')).value = '';
    autoGrow($('capture-text'));
    renderParsed();
    state.tasks.unshift(t);
    if (!state.projects.some((x) => x.project === t.project)) {
      state.projects.push({ project: t.project, open: 1 });
      renderProjects();
    }
    toast(`Added to ${t.project}: ${t.title}`, () => save(t.id, { status: 'dropped' }));
    showError(null);
    void render();
  } catch (err) {
    showError(err);
  } finally {
    btn.disabled = false;
  }
}

// ------------------------------------------------------------------ boot

$('capture').addEventListener('submit', capture);
$('capture-text').addEventListener('input', (e) => { autoGrow(e.target); renderParsed(); });
$('capture-text').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); /** @type {HTMLFormElement} */ ($('capture')).requestSubmit(); }
});
renderParsed();

let searchTimer;
$('search').addEventListener('input', (e) => {
  clearTimeout(searchTimer);
  const q = /** @type {HTMLInputElement} */ (e.target).value.trim();
  searchTimer = setTimeout(() => {
    const hash = q ? `#/search/${encodeURIComponent(q)}` : '#/now';
    if (location.hash === hash) void render(); else location.hash = hash;
  }, 250);
});
$('search').addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && /** @type {HTMLInputElement} */ ($('search')).value) { e.stopPropagation(); /** @type {HTMLInputElement} */ ($('search')).value = ''; location.hash = '#/now'; }
});
document.addEventListener('keydown', (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if (e.key === 'Escape') { closeMenu(); if (typing) /** @type {HTMLElement} */ (document.activeElement).blur(); return; }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === '/') { e.preventDefault(); $('search').focus(); }
  if (e.key === 'n' && current().view !== 'triage') { e.preventDefault(); $('capture-text').focus(); return; }
  if (triageKeys[e.key]) { e.preventDefault(); triageKeys[e.key](); }
});

window.addEventListener('hashchange', route);
document.addEventListener('visibilitychange', () => { if (!document.hidden) void load(); });
setInterval(() => { if (!document.hidden && !document.activeElement?.matches('textarea, input')) void load(); }, 30000);
if (location.pathname === '/new') { history.replaceState(null, '', '/#/now'); setTimeout(() => $('capture-text').focus(), 0); }
// paint the last snapshot at once (a few seconds old at most), then the fresh data
const last = snap.get('tasks');
if (last) { try { take(last); renderProjects(); } catch { /* an old shape: wait for fresh data */ } }
route();
listLoad = load();

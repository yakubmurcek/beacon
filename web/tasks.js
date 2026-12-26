// Tasks: the hub's task list (docs/specs/2026-10-06-tasks-design.md). Plain JS, no build.
// Views by hash: #/now (home), #/later (Up next), #/backlog[/<project>], #/triage[/stale|high], #/task/<id>, #/search/<q>.
// Old links (#/projects, #/project/<name>, #/stale) land on their new homes.
import { $, ago, api, closeMenu, date, DAY, dayLong, h, isoDay, keepFresh, markdown, openMenu, pragueToday, setDecisionsBadge, shape, showError, snap, toast } from './shared.js';
import { pname, projChip, projectColor, shortTitle } from './names.js';
import { qCard, slideshow } from './qcards.js';
import './viewer.js';
import { mountMoves } from './moves.js';
import { shownValue } from './outcomes.js';
import { projectLink } from './project-parts.js';
import { dueOf, parseCapture } from './tasks-capture.js';

mountMoves('tasks');  // the page's next moves, one tap away (hub/moves.py)

const PRIORITY = { 1: 'urgent', 2: 'high', 3: 'normal', 4: 'low' };
const STALE_DAYS = 14;

/** @type {{ tasks: any[], live: any[], projects: any[], questions: any[], agentPickup: number | null, loaded: boolean, flow: any[], done: any[], outcomes?: any, sig?: string | null }} */
const state = { tasks: [], live: [], projects: [], questions: [], agentPickup: null, loaded: false, flow: [], done: [] };
/** @type {Promise<void> | null} the page's first load of the list */
let listLoad = null;

// The agent: a task tagged `claude` (his go-ahead) waits for the task agent on its home machine
// (client/task-agent), which claims it, links its session and works it to a PR.
const AGENT_TAG = 'claude';
const AGENT_HOME = window.BEACON.hub.agent_home;
const PR_URL = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+/;

// ------------------------------------------------------------------ helpers (the shared ones: shared.js)

function dueLabel(due) {
  if (!due) return null;
  const day = due.slice(0, 10), time = due.slice(11);
  const today = pragueToday();
  let word;
  if (day < today) {  // how late, not a date to count from; the day itself is one hover away (dueChip)
    const n = Math.round((Date.parse(today) - Date.parse(day)) / 864e5);
    return { text: `${n} ${n === 1 ? 'day' : 'days'} late`, overdue: true, today: false, when: `Was due ${dayLong(day)}${time ? ` ${time}` : ''}` };
  }
  else if (day === today) word = 'today';
  else if (day === pragueToday(1)) word = 'tomorrow';
  else word = dayLong(day);
  return { text: time ? `${word} ${time}` : word, overdue: false, today: day === today, when: null };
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

function take([t, live, p, q, out, done, flow]) {
  state.tasks = t.tasks;
  state.outcomes = out || null;
  state.done = done ? done.tasks : [];
  state.flow = flow ? flow.days : [];
  state.agentPickup = t.agent_pickup ?? null;
  state.questions = q ? q.questions : [];
  state.live = live ? live.machines.flatMap((m) => m.sessions) : [];
  state.projects = p.projects;
  state.loaded = true;
}

/** Writes started and ended: a read that overlapped one may hold the list from before it. */
let writes = 0;
/** @template T @param {Promise<T>} sent @returns {Promise<T>} */
function writing(sent) {
  writes++;
  return sent.finally(() => { writes++; });
}

const readAll = () => Promise.all([api('/api/tasks?status=open&limit=2000&brief=1'), api('/api/live').catch(() => null),
      api('/api/tasks/projects'), api('/api/questions?status=open&limit=200').catch(() => null),
      api('/api/outcomes').catch(() => null), api('/api/tasks?status=done&limit=300&brief=rows').catch(() => null),
      api('/api/tasks/flow?days=14').catch(() => null)]);

async function load() {
  try {
    let got, seen;
    // a done ticked while this read was on its way must not come back for one refresh: read again after it
    for (let tries = 0; tries < 3; tries++) {
      seen = writes;
      got = await readAll();
      if (seen === writes) break;
    }
    if (seen !== writes && state.loaded) return;  // he is writing faster than the hub answers: the next poll has it
    take(got);
    snap.set('tasks', got);
    if (got[3]) setDecisionsBadge(Number(got[3].on_him) || 0);
    showError(null);
  } catch (e) {
    showError(e);
  }
  // A poll that brought nothing new leaves the page alone: open folds, scroll and focus stay (no blink).
  const sig = JSON.stringify([state.tasks, state.projects, state.outcomes?.collected_at, state.done.length, state.flow, state.agentPickup, state.questions.map((q) => [q.id, q.updated_at]),
    state.live.map((x) => [x.id, x.state, x.project]), Math.floor(Date.now() / 60000)]);  // "touched 5 min ago" moves once a minute
  if (sig === state.sig) return;
  state.sig = sig;
  renderProjects();
  // never under an open editor or a half-typed answer or note
  if (!editing() && !document.activeElement?.matches('.answer-own input, .tk-note-in, #task-search')) {
    void render();
    if (panel.task && current().view === 'task') void openPanel(panel.id, true);  // an open task follows the list: its card was answered
  } else state.sig = null;
}

/** One change to a task. `undo`: { text, fields, after? } offers the way back. Closing a task withdraws its open cards
 * (hub), so the undo of a close opens those again. */
async function save(id, fields, undo) {
  const closing = fields.status === 'done' || fields.status === 'dropped';
  const cards = closing ? state.questions.filter((q) => q.task_id === id).map((q) => q.id) : [];
  try {
    const t = listed(await writing(api(`/api/tasks/${id}`, fields)));
    const held = fields.status === 'done' && t.status !== 'done';  // done means merged (hub/tasks.py update)
    const i = state.tasks.findIndex((x) => x.id === id);
    if (t.status === 'todo' || t.status === 'doing') {
      if (i >= 0) state.tasks[i] = t; else state.tasks.unshift(t);
    } else if (i >= 0) state.tasks.splice(i, 1);
    if (undo) toast(held ? 'Not done yet: it closes by itself when its PR merges' : undo.text, async () => {
      await save(id, undo.fields);
      undo.after?.();
      if (!held) await reopenCards(cards);
    });
    else if (held) toast('Not done yet: it closes by itself when its PR merges');
    // The task editor updates its own fields; rebuilding it would throw away a half-typed edit.
    if (!editing()) void render();
    if (panel.id === id && current().view === 'task') void openPanel(id, true);
    return t;
  } catch (e) {
    showError(e);
    if (!editing()) void render();  // the card that was sliding away comes back
  }
}

/** Opens the cards a closed task withdrew; one he answered meanwhile on another device keeps its answer. @param {number[]} ids */
async function reopenCards(ids) {
  for (const id of ids) {
    try { await writing(api(`/api/questions/${id}/reopen`, { withdrawn: true })); } catch (e) { showError(e); }
  }
  if (ids.length) void load();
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

// What the agent is doing with a task: from its linked sessions that are live right now
// (`live`: session objects with state, machine, doing) and its latest note.
function agentStatus(t, live) {
  // a run working it wins over a later one waiting, so this line agrees with the page's State (task 2407)
  const s = live.find((x) => x.state === 'working') || [...live].sort((a, b) => (b.last || 0) - (a.last || 0))[0];
  const pr = t.last_note && (t.last_note.text.match(PR_URL) || [])[0];
  if (t.status === 'todo') return stuck(t) ? { cls: 'queued stuck', text: stuckText(t) } : { cls: 'queued', text: `Queued: the agent on ${AGENT_HOME} picks it up within a minute` };
  if (s && s.state === 'working') return { cls: 'working', text: `Working on ${s.machine}${s.doing ? ` · ${s.doing}` : ''}` };
  if (pr) return { cls: 'review', text: 'PR open, not merged yet', link: pr };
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

const handToAgent = (t) => save(t.id, { tags: [...new Set([...t.tags.filter((x) => x !== 'parked'), AGENT_TAG])], status: 'todo' },
  { text: `Handed to the agent: ${t.title}`, fields: { tags: t.tags, status: t.status } });
// back to todo as well: a started task without the tag still counts as an agent's (whose)
// (one that waits for its merge stays started: a new status would end that hold, and the merge would not close it)
const takeBack = (t) => {
  const held = t.tags.includes('awaiting-merge');
  return save(t.id, { tags: t.tags.filter((x) => x !== AGENT_TAG), ...(held ? {} : { status: 'todo' }) },
    { text: `Back with you: ${t.title}`, fields: { tags: t.tags, ...(held ? {} : { status: t.status }) } });
};

// ------------------------------------------------------------------ rows

function taskMenu(t) {
  const items = [
    withAgent(t) ? ['Take back from the agent', () => takeBack(t)] : ['Hand to the agent', () => handToAgent(t)],
    '-',
    [t.status === 'doing' ? 'Back to to do' : 'Start (doing)', () => save(t.id, { status: t.status === 'doing' ? 'todo' : 'doing' })],
    ['Snooze to tomorrow', () => snooze(t, 1, 'Snoozed to tomorrow')],
    ['Snooze a week', () => snooze(t, 7, 'Snoozed a week')],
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

/** The same task another day, at the hour it had. */
const movedTo = (t, days) => pragueToday(days) + (t.due || '').slice(10);
const snooze = (t, days, text) => save(t.id, { due: movedTo(t, days) }, { text, fields: { due: t.due } });
const done = (t) => save(t.id, { status: 'done' }, { text: `Done: ${t.title}`, fields: { status: t.status } });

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

// Due as a pill with an icon, red when late, so the line reads at a glance, not as three plain words.
const duePill = (due) => due && h('span', { class: `tpill due${due.overdue ? ' overdue' : due.today ? ' today' : ''}` },
  `${due.overdue ? '⚠️' : '📅'} ${due.text.charAt(0).toUpperCase() + due.text.slice(1)}`);

// ------------------------------------------------------------------ the board (#/now): his moves left, his numbers right

// The 2026-12-21 redesign (the Tasks board he shaped in the design canvas): "Your move" on the left, an Up next card
// for his first move and the rest under Then; on the right Today's goal, Your moves (a bar and chips per project
// that filter the list), Agents on it (a dot per agent task), Your week and Done vs new. The page itself never
// scrolls on a desktop, only the list does (his words: "literally everything scrolls ... even the top bar").
// A task opens in a panel the same width as the right column ("always unified"); a tap elsewhere closes it.
const board = { project: null, week: null, bar: null, drawn: '', rows: 10, enter: false, goalDraft: '', goalBusy: false };
const TOP_PROJECTS = 5;
const OTHER = '_other';

/** His moves, the agents' tasks and the ones whose day passed, from one pass over the open tasks. */
function piles(today = pragueToday()) {
  const pile = { mine: [], agents: [], later: [], late: [] };
  for (const t of state.tasks) { const w = whose(t, today); if (pile[w]) pile[w].push(t); }
  pile.mine.sort(mineOrder);
  pile.later.sort(byUrgency);
  return pile;
}
const isLate = (t, today = pragueToday()) => Boolean(t.due) && t.due.slice(0, 10) < today;

/** The projects with the most of his moves (the bar's segments and chips), the rest as one "Other". */
function topProjects(mine) {
  const n = new Map();
  for (const t of mine) n.set(t.project, (n.get(t.project) || 0) + 1);
  const all = [...n].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const top = all.slice(0, all.length > TOP_PROJECTS + 1 ? TOP_PROJECTS : TOP_PROJECTS + 1);
  const rest = all.slice(top.length).reduce((sum, [, k]) => sum + k, 0);
  return [...top.map(([p, k]) => ({ p, n: k })), ...(rest ? [{ p: OTHER, n: rest }] : [])];
}
const topSet = (mine) => new Set(topProjects(mine).map((x) => x.p));
const inFilter = (t, top) => !board.project || (board.project === OTHER ? !top.has(t.project) : t.project === board.project);
const filterName = (p) => (p === OTHER ? 'Other' : pname(p) || 'Personal');
const filterColor = (p) => (p === OTHER ? 'var(--other)' : projectColor(p));
function setFilter(p) {
  board.project = board.project === p ? null : p;
  board.rows = 10;
  drawBoard(true);
  if (current().view === 'task') location.hash = '#/now';
}

// Small line icons for chips and links (an icon plus a word, never a bare word).
const ICONS = {
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z"/>',
  broom: '<path d="M14 4 20 10M4 20l7-7M9 11l4 4-3 5-6-6z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  dots: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  bot: '<rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 4v4M9 13h.01M15 13h.01"/>',
  back: '<path d="M15 6l-6 6 6 6"/>',
  play: '<path d="M8 5v14l11-7z"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>',
};
/** @param {keyof typeof ICONS} name */
const icon = (name) => h('svg', { svg: true, class: 'tk-ic', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '2',
  'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', html: ICONS[name] });

/** "27 days late", "Today 14:00", "Tomorrow", "Fri 24 Dec" as a chip, red when its day passed. */
function dueChip(t) {
  const due = dueLabel(t.due);
  if (!due) return null;
  return h('span', { class: `tk-due${due.overdue ? ' late' : due.today ? ' today' : ''}`, title: due.when }, due.text.charAt(0).toUpperCase() + due.text.slice(1));
}
// "#claude" is the switch that lets an agent take it, not a word for him: the card's state says who has it
const tagChips = (t) => t.tags.filter((x) => x !== 'goal' && x !== AGENT_TAG).map((x) => h('span', { class: 'tk-tag' }, `#${x}`));
const prioChip = (t) => t.priority && t.priority <= 2 && h('span', { class: `tk-prio p${t.priority}` }, `▲ ${PRIORITY[t.priority]}`);

/** Done with a beat of motion first: the row or card says it went, then the list closes over it. */
function doneSoon(t, el) {
  el?.classList.add('going');
  board.enter = true;  // the next card slides in
  setTimeout(() => done(t), matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 340);
}

function boardHead(pile) {
  const lateN = pile.mine.filter((t) => isLate(t)).length;
  const now = new Date();
  return [
    h('div', { class: 'tk-title' }, h('div', { class: 'tk-lab' }, `${date(now, { weekday: 'long' })} · ${date(now, { day: 'numeric', month: 'long' })}`),
      h('h1', {}, 'Your move')),
    h('div', { class: 'tk-counts' }, h('b', {}, String(pile.mine.length)), pile.mine.length === 1 ? ' task for you' : ' tasks for you',
      lateN > 0 && [' · ', h('b', { class: 'late' }, String(lateN)), ' late']),
  ];
}

// His first move, big but one line (2026-12-21: "maybe it could be at least fit like one line"): the task, the step
// he does under it, and Done / Tomorrow / Details.
function upNext(t) {
  const step = moveText(t), title = shortTitle(t);
  const card = h('article', { class: `tk-hero${board.enter ? ' enter' : ''}`, style: `--pc:${projectColor(t.project)}`, 'data-id': t.id },
    h('div', { class: 'tk-hero-top' }, projChip(t.project), dueChip(t), prioChip(t), h('span', { class: 'tk-lab' }, 'Up next')),
    h('a', { class: 'tk-hero-title', href: `#/task/${t.id}`, title }, title),
    saysMore(step, title) && h('p', { class: 'tk-hero-step' }, step),
    h('div', { class: 'tk-hero-actions' },
      h('button', { class: 'tk-btn pri', onclick: () => doneSoon(t, card) }, icon('check'), 'Done'),
      h('button', { class: 'tk-btn soft', onclick: () => { card.classList.add('going'); board.enter = true; setTimeout(() => snooze(t, 1, 'Moved to tomorrow'), 340); } }, 'Tomorrow'),
      h('a', { class: 'tk-btn soft', href: `#/task/${t.id}` }, 'Details')));
  return card;
}

/** A first step cut from the title says the title twice. @param {string} step @param {string} title */
const saysMore = (step, title) => !!step && !title.toLowerCase().startsWith(step.replace(/[…. ]+$/, '').toLowerCase());

function taskRow(t, i, opts = {}) {
  const step = moveText(t), title = shortTitle(t);
  const st = opts.agent ? workState(t, liveFor(t)) : null;
  const row = h('div', { class: `tk-row${t.id === openId() ? ' on' : ''}`, style: `--pc:${projectColor(t.project)};--i:${Math.min(i, 12)}`, 'data-id': t.id },
    opts.agent ? h('span', { class: `tk-state is-${st.key}`, title: WORK[st.key].label })
      : h('button', { class: 'tk-tick', 'aria-label': `Done: ${title}`, onclick: () => doneSoon(t, row) }, icon('check')),
    h('a', { class: 'tk-rbody', href: `#/task/${t.id}` },
      h('span', { class: 'tk-rt', title }, title),
      opts.agent ? h('span', { class: 'tk-rs' }, WORK[st.key].label) : saysMore(step, title) && h('span', { class: 'tk-rs' }, step),
      h('span', { class: 'tk-meta' }, projChip(t.project), dueChip(t), prioChip(t), ...tagChips(t))));
  return row;
}

function divider(label, ...right) {
  return h('div', { class: 'tk-divider' }, h('span', { class: 'tk-lab' }, label), h('span', { class: 'tk-rule' }), ...right);
}

/** The links to every other view (by project, ideas, clean up, the ones whose day passed): the board's way out. */
function boardJumps(pile) {
  const open = state.tasks.filter((t) => !isAside(t)).length;
  const ideas = state.tasks.filter(isIdea).length;
  const stale = state.tasks.filter((t) => isStale(t) && !isIdea(t) && !withAgent(t) && !agentAsks(t)).length;
  const link = (href, ic, label, n) => h('a', { class: 'tk-jump', href }, icon(ic), h('span', {}, label), n != null && h('b', {}, String(n)));
  return h('nav', { class: 'tk-jumps', 'aria-label': 'More views' },
    pile.later.length > 0 && link('#/later', 'list', 'Up next', pile.later.length),
    link('#/backlog', 'folder', 'All by project', open),
    pile.late.length > 0 && link('#/triage/late', 'clock', 'Day passed', pile.late.length),
    stale > 0 && link('#/triage', 'broom', 'Clean up', stale),
    ideas > 0 && link('#/backlog', 'bulb', 'Ideas', ideas),
    link('#/search/', 'search', 'Search', null));
}

function boardList(pile) {
  const top = topSet(pile.mine);
  const mine = pile.mine.filter((t) => !isGoal(t) && inFilter(t, top));
  const [hero, ...rest] = mine;
  const shown = rest.slice(0, board.rows);
  const agents = board.project ? pile.agents.filter((t) => inFilter(t, top)) : [];
  const chip = board.project && h('button', { class: 'tk-fchip', style: `--pc:${filterColor(board.project)}`, onclick: () => setFilter(board.project),
    'aria-label': `Show every project, not only ${filterName(board.project)}` }, h('i', {}), filterName(board.project), icon('x'));
  return [
    hero ? upNext(hero) : h('section', { class: 'tk-clear' }, h('span', { class: 'tk-clear-ic' }, icon('check')),
      h('div', {}, h('b', {}, board.project ? `Nothing from ${filterName(board.project)} on you` : 'Nothing on you'),
        h('span', {}, pile.agents.length ? 'The agents have it.' : 'All clear.'))),
    (rest.length > 0 || chip) && divider('Then', chip, h('span', { class: 'tk-more' }, rest.length ? `${rest.length} more` : 'nothing more')),
    h('div', { class: 'tk-list' }, shown.map((t, i) => taskRow(t, i))),
    rest.length > shown.length && h('button', { class: 'tk-showmore', onclick: () => { board.rows += 30; drawBoard(false); } },
      `Show ${Math.min(30, rest.length - shown.length)} more`),
    agents.length > 0 && [divider(`Agents on ${filterName(board.project)}`, h('span', { class: 'tk-more' }, String(agents.length))),
      h('div', { class: 'tk-list' }, agents.slice(0, 12).map((t, i) => taskRow(t, i, { agent: true })))],
    boardJumps(pile),
  ];
}

// ---- the right column

function goalTile(today) {
  const goal = state.tasks.filter(isGoal).sort((a, b) => (a.due || '9').localeCompare(b.due || '9') || a.id - b.id)[0];
  if (goal) {
    const tile = h('div', { class: `tk-goal set${isLate(goal, today) ? ' late' : ''}`, style: `--pc:${projectColor(goal.project)}` },
      icon('target'), h('span', { class: 'tk-goal-txt' }, h('b', {}, "Today's goal"), ' · ', h('a', { href: `#/task/${goal.id}` }, shortTitle(goal))),
      h('button', { class: 'tk-tick', 'aria-label': `Done: ${shortTitle(goal)}`, onclick: () => doneSoon(goal, tile) }, icon('check')));
    return tile;
  }
  const input = h('input', { type: 'text', name: 'goal', 'aria-label': "Today's goal", autocomplete: 'off', placeholder: 'what will a user get?', value: board.goalDraft,
    oninput: (e) => { board.goalDraft = e.target.value; } });
  const submit = async (e) => {
    e.preventDefault();
    const p = parsed(/** @type {HTMLInputElement} */ (input).value.trim());
    if (!p.text || board.goalBusy) return;  // a second Enter while the first is on its way made two goals
    board.goalBusy = true;
    try {
      const due = dueOf(p) || today;  // "… friday" sets its own day, as in Add a task
      state.tasks.unshift(listed(await writing(api('/api/tasks', { body: p.text, project: p.project || undefined, tags: ['goal'], due,
        ...(p.priority ? { priority: p.priority } : {}) }))));
      board.goalDraft = '';
      showError(null);
      void render();
    } catch (err) { showError(err); } finally { board.goalBusy = false; }
  };
  return h('form', { class: 'tk-goal', onsubmit: submit }, icon('target'), h('b', {}, "Today's goal"), h('span', { class: 'tk-goal-sep' }, '·'), input);
}

function waitingTile(pile) {
  const segs = topProjects(pile.mine);
  if (!segs.length) return null;  // nothing of his is open: no project to tap
  const cls = (p) => (board.project === p ? ' on' : board.project ? ' dim' : '');
  return h('section', { class: 'tk-tile wide' },
    h('div', { class: 'tk-tile-head' }, h('span', { class: 'tk-lab' }, 'By project'),
      h('span', { class: 'tk-pk' }, board.project ? `Showing ${filterName(board.project)} · tap again for all` : 'Tap a project to filter your list')),  // how many in all, and how many late, stand beside "Your move"
    h('div', { class: 'tk-stack', role: 'presentation' }, segs.map((x) => h('span', { class: cls(x.p).trim(),
      style: `--pc:${filterColor(x.p)};flex:${x.n}`, title: `${filterName(x.p)}: ${x.n}`, onclick: () => setFilter(x.p) }))),
    h('div', { class: 'tk-legend' }, segs.map((x) => h('button', { class: `tk-lg${cls(x.p)}`, style: `--pc:${filterColor(x.p)}`,
      'aria-pressed': board.project === x.p ? 'true' : 'false', onclick: () => setFilter(x.p) }, h('i', {}), filterName(x.p), h('b', {}, String(x.n))))));
}

const AGENT_NAMES = 4;
function agentsTile(pile) {
  const rows = pile.agents.map((t) => ({ t, live: workState(t, liveFor(t)).key === 'working' }));
  const by = new Map();
  for (const r of rows) (by.get(r.t.project) || by.set(r.t.project, []).get(r.t.project)).push(r);
  const groups = [...by].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  const live = rows.filter((r) => r.live).length;
  const top = topSet(pile.mine);
  const pickedN = board.project ? rows.filter((r) => inFilter(r.t, top)).length : 0;
  let i = 0;
  return h('section', { class: 'tk-tile' },
    h('div', { class: 'tk-tile-head' }, h('span', { class: 'tk-lab' }, 'Agents on it'), h('a', { class: 'tk-pk link', href: '#/backlog' }, 'All →')),
    h('div', { class: 'tk-bigline' }, h('span', { class: 'tk-big accent' }, String(rows.length)),
      h('span', {}, 'tasks', live > 0 && [' · ', h('span', { class: 'hi' }, `${live} live now`)])),
    rows.length > 0 && h('div', { class: 'tk-dots', role: 'img', 'aria-label': `${rows.length} agent tasks in ${groups.length} projects, ${live} working now` },
      groups.flatMap(([p, rs]) => [...rs].sort((a, b) => Number(b.live) - Number(a.live)).map((r) => h('i', {
        class: `${r.live ? 'live' : ''}${board.project && !inFilter(r.t, top) ? ' dim' : ''}`.trim(), style: `--pc:${projectColor(p)};--i:${Math.min(i++, 80)}`,
        title: `${pname(p) || 'Personal'} · ${shortTitle(r.t)}`, onclick: () => setFilter(p) })))),
    // what the biggest colours are, in words
    rows.length > 0 && !board.project && h('p', { class: 'tk-names' }, groups.slice(0, AGENT_NAMES).map(([p, rs]) => h('span', { style: `--pc:${projectColor(p)}` },
      h('i', { 'aria-hidden': 'true' }), pname(p) || 'Personal', h('b', {}, String(rs.length)))),
    groups.length > AGENT_NAMES && h('span', {}, `+${groups.length - AGENT_NAMES} more ${groups.length - AGENT_NAMES === 1 ? 'project' : 'projects'}`)),
    (board.project || !rows.length) && h('p', { class: 'tk-pk' }, board.project ? `${pickedN} agent ${pickedN === 1 ? 'task' : 'tasks'} on ${filterName(board.project)}`
      : 'No agent holds a task right now'));
}

const WEEKDAY = (day) => date(day, { weekday: 'short' });
function weekTile() {
  const days = state.flow.slice(-7), before = state.flow.slice(-14, -7);
  const n = days.reduce((s, d) => s + d.done, 0), prev = before.reduce((s, d) => s + d.done, 0);
  const max = Math.max(1, ...days.map((d) => d.done));
  const today = pragueToday();
  const picked = board.week != null ? days[board.week] : null;
  const goals = state.done.filter((t) => isGoal(t) && t.closed_at && isoDay(new Date(t.closed_at * 1000)) >= (days[0]?.day || today)).length;
  return h('section', { class: 'tk-tile' },
    h('span', { class: 'tk-lab' }, 'Your week'),
    h('div', { class: 'tk-dv' }, h('b', { class: 'accent' }, String(n)), h('span', {}, 'closed'), before.length > 0 && h('span', { class: 'sub' }, `${prev} the week before`)),
    h('div', { class: 'tk-week' }, days.map((d, i) => h('button', { class: `tk-wd${d.day === today ? ' today' : ''}${board.week === i ? ' pk' : ''}`,
      'aria-label': `${WEEKDAY(d.day)}: ${d.done} closed`, onclick: () => { board.week = board.week === i ? null : i; drawSide(); } },
      h('span', { class: 'sq', style: `--a:${(0.12 + 0.88 * d.done / max).toFixed(2)}` }, String(d.done)), h('span', { class: 'wl' }, WEEKDAY(d.day))))),
    h('p', { class: 'tk-pk' }, picked ? `${dayLong(picked.day)}: ${picked.done} closed, ${picked.new} new`
      : goals ? `${goals} ${goals === 1 ? 'goal' : 'goals'} done` : ''));
}

function flowTile() {
  const days = state.flow;
  const max = Math.max(1, ...days.map((d) => Math.max(d.new, d.done)));
  const sum = (k) => days.reduce((s, d) => s + d[k], 0);
  const today = pragueToday();
  const picked = board.bar != null ? days[board.bar] : null;
  return h('section', { class: 'tk-tile wide' },
    h('div', { class: 'tk-tile-head' }, h('span', { class: 'tk-lab' }, 'Done vs new ', h('em', {}, `${days.length} days`)),
      h('span', { class: 'tk-pk' }, picked ? `${dayLong(picked.day)}: ${picked.new} new, ${picked.done} done` : 'Tap a day for its numbers')),
    h('div', { class: 'tk-dv' }, h('b', { class: 'good' }, String(sum('done'))), h('span', {}, 'done'), h('b', { class: 'muted' }, String(sum('new'))), h('span', {}, 'new')),
    h('div', { class: 'tk-bars', style: `--n:${days.length}` }, days.map((d, i) => h('button', {
      class: `tk-bar${d.day === today ? ' today' : ''}${board.bar === i ? ' pk' : ''}`, 'aria-label': `${dayLong(d.day)}: ${d.new} new, ${d.done} done`,
      onclick: () => { board.bar = board.bar === i ? null : i; drawSide(); } },
      h('span', { class: 'pair' }, h('i', { class: 'nb', style: `height:${(100 * d.new / max).toFixed(1)}%;--i:${i}` }),
        h('i', { class: 'db', style: `height:${(100 * d.done / max).toFixed(1)}%;--i:${i}` })),
      h('span', { class: 'bl' }, WEEKDAY(d.day).charAt(0))))));
}

// The owner's outcome numbers for this week (GET /api/outcomes, the same cards as Team > Results); calls stay on Team.
const WEEK_KEYS = [['users', 'new users'], ['paying', 'paying'], ['money', 'Kč in'], ['shipped', 'shipped'], ['emails', 'emails']];
const kc = (v) => (v >= 10000 ? `${Math.round(v / 1000)}k` : v >= 1000 ? `${(v / 1000).toFixed(1).replace(/\.0$/, '')}k` : String(v));
function resultsTile() {
  const week = state.outcomes?.periods?.week;
  const cards = new Map((week?.cards || []).map((c) => [c.key, c]));
  const shown = WEEK_KEYS.filter(([k]) => cards.has(k));
  if (!shown.length) return null;
  return h('a', { class: 'tk-tile wide tk-results', href: '/team', 'aria-label': 'This week in results, open Team' },
    h('div', { class: 'tk-tile-head' }, h('span', { class: 'tk-lab' }, 'Results ', h('em', {}, 'this week')), h('span', { class: 'tk-pk' }, 'Team →')),
    h('div', { class: 'tk-res' }, shown.map(([k, label]) => {
      const v = shownValue(cards.get(k));  // Team's number, a late platform's newest days included
      return h('span', { class: `tk-re${v ? ' hot' : ''}` }, h('b', {}, v == null ? '—' : k === 'money' ? kc(v) : String(v)), h('span', {}, label));
    })));
}

function drawSide() {
  const pile = piles();
  $('tk-side').replaceChildren(...[goalTile(pragueToday()), waitingTile(pile), resultsTile(), agentsTile(pile),
    state.flow.length > 0 && weekTile(), state.flow.length > 0 && flowTile()].filter(Boolean));
}

/** The board: head, list and the right column. `fresh` scrolls the list to its top (a new filter). */
function drawBoard(fresh) {
  const pile = piles();
  const scroller = $('view');
  const keep = fresh ? 0 : scroller.scrollTop;
  $('tk-head').replaceChildren(...boardHead(pile));
  scroller.replaceChildren(...[boardList(pile)].flat(3).filter(Boolean));
  scroller.scrollTop = keep;
  drawSide();
  board.drawn = state.sig || 'x';
  board.enter = false;
}

// ---- the task panel: one task, everything the old task page said at a glance; the full editor is one tap away

const panel = { id: /** @type {number | null} */ (null), task: /** @type {any} */ (null), qs: /** @type {any[]} */ ([]), notesAll: false, poll: 0, draft: '', noting: false };
const openId = () => (current().view === 'task' && /^\d+$/.test(current().arg) ? Number(current().arg) : null);

const STATUS = {
  todo: { label: 'To do', color: 'var(--faint)' }, doing: { label: 'In progress', color: 'var(--accent)' },
  asks: { label: 'Waiting on you', color: 'var(--warn)' }, working: { label: 'Agent working', color: 'var(--good)' },
  done: { label: 'Done', color: 'var(--good)' }, dropped: { label: 'Dropped', color: 'var(--quiet)' },
};
function statusOf(t) {
  if (t.status === 'done' || t.status === 'dropped') return STATUS[t.status];
  const g = glanceState(t);
  if (g.key === 'asks') return STATUS.asks;
  if (g.key === 'working') return STATUS.working;
  return STATUS[t.status] || STATUS.todo;
}

function planSteps(t) {
  if (!t.plan || !t.plan.length) return null;
  const now = t.step && t.step <= t.plan.length ? t.step - 1 : t.plan.findIndex((s) => !s.done);
  return h('section', { class: 'tk-sec' }, h('div', { class: 'tk-lab' }, 'Plan', h('em', {}, `${t.plan.filter((s) => s.done).length} of ${t.plan.length} done`)),
    h('ol', { class: 'tk-plan' }, t.plan.map((s, i) => h('li', { class: s.done ? 'ok' : i === now ? 'now' : '' }, h('i', {}),
      h('span', {}, s.label), h('b', { class: s.owner ? 'you' : 'bot' }, s.owner ? 'you' : 'agent')))));
}

const Q_STATE = { open: ['Open', 'qo'], answered: ['Answered', 'qa'], withdrawn: ['Withdrawn', 'qa'], expired: ['Expired', 'qa'] };
function panelDecisions(qs) {
  if (!qs.length) return null;
  const open = qs.filter((q) => q.status === 'open').length;
  return h('section', { class: 'tk-sec' }, h('div', { class: 'tk-lab' }, 'Decisions', h('em', {}, open ? `${open} open` : String(qs.length))),
    qs.slice(0, 6).map((q) => {
      const [label, cls] = Q_STATE[q.status] || [q.status, 'qa'];
      return h('a', { class: 'tk-q', href: `/decisions#/q/${q.id}` }, h('span', { class: `tk-qs ${cls}` }, label),
        h('span', { class: 'tk-qt' }, q.question, q.status === 'answered' && q.answer ? h('span', { class: 'tk-qa' }, ` · ${q.answer}`) : null));
    }));
}

function panelNotes(t) {
  const notes = [...t.comments].reverse();
  const shown = panel.notesAll ? notes : notes.slice(0, 3);
  const input = h('input', { type: 'text', placeholder: 'Add a note', 'aria-label': 'Add a note', class: 'tk-note-in',
    value: panel.draft, oninput: (e) => { panel.draft = e.target.value; } });
  const add = async (e) => {
    e.preventDefault();
    const text = /** @type {HTMLInputElement} */ (input).value.trim();
    if (!text || panel.noting) return;
    panel.noting = true;
    try {
      t.comments.push(await writing(api(`/api/tasks/${t.id}/comments`, { text })));
      if (panel.id === t.id) { panel.draft = ''; panel.task = t; fillPanel(); }
    } catch (err) { showError(err); } finally { panel.noting = false; }
  };
  return h('section', { class: 'tk-sec' }, h('div', { class: 'tk-lab' }, 'Notes', h('em', {}, String(notes.length))),
    shown.map((c) => h('div', { class: 'tk-nt' }, h('span', { class: 'tk-nw' }, `${c.author === window.BEACON.owner.id ? 'You' : c.author} · ${ago(c.at)}`),
      h('div', { class: 'tk-nx md', html: markdown(c.text) }))),
    notes.length > shown.length && h('button', { class: 'tk-showmore', onclick: () => { panel.notesAll = true; fillPanel(); } }, `Show all ${notes.length} notes`),
    h('form', { class: 'tk-note-add', onsubmit: add }, input, h('button', { class: 'tk-btn soft sm', type: 'submit' }, 'Add')));
}

function panelRuns(t) {
  const runs = t.sessions;
  const last = Math.max(0, ...runs.map((s) => s.last || s.linked_at || 0));
  const handed = withAgent(t);
  const closed = t.status === 'done' || t.status === 'dropped';
  return h('section', { class: 'tk-sec' }, h('div', { class: 'tk-lab' }, 'Agent runs'),
    h('div', { class: 'tk-runs' }, runs.length > 0 && h('span', { class: 'tk-rd' }, runs.map((s) => h('i', { class: s.state === 'working' ? 'live' : '' }))),
      h('span', {}, runs.length ? `${runs.length} agent ${runs.length === 1 ? 'run' : 'runs'} · last ${ago(last)}` : 'No agent has worked on it yet')),
    handed && agentLine(agentStatus(listed(t), runs.filter((s) => s.state))),
    runs.length > 0 && h('ul', { class: 'tk-sessions' }, runs.slice(-4).reverse().map((s) => h('li', {},
      h('a', { href: `/usage#/session/${encodeURIComponent(s.session_id)}` }, h('span', { class: `state ${s.state || 'closed'}` }),
        h('span', {}, s.title || 'Agent run'), h('span', { class: 'muted' }, s.state ? ` · ${s.state} on ${s.machine}` : ` · ${ago(s.linked_at)}`))))),
    !closed && !liveRun(t) && h('button', { class: 'tk-btn soft sm', onclick: async () => {
      await (handed ? takeBack(listed(t)) : handToAgent(listed(t)));
      void openPanel(t.id, true);
    } }, icon('bot'), handed ? 'Take back from the agent' : `Hand to the agent on ${AGENT_HOME}`));
}

/** From the ask to live, step by step, on the Journeys page: any task an agent worked on has one. */
const journeyLink = (t) => t.sessions.length > 0 && h('a', { class: 'tk-btn soft tk-journey', href: `/journey#${t.id}` }, icon('play'), 'Replay its journey');

/** The step he or an agent stands on, in a box under the title. */
function stepBox(t) {
  const step = t.next_step;
  if (t.status === 'done' || t.status === 'dropped') {
    const note = resultNote(t);
    return note && h('div', { class: 'tk-step' }, h('div', { class: 'tk-lab' }, 'Result'), h('div', { class: 'md', html: markdown(firstLine(note.text)) }));
  }
  const asked = panel.qs.find((q) => q.status === 'open' && q.blocking) || (t.waiting_on_him && panel.qs.find((q) => q.status === 'open'));
  if (asked && !step?.mine) {  // an agent waits for his answer: that is the step, not the one it paused on
    return h('a', { class: 'tk-step', href: `/decisions#/q/${asked.id}` }, h('div', { class: 'tk-lab' }, 'Your step'), h('div', {}, `Answer: ${asked.question}`));
  }
  const mine = step ? step.mine : !withAgent(t) && t.status === 'todo';
  return h('div', { class: `tk-step${mine ? '' : ' bot'}` }, h('div', { class: 'tk-lab' }, mine ? 'Your step' : "The agent's step"),
    h('div', {}, step ? step.label : whyLine(t.body) || shortTitle(t)));
}

function panelBody(t) {
  const st = statusOf(t);
  const closed = t.status === 'done' || t.status === 'dropped';
  const menu = h('button', { class: 'tk-x', 'aria-label': 'More', onclick: (e) => { e.stopPropagation();
    openMenu(e.currentTarget, [['Edit the task', () => { location.hash = `#/task/${t.id}/edit`; }], ['-'], ...taskMenu(listed(t))]); } }, icon('dots'));
  return [
    h('div', { class: 'tk-ph' }, projectLink(t.project, projChip(t.project)), h('span', { class: 'tk-stp', style: `--sc:${st.color}` }, h('i', {}), st.label),
      h('span', { class: 'tk-grow' }), menu, h('a', { class: 'tk-x', href: '#/now', 'aria-label': 'Close' }, icon('x'))),
    h('h2', { class: 'tk-ptitle' }, t.title),
    h('div', { class: 'tk-tmeta' }, dueChip(t), prioChip(t), ...tagChips(t),
      h('span', { class: 'tk-age' }, `Opened ${ago(t.created_at)}${t.updated_at - t.created_at > 3600 ? ` · touched ${ago(t.updated_at)}` : ''}`)),
    stepBox(t),
    journeyLink(t),
    liveCard(t),
    planSteps(t),
    panelDecisions(panel.qs),
    panelNotes(t),
    panelRuns(t),
    t.body && h('details', { class: 'tk-sec tk-body' }, h('summary', { class: 'tk-lab' }, 'Details'), taskMedia(t.body), h('div', { class: 'md', html: markdown(t.body) })),
    h('div', { class: 'tk-pfoot' }, closed
      ? h('button', { class: 'tk-btn pri', onclick: () => save(t.id, { status: 'todo' }).then(() => openPanel(t.id, true)) }, 'Reopen')
      : [h('button', { class: 'tk-btn pri grow', onclick: () => { location.hash = '#/now'; void done(listed(t)); } }, icon('check'), 'Done'),
        h('button', { class: 'tk-btn', onclick: () => { location.hash = '#/now'; void snooze(listed(t), 1, 'Moved to tomorrow'); } }, 'Tomorrow')],
      h('a', { class: 'tk-btn', href: `#/task/${t.id}/edit` }, icon('edit'), 'Edit')),
  ];
}

function fillPanel() {
  const el = $('tk-panel');
  if (!panel.task) return;
  el.style.setProperty('--pc', projectColor(panel.task.project));
  const top = el.scrollTop;
  const typing = document.activeElement?.matches('.tk-note-in');
  el.replaceChildren(...[panelBody(panel.task)].flat(2).filter(Boolean));
  if (typing) /** @type {HTMLElement | null} */ (el.querySelector('.tk-note-in'))?.focus();
  el.scrollTop = top;
}

/** Opens (or refreshes) the panel on one task: its list copy at once, then the whole task and its decisions. */
async function openPanel(id, refresh = false) {
  const el = $('tk-panel');
  for (const r of document.querySelectorAll('.tk-row')) r.classList.toggle('on', Number(/** @type {HTMLElement} */ (r).dataset.id) === id);
  if (panel.id !== id) {
    panel.id = id; panel.notesAll = false; panel.qs = []; panel.draft = '';
    const list = state.tasks.find((x) => x.id === id);
    panel.task = list ? { ...list, comments: [], sessions: [], plan: [] } : null;
    el.classList.remove('out');
    el.hidden = false;
    el.replaceChildren(...(list ? [h('div', { class: 'tk-loading' }, shortTitle(list))] : [shape('rows', 4)]));
    if (panel.task) fillPanel();
    el.scrollTop = 0;
    document.body.classList.add('tk-panel-open');
  } else if (!refresh) return;
  const [t, qs] = await Promise.all([api(`/api/tasks/${id}`).catch((e) => e), api(`/api/questions?status=all&limit=50&task=${id}`).catch(() => null)]);
  if (panel.id !== id) return;  // another task opened meanwhile
  if (t instanceof Error) { el.replaceChildren(h('p', { class: 'tk-loading' }, t.message === 'not found' ? 'No such task.' : t.message)); return; }
  panel.task = t; panel.qs = qs ? qs.questions : [];
  fillPanel();
  clearInterval(panel.poll);
  // while an agent holds it, its runs and notes follow along (an open note box is left alone)
  if (withAgent(t) || t.sessions.some((s) => s.state)) panel.poll = setInterval(() => {
    if (!document.hidden && panel.id === id && !document.activeElement?.matches('.tk-note-in')) void openPanel(id, true);
  }, 15000);
}

function closePanel() {
  const el = $('tk-panel');
  clearInterval(panel.poll);
  panel.id = null; panel.task = null;
  document.body.classList.remove('tk-panel-open');
  for (const r of document.querySelectorAll('.tk-row.on')) r.classList.remove('on');
  if (el.hidden) return;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) { el.hidden = true; return; }
  el.classList.add('out');
  setTimeout(() => { if (panel.id == null) { el.hidden = true; el.classList.remove('out'); } }, 300);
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
  const act = (fn) => async () => { if (await fn() !== undefined) triageSeen.add(t.id); void render(); };
  // an undo deals the card again; `touch: false` (a drop) keeps its old date, so it comes back to this same pile
  const change = (fields, text, back) => save(t.id, fields, { text, fields: back, after: () => { triageSeen.delete(t.id); void render(); } });
  const due = dueLabel(t.due);
  /** @type {[string, string, () => Promise<void>, string?][]} */
  const actions = kind === 'late' ? [
    ['Today', 't', act(() => change({ due: movedTo(t, 0) }, 'Moved to today', { due: t.due })), 'primary'],
    ['In a week', 'w', act(() => change({ due: movedTo(t, 7) }, 'Back in a week', { due: t.due }))],
    ['No date', 'n', act(() => change({ due: null }, 'Date cleared', { due: t.due }))],
  ] : kind === 'high' ? [
    ['Not urgent', 'n', act(() => change({ priority: 3 }, `Normal priority: ${t.title}`, { priority: t.priority })), 'primary'],
    ['Yes, urgent', 'k', act(() => save(t.id, {}))],
  ] : [
    ['Keep', 'k', act(async () => {
      const kept = await save(t.id, {});  // no Undo: keeping only touches it, and an undo would touch it again
      if (kept) toast(`Kept: ${t.title}`);
      return kept;
    }), 'primary'],
    ['In a week', 'w', act(() => change({ due: movedTo(t, 7) }, 'Back in a week', { due: t.due }))],
  ];
  actions.push(['Drop', 'd', act(() => change({ status: 'dropped', touch: false }, `Dropped: ${t.title}`, { status: t.status, touch: false })), 'danger'], ['Agent', 'a', act(() => handToAgent(t))], ['Skip', 's', act(() => true)]);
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
    try { await writing(api(`/api/tasks/${t.id}`, { status: 'dropped', touch: false })); } catch (e) { showError(e); break; }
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
      try { await writing(api(`/api/tasks/${t.id}`, { status: t.status, touch: false })); } catch (e) { showError(e); }
    }
    await reopenCards(cards);
    void load();
  }, BULK_UNDO_MS);
}
let triageKeys = {};

const liveIn = (project) => state.live.filter((s) => s.project === project && s.state !== 'done');

const CLOSED_READ = 300, CLOSED_STEP = 50;
function closedRow(t) {
  return h('li', { class: 'task closed' },
    h('button', { class: 'check on', title: 'Reopen', 'aria-label': `Reopen: ${t.title}`, onclick: () => save(t.id, { status: 'todo' }).then(() => route()) }),
    h('a', { class: 'body', href: `#/task/${t.id}` }, h('span', { class: 'title' }, shortTitle(t)),
      h('span', { class: 'meta' }, projChip(t.project), h('span', {}, `${t.status} ${ago(t.closed_at || t.updated_at)}`))));
}

/** Open and closed are two reads: one limit over both let a pile of newer closed ones push open tasks out. */
async function viewSearch(q) {
  if (!q.trim()) return h('p', { class: 'muted empty' }, 'Type to search every task, open and closed.');
  const read = (status, limit) => api(`/api/tasks?status=${status}&q=${encodeURIComponent(q)}&limit=${limit}&brief=1`)
    .then((r) => r.tasks).catch((e) => { showError(e); return null; });
  const [open, closed] = await Promise.all([read('open', 2000), read('done,dropped', CLOSED_READ)]);
  let shown = Math.min(CLOSED_STEP, closed?.length || 0);
  const list = h('ul', { class: 'tasks' }, (closed || []).slice(0, shown).map(closedRow));
  return [
    open ? section(`Open matching “${q}”`, open, { always: true, limit: 60, step: 60, empty: 'No open task matches.' })
      : h('p', { class: 'muted empty' }, 'The search failed. Try again in a moment.'),
    closed?.length > 0 && h('section', { class: 'group closed' },
      h('h2', {}, 'Closed', h('span', { class: 'n' }, closed.length === CLOSED_READ ? `newest ${CLOSED_READ}` : closed.length)), list,
      closed.length > shown && h('button', { class: 'show-all', onclick: (e) => {
        list.append(...closed.slice(shown, shown + CLOSED_STEP).map(closedRow));
        shown += CLOSED_STEP;
        if (shown >= closed.length) e.currentTarget.remove();
      } }, 'Show more closed')),
  ];
}

async function viewTask(id) {
  let t;
  try {
    t = await api(`/api/tasks/${id}`);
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
    if (!comment.value.trim() || addComment.disabled) return;
    addComment.disabled = true;
    try {
      const c = await writing(api(`/api/tasks/${t.id}/comments`, { text: comment.value }));
      comments.append(noteItem(c));
      notesCount.textContent = comments.children.length;
      comment.value = '';
    } catch (e) { showError(e); } finally { addComment.disabled = false; }
  } }, 'Add note');

  let agent = agentBar(t), sessions = sessionsSection(t) || h('span', { hidden: true }), live = liveCard(t), top = glance(t);
  // While the agent has it, its state, sessions and notes follow along (the rest of the page
  // is left alone, so a half-typed edit survives).
  clearInterval(taskPoll);
  // a run working it without the agent tag (an answer carried out on its own) is followed live too
  if (withAgent(t) || t.sessions.some((s) => s.state)) taskPoll = setInterval(async () => {
    if (document.hidden || current().view !== 'task' || !current().arg.startsWith(`${t.id}/`)) return;
    const fresh = await api(`/api/tasks/${t.id}`).catch(() => null);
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
    h('p', { class: 'crumb' }, h('a', { href: `#/task/${t.id}` }, '← Back to the task'), ' · ', h('a', { href: `#/backlog/${encodeURIComponent(t.project)}` }, pname(t.project))),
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
    // the agents' running notes and their sessions sit below a fold: the header above already says where it stands
    h('details', { class: 'group fold' }, h('summary', {}, h('h2', {}, 'Notes and agent runs', notesCount)),
      h('p', { class: 'meta' }, `created ${ago(t.created_at)} · updated ${ago(t.updated_at)}`,
        t.source ? ' · ' : '', sourceLink(t.source)),
      sessions,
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
  const step = t.next_step;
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
      ...open.map((q) => qCard(q, { onChange: fill, href: `/decisions#/q/${q.id}` })),
      done.length > 0 && h('ul', { class: 'linked-list' }, done.map((q) => h('li', {},
        h('a', { href: `/decisions#/q/${q.id}` }, q.question),
        h('span', { class: 'muted' }, q.status === 'answered' ? ` · ✓ ${q.answer}` : ' · no longer needed')))));
    box.hidden = false;
  }).catch(() => {});
  void fill();
  return box;
}

let taskPoll;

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

function sessionsSection(t) {
  if (!t.sessions.length) return null;
  return h('section', { class: 'group' }, h('h2', {}, 'Agent sessions'), journeyLink(t),
    h('ul', { class: 'tasks' }, t.sessions.map((s) => h('li', { class: 'agent' },
      h('span', { class: `state ${s.state || 'closed'}` }),
      h('a', { class: 'body', href: `/usage#/session/${encodeURIComponent(s.session_id)}` }, h('span', { class: 'title' }, s.title || 'Agent run'),
        h('span', { class: 'meta' }, h('span', {}, s.state ? `${s.state} on ${s.machine}` : 'closed'), s.doing && h('span', {}, plainStep(s.doing).label)))))));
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

// The board (#/now, and #/task/<id> with its panel open) or one of the other views, which take the left column's
// place in one narrow scrolling column: by project, clean up, search and the task editor (#/task/<id>/edit).
const onBoard = ({ view, arg } = current()) => view === 'now' || (view === 'task' && /^\d+$/.test(arg));
const editing = () => current().view === 'task' && !onBoard();
const SUB_TITLES = { later: 'Up next', backlog: 'All by project', triage: 'Clean up', search: 'Search', task: 'Edit the task' };

/** The search box lives in the head and survives every render, so typing never loses focus. */
let searchBox = null;
function taskSearch(q) {
  if (!searchBox) {
    let timer;
    searchBox = h('input', { type: 'search', id: 'task-search', placeholder: 'Search tasks, open and closed', 'aria-label': 'Search tasks', autocomplete: 'off',
      oninput: (e) => {
        clearTimeout(timer);
        timer = setTimeout(() => { location.hash = `#/search/${encodeURIComponent(/** @type {HTMLInputElement} */ (e.target).value.trim())}`; }, 250);
      } });
  }
  if (document.activeElement !== searchBox) /** @type {HTMLInputElement} */ (searchBox).value = q;
  return searchBox;
}

function subHead(view, arg) {
  const title = view === 'backlog' && arg ? pname(arg) || arg : SUB_TITLES[view] || 'Tasks';
  return [h('div', { class: 'tk-title' }, h('a', { class: 'tk-back', href: '#/now' }, icon('back'), 'Your move'), h('h1', {}, title)),
    view === 'search' && h('div', { class: 'tk-search' }, icon('search'), taskSearch(arg))];
}

/** One of the views off the board, as the nodes that fill the column. */
async function subView(view, arg) {
  if (view === 'triage') return viewTriage(arg);
  if (view === 'task') return viewTask(Number(arg.split('/')[0]));
  if (view === 'search') return viewSearch(arg);
  if (view === 'later') return section('', piles().later, { always: true, step: 30, limit: 30, noCount: true, empty: 'Nothing waiting after what is on the board.' });
  return viewBacklog(view === 'backlog' ? arg : '');
}

let renderSeq = 0;
async function render() {
  const { view, arg } = current();
  const boardView = onBoard();
  document.body.classList.toggle('tk-on-board', boardView);
  document.body.classList.toggle('tk-sub', !boardView);
  document.body.classList.toggle('tk-add-here', captureOnProject());
  document.body.classList.toggle('on-task', view === 'task' && !boardView || view === 'triage');
  document.title = 'Beacon · Tasks';
  if (view !== 'triage') triageKeys = {};
  if (boardView) {
    if (!state.loaded) return;
    ++renderSeq;
    drawBoard(false);
    if (view === 'task') void openPanel(Number(arg)); else closePanel();
    return;
  }
  closePanel();
  if (!state.loaded && !['task', 'search'].includes(view)) return;
  const seq = ++renderSeq;
  const nodes = await subView(view, arg);
  if (seq !== renderSeq) return;  // a newer render started while this one waited
  if (!(view === 'search' && $('tk-head').contains(searchBox))) $('tk-head').replaceChildren(...subHead(view, arg).filter(Boolean));
  $('view').replaceChildren(...[nodes].flat(3).filter(Boolean));
  if (view === 'search' && !arg && document.activeElement !== searchBox) /** @type {HTMLInputElement} */ (searchBox).focus();
}

const OLD_LINKS = { projects: '#/backlog', project: '#/backlog/', stale: '#/triage', now: null };

let lastBoard = false;
function route() {
  const old = current();
  if (OLD_LINKS[old.view] !== undefined && OLD_LINKS[old.view]) {
    history.replaceState(null, '', OLD_LINKS[old.view] + (old.view === 'project' ? encodeURIComponent(old.arg) : ''));
  }
  const { view, arg } = current();
  if (view === 'new') { history.replaceState(null, '', '#/now'); $('capture-text').focus(); }
  const was = lastBoard;
  lastBoard = onBoard();
  // between the board and a task's panel only the panel moves: the list keeps its place
  if (lastBoard && was && board.drawn && state.loaded) {
    if (current().view === 'task') void openPanel(Number(arg)); else closePanel();
    return;
  }
  if (!lastBoard || view === 'new') window.scrollTo(0, 0);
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

// One line does it all: "Call the plumber #house-cleanup !1 tomorrow 14:00". The words for
// project, priority and day come out of the title and show as chips while he types (tasks-capture.js).
const parsed = (text) => parseCapture(text, state.projects, current().view === 'backlog' ? current().arg : null);

function renderParsed() {
  const text = /** @type {HTMLInputElement} */ ($('capture-text')).value;
  const p = parsed(text);
  const due = dueLabel(dueOf(p));
  // what the words did, while he types (the placeholder says which words do it)
  $('capture').classList.toggle('typing', Boolean(text.trim()));
  $('capture-chips').replaceChildren(...(text.trim() ? [
    h('span', { class: 'cchip', style: `--pc:${projectColor(p.project || 'personal')}` }, h('i', {}), pname(p.project || 'personal')),
    due && h('span', { class: 'cchip' }, due.text),
    p.priority && h('span', { class: `cchip prio${p.priority}` }, PRIORITY[p.priority]),
  ] : []).filter(Boolean));
}

async function capture(e) {
  e.preventDefault();
  const p = parsed(/** @type {HTMLInputElement} */ ($('capture-text')).value.trim());
  const btn = e.target.querySelector('button[type=submit]');
  if (!p.text || btn.disabled) return;  // Enter again while the first is on its way added it twice
  const body = { body: p.text, project: p.project || undefined };
  if (p.priority) body.priority = p.priority;
  if (p.day) body.due = dueOf(p);
  btn.disabled = true;
  try {
    const t = listed(await writing(api('/api/tasks', body)));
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

/** Add a task shows on the board and on one project's list (it pre-fills that project), nowhere else. */
const captureOnProject = () => current().view === 'backlog' && Boolean(current().arg);
const captureShown = () => getComputedStyle($('capture')).display !== 'none';

$('capture').addEventListener('submit', capture);
$('capture-text').addEventListener('input', (e) => { autoGrow(e.target); renderParsed(); });
$('capture-text').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); /** @type {HTMLFormElement} */ ($('capture')).requestSubmit(); }
});
renderParsed();

document.addEventListener('keydown', (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if (e.key === 'Escape') {
    closeMenu();
    if (typing) /** @type {HTMLElement} */ (document.activeElement).blur();
    else if (panel.id != null) location.hash = '#/now';
    return;
  }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === 'n' && captureShown()) { e.preventDefault(); $('capture-text').focus(); return; }
  if (e.key === '/') { e.preventDefault(); if (current().view === 'search') /** @type {HTMLInputElement} */ (searchBox)?.focus(); else location.hash = '#/search/'; return; }
  if (triageKeys[e.key]) { e.preventDefault(); triageKeys[e.key](); }
});
// A tap anywhere off the panel closes it (2026-12-21: "make it closeable by clicking elsewhere"), not a tap on a
// control, a link or a filter: those do their own thing.
document.addEventListener('click', (e) => {
  const el = e.target;
  if (panel.id == null || !(el instanceof Element) || !el.isConnected) return;
  if (el.closest('#tk-panel, a, button, input, textarea, select, label, #menu, .toast, .tk-dots, .tk-stack, .top')) return;
  location.hash = '#/now';
});

window.addEventListener('hashchange', route);
keepFresh(load, 30000, () => !document.activeElement?.matches('textarea, input'));
if (location.pathname === '/new') { history.replaceState(null, '', '/#/now'); setTimeout(() => $('capture-text').focus(), 0); }
// paint the last snapshot at once (a few seconds old at most), then the fresh data
const last = snap.get('tasks');
if (last) { try { take(last); renderProjects(); } catch { /* an old shape: wait for fresh data */ } }
route();
listLoad = load();
// the projects' colours: the slots seen last paint at once; names.js fires hub:colors when Usage moved one
addEventListener('hub:colors', () => { if (!editing()) void render(); });

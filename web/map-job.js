// One job on the Workflows page: how it is doing and what broke in plain words, whether an agent is repairing it, its
// last runs with their logs, and one step's card (web/map.js lays them out). The words of a step come from
// web/job-steps.js. Data: GET /api/job-runs?job= {runs newest first, failing_since, plain, note},
// /api/job-runs/log?job=&id= {lines, cut} and /api/repairs {on, jobs: {name: {phase, words, ...}}}; all three answer only
// the owner's login or the token: without it the page says the runs are locked and draws no agent line.
import { ago, api, clock, dateTime, h, isoDay } from './shared.js';
import { icon, STATE, STEP, UI } from './map-icons.js';
import { failedStep, lower, rules, safety, stepResult } from './job-steps.js';

/** @type {Map<string, any>} */
const cache = new Map();          // job name -> what /api/job-runs said, or {off: why there is nothing}
/** @type {{job: string, id: string, log: any}|null} */
let openRun = null;
/** @type {Record<string, any>} */
let repairs = {};                 // job name -> the agent on it, from /api/repairs; empty while self-repair is off
const locked = (/** @type {any} */ e) => /^Only you/.test(String(e?.message || ''));  // shared.js api() on a 401

/** @param {string} name */
export const runsOf = (name) => cache.get(name) || null;

/** Read a job's runs; true when they differ from what the page already shows. @param {string} name */
export async function loadRuns(name) {
  /** @type {any} */
  let got;
  try {
    got = await api(`/api/job-runs?job=${encodeURIComponent(name)}`);
  } catch (e) {
    if (cache.get(name)?.runs) return false;  // a hiccup keeps what is shown
    got = { off: locked(e) ? 'Runs and their logs show only with your login.' : 'No run history here yet.' };
  }
  const same = JSON.stringify(cache.get(name)) === JSON.stringify(got);
  cache.set(name, got);
  return !same;
}

/** The best reason at hand: the newest run's own, else what the machine said. @param {any} j */
const rawError = (j) => runsOf(j.name)?.runs?.find((r) => r.ok === false)?.why || j.fail || '';
/** @param {any} j @param {any[]} seq */
export const brokeAt = (j, seq) => (j.state === 'bad' ? failedStep(j, seq, rawError(j)) : -1);

/** Why a job is red, in one sentence. @param {any} j */
export function plainWhy(j) {
  return knownWhy(j) || 'The last run ended with an error.';
}

/** The same, or '' when nothing says more than that it failed. @param {any} j */
export function knownWhy(j) {
  const said = runsOf(j.name)?.plain || j.plain;
  if (said) return said;
  if (j.state === 'down') return 'Its machine is off or cannot be reached.';
  if (j.state === 'missing') return 'No machine reports this job: it may have been moved or renamed.';
  return '';
}

/** What a failing job gives him that is missing until it works: "a safe copy". @param {any} j */
export const lostParts = (j) => (j.gives || []).filter((/** @type {string} */ g) => !/^An alarm|^A log/.test(g)).map(lower);

// ------------------------------------------------------------ how it is doing

/** @param {any} j @param {string[]} waiting titles of the jobs that need this one's result */
export function heroPart(j, waiting) {
  const st = STATE[j.state] || STATE.missing;
  const broken = j.state === 'bad';
  const since = runsOf(j.name)?.failing_since;
  const raw = rawError(j);
  return h('div', { class: `au-hero s-${st[0]} rise`, style: '--d:.06s' },
    h('div', { class: 'au-ht' }, h('span', { class: 'au-pulse' }, h('i')), h('b', {}, st[1]),
      h('small', {}, broken && since ? `since ${stamp(since)}` : j.last_run ? ago(j.last_run) : 'No run seen yet')),
    broken || j.state === 'down' || j.state === 'missing' ? h('p', { class: 'au-plain' }, plainWhy(j)) : null,
    broken ? h('p', {}, hurts(j, waiting)) : null,
    repairPart(j),
    broken && raw ? h('details', { class: 'au-raw' }, h('summary', {}, 'What the machine wrote'), h('pre', { translate: 'no' }, raw.trim())) : null);
}

/** What a failure costs him. @param {any} j @param {string[]} waiting */
function hurts(j, waiting) {
  const lost = lostParts(j);
  const said = lost.length ? `Until it works, nothing new here: ${lost.join(', ')}.` : 'Nothing you read depends on it directly.';
  return waiting.length ? `${said} Waiting for it: ${waiting.slice(0, 3).join(', ')}${waiting.length > 3 ? ` and ${waiting.length - 3} more` : ''}.` : said;
}

/** Today by the clock, an older day by its date. @param {number} t */
const stamp = (t) => (isoDay(t) === isoDay(Date.now() / 1000) ? clock(t) : dateTime(t));

// ------------------------------------------------------------ the agent that repairs it

/** Read what the repair agents are doing. A hub without them, or a page without his login, draws no agent line. */
export async function loadRepairs() {
  const got = await api('/api/repairs').catch(() => null);
  repairs = got?.on ? got.jobs || {} : {};
}
/** @param {any} j */
export const repairOf = (j) => repairs[j.name] || null;

const LOOK = { fixed: ['done', STEP.check], needs_you: ['wait', STEP.bell] };

/** Who is on it, in the hub's own words; what it found and did folded below; "Try again" once it gave up.
 * @param {any} j @returns {HTMLElement|null} */
function repairPart(j) {
  const r = repairOf(j);
  if (!r) return null;
  const [cls, pic] = LOOK[r.phase] || ['live', STEP.ai];
  const links = [r.task ? h('a', { href: `/tasks#/task/${r.task}` }, 'Its task') : null,
    r.pr ? h('a', { href: r.pr, target: '_blank', rel: 'noopener' }, 'The change it made') : null].filter(Boolean);
  const told = [['Why it broke', r.cause], ['What it did', r.did]].filter(([, v]) => v);
  const history = r.history || [];
  return h('div', { class: `au-fix ${cls}` },
    h('div', { class: 'au-fh' }, h('span', { class: 'au-fi' }, icon(pic, 16)), h('b', {}, r.words)),
    rulesRow(rules(r)),
    r.shadow ? h('p', {}, 'It only looks for now and changes nothing.') : null,
    told.length || history.length ? h('details', { class: 'au-raw' }, h('summary', {}, 'What the agent found'),
      told.map(([k, v]) => h('p', {}, h('b', {}, `${k}: `), v)),
      history.length ? h('ol', {}, history.map((/** @type {any} */ x) => h('li', {}, h('time', {}, stamp(x.at)), x.what))) : null) : null,
    links.length || r.again ? h('div', { class: 'au-fl' }, r.again ? againButton(j) : null, links) : null);
}

const RULE = { queue: UI.steps, once: STEP.check, again: STEP.sync, limit: UI.clock, logged: STEP.file, aside: STEP.bell };
/** @param {[string, string][]} list */
const rulesRow = (list) => (list.length ? h('ul', { class: 'au-rules' }, list.map(([k, t]) => h('li', {}, icon(RULE[k], 13), t))) : null);

const NAMED = { queue: 'Queue', once: 'No doubles', again: 'Retries', limit: 'Hard limits', logged: 'Logged' };
/** What keeps the job safe: its rules from its own code (hub/safety.py) and how its runs are kept. @param {any} j */
export function safetyPart(j) {
  const list = safety(j, runsOf(j.name), stamp);
  return list.length ? h('div', { class: 'au-sec rise', style: '--d:.12s' }, h('div', { class: 'au-cap' }, 'Safety'),
    h('ul', { class: 'au-rules au-safe' }, list.map(([k, t, ok]) => h('li', { class: ok ? null : 'off' }, icon(RULE[k], 15), h('b', {}, NAMED[k]), h('span', {}, t))))) : null;
}

/** @param {any} j */
function againButton(j) {
  const go = h('button', { type: 'button', class: 'primary au-again' }, icon(STEP.sync, 14), h('span', {}, 'Try again'));
  go.addEventListener('click', async () => {
    go.disabled = true;
    try {
      repairs[j.name] = (await api('/api/repairs/again', { job: j.name })).job;
      go.closest('.au-fix')?.replaceWith(repairPart(j) || '');
    } catch (e) {  // its cap is used up, or it is switched off: the hub says which
      go.disabled = false;
      const row = go.closest('.au-fl');
      row?.querySelector('.au-hint')?.remove();
      row?.append(h('p', { class: 'au-hint', role: 'status' }, String(/** @type {any} */ (e).message || e)));
    }
  });
  return go;
}

// ------------------------------------------------------------ its last runs

/** @param {number|null} s */
export function took(s) {
  if (s == null) return '';
  if (s < 1) return 'under a second';
  if (s < 90) return `${Math.round(s)} s`;
  return s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
}
/** @param {any} r */
const runWord = (r) => (r.ok === true ? 'went well' : r.ok === false ? 'failed' : 'running');
/** @param {any} r */
const runClass = (r) => (r.ok === true ? 'ok' : r.ok === false ? 'bad' : 'run');

/** The last runs as a row of bars, oldest left; a tap opens that run's log. @param {any} j */
export function runsPart(j) {
  const box = h('div', { class: 'au-sec au-runs rise', style: '--d:.1s' });
  fillRuns(box, j);
  return box;
}

/** @param {HTMLElement} box @param {any} j */
function fillRuns(box, j) {
  const got = runsOf(j.name);
  const runs = (got?.runs || []).slice(0, 20);
  const on = openRun?.job === j.name ? runs.find((r) => r.id === openRun?.id) : null;
  const bad = runs.filter((r) => r.ok === false).length;
  const longest = Math.max(1, ...runs.map((r) => r.seconds || 0));
  box.replaceChildren(...[
    h('div', { class: 'au-cap' }, 'Last runs', runs.length ? h('span', {}, bad ? `${bad} of ${runs.length} failed` : `all ${runs.length} went well`) : null),
    runs.length ? h('div', { class: 'au-bars' }, runs.slice().reverse().map((r) => h('button', { type: 'button', class: `au-bar r-${runClass(r)}`,
      'aria-pressed': String(r === on), 'aria-label': `${stamp(r.at)}, ${runWord(r)}${r.seconds == null ? '' : `, took ${took(r.seconds)}`}: open its log`,
      title: `${stamp(r.at)} · ${runWord(r)}${r.seconds == null ? '' : ` · ${took(r.seconds)}`}`, 'data-run': r.id,
      onclick: () => void tapRun(box, j, r) }, h('i', { style: `--h:${(0.3 + 0.7 * Math.sqrt((r.seconds || 0) / longest)).toFixed(2)}` })))) : null,
    on ? runLog(j, on) : runs.length ? h('p', { class: 'au-hint' }, 'Taller = took longer. Tap one to read its log.')
      : h('p', { class: 'au-hint' }, got ? got.off || got.note || 'No run recorded yet: the next one shows here.' : 'Reading its runs…'),
    on || !runs.length || !got.note ? null : h('p', { class: 'au-hint' }, got.note),
  ].filter(Boolean));
}

/** @param {any} j @param {any} r */
function runLog(j, r) {
  const log = openRun?.log;
  return h('div', { class: `au-log r-${runClass(r)}` },
    h('div', { class: 'au-lh' }, h('b', {}, stamp(r.at)), h('span', {}, [runWord(r), took(r.seconds)].filter(Boolean).join(' · ')), r.machine && r.machine !== j.machine ? h('span', {}, r.machine) : null,
      log?.read ? h('span', { title: 'When Beacon got these lines' }, `log from ${stamp(log.read)}`) : null),
    !log ? h('p', { class: 'au-hint' }, 'Opening its log…')
      : log.error ? h('p', { class: 'au-hint' }, log.error)
        : log.lines?.length ? h('pre', { translate: 'no', tabindex: '0', 'aria-label': 'The log of this run' }, `${log.cut ? '… only the end of the log is kept\n' : ''}${log.lines.join('\n')}`)
          : h('p', { class: 'au-hint' }, 'This run wrote nothing down.'));
}

/** @param {HTMLElement} box @param {any} j @param {any} r */
async function tapRun(box, j, r) {
  if (openRun?.job === j.name && openRun.id === r.id) { openRun = null; fillRuns(box, j); refocus(box, r.id); return; }
  openRun = { job: j.name, id: r.id, log: null };
  const mine = openRun;
  fillRuns(box, j);
  refocus(box, r.id);
  try {
    mine.log = await api(`/api/job-runs/log?job=${encodeURIComponent(j.name)}&id=${encodeURIComponent(r.id)}`);
  } catch (e) {
    mine.log = { error: locked(e) ? 'Logs open only with your login.' : 'This log cannot be read right now.' };
  }
  if (openRun !== mine) return;
  const now = box.isConnected ? box : /** @type {HTMLElement|null} */ (document.querySelector('.au-runs'));  // the minute's refresh drew a new one
  if (now) { fillRuns(now, j); refocus(now, r.id); }
}
/** @param {HTMLElement} box @param {string} id */
const refocus = (box, id) => /** @type {HTMLElement|null} */ (box.querySelector(`[data-run="${CSS.escape(id)}"]`))?.focus({ preventScroll: true });

// ------------------------------------------------------------ one step

export const PHASE = { start: 'Starts', in: 'Takes in', do: 'Does', out: 'Gives you' };
/** @param {any} st @param {number} size */
export const stepIcon = (st, size) => icon(STEP[st.icon] || (st.icon === 'gift' ? UI.gift : STEP.gear), size);
const BY = { ai: 'AI decides here', code: 'Plain code' };

/** A step opened: what it does, what goes in and out, how it went, where its code is.
 * @param {any} j @param {any[]} seq @param {number} i @param {(i: number) => void} pick */
export function stepCard(j, seq, i, pick) {
  const x = seq[i];
  const [cls, words] = stepResult(j, seq, i, brokeAt(j, seq));
  const side = (label, k) => h('div', {}, h('span', { class: 'au-cap' }, label), seq[k]
    ? h('button', { type: 'button', class: `au-hop f-${seq[k].phase}`, onclick: (/** @type {Event} */ e) => { e.stopPropagation(); pick(k); } }, stepIcon(seq[k], 14), seq[k].t)
    : h('b', {}, k < 0 ? 'Nothing: it is the start' : 'Nothing: it ends here'));
  return h('div', { class: `au-stepcard f-${x.phase}` },
    h('div', { class: 'au-sch' }, h('span', { class: 'au-sc' }, stepIcon(x, 16)), h('h4', {}, x.t),
      x.by ? h('span', { class: `au-by by-${x.by}` }, x.by === 'ai' ? icon(UI.stars, 12) : null, BY[x.by]) : null,
      x.ext ? h('span', { class: 'au-by' }, 'Outside service') : null),
    h('p', {}, x.says),
    h('div', { class: 'au-io' }, side('Comes from', i - 1), side('Goes to', i + 1),
      h('div', {}, h('span', { class: 'au-cap' }, 'Last time'), h('b', { class: `au-went w-${cls}` }, h('i'), words))),
    h('dl', { class: 'au-code' }, ...[['In the code', x.raw.join('\n')], ['Set up in', j.code]].filter(([, v]) => v)
      .flatMap(([k, v]) => [h('dt', {}, k), h('dd', { translate: 'no' }, v)])));
}

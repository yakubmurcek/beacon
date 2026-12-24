// One automation as a line of steps, and what each step says when it is tapped (web/map.js draws them).
// Every job starts with what sets it off, then what it takes in, what it does, and what comes out of it. Nothing here
// touches the page, so tests/test_job_steps.py runs it on whole registries: no step may be left without its words.
import { ago } from './shared.js';

/** @typedef {{t: string, s: string, says: string, by: string, raw: string[], icon: string, phase: string, ext: boolean}} Step */

const ALWAYS = /\balways\b/i;
const CALLED = /\b(when|asked|connects)\b/i;

/** @param {any} j @returns {string} what sets the job off, in a sentence */
function startSays(j) {
  if (j.state === 'off') return 'Switched off on purpose: it does not start.';
  if (ALWAYS.test(j.when)) return 'It never stops: the machine keeps it running and starts it again if it falls over.';
  if (!j.when || CALLED.test(j.when)) return 'It does not run by the clock: it starts when it is needed.';
  if (/^once\b/i.test(j.when)) return 'It was set to run once.';
  return 'The machine starts it by itself. Nobody has to remember it.';
}

/** @param {any} j @returns {Step[]} what sets it off, its steps, and what it gives */
export function line(j) {
  const raw = j.raw || {};
  /** @type {Step[]} */
  const out = [{ t: j.when || 'When asked', s: '', says: startSays(j), by: '', raw: [raw.trigger].filter(Boolean), icon: 'clock', phase: 'start', ext: false }];
  for (const x of j.steps || []) out.push({ ...x, says: x.says || x.s || j.what || x.t, by: x.by || '', raw: x.raw || [] });
  const gives = j.gives || [];
  if (gives.length) {
    out.push({ t: gives[0], s: '', says: gives.length > 1 ? `What comes out of it: ${gives.map(lower).join(' and ')}.` : 'What comes out of it, ready to use.',
      by: '', raw: [raw.outputs].filter(Boolean), icon: 'gift', phase: 'out', ext: false });
  }
  return out;
}
/** @param {string} t */
export const lower = (t) => (/^([A-Z][a-z]|A )/.test(t) && !/^(Beacon|Claude|Lighthouse|Decisions|Tasks|Machines|Leads|Labs|Money)\b/.test(t) ? t[0].toLowerCase() + t.slice(1) : t);

// an error that names no cause: an exit code, or a program's own chatter
const EMPTY = /(?:^\s*(?:last (?:exit code|result)|exit code|ended with)\b)|(?::(?:INFO|WARNING|VERBOSE\d*):)/i;

/** The step an error came from, or -1 when nobody can tell: a wrong red step is worse than none. A job with one
 * working step can only have failed there; else the error must name the tool of exactly one step (`asc: no report`),
 * and a tool that is in the job's own name says nothing (`photos: pause failed`).
 * @param {any} j @param {Step[]} seq @param {string|null|undefined} error */
export function failedStep(j, seq, error) {
  const work = [...seq.keys()].filter((i) => ['in', 'do'].includes(seq[i].phase) && seq[i].icon !== 'bell');
  if (work.length === 1) return work[0];
  if (!error || EMPTY.test(error)) return -1;
  const said = new Set(error.toLowerCase().match(/[a-z][a-z0-9_-]{2,}/g) || []);
  const own = new Set(`${j.name} ${j.title || ''}`.toLowerCase().split(/[^a-z0-9]+/));
  const hits = work.filter((i) => seq[i].raw.some((r) => {
    const tool = (r.toLowerCase().match(/^[a-z][a-z0-9_-]{2,}/) || [''])[0];
    return tool && !own.has(tool) && said.has(tool);
  }));
  return hits.length === 1 ? hits[0] : -1;
}

const CALM = {
  off: 'Switched off, so nothing happens here.', down: 'Its machine is off, so nothing happens here until it is back.',
  asleep: 'Its machine is asleep. It goes on when the machine wakes up.',
  missing: 'No machine reports this job, so nobody knows how it went.', unwatched: 'Nothing reports on this one, so Beacon cannot tell how it went.',
};

/** @param {any} j */
const when = (j) => (j.last_run ? ago(j.last_run) : '');

/** @param {any} j @param {Step} x @param {number} i @param {number} broke @returns {[string, string]} */
function badResult(j, x, i, broke) {
  if (x.phase === 'start') return ['wait', j.last_run ? `Started ${when(j)}, then failed.` : 'It started, then failed.'];
  if (i === broke) return ['bad', 'It stopped here, going by the error it left.'];
  if (x.phase === 'out') return ['wait', 'Nothing new until a run ends well.'];
  if (x.icon === 'bell') return ['wait', 'This part speaks up about the result. The failure is not here.'];
  if (broke < 0) return ['wait', 'The last run failed. Its error does not say at which step.'];
  return i < broke ? ['ok', 'No error from this step.'] : ['wait', 'It waits for the step that stopped.'];
}

/** How a step went the last time: [ok | bad | run | wait, a sentence]. A machine reports one result for the whole
 * job, so a step only claims what follows from it.
 * @param {any} j @param {Step[]} seq @param {number} i @param {number} broke the failed step, -1 when nobody knows
 * @returns {[string, string]} */
export function stepResult(j, seq, i, broke) {
  const x = seq[i];
  if (CALM[j.state]) return ['wait', CALM[j.state]];
  if (j.state === 'bad') return badResult(j, x, i, broke);
  if (j.state === 'running') return ['run', x.phase === 'start' ? `Started${j.last_run ? ` ${when(j)}` : ''} and running now.` : 'Running right now.'];
  if (!j.last_run) return ['wait', 'Its machine says it is fine. No run seen yet.'];
  return ['ok', x.phase === 'start' ? `Last started ${when(j)}.` : `The last run ended well, ${when(j)}.`];
}

/** The rules this job is held to right now, each only when the hub's own data says so.
 * @param {any} r its entry in /api/repairs, or null @returns {[string, string][]} [picture, words] */
export function rules(r) {
  if (!r) return [];
  /** @type {[string, string][]} */
  const out = [];
  if (r.queued) out.push(['queue', 'In the queue']);
  if (r.attempt?.n && r.attempt.of) out.push(['again', `Attempt ${r.attempt.n} of ${r.attempt.of}`]);
  const ends = [r.limit?.min ? `${r.limit.min} min` : '', r.limit?.usd ? `$${r.limit.usd}` : ''].filter(Boolean);
  if (ends.length) out.push(['limit', `Stops after ${ends.join(' or ')}`]);
  if (r.phase === 'needs_you') out.push(['aside', 'Set aside for you']);
  return out;
}

/** What keeps a job safe, a row each: the rules read from its code, then how its runs are kept. A page without the
 * login does not know the runs, so it says nothing about them.
 * @param {any} j @param {any} got what /api/job-runs said, or null @param {(t: number) => string} stamp
 * @returns {[string, string, boolean][]} [kind, words, is it there] */
export function safety(j, got, stamp) {
  /** @type {[string, string, boolean][]} */
  const out = (j.safety || []).map((/** @type {any} */ r) => [r.kind, r.text, r.state === 'ok']);
  const runs = got?.runs;
  if (runs?.length) out.push(['logged', `Last ${runs.length === 1 ? 'run' : `${runs.length} runs`}${runs.some((r) => r.log) ? ' with the log' : ''}, since ${stamp(runs[runs.length - 1].at)}`, true]);
  else if (runs) out.push(['logged', 'Not there yet', false]);
  return out;
}

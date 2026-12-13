// Automations on the machines page (#/auto): everything that runs by itself, one tile per workflow, grouped by what it
// serves him; tap a tile for its jobs, its place in a pipeline and what it costs.
// Data: /api/machines `flows` (hub/flows.py) joined there with the owner's workflow registry, the same file agents
// read; AI cost from /api/ai. Nothing about a workflow is written here, only how it is drawn.
import { $, ago, h, usd } from './shared.js';
import { cadence } from './machines-words.js';

const AREAS = [['brain', '🧠', 'Memory and transcripts'], ['agents', '🤖', 'Agents'], ['apps', '📱', 'Apps and games'],
  ['work', '💼', 'Work and leads'], ['watch', '🚨', 'Watchers'], ['backup', '💾', 'Backups'], ['home', '🏠', 'Home and devices'],
  ['clean', '🧹', 'Cleanup'], ['other', '❔', 'Other']];
const ORDER = ['bad', 'missing', 'down', 'running', 'ok', 'moved', 'asleep', 'unwatched', 'off'];
const WORDS = { ok: 'Working', running: 'Running now', bad: 'Broken', missing: 'Not found', down: 'Machine offline',
  moved: 'Moved', asleep: 'Machine asleep', unwatched: 'Not watched live', off: 'Switched off' };
const ALARM = new Set(['bad', 'missing']);
const NODE = { you: '👤', service: '☁️', job: '⏱️', ai: '✨', store: '🗄️', notify: '📣' };

let open = null;  // the tile key whose panel is open; kept across the 30 s refresh

const when = (t, now) => (t <= now ? ago(t) : t - now < 90 ? 'in a minute' : `in ${ago(2 * now - t).replace(' ago', '')}`);
const dot = (st) => h('i', { class: `au-dot st-${st}` });

/** {`machine/name`: {cost, model}} from /api/ai: the AI jobs page's own numbers, joined by machine and job name. */
export function aiCosts(ai) {
  const out = new Map();
  for (const j of ai?.jobs || []) {
    const [machine, rest = ''] = j.id.split('/');
    const name = rest.slice(rest.indexOf(':') + 1).replace(/^\\/, '').replace(/\.service$/, '');
    const model = (j.models || [])[0]?.name || (j.asks?.models || [])[0] || '';
    out.set(`${machine}/${name}`, { cost: j.cost || 0, model: model.split(' ')[0] });
  }
  return out;
}

/** What a tile is, in one pill: AI (and which model), a plain script, something always on, or done by hand. */
function kindOf(t, costs) {
  const ai = t.jobs.map((j) => costs.get(`${j.machine}/${j.name}`)).filter(Boolean);
  const cost = ai.reduce((sum, c) => sum + c.cost, 0);
  if (ai.length || t.jobs.some((j) => j.ai)) {
    const model = ai.filter((c) => c.model).sort((a, b) => b.cost - a.cost)[0]?.model;
    return { pill: model ? `✨ AI · ${model}` : '✨ AI', cls: 'ai', cost };
  }
  if (['service', 'app'].includes(t.kind) || (t.jobs.length && t.jobs.every((j) => j.kind === 'daemon'))) return { pill: '🟢 Always on', cls: 'on', cost };
  if (!t.jobs.length && ['agent', 'routine'].includes(t.kind)) return { pill: '👤 When you ask', cls: 'hand', cost };
  return { pill: '⚙️ Script', cls: 'script', cost };
}

/** The one fact worth a glance: what it costs (AI), how often it runs (script), and where. */
function fact(t, k) {
  if (k.cost >= 0.01) return [h('b', {}, usd(k.cost)), ' this week'];
  if (k.cls === 'on') return '';
  return t.jobs.map(cadence).find(Boolean) || '';
}

function where(t) {
  const boxes = [...new Set(t.jobs.map((j) => j.machine))];
  return boxes.length > 2 ? `${boxes.length} machines` : boxes.join(', ');
}

function lastRun(t, now) {
  if (t.jobs.some((j) => j.state === 'running')) return 'running';
  const last = Math.max(0, ...t.jobs.map((j) => j.last_run || 0));
  return last ? when(last, now) : '';
}

function pipeOf(t, pipes) { return pipes.find((p) => p.steps.some((s) => s.auto === t.key)); }

/** The tile that carries a pipeline's chain on the list: the one owning most of its steps. */
function homeOf(pipe) {
  const n = new Map();
  for (const s of pipe.steps) if (s.auto) n.set(s.auto, (n.get(s.auto) || 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1])[0]?.[0];
}

function tile(t, ctx) {
  const k = kindOf(t, ctx.costs);
  const pipe = ctx.pipes.find((p) => homeOf(p) === t.key);
  const broken = t.jobs.find((j) => j.state === t.state && j.why) || t.jobs.find((j) => j.why);
  const why = ALARM.has(t.state) ? (broken?.why || WORDS[t.state]) : null;
  const f = fact(t, k);
  return h('button', { type: 'button', class: `au-tile st-${t.state}${pipe ? ' wide' : ''}`, onclick: () => show(t.key, ctx) },
    h('span', { class: 'au-top' }, dot(t.state), h('span', { class: 'au-name' }, t.title), h('span', { class: 'au-when' }, lastRun(t, ctx.now))),
    why ? h('span', { class: 'au-why' }, why)
      : h('span', { class: 'au-meta' }, h('span', { class: `au-kind k-${k.cls}` }, k.pill), f ? h('span', { class: 'au-fact' }, f) : null,
        h('span', { class: 'au-where', translate: 'no' }, where(t))),
    pipe ? h('span', { class: 'au-chain', 'aria-hidden': 'true' }, pipe.steps.map((s) => h('i', { class: `st-${s.state}`, title: s.title }))) : null);
}

/** One card per machine that should be on and is not: five stopped tiles are one problem. */
function downCards(tiles) {
  const by = new Map();
  for (const t of tiles) for (const j of t.jobs) if (j.state === 'down') by.set(j.machine, (by.get(j.machine) || new Set()).add(t.title));
  return [...by].map(([m, names]) => h('a', { class: 'au-tile st-bad', href: `#/m/${encodeURIComponent(m)}` },
    h('span', { class: 'au-top' }, dot('bad'), h('span', { class: 'au-name', translate: 'no' }, `${m} is offline`), h('span', { class: 'au-when' }, '')),
    h('span', { class: 'au-why' }, `${names.size === 1 ? '1 automation' : `${names.size} automations`} stopped: ${[...names].join(', ')}`)));
}

function hero(tiles, loose, ctx) {
  const n = (st) => tiles.filter((t) => t.state === st).length;
  const down = new Set(tiles.flatMap((t) => t.jobs.filter((j) => j.state === 'down').map((j) => j.machine))).size;
  const need = n('bad') + n('missing') + down;
  const cost = [...ctx.costs.values()].reduce((s, c) => s + c.cost, 0);
  const bar = (list) => h('span', { class: 'au-bar' }, ORDER.map((st) => {
    const c = list.filter((t) => t.state === st).length;
    return c ? h('i', { class: `st-${st}`, style: `flex:${c}` }) : null;
  }));
  return h('section', { class: 'panel au-hero' },
    h('div', { class: 'au-sum' },
      h('h2', {}, 'Automations'),
      h('p', { class: 'au-big' }, need ? [h('strong', { class: 'bad' }, String(need)), h('span', {}, need === 1 ? 'needs a look' : 'need a look')] : h('strong', {}, 'All fine')),
      h('p', { class: 'muted' }, h('strong', {}, String(tiles.length)), ' ', h('span', {}, 'automations'), cost ? [' · ', h('span', {}, `AI ${usd(cost)} this week`)] : null),
      bar(tiles),
      h('p', { class: 'au-legend' }, ORDER.filter(n).map((st) => h('span', {}, dot(st), h('strong', {}, String(n(st))), ` ${WORDS[st].toLowerCase()}`)))),
    h('div', { class: 'au-areas' }, AREAS.filter(([a]) => tiles.some((t) => t.area === a)).map(([a, icon, label]) => {
      const list = tiles.filter((t) => t.area === a);
      const bad = list.filter((t) => ALARM.has(t.state) || t.state === 'down');
      return h('a', { class: 'au-row', href: `#/auto/${a}` }, h('span', { class: 'au-label' }, h('span', {}, icon), ' ', h('span', {}, label)), bar(list),
        h('span', { class: 'au-n' }, String(list.length)),
        h('span', { class: `au-st${bad.length ? ' bad' : ''}` }, bad.length ? bad.map((t) => t.title).join(', ') : 'all fine'));
    }),
    loose.length ? h('a', { class: 'au-row', href: '#/auto/loose' }, h('span', { class: 'au-label' }, h('span', {}, '❔'), ' ', h('span', {}, 'Not in any workflow')), h('span', {}),
      h('span', { class: 'au-n' }, String(loose.length)), h('span', { class: 'au-st' }, 'the daily check alarms on new ones')) : null));
}

/** The whole tab. */
export function automationsView(flows, ai, now, query, area) {
  const all = flows?.automations || [];
  const q = (query || '').toLowerCase();
  const hit = (t) => !q || [t.title, t.purpose, ...t.jobs.map((j) => j.name)].some((x) => (x || '').toLowerCase().includes(q));
  const tiles = all.filter(hit);
  const ctx = { costs: aiCosts(ai), pipes: flows?.pipelines || [], now, all };
  const loose = (flows?.loose || []).filter((j) => !q || (j.name || '').toLowerCase().includes(q));
  const sort = (a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || a.title.localeCompare(b.title);
  const alarms = tiles.filter((t) => ALARM.has(t.state)).sort(sort);
  const downs = downCards(tiles);
  const out = [hero(all, flows?.loose || [], ctx)];
  if (flows?.error) out.push(h('p', { class: 'problems' }, flows.error));
  if (alarms.length || downs.length) {
    out.push(h('section', { class: 'au-sec', id: 'au-needs' }, h('h2', {}, h('span', {}, '⚠️'), ' ', h('span', {}, 'Needs a look')),
      h('div', { class: 'au-grid' }, downs, alarms.map((t) => tile(t, ctx)))));
  }
  for (const [a, icon, label] of AREAS) {
    const list = tiles.filter((t) => t.area === a).sort(sort);
    if (list.length) out.push(h('section', { class: 'au-sec', id: `au-${a}` }, h('h2', {}, h('span', {}, icon), ' ', h('span', {}, label)), h('div', { class: 'au-grid' }, list.map((t) => tile(t, ctx)))));
  }
  if (loose.length) {
    out.push(h('section', { class: 'au-sec', id: 'au-loose' }, h('h2', {}, h('span', {}, '❔'), ' ', h('span', {}, 'Not in any workflow')),
      h('p', { class: 'muted' }, 'They run, or ran, but no workflow names them. A new one sets off the daily drift alarm.'),
      h('div', { class: 'au-loose' }, loose.map((j) => h('span', { class: 'au-chip' }, dot(j.state), h('span', { translate: 'no' }, j.name), h('em', { translate: 'no' }, j.machine))))));
  }
  if (!all.length) out.push(h('p', { class: 'muted' }, 'No workflow registry is set, or it is empty.'));
  requestAnimationFrame(() => {
    if (area) $(`au-${area}`)?.scrollIntoView({ block: 'start' });
    if (open) panel(all.find((t) => t.key === open), ctx);
  });
  return out;
}

// ------------------------------------------------------------------ the panel

function show(key, ctx) {
  open = key;
  panel(ctx.all.find((t) => t.key === key), ctx);
}

/** Shut the panel: Escape, the scrim, ×, or leaving the tab (machines.js render). */
export function close() {
  open = null;
  document.body.classList.remove('au-open');
}

function flowRows(pipe, t, ctx) {
  const depth = new Map();
  const deep = (id, seen = new Set()) => {
    if (depth.has(id)) return depth.get(id);
    if (seen.has(id)) return 0;  // a loop in the registry is drawn flat, never hangs the page
    seen.add(id);
    const d = Math.max(-1, ...pipe.steps.filter((s) => s.next.includes(id)).map((s) => deep(s.id, seen))) + 1;
    depth.set(id, d);
    return d;
  };
  const rows = [];
  for (const s of pipe.steps) {
    const d = deep(s.id);
    rows[d] = [...(rows[d] || []), s];
  }
  return h('div', { class: 'au-flow' }, rows.flatMap((r, i) => [i ? h('i', { class: 'au-arrow' }) : null,
    h('div', { class: 'au-frow' }, r.map((s) => {
      const target = s.auto && ctx.all.find((x) => x.key === s.auto);
      const me = s.auto === t.key;
      return h(target ? 'button' : 'span', { type: target ? 'button' : null, class: `au-node${me ? ' me' : ''}`, title: s.label,
        onclick: target && !me ? () => show(s.auto, ctx) : null }, `${NODE[s.kind] || ''} `, dot(s.state), s.title);
    }))]));
}

function panel(t, ctx) {
  if (!t) return close();
  const k = kindOf(t, ctx.costs);
  const pipe = pipeOf(t, ctx.pipes);
  const lead = t.jobs.find((j) => j.state === t.state) || t.jobs[0];
  const nextRun = Math.min(...t.jobs.map((j) => j.next_run || Infinity));
  const facts = [['Runs on', h('span', { translate: 'no' }, where(t) || '—')], ['Type', k.pill], k.cost >= 0.01 ? ['AI this week', usd(k.cost)] : null,
    Number.isFinite(nextRun) ? ['Next run', nextRun > ctx.now ? when(nextRun, ctx.now) : 'due now'] : ['When', t.trigger || '—']].filter(Boolean);
  const box = $('au-panel') || document.body.appendChild(h('aside', { id: 'au-panel', class: 'au-panel', 'aria-label': 'Automation' }));
  if (!$('au-scrim')) document.body.appendChild(h('div', { id: 'au-scrim', class: 'au-scrim', onclick: close }));
  const area = AREAS.find(([a]) => a === t.area) || AREAS[AREAS.length - 1];
  box.replaceChildren(...[
    h('button', { type: 'button', class: 'au-x', 'aria-label': 'Close', onclick: close }, '×'),
    h('p', { class: 'au-area' }, h('span', {}, area[1]), ' ', h('span', {}, area[2])),
    h('h2', {}, t.title),
    t.purpose ? h('p', { class: 'muted' }, t.purpose) : null,
    h('p', { class: `au-banner st-${t.state}` }, dot(t.state), h('span', {}, WORDS[t.state], lead?.last_run ? [' · ', h('span', {}, `ran ${when(lead.last_run, ctx.now)}`)] : null,
      lead?.why ? h('small', {}, lead.why) : null)),
    h('dl', { class: 'au-facts' }, facts.map(([a, b]) => h('div', {}, h('dt', {}, a), h('dd', {}, b)))),
    pipe ? [h('h3', {}, `Part of: ${pipe.title.split(':')[0]}`), flowRows(pipe, t, ctx)] : null,
    t.jobs.length ? [h('h3', {}, t.jobs.length === 1 ? 'Its job' : `Its ${t.jobs.length} jobs`),
      h('ul', { class: 'au-jobs' }, t.jobs.map((j) => {
        const c = ctx.costs.get(`${j.machine}/${j.name}`);
        return h('li', {}, dot(j.state), h('span', {}, h('code', { translate: 'no' }, j.name), h('small', { translate: 'no' }, j.machine)),
          h('small', {}, c?.cost >= 0.01 ? `${usd(c.cost)} · ` : '', j.state === 'running' ? 'running' : j.last_run ? when(j.last_run, ctx.now) : WORDS[j.state]));
      }))] : null,
    t.why ? [h('h3', {}, 'Why it exists'), h('p', { class: 'au-note' }, t.why)] : null].flat(2).filter(Boolean));
  if (!document.body.classList.contains('au-open')) box.querySelector('.au-x')?.focus({ preventScroll: true });
  document.body.classList.add('au-open');
}

document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && open) close(); });

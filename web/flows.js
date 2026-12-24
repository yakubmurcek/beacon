// Workflows on the machines page (#/flows, #/flow/<name>): every outcome end to end, each step live.
// The data is /api/machines `flows` (hub/flows.py), read from the owner's workflow registry: the same file agents
// read, so this picture and what they know never drift. Nothing about a workflow is written here.
import { emptyState, h } from './shared.js';
import { span } from './machines-words.js';

const KIND = { you: ['👤', 'You'], client: ['🤝', 'Your client'], service: ['☁️', 'Outside service'], job: ['⏱️', 'Job'], ai: ['✨', 'AI'],
  store: ['🗄️', 'Saved'], notify: ['📣', 'Reaches you'] };
const STATE = { ok: ['ok', 'Working'], running: ['ok', 'Running now'], bad: ['bad', 'Failing'], missing: ['warn', 'Not found on its machine'], moved: ['warn', 'Moved to another machine'],
  asleep: ['asleep', 'Machine asleep'], unwatched: ['quiet', 'Not watched live'] };
const PIPE = { ok: ['ok', 'Every watched step works'], bad: ['bad', 'A step is failing'], missing: ['warn', 'A step is not found'] };
const SVG = 'http://www.w3.org/2000/svg';

/** @param {number} sec */
const ago = (sec) => (sec < 60 ? 'just now' : `${span(sec)} ago`);

/** Steps in rows: each step one row below everything that feeds it, ordered to keep lines short. */
function layers(all) {
  const steps = all.filter((s, i) => all.findIndex((x) => x.id === s.id) === i);  // a repeated id is drawn once
  const by = new Map(steps.map((s) => [s.id, s]));
  const parents = new Map(steps.map((s) => [s.id, []]));
  for (const s of steps) for (const n of s.next) parents.get(n)?.push(s.id);
  const depth = new Map();
  const deep = (id, seen = new Set()) => {
    if (depth.has(id)) return depth.get(id);
    if (seen.has(id)) return 0;  // a loop in the registry: drawn flat, never hangs the page
    seen.add(id);
    const d = Math.max(-1, ...parents.get(id).map((p) => deep(p, seen))) + 1;
    depth.set(id, d);
    return d;
  };
  const rows = [];
  for (const s of steps) {
    const d = deep(s.id);
    rows[d] = rows[d] || [];
    rows[d].push(s);
  }
  const place = new Map();
  rows.forEach((row, r) => {
    if (r) {
      const at = (s) => { const ps = parents.get(s.id).map((p) => place.get(p)).filter((x) => x !== undefined); return ps.length ? ps.reduce((a, b) => a + b) / ps.length : 0; };
      row.sort((a, b) => at(a) - at(b));
    }
    row.forEach((s, i) => { place.set(s.id, i); });
  });
  return rows.filter(Boolean).map((row) => row.map((s) => by.get(s.id)));
}

function stateLine(s, now) {
  const [, word] = STATE[s.state] || STATE.unwatched;
  if (s.state === 'bad' && s.why) return `${word}: ${s.why}`;
  if ((s.state === 'ok' || s.state === 'running') && s.last_run) return `${word} · ran ${ago(now - s.last_run)}`;
  if (s.state === 'missing') return `${word} (${s.job})`;
  return word;
}

function node(s, now, open, pipe) {
  const key = `${pipe}/${s.id}`;
  const [icon, kind] = KIND[s.kind] || KIND.job;
  const [st] = STATE[s.state] || STATE.unwatched;
  const more = [s.breaks ? h('p', {}, h('strong', {}, 'When it breaks: '), s.breaks) : null,
    s.purpose ? h('p', { class: 'muted' }, s.purpose) : null,
    s.workflow ? h('p', { class: 'muted' }, 'Part of ', h('span', { translate: 'no' }, s.workflow),
      s.job && s.job !== s.workflow ? [' · job ', h('span', { translate: 'no' }, s.job)] : null) : null].filter(Boolean);
  const top = [h('span', { class: 'wf-icon', 'aria-hidden': 'true' }, icon),
    h('span', { class: 'wf-txt' }, h('strong', {}, s.label),
      h('span', { class: 'wf-meta' }, h('span', { class: 'wf-kind' }, kind),
        s.machine ? h('a', { class: 'job-m', href: `#/m/${encodeURIComponent(s.machine)}`, translate: 'no' }, s.machine) : null),
      h('span', { class: 'wf-state' }, h('span', { class: 'dot' }), stateLine(s, now)))];
  const attrs = { class: `wf-node st-${st}${s.state === 'running' ? ' live' : ''}`, 'data-id': s.id };
  if (!more.length) return h('div', attrs, h('div', { class: 'wf-top' }, top));
  return h('details', { ...attrs, open: open.has(key) || null,
    ontoggle: (e) => { open[e.target.open ? 'add' : 'delete'](key); } },
  h('summary', { class: 'wf-top' }, top), h('div', { class: 'wf-more' }, more));
}

/** Lines between the steps, drawn once the boxes have their places (and again on every redraw). */
function wire(board, steps) {
  const old = board.querySelector('svg.wf-lines');
  if (old) old.remove();
  const box = board.getBoundingClientRect();
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('class', 'wf-lines');
  svg.setAttribute('width', String(box.width));
  svg.setAttribute('height', String(box.height));
  svg.setAttribute('aria-hidden', 'true');
  const at = (id) => board.querySelector(`[data-id="${CSS.escape(id)}"]`)?.getBoundingClientRect();
  for (const s of steps) {
    const a = at(s.id);
    for (const n of s.next) {
      const b = at(n);
      if (!a || !b) continue;
      const x1 = a.left + a.width / 2 - box.left, y1 = a.bottom - box.top;
      const x2 = b.left + b.width / 2 - box.left, y2 = b.top - box.top;
      const mid = (y1 + y2) / 2;
      const p = document.createElementNS(SVG, 'path');
      p.setAttribute('d', `M${x1},${y1} C${x1},${mid} ${x2},${mid} ${x2},${y2 - 6}`);
      p.setAttribute('class', `wf-line${s.state === 'bad' ? ' st-bad' : ''}`);
      svg.append(p);
      const tip = document.createElementNS(SVG, 'path');
      tip.setAttribute('d', `M${x2 - 5},${y2 - 9} L${x2},${y2 - 2} L${x2 + 5},${y2 - 9}`);
      tip.setAttribute('class', 'wf-tip');
      svg.append(tip);
    }
  }
  board.prepend(svg);
}

const opened = new Set();  // steps he opened stay open across the 30 s refresh

/** One workflow as a live diagram. */
export function flowView(flows, name, now) {
  const p = (flows?.pipelines || []).find((x) => x.name === name);
  if (!p) return h('section', { class: 'panel' }, emptyState('🧭', 'No workflow by that name.', h('a', { href: '#/flows' }, 'See every workflow →')));
  const [st, word] = PIPE[p.state] || PIPE.ok;
  // a phone stacks the steps: no lines there, an arrow between rows and a frame round steps that run side by side
  const board = h('div', { class: 'wf-board' }, layers(p.steps).flatMap((row, i) => [
    i ? h('div', { class: 'wf-arrow', 'aria-hidden': 'true' }, '↓') : null,
    h('div', { class: `wf-row${row.length > 1 ? ' wf-many' : ''}` },
      row.length > 1 ? h('span', { class: 'wf-together' }, i ? 'Then, side by side' : 'Starts with any of these') : null,
      row.map((s) => node(s, now, opened, p.name)))]));
  const redraw = () => { if (board.isConnected) wire(board, p.steps); };
  requestAnimationFrame(redraw);
  board.addEventListener('toggle', () => requestAnimationFrame(redraw), true);
  const counts = { live: p.steps.filter((s) => s.state !== 'unwatched').length, all: p.steps.length };
  return h('section', { class: 'panel wf' },
    h('a', { class: 'wf-back', href: '#/flows' }, '← Every workflow'),
    h('div', { class: 'panel-head' }, h('h2', {}, p.title)),
    p.why ? h('p', { class: 'wf-why' }, p.why) : null,
    h('p', { class: `wf-sum st-${st}` }, h('span', { class: 'dot' }), h('strong', {}, word),
      h('span', { class: 'muted' }, `${counts.live} of ${counts.all} steps watched live · tap a step for what happens when it breaks`)),
    board);
}

/** Every workflow as a card: its name, its state, its steps as a strip of icons. */
export function flowsList(flows) {
  const pipes = flows?.pipelines || [];
  const err = flows?.error ? h('p', { class: 'problems' }, flows.error) : null;
  if (!pipes.length) {
    return h('section', { class: 'panel' }, err, emptyState('🧭', 'No workflow is drawn yet.',
      'Each one comes from the workflow registry named in the settings (workflows.registry).'));
  }
  return h('section', { class: 'panel wf-list' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'Workflows'),
      h('span', { class: 'sum' }, h('strong', {}, String(pipes.length)), ' end to end, every step live')), err,
    h('div', { class: 'wf-cards' }, pipes.map((p) => {
      const [st, word] = PIPE[p.state] || PIPE.ok;
      return h('a', { class: `wf-card st-${st}`, href: `#/flow/${encodeURIComponent(p.name)}` },
        h('strong', {}, p.title),
        h('span', { class: 'wf-strip', 'aria-hidden': 'true' }, p.steps.map((s) =>
          h('span', { class: `wf-chip st-${(STATE[s.state] || STATE.unwatched)[0]}` }, (KIND[s.kind] || KIND.job)[0]))),
        h('span', { class: 'wf-state' }, h('span', { class: 'dot' }), `${word} · ${p.steps.length} steps`));
    })));
}

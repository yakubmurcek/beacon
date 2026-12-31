// "How this list was made" at the foot of /events: one weekly run of the scouts. The replay with Play, how many events
// each step kept, which scout saw what, and the past runs. Every number is counted by the hub (hub/eventscout.py).
import { clock, dayLong, dayShort, emptyState, h, num, s, usd } from './shared.js';

const LEFT = 6;                                    // left-out events drawn before "Show all"
const PLAY_MS = 22000;                             // a whole run in this long

const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>',
  play: '<path d="M7 4.5v15l12-7.5z"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  train: '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 11h14M9 14h.01M15 14h.01M8 17l-2 4M16 17l2 4"/>',
  bus: '<rect x="4" y="4" width="16" height="14" rx="2"/><path d="M4 12h16M8 15h.01M16 15h.01M7 18v2M17 18v2"/>',
  bed: '<path d="M3 5v14M3 15h18v4M21 15v-2a4 4 0 0 0-4-4h-6v6"/><circle cx="7" cy="11" r="2"/>',
  home: '<path d="m3 11 9-7 9 7"/><path d="M6 9.5V20h12V9.5"/>',
  door: '<path d="M4 21h16"/><path d="M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17"/><circle cx="14" cy="12" r="1"/>',
  link: '<path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
  memory: '<path d="M20 11a8 8 0 0 0-14.9-3.9L3 9"/><path d="M3 4v5h5"/><path d="M12 8v4l3 2"/><path d="M4 14a8 8 0 0 0 15.5 1.5"/>',
  pin: '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  merge: '<path d="M6 3v4c0 4 6 4 6 8v6"/><path d="M18 3v4c0 4-6 4-6 8"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  calendar: '<rect x="4" y="5" width="16" height="16" rx="2"/><path d="M4 10h16M8 3v4M16 3v4"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  cross: '<path d="M6 6l12 12M18 6 6 18"/>',
  eye: '<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/>',
  out: '<path d="M8 16 17 7"/><path d="M9.5 7H17v7.5"/>',
  ticket: '<path d="M4 7h16v3a2 2 0 0 0 0 4v3H4v-3a2 2 0 0 0 0-4z"/><path d="M14 7v10"/>',
  people: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.6 2.6-6 6-6s6 2.4 6 6"/><path d="M16 5.2a3.2 3.2 0 0 1 0 5.8M17.5 14.4c2.2.8 3.5 2.8 3.5 5.6"/>',
};
export const ic = (name) => h('span', { class: 'ic', 'aria-hidden': 'true',
  html: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>` });

// ------------------------------------------------------------------ words

const WHO = { a: 'Scout A', b: 'Scout B', lead: 'Merge', code: 'Checks' };
export const plural = (n, one) => `${num(n)} ${n === 1 ? one : `${one}s`}`;
export const GOOD = 6;                             // the scout's own bar for the phone
/** What a score of the scouts means, in a word. */
export const fit = (n) => (n >= 8 ? 'Great' : n >= GOOD ? 'Good' : n >= 4 ? 'Fair' : 'Weak');
export const best = (e) => Math.max(e.clients, e.job);
const mmss = (sec) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, '0')}`;
/** "claude-sonnet-5-5" as people say it. */
function modelName(m) {
  const x = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-|$)/.exec(m || '');
  return x ? `${x[1][0].toUpperCase()}${x[1].slice(1)} ${x[2]}${x[3] ? `.${x[3]}` : ''}` : m;
}
/** The sites a step touched, as people know them: not the address of a site's API. */
const sites = (what) => [...new Set(what.replace(/\b(api\.)?lu\.ma\b/g, 'luma.com').split(', '))].join(', ');
const badge = (k) => h('i', { class: `who w-${k}` }, k.toUpperCase());

// ------------------------------------------------------------------ what went wrong in this run

/** What followed a try that brought nothing. */
function secondTry(run, t) {
  const next = run.tries.find((o) => o.name === t.name && o.try === t.try + 1);
  if (next) return next.result === 'ok' ? 'The second try worked.' : 'It got one more try.';
  return t.try > 1 ? 'Two tries are the most it gets.' : 'Another try could not help.';
}

/** One line per kind of trouble, both scouts together when they had the same one; calm when the second try worked. */
function failedTries(run) {
  const lines = new Map();
  for (const t of run?.tries ?? []) {
    if (t.result === 'ok') continue;
    const after = secondTry(run, t), key = `${t.try} ${t.result} ${after}`;
    lines.set(key, { ...t, after, who: [...(lines.get(key)?.who ?? []), WHO[t.name]].sort((a, b) => a.localeCompare(b)) });
  }
  return [...lines.values()].map((t) => h('p', { class: t.after.endsWith('worked.') ? 'ev-old' : 'ev-warn' }, ic('clock'),
    h('span', null, h('b', null, `${t.who.join(' and ')}: ${t.result}.`), ' ', t.after)));
}

function troubles(run, back) {
  const out = failedTries(run);
  const say = (what, then) => out.unshift(h('p', { class: 'ev-warn' }, ic('alert'), h('span', null, h('b', null, what), ' ', then)));
  if (!run.failed && run.missing.length) {
    const both = run.missing.length > 1;
    say(both ? 'Neither scout brought a list.' : `${WHO[run.missing[0]]} brought no list.`, both ? 'This one is from the known sites only.' : 'This one is without it.');
  }
  if (run.failed) say('This run failed.', run.failed);
  if (back) out.unshift(h('p', { class: 'ev-old' }, ic('calendar'), h('span', null, `Run of ${dayLong(run.at)}`), h('button', { type: 'button', onclick: back }, 'Newest run')));
  return out;
}

// ------------------------------------------------------------------ the replay

const player = { at: 0, frame: 0, end: 1, draw: () => {} };
const LANE_H = 46;

function stopPlay() {
  cancelAnimationFrame(player.frame);
  player.frame = 0;
}

/** What a scout did up to now, newest on top. */
function feedRows(agent, at) {
  const done = agent.steps.filter(([t, kind]) => t <= at && kind !== 'read').slice(-5).reverse();
  if (!done.length) return [h('li', { class: 'none' }, 'Reads its brief…')];
  return done.map(([, kind, what]) => h('li', null, ic(kind === 'search' ? 'search' : 'globe'), h('span', null, kind === 'search' ? what : sites(what))));
}

/** One lane: its line, then a mark per action: a ring for a search, a dot for a site opened, a tick for reading. */
function lane(a, y, x) {
  const from = x(a.start), to = Math.max(x(a.end), from + 2);
  const marks = a.steps.map(([t, kind]) => {
    const at = { class: `mk ${kind}`, 'data-t': String(t) };
    return kind === 'read' ? s('path', { ...at, d: `M${x(t)} ${y - 4}v8` }) : s('circle', { ...at, cx: x(t), cy: y, r: kind === 'search' ? 6 : 4 });
  });
  return s('g', { class: `lane w-${a.name}` }, s('text', { x: 0, y: y + 5 }, WHO[a.name]),
    s('path', { class: 'ln', d: `M${from} ${y}H${to}`, 'data-from': String(from), 'data-to': String(to), 'data-y': String(y) }), ...marks);
}

function timeline(run, box) {
  const w = Math.max(280, box.clientWidth), left = w < 560 ? 62 : 84, right = 10;
  const [codeFrom, codeTo] = run.code;
  const lanes = [...run.agents].sort((a, b) => (a.name === 'lead' ? 1 : b.name === 'lead' ? -1 : a.name.localeCompare(b.name)));
  if (codeTo > codeFrom && !run.failed) lanes.push({ name: 'code', start: codeFrom, end: codeTo, steps: [] });
  const x = (t) => left + ((w - left - right) * t) / player.end;
  const height = lanes.length * LANE_H + 22, minutes = player.end / 60;
  const every = [1, 2, 5, 10, 20].find((n) => minutes / n <= (w < 560 ? 4 : 8)) || 60;
  const ticks = Array.from({ length: Math.floor(minutes / every) + 1 }, (_, i) => i * every).filter((m) => x(m * 60) < w - 20);
  const svg = s('svg', { viewBox: `0 0 ${w} ${height}`, width: w, height, role: 'img',
    'aria-label': `Timeline of ${run.steps} actions by the scouts, then the merge and the checks by code` },
  ...ticks.map((m) => s('g', { class: 'tick' }, s('path', { d: `M${x(m * 60)} 4V${height - 18}` }), s('text', { x: x(m * 60), y: height - 3 }, m ? `${m} min` : 'start'))),
  ...lanes.map((a, i) => lane(a, 24 + i * LANE_H, x)),
  s('path', { class: 'head', d: `M0 4V${height - 18}` }));
  box.replaceChildren(svg);
  return { svg, x, left, right };
}

/** Moves the picture to player.at: marks, lines, the clock, both feeds and the numbers further down the page. */
function drawAt(ui, feeds) {
  const { view, clock, slider, button } = ui, at = player.at, live = player.frame !== 0, over = at >= player.end;
  for (const m of view.svg.querySelectorAll('.mk')) {
    const t = Number(m.getAttribute('data-t'));
    m.classList.toggle('off', t > at);
    m.classList.toggle('now', live && t <= at && at - t < player.end / 60);
  }
  for (const l of view.svg.querySelectorAll('.ln')) {
    const from = Number(l.getAttribute('data-from')), to = Math.min(Number(l.getAttribute('data-to')), view.x(at));
    l.classList.toggle('off', view.x(at) < from);
    l.setAttribute('d', `M${from} ${l.getAttribute('data-y')}H${Math.max(from, to)}`);
  }
  const head = view.svg.querySelector('.head');
  head.setAttribute('transform', `translate(${view.x(at)} 0)`);
  head.classList.toggle('off', over);
  clock.textContent = mmss(at);
  slider.value = String(at);
  slider.setAttribute('aria-valuetext', mmss(at));
  const word = live ? 'Pause' : 'Play';
  if (button.textContent !== word) button.replaceChildren(ic(live ? 'pause' : 'play'), word);
  for (const f of feeds) {
    const upTo = f.a.steps.filter(([t]) => t <= at).length;
    if (f.upTo !== upTo) f.list.replaceChildren(...feedRows(f.a, at));
    f.upTo = upTo;
  }
  for (const el of document.querySelectorAll('[data-stage]')) el.classList.toggle('later', Number(el.getAttribute('data-stage')) > at);
}

function togglePlay() {
  if (player.frame) { stopPlay(); player.draw(); return; }
  const from = player.at >= player.end ? 0 : player.at;
  let began = 0;
  const step = (now) => {
    began = began || now;
    player.at = Math.min(player.end, from + ((now - began) * player.end) / PLAY_MS);
    player.frame = player.at >= player.end ? 0 : requestAnimationFrame(step);
    player.draw();
  };
  player.at = from;
  player.frame = requestAnimationFrame(step);
  player.draw();
}

/** Where a scout looks: beyond the known sites when code read those, else the source list from its own end. */
function beat(run, name) {
  if (run.sources.length) return name === 'a' ? 'new places, Ostrava first' : 'new places, Praha first';
  return name === 'a' ? 'known sources, top down' : 'the same list, bottom up';
}

function replay(run) {
  const scouts = run.agents.filter((a) => a.name !== 'lead').sort((a, b) => a.name.localeCompare(b.name));
  if (!scouts.length) {
    return h('section', { id: 'replay', class: 'panel' }, h('h2', { class: 'ev-h2' }, 'Replay'),
      emptyState('🎞️', 'This run kept no step-by-step record.', 'Its numbers and events are still here.'));
  }
  player.end = player.at = Math.max(run.code[1], 1);
  const count = (kind) => scouts.reduce((n, a) => n + a.steps.filter((x) => x[1] === kind).length, 0);
  const box = h('div', { class: 'ev-lanes' });
  const ui = { view: null, clock: h('span', { class: 'ev-clock' }), button: h('button', { type: 'button', class: 'primary ev-play', onclick: togglePlay }),
    slider: h('input', { type: 'range', class: 'ev-slider', min: '0', max: String(player.end), step: 'any', 'aria-label': 'Move through the run' }) };
  const feeds = scouts.map((a) => ({ a, upTo: -1, list: h('ul', null) }));
  player.draw = () => { if (ui.view) drawAt(ui, feeds); };
  ui.slider.addEventListener('input', () => { stopPlay(); player.at = Number(ui.slider.value); player.draw(); });
  new ResizeObserver(() => {
    if (!box.isConnected || (ui.view && Number(ui.view.svg.getAttribute('width')) === Math.max(280, box.clientWidth))) return;
    ui.view = timeline(run, box);
    ui.slider.style.marginLeft = `${ui.view.left - 8}px`;  // its knob's middle stays under the playhead
    ui.slider.style.width = `calc(100% - ${ui.view.left + ui.view.right - 16}px)`;
    player.draw();
  }).observe(box);
  const fact = (cls, n, word) => h('span', null, cls ? h('i', { class: `key ${cls}`, 'aria-hidden': 'true' }) : null, h('b', null, num(n)), word);
  const models = [...new Set(run.agents.map((a) => modelName(a.model)).filter(Boolean))].join(', ');
  return h('section', { id: 'replay', class: 'panel ev-replay' },
    h('div', { class: 'ev-bar' },
      h('div', null, h('h2', { class: 'ev-h2' }, 'Replay'), h('p', { class: 'ev-p' }, 'Searches and site visits, minute by minute.')),
      h('div', { class: 'ev-ctl' }, ui.clock, ui.button)),
    h('div', { class: 'ev-facts' }, fact('search', count('search'), 'web searches'), fact('open', count('open'), 'site visits'),
      fact('read', count('read'), 'reads and notes'), fact('', run.sites, 'different sites')),
    box, ui.slider,
    h('div', { class: 'ev-feeds' }, feeds.map((f) => h('div', { class: `ev-feed w-${f.a.name}` },
      h('h3', null, badge(f.a.name), WHO[f.a.name], h('small', null, beat(run, f.a.name))), f.list))),
    h('p', { class: 'note' }, `${dayLong(run.at, true)} · ${mmss(player.end)} min · ${models} · ${num(run.tokens)} tokens written${run.cost ? ` · ${usd(run.cost)} at list price` : ''}`));
}

// ------------------------------------------------------------------ who did what: the AI, then plain code

/** A bar cut into parts: [css class, amount, word]; the words are on hover and for a screen reader. */
function bar(parts) {
  const real = parts.filter(([, n]) => n > 0);
  return h('div', { class: 'ev-split', role: 'img', 'aria-label': real.map(([, n, word]) => `${n} ${word}`).join(', ') },
    real.map(([cls, n, word]) => h('i', { class: cls, style: `flex-grow:${n}`, title: `${n} ${word}` })));
}

const stage = (at, icon, n, word, mark) => h('div', { class: 'ev-stage', 'data-stage': String(at) },
  h('div', { class: 'ev-n' }, ic(icon), h('b', null, num(n))), h('p', null, word), mark);

function phoneWord(run) {
  if (run.sent) return 'sent to my phone';
  if (!run.picked) return 'nothing new this time';
  return run.trial ? 'best new ones, not sent (trial run)' : 'best new ones for my phone';
}

function flow(run) {
  const scouts = run.agents.filter((a) => a.name !== 'lead'), merge = run.agents.find((a) => a.name === 'lead');
  const t1 = Math.max(0, ...scouts.map((a) => a.end)), t2 = merge ? merge.end : t1, [from, to] = run.code;
  const code = (part) => from + (to - from) * part;
  const { ok, dead, blocked, unknown } = run.links, tried = ok + dead + blocked, { a, b, c } = run.found_by, phone = run.sent || run.picked;
  return h('section', { class: 'ev-flow', 'aria-label': 'How many events each step kept' },
    h('div', { class: 'ev-side ai' }, h('h2', null, ic('spark'), 'Found and scored'), h('div', { class: 'ev-stages' },
      stage(t1, 'search', run.found, 'found, doubles included', a || b || c ? bar([['known', c ?? 0, 'on known sites, by code'], ['a', a ?? 0, 'by scout A'], ['b', b ?? 0, 'by scout B']]) : bar([['new', run.found, 'found']])),
      stage(t2, 'merge', run.new, 'left without doubles', bar([['new', run.new, 'left'], ['rest', Math.max(0, run.found - run.new), 'doubles or dropped']])))),
    h('div', { class: 'ev-side code' }, h('h2', null, ic('gear'), 'Checked and picked'), h('div', { class: 'ev-stages' }, ...(tried ? [
      stage(code(0.05), 'memory', run.remembered, 'added from the last run', bar([['rem', run.remembered, 'remembered'], ['rest', run.new, 'found now']])),
      stage(code(0.9), 'link', ok, `of ${num(run.events)} links open`,
        bar([['ok', ok, 'open'], ['dead', dead, 'gone'], ['rest', blocked + unknown, 'not checked']])),
      stage(code(0.95), 'door', run.shut, 'marked closed or full', bar([['warn', run.shut, 'closed or full'], ['rest', run.events - run.shut, 'not marked']]))] : []),
      stage(to, 'phone', phone, phoneWord(run), h('div', { class: 'ev-slots', 'aria-hidden': 'true' }, [0, 1, 2].map((i) => h('i', { class: i < phone ? 'on' : null }))))),
    tried ? null : h('p', { class: 'ev-p' }, 'An older run: link checks and memory came after it.')));
}

// ------------------------------------------------------------------ the known sites, and what was left out

const outLink = (e) => (e.url ? h('a', { href: e.url, target: '_blank', rel: 'noopener' }, e.title) : e.title);

/** The sites code reads every week: what each gave, the ones it could not read first. */
function knownSites(run) {
  const left = [...run.unjudged.map((e) => ({ ...e, why: 'not scored' })), ...run.dropped];
  const row = (e) => h('li', null, h('span', null, outLink(e)), h('small', null, e.why));
  const list = h('ul', null, left.slice(0, LEFT).map(row));
  const more = h('button', { type: 'button', class: 'ev-more', onclick: () => { list.append(...left.slice(LEFT).map(row)); more.remove(); } }, `Show all ${num(left.length)}`);
  if (!run.sources.length && !left.length) return null;
  const bad = run.sources.filter((x) => x.problem), good = run.sources.filter((x) => !x.problem).sort((p, q) => q.events - p.events);
  const chip = (x) => h('li', { class: x.problem ? 'bad' : x.events ? '' : 'none' }, ic(x.problem ? 'alert' : 'check'), h('span', null, x.name),
    h('b', { title: x.problem || null }, x.problem || num(x.events)));
  const read = bad.length ? `${num(good.length)} of ${num(run.sources.length)} read, ${num(bad.length)} would not open.` : `All ${num(good.length)} read, every week the same way.`;
  return h('section', { id: 'sites', class: 'panel ev-sites' }, h('h2', { class: 'ev-h2' }, 'Known sites'),
    h('p', { class: 'ev-p' }, run.sources.length ? read : 'This run brought no list of the sites.'),
    run.sources.length ? h('ul', { class: 'ev-sitelist' }, [...bad, ...good].map(chip)) : null,
    left.length ? h('div', { class: 'ev-left' }, h('h3', null, `${plural(left.length, 'event')} left out, and why`), list, left.length > LEFT ? more : null) : null);
}

// ------------------------------------------------------------------ which scout saw what, and the past runs

function twoScouts(run) {
  const { only_a: a, only_b: b, both } = run, oval = (cls, x) => s('ellipse', { class: cls, cx: x, cy: 56, rx: 96, ry: 54 });
  const part = (x, n, word) => [s('text', { class: 'n', x, y: 60 }, String(n)), s('text', { class: 'w', x, y: 82 }, word)];
  const lone = run.events_list.filter((e) => !e.remembered && e.series == null && e.found_by.length === 1 && e.found_by[0] !== 'c').sort((p, q) => best(q) - best(p)).slice(0, 4);
  return h('section', { id: 'two', class: 'panel ev-two' }, h('h2', { class: 'ev-h2' }, run.known ? 'What the scouts added' : 'Who found what'),
    run.known ? h('p', { class: 'ev-p' }, `On top of ${plural(run.known, 'event')} from the known sites.`) : null,
    h('div', { class: 'ev-venn' },
      s('svg', { viewBox: '0 0 360 112', role: 'img', 'aria-label': `Only scout A found ${a}, both ${both}, only scout B ${b}` },
        oval('w-a', 122), oval('w-b', 238), ...part(84, a, 'only A'), ...part(180, both, 'both'), ...part(276, b, 'only B')),
      lone.length ? h('div', { class: 'ev-lone' }, h('h3', null, 'Best ones seen by one scout'),
        h('ul', null, lone.map((e) => h('li', null, badge(e.found_by[0]), h('span', null, e.title), h('b', null, fit(best(e))))))) : null));
}

/** The hour too, when that day had more than one run. */
const hourOf = (r, runs) => (runs.filter((o) => dayShort(o.at) === dayShort(r.at)).length > 1
  ? h('small', null, clock(r.at)) : null);

function runRow(r, run, most, runs, pick) {
  const word = r.failed || [plural(r.events, 'date'), r.sent ? `${num(r.sent)} sent` : r.trial ? 'trial run' : ''].filter(Boolean).join(', ');
  return h('button', { type: 'button', class: `ev-run${run.id === r.id ? ' on' : ''}${r.failed ? ' failed' : ''}`, 'aria-pressed': String(run.id === r.id), onclick: () => pick(r.id) },
    h('span', { class: 'd' }, dayShort(r.at), hourOf(r, runs)),
    h('span', { class: 'b' }, r.failed ? 'Failed' : h('span', { style: `width:${(100 * r.events) / most}%` },
      bar([['known', r.known, 'known sites'], ['a', r.only_a, 'only scout A'], ['mix', r.both, 'both scouts'], ['b', r.only_b, 'only scout B'], ['rest', r.remembered, 'remembered']]))),
    h('span', { class: 'n' }, word));
}

function pastRuns(x, run, pick) {
  const most = Math.max(1, ...x.runs.map((r) => r.events));
  return h('section', { id: 'past', class: 'panel ev-past' }, h('h2', { class: 'ev-h2' }, 'Past runs'), h('p', { class: 'ev-p' }, 'Tap one to open it.'),
    h('div', { class: 'ev-runs' }, x.runs.slice(0, 12).map((r) => runRow(r, run, most, x.runs, pick))),
    h('p', { class: 'ev-keys' }, [['known', 'known sites'], ['a', 'only A'], ['mix', 'both'], ['b', 'only B'], ['rest', 'remembered']].map(([cls, word]) => h('span', null, h('i', { class: cls }), word))));
}

/** The whole section's inside. `pick(id)` opens a past run here, '' goes back to the newest; the list above stays. */
export function howParts(x, given, isOld, pick) {
  const run = { sources: [], unjudged: [], dropped: [], tries: [], ...given };  // a run kept by an older hub has none of these
  stopPlay();
  player.draw = () => {};
  const past = pastRuns(x, run, pick), notes = troubles(run, isOld ? () => pick('') : null);
  if (run.failed) return [...notes, run.agents.length ? replay(run) : null, past].filter((el) => el !== null);
  return [...notes, replay(run), flow(run), knownSites(run), h('div', { class: 'ev-pair' }, twoScouts(run), past)].filter((el) => el !== null);
}

export const isPlaying = () => player.frame !== 0;

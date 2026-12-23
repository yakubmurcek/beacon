// Networking scout (/events): one weekly run, replayed. Two AI scouts look for events apart from each other, a third
// run merges and scores, and plain code checks, remembers and picks. The page shows what each really did (the trace
// from its own transcript), the numbers at every step, the scored events, the past runs and what happens when
// something breaks. Reads GET /api/eventscout (hub/eventscout.py), which counts every number; nothing is written here.
import { $, api, ago, date, dayLong, dayShort, emptyState, h, num, s, showError, snap } from './shared.js';

/** @type {any} */
let data = snap.get('events');
let painted = '';
let chosen = '';                                   // a past run he tapped; '' = the newest
const st = { mark: 'all', city: 'all', sort: 'best', all: false };
const FIRST = 8;                                   // event cards drawn before "Show all"
const PLAY_MS = 22000;                             // a whole run in this long
const GOOD = 6;                                    // the scout's own bar for the phone

const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>',
  play: '<path d="M7 4.5v15l12-7.5z"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  door: '<path d="M4 21h16"/><path d="M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17"/><circle cx="14" cy="12" r="1"/>',
  link: '<path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
  memory: '<path d="M20 11a8 8 0 0 0-14.9-3.9L3 9"/><path d="M3 4v5h5"/><path d="M12 8v4l3 2"/><path d="M4 14a8 8 0 0 0 15.5 1.5"/>',
  pin: '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  merge: '<path d="M6 3v4c0 4 6 4 6 8v6"/><path d="M18 3v4c0 4-6 4-6 8"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  calendar: '<rect x="4" y="5" width="16" height="16" rx="2"/><path d="M4 10h16M8 3v4M16 3v4"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  hub: '<circle cx="12" cy="12" r="3"/><path d="M12 3v6M12 15v6M3 12h6M15 12h6"/>',
  file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
};
const ic = (name) => h('span', { class: 'ic', 'aria-hidden': 'true',
  html: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>` });

// ------------------------------------------------------------------ words

const WHO = { a: 'Scout A', b: 'Scout B', lead: 'Merge', code: 'Code' };
const plural = (n, one) => `${num(n)} ${n === 1 ? one : `${one}s`}`;
const best = (e) => Math.max(e.clients, e.job);
const mmss = (sec) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, '0')}`;
const day = (e) => e.start.slice(0, 10);
const hour = (e) => (!e.start.includes('T') || e.start.includes('T00:00') ? '' : e.start.slice(11, 16));
/** "claude-sonnet-5-5" as people say it. */
function modelName(m) {
  const x = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-|$)/.exec(m || '');
  return x ? `${x[1][0].toUpperCase()}${x[1].slice(1)} ${x[2]}${x[3] ? `.${x[3]}` : ''}` : m;
}
/** The sites a step touched, as people know them: not the address of a site's API. */
const sites = (what) => [...new Set(what.replace(/\b(api\.)?lu\.ma\b/g, 'luma.com').split(', '))].join(', ');
const badge = (k) => h('i', { class: `who w-${k}` }, k.toUpperCase());

// ------------------------------------------------------------------ the head, and what is wrong right now

const isLate = (x) => x.runs[0] && Date.now() / 1000 - x.runs[0].at > x.late_days * 86400;

function health(x) {
  const last = x.runs[0], job = x.job;
  const bad = !last || last.failed || isLate(x) || ['failed', 'down'].includes(job?.status);
  return h('a', { class: `ev-health${bad ? ' bad' : ''}`, title: 'The weekly job on its machine',
    href: job?.machine ? `/machines#/m/${encodeURIComponent(job.machine)}` : '/machines#/jobs' },
  h('span', { class: `dot ${bad ? 'dead' : 'fresh'}` }),
  h('span', null, last ? `Last run ${dayLong(last.at)}` : 'No run yet'),
  h('span', { class: 'muted' }, job?.next_run ? `Next ${dayLong(job.next_run)}` : 'Runs every Monday'));
}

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
    const then = secondTry(run, t), key = `${t.try} ${t.result} ${then}`;
    lines.set(key, { ...t, then, who: [...(lines.get(key)?.who ?? []), WHO[t.name]].sort() });
  }
  return [...lines.values()].map((t) => h('p', { class: t.then.endsWith('worked.') ? 'ev-old' : 'ev-warn' }, ic('clock'),
    h('span', null, h('b', null, `${t.who.join(' and ')}: ${t.result}.`), ' ', t.then)));
}

function warnings(x, run) {
  const last = x.runs[0], out = [];
  const say = (what, then) => out.push(h('p', { class: 'ev-warn' }, ic('alert'), h('span', null, h('b', null, what), ' ', then)));
  if (isLate(x)) say('A week is missing.', `The last run was ${ago(last.at)}.`);
  if (last?.failed && run?.id !== last.id) say('The last run failed.', `${last.failed} Below is the last one that worked.`);
  if (run?.failed) say('This run failed.', run.failed);
  out.push(...failedTries(run));
  if (!run?.failed && run?.missing.length) say(`${WHO[run.missing[0]]} brought no list.`, 'The other list still went out.');
  if (chosen && run) {
    out.push(h('p', { class: 'ev-old' }, ic('calendar'), h('span', null, `This is the run of ${dayLong(run.at)}.`),
      h('button', { type: 'button', onclick: () => void pick('') }, x.runs[0].failed ? 'Back to the last list' : 'Back to the last run')));
  }
  return out;
}

function hero(x, run) {
  return h('section', { class: 'ev-hero' },
    h('div', { class: 'ev-title' }, h('h1', null, 'Networking scout'), health(x)),
    h('p', { class: 'ev-lead' }, 'Every Monday two AI scouts look for events where I can meet clients. The best three reach my phone.'),
    ...warnings(x, run));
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
  const word = live ? 'Pause' : over ? 'Play the run' : 'Play';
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

function replay(run) {
  const scouts = run.agents.filter((a) => a.name !== 'lead').sort((a, b) => a.name.localeCompare(b.name));
  if (!scouts.length) {
    return h('section', { id: 'replay', class: 'panel' }, h('h2', { class: 'ev-h2' }, 'Watch the run'),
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
      h('div', null, h('h2', { class: 'ev-h2' }, 'Watch the run'), h('p', { class: 'ev-p' }, 'Every mark is one real action, read from the scouts’ own logs.')),
      h('div', { class: 'ev-ctl' }, ui.clock, ui.button)),
    h('div', { class: 'ev-facts' }, fact('search', count('search'), 'web searches'), fact('open', count('open'), 'site visits'),
      fact('read', count('read'), 'reads and notes'), fact('', run.sites, 'different sites')),
    box, ui.slider,
    h('div', { class: 'ev-feeds' }, feeds.map((f) => h('div', { class: `ev-feed w-${f.a.name}` },
      h('h3', null, badge(f.a.name), WHO[f.a.name], h('small', null, f.a.name === 'a' ? 'known sources, top down' : 'the same list, bottom up')), f.list))),
    h('p', { class: 'note' }, `${dayLong(run.at, true)} · ${mmss(player.end)} min · ${models} · ${num(run.tokens)} tokens written${run.cost ? ` · $${run.cost.toFixed(2)} at list price, covered by my plan` : ''}`));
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
  const { ok, dead, blocked, unknown } = run.links, tried = ok + dead + blocked, { a, b } = run.found_by, phone = run.sent || run.picked;
  return h('section', { class: 'ev-flow', 'aria-label': 'What the AI did and what plain code did' },
    h('div', { class: 'ev-side ai' }, h('h2', null, ic('spark'), 'AI finds and judges'), h('div', { class: 'ev-stages' },
      stage(t1, 'search', run.found, 'found by the two scouts', a && b ? bar([['a', a, 'by scout A'], ['b', b, 'by scout B']]) : bar([['new', run.found, 'found']])),
      stage(t2, 'merge', run.new, 'left without doubles, scored', bar([['new', run.new, 'left'], ['rest', Math.max(0, run.found - run.new), 'doubles or dropped']])))),
    h('div', { class: 'ev-side code' }, h('h2', null, ic('gear'), 'Plain code checks and decides'), h('div', { class: 'ev-stages' }, ...(tried ? [
      stage(code(0.05), 'memory', run.remembered, 'added from the last run', bar([['rem', run.remembered, 'remembered'], ['rest', run.new, 'found now']])),
      stage(code(0.9), 'link', ok, `of ${num(run.events)} links open`,
        bar([['ok', ok, 'open'], ['dead', dead, 'gone'], ['rest', blocked + unknown, 'not checked']])),
      stage(code(0.95), 'door', run.shut, 'marked closed or full', bar([['warn', run.shut, 'closed or full'], ['rest', run.events - run.shut, 'not marked']]))] : []),
      stage(to, 'phone', phone, phoneWord(run), h('div', { class: 'ev-slots', 'aria-hidden': 'true' }, [0, 1, 2].map((i) => h('i', { class: i < phone ? 'on' : null }))))),
    tried ? null : h('p', { class: 'ev-p' }, 'An older run: link checks and memory came after it.')));
}

// ------------------------------------------------------------------ the events

/** @type {[string, string, string | null, (e: any) => boolean][]} */
const MARKS = [
  ['all', 'All', null, () => true],
  ['picked', 'For my phone', 'phone', (e) => e.picked],
  ['shut', 'Closed or full', 'door', (e) => e.access === 'closed' || e.access === 'waitlist'],
  ['new', 'Found now', 'search', (e) => !e.remembered],
  ['remembered', 'Remembered', 'memory', (e) => e.remembered],
];

const scoreBar = (word, n) => h('div', { class: `ev-score${n >= GOOD ? ' hi' : ''}` }, h('span', null, word),
  h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${n * 10}%` })), h('b', null, String(n)));

function marksOf(e, more) {
  const days = [e, ...more].filter((o) => o.picked || o.sent).length, on = days > 1 ? `, ${days} days` : '';
  const mark = (cls, icon, text, title) => h('span', { class: `ev-mark ${cls}`, title }, ic(icon), text);
  return [
    e.sent ? mark('good', 'phone', `Sent to my phone${on}`) : e.picked ? mark('good', 'phone', `For my phone${on}`) : null,
    e.access === 'closed' ? mark('warn', 'alert', 'Write to the organizer first') : null,
    e.access === 'waitlist' ? mark('warn', 'alert', 'Full, join the waitlist') : null,
    e.link === 'dead' ? mark('bad', 'ban', 'Page is gone, never sent') : null,
    e.link === 'blocked' ? mark('', 'ban', 'Link not checked, the site refuses robots') : null,
    e.remembered ? mark('', 'memory', 'Remembered', 'Not found again this time, kept from an earlier run') : null,
  ].filter(Boolean);
}

function eventCard(e, list) {
  const i = list.indexOf(e), more = list.filter((o) => o.series === i), marks = marksOf(e, more);
  return h('article', { class: `ev-card${best(e) >= GOOD ? ' top' : ''}` },
    h('div', { class: 'ev-date' }, h('span', null, date(day(e), { month: 'short' })), h('b', null, date(day(e), { day: 'numeric' })),
      h('small', null, `${date(day(e), { weekday: 'short' })} ${hour(e)}`)),
    h('div', { class: 'ev-body' },
      h('h3', null, h('a', { href: e.url, target: '_blank', rel: 'noopener noreferrer' }, e.title)),
      h('p', { class: 'ev-meta' }, h('span', null, ic('pin'), e.city), e.price ? h('span', null, e.price) : null,
        e.found_by.length ? h('span', { class: 'ev-by', title: `Found by ${e.found_by.map((k) => WHO[k]).join(' and ')}` }, e.found_by.map(badge)) : null),
      e.why ? h('p', { class: 'ev-why' }, e.why) : null,
      e.note ? h('p', { class: 'ev-note' }, `“${e.note}”`) : null,
      more.length ? h('p', { class: 'ev-also' }, ic('calendar'), `Also ${more.map((o) => dayShort(day(o))).join(', ')}`) : null,
      marks.length ? h('div', { class: 'ev-marks' }, marks) : null),
    h('div', { class: 'ev-scores' }, scoreBar('Clients', e.clients), scoreBar('Job', e.job)));
}

/** A town with a single event is no filter of its own: those share "Elsewhere". */
function places(list) {
  const n = new Map();
  for (const e of list) n.set(e.city, (n.get(e.city) || 0) + 1);
  return (e) => (n.get(e.city) > 1 ? e.city : 'Elsewhere');
}

function eventsSection(run) {
  const list = run.events_list, firsts = list.filter((e) => e.series == null), place = places(firsts);
  const byMark = MARKS.find((m) => m[0] === st.mark)[3], inCity = (e) => st.city === 'all' || place(e) === st.city;
  const fit = firsts.filter((e) => byMark(e) && inCity(e));
  if (st.sort === 'soon') fit.sort((a, b) => a.start.localeCompare(b.start));
  const shown = st.all ? fit : fit.slice(0, FIRST);
  const set = (k, v) => () => { st[k] = v; st.all = false; repaintEvents(run); };
  const chip = (k, v, label, icon, n) => h('button', { type: 'button', class: `chip${st[k] === v ? ' on' : ''}`, 'aria-pressed': String(st[k] === v),
    'data-k': `${k}:${v}`, onclick: set(k, v) }, icon ? ic(icon) : null, label, h('b', null, num(n)));
  const cities = [...new Set(firsts.map(place))].map((c) => ({ c, all: firsts.filter((e) => place(e) === c).length, n: firsts.filter((e) => byMark(e) && place(e) === c).length }))
    .sort((a, b) => Number(a.c === 'Elsewhere') - Number(b.c === 'Elsewhere') || b.all - a.all || a.c.localeCompare(b.c));
  const again = list.length - firsts.length;
  return h('section', { id: 'events', class: 'ev-events' },
    h('div', { class: 'ev-sec' }, h('div', null, h('h2', { class: 'ev-h2' }, `${plural(firsts.length, 'event')} on the list`),
      h('p', { class: 'ev-p' }, `Scored 1 to 10 by who will be in the room.${again ? ` A club that meets again is one card, so ${num(list.length)} dates in all.` : ''}`)),
    h('div', { class: 'seg', role: 'group', 'aria-label': 'Order' }, [['best', 'Best first'], ['soon', 'Soonest first']].map(([v, label]) =>
      h('button', { type: 'button', class: st.sort === v ? 'on' : null, 'aria-pressed': String(st.sort === v), 'data-k': `sort:${v}`, onclick: set('sort', v) }, label)))),
    h('div', { class: 'ev-chips' },
      h('div', { class: 'filters', role: 'group', 'aria-label': 'Which events' }, MARKS.filter((m) => firsts.some(m[3]))
        .map(([v, label, icon, f]) => chip('mark', v, label, icon, firsts.filter((e) => f(e) && inCity(e)).length))),
      h('div', { class: 'filters', role: 'group', 'aria-label': 'Where' }, chip('city', 'all', 'Everywhere', 'pin', firsts.filter(byMark).length),
        cities.map(({ c, n }) => chip('city', c, c, null, n)))),
    fit.length ? h('div', { class: 'ev-list' }, shown.map((e) => eventCard(e, list))) : emptyState('🔎', 'No event fits both filters.', 'Pick another one above.'),
    fit.length > shown.length ? h('button', { type: 'button', class: 'ev-more', onclick: () => { st.all = true; repaintEvents(run); } }, `Show all ${num(fit.length)}`) : null);
}

/** Only the list changes on a filter tap: the replay keeps its place, and the tapped button keeps the focus. */
function repaintEvents(run) {
  const key = document.activeElement?.getAttribute('data-k');
  $('events').replaceWith(eventsSection(run));
  if (key) /** @type {HTMLElement | null} */ (document.querySelector(`#events [data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}

// ------------------------------------------------------------------ why two scouts, and the past runs

function missedLine(run) {
  const low = Math.min(run.only_a, run.only_b), high = Math.max(run.only_a, run.only_b);
  if (run.missing.length) return 'Only one scout brought a list this time. That is the other reason for two.';
  return `Same goal, and neither knows about the other. One alone would have missed ${low === high ? low : `${low} to ${high}`} of ${plural(run.new, 'event')}.`;
}

function twoScouts(run) {
  const { only_a: a, only_b: b, both } = run, circle = (cls, x) => s('circle', { class: cls, cx: x, cy: 100, r: 86 });
  const part = (x, n, word) => [s('text', { class: 'n', x, y: 104 }, String(n)), s('text', { class: 'w', x, y: 126 }, word)];
  const lone = run.events_list.filter((e) => !e.remembered && e.series == null && e.found_by.length === 1).sort((p, q) => best(q) - best(p)).slice(0, 4);
  return h('section', { id: 'two', class: 'panel ev-two' }, h('h2', { class: 'ev-h2' }, 'Why two scouts'), h('p', { class: 'ev-p' }, missedLine(run)),
    h('div', { class: 'ev-venn' },
      s('svg', { viewBox: '0 0 360 200', role: 'img', 'aria-label': `Only scout A found ${a}, both ${both}, only scout B ${b}` },
        circle('w-a', 128), circle('w-b', 232), ...part(84, a, 'only A'), ...part(180, both, 'both'), ...part(276, b, 'only B')),
      lone.length ? h('div', { class: 'ev-lone' }, h('h3', null, 'Best ones only one scout saw'),
        h('ul', null, lone.map((e) => h('li', null, badge(e.found_by[0]), h('span', null, e.title), h('b', null, `${best(e)}/10`))))) : null));
}

/** The hour too, when that day had more than one run. */
const hourOf = (r, runs) => (runs.filter((o) => dayShort(o.at) === dayShort(r.at)).length > 1
  ? h('small', null, new Date(r.at * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })) : null);

function runRow(r, run, most, runs) {
  const word = r.failed || [plural(r.events, 'date'), r.sent ? `${num(r.sent)} sent` : r.trial ? 'trial run' : ''].filter(Boolean).join(', ');
  return h('button', { type: 'button', class: `ev-run${run.id === r.id ? ' on' : ''}${r.failed ? ' failed' : ''}`, 'aria-pressed': String(run.id === r.id), onclick: () => void pick(r.id) },
    h('span', { class: 'd' }, dayShort(r.at), hourOf(r, runs)),
    h('span', { class: 'b' }, r.failed ? 'Failed' : h('span', { style: `width:${(100 * r.events) / most}%` },
      bar([['a', r.only_a, 'only scout A'], ['mix', r.both, 'both scouts'], ['b', r.only_b, 'only scout B'], ['rest', r.remembered, 'remembered']]))),
    h('span', { class: 'n' }, word));
}

function pastRuns(x, run) {
  const most = Math.max(1, ...x.runs.map((r) => r.events));
  return h('section', { id: 'past', class: 'panel ev-past' }, h('h2', { class: 'ev-h2' }, 'Past runs'), h('p', { class: 'ev-p' }, 'Every run is kept. Tap one to replay it.'),
    h('div', { class: 'ev-runs' }, x.runs.slice(0, 12).map((r) => runRow(r, run, most, x.runs))),
    h('p', { class: 'ev-keys' }, [['a', 'only A'], ['mix', 'both'], ['b', 'only B'], ['rest', 'remembered']].map(([cls, word]) => h('span', null, h('i', { class: cls }), word))));
}

// ------------------------------------------------------------------ what happens when something breaks

const BREAKS = [
  ['clock', 'A scout hangs', 'It is stopped after 35 minutes and gets one more try. The other list goes out either way.', '7 Dec'],
  ['door', 'The door may be closed', 'The event stays, with a warning to write to the organizer first.', '21 Dec'],
  ['memory', 'Both scouts miss an event', 'Events from the last run stay on the list until their day is over.', '22 Dec'],
  ['file', 'The AI returns nonsense', 'Code checks every title, link, date and score. A broken list gets one more try, then nothing is sent.'],
  ['link', 'A page does not open', 'A dead one is never sent. A busy site is asked once more later, a refusal is respected.'],
  ['gear', 'The AI runs in circles', 'Each AI run has a time and a cost limit. At most two tries, and three full runs a day.'],
  ['phone', 'The message fails', 'A second way to the phone is tried. Its events stay new, so the next run sends them again.'],
  ['hub', 'Beacon is down', 'The message goes out first. The run is sent three times, with longer waits, then again next week.'],
  ['calendar', 'A week is missing', 'A missed Monday runs as soon as the machine is back. If not, a daily check turns red.'],
];

function breaks() {
  return h('section', { id: 'breaks', class: 'ev-breaks' }, h('div', { class: 'ev-sec' }, h('div', null, h('h2', { class: 'ev-h2' }, 'When it breaks'),
    h('p', { class: 'ev-p' }, 'The worst failure is a silent one. Those with a date really happened.'))),
  h('div', { class: 'ev-bgrid' }, BREAKS.map(([icon, what, then, when]) => h('div', { class: 'ev-break' }, ic(icon),
    h('div', null, h('h3', null, what, when ? h('small', null, when) : null), h('p', null, then))))));
}

// ------------------------------------------------------------------ page

function render() {
  stopPlay();
  player.draw = () => {};
  if (!data) return;
  const run = data.run, view = $('view');
  if (!run) {
    view.replaceChildren(hero(data, null), emptyState('🎟️', 'No run has arrived yet.', 'The scout runs every Monday morning and sends its run here by itself.'), breaks());
  } else if (run.failed) {
    view.replaceChildren(...[hero(data, run), run.agents.length ? replay(run) : null, pastRuns(data, run), breaks()].filter((el) => el !== null));
  } else {
    view.replaceChildren(hero(data, run), replay(run), flow(run), eventsSection(run), h('div', { class: 'ev-pair' }, twoScouts(run), pastRuns(data, run)), breaks());
  }
  markTab();
}

async function load() {
  const asked = chosen;
  try {
    const x = await api(asked ? `/api/eventscout?run=${encodeURIComponent(asked)}` : '/api/eventscout');
    if (asked !== chosen) return;  // he tapped another run meanwhile: its own answer comes
    showError(null);
    if (!chosen) snap.set('events', x);
    const now = chosen + JSON.stringify(x);
    if (now === painted) return;  // nothing new: the replay and the filters stay as they are
    painted = now;
    data = x;
    render();
  } catch (e) {
    showError(e);
  }
}

async function pick(id) {
  chosen = id === data.runs.find((r) => !r.failed)?.id ? '' : id;
  Object.assign(st, { mark: 'all', city: 'all', all: false });
  await load();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

// the header's section links follow the scroll
const tabs = [...document.querySelectorAll('#tabs a')];
function markTab() {
  let on = 0;
  tabs.forEach((a, i) => { const top = document.querySelector(a.getAttribute('href'))?.getBoundingClientRect().top; if (top != null && top <= 180) on = i; });
  if (window.scrollY > 0 && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) on = tabs.length - 1;
  tabs.forEach((a, i) => { a.classList.toggle('on', i === on); });
}
window.addEventListener('scroll', markTab, { passive: true });

render();
void load();
setInterval(() => { if (!document.hidden && !player.frame) void load(); }, 60000);

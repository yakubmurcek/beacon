// Beacon map (task 2497, a Labs experiment): everything Beacon does as a sky of stars, one per outcome for its owner,
// grouped by area. A star's colour is its live state; tapping one zooms into it: what it does, its flow (when it has
// one), its knobs as they really run, what watches it, the code and jobs underneath and the pages it shows on.
// The one source is web/features.json, joined with live state by hub/featuremap.py (GET /api/map). Read-only.
// Below the sky, every piece of data Beacon makes (task 2543): who makes it, where it is kept, and the pages that show
// it, found in the code by the hub; a feed nothing reads is drawn unplugged, so data made for nobody shows at sight.
import { $, ago, emptyState, h, num, s, signedOut, snap } from './shared.js';
import { GROUPS, PAGES } from './nav-pages.js';

/** @type {any} */
let data = null;
/** @type {string | null} */
let open = null;
const phone = () => innerWidth <= 700;
const STATE = {
  ok: ['ok', 'Running'], bad: ['bad', 'A job fails or work is stuck'], warn: ['warn', 'Runs, but work piles up'], missing: ['warn', 'A job is gone'], unwatched: ['dim', 'No live check yet'],
};
/** Under the name of a star in trouble: its colour in words, so the sky needs no legend (the hollow ones are named on their tile). */
const SHORT = { bad: 'failing or stuck', warn: 'work piles up', missing: 'job is gone' };
const TROUBLE = ['bad', 'warn', 'missing'];
const pageOf = (part) => {
  const id = String(part).split('.')[0];
  return PAGES.find((p) => p.id === id) || (id === 'shell' ? { id, label: 'Every page', href: '' } : { id, label: id, href: '' });
};

async function load() {
  try {
    const r = await fetch('/api/map', { cache: 'no-store' });
    if (r.status === 401) signedOut();
    if (!r.ok) throw new Error(r.status === 401 ? 'Open this from your own phone or computer: the map shows your own use of Beacon.' : `The map did not load (${r.status}).`);
    data = await r.json();
    snap.set('beacon-map', data);
    paint();
  } catch (e) {
    $('view').replaceChildren(emptyState('🛰️', String(/** @type {any} */ (e).message || e), h('a', { href: '/labs' }, 'Back to Labs')));
  }
}

function paint() {
  data.feeds ??= [];  // a hub not restarted since web/ was pulled serves the map without its feeds: nothing is said about them
  const want = location.hash.slice(1);
  render(data.features.some((f) => f.id === want) ? want : null, false);
}

function render(id, animate) {
  open = id;
  document.body.classList.toggle('map-zoomed', !!id);
  const view = $('view');
  if (!id) {
    view.replaceChildren(...[hero(), sky(), data.feeds.length ? feedsSec(data.feeds, 'all') : null].filter(Boolean));
    drawSky();
    history.replaceState(null, '', location.pathname);
    return;
  }
  const f = data.features.find((x) => x.id === id);
  const d = detail(f);
  if (animate) d.classList.add('map-zoom-in');
  view.replaceChildren(d);
  history.replaceState(null, '', `#${id}`);
  scrollTo({ top: 0 });
  if (f.flow) drawFlow(f);
}

// ------------------------------------------------------------------ the sky

function hero() {
  const fs = data.features;
  const bad = fs.filter((f) => TROUBLE.includes(f.state)).length;
  const blind = fs.filter((f) => f.state === 'unwatched').length;
  const tile = (n, label, tone) => h('div', { class: `map-stat ${tone}` }, h('b', {}, num(n)), h('span', {}, label));
  return h('header', { class: 'map-hero' },
    h('p', { class: 'map-kicker' }, '🧪 Labs experiment'),
    h('h1', {}, 'Everything Beacon does, ', h('em', {}, 'alive.')),
    h('p', { class: 'map-lede' }, 'Every star is one thing Beacon does for you. Its colour is how it is doing right now. Tap a star to zoom in. Looking for the jobs that run by themselves? They are on ',
      h('a', { href: '/map' }, 'Workflows'), '.'),
    h('div', { class: 'map-stats' },
      tile(fs.length, 'things it does', 'plain'),
      tile(bad, bad === 1 ? 'needs a look' : 'need a look', fs.some((f) => f.state === 'bad') ? 'bad' : bad ? 'warn' : 'ok'),
      h('div', { class: 'map-stat plain' }, h('b', {}, num(blind)), h('span', {}, h('i', { class: 'map-hollow', 'aria-hidden': 'true' }), 'with no live check')),
      tile(data.mapped, 'drawn as a flow', 'accent'),
      data.feeds.length ? h('a', { class: `map-stat ${data.unplugged ? 'bad' : data.no_view ? 'warn' : 'ok'}`, href: '#feeds', onclick: (e) => { e.preventDefault(); $('feeds')?.scrollIntoView({ behavior: 'smooth' }); } },
        h('b', {}, num(data.no_view)), h('span', {}, `of ${num(data.feeds.length)} data feeds on no page`)) : null),
    look(fs.filter((f) => TROUBLE.includes(f.state))));
}

// The stars in trouble by name, one line per kind of trouble, so the red number is one tap from what it means.
function look(fs) {
  const kinds = TROUBLE.map((k) => [k, fs.filter((f) => f.state === k)]).filter(([, list]) => list.length);
  return kinds.length ? h('div', { class: 'map-look' }, kinds.map(([k, list]) => h('div', { class: `map-look-k ${STATE[k][0]}` },
    h('b', {}, STATE[k][1]),
    list.map((f) => h('button', { type: 'button', class: 'map-look-b', onclick: () => render(f.id, true) }, f.title))))) : null;
}

function sky() {
  return h('section', { class: 'map-sky glass', id: 'sky', }, s('svg', { class: 'map-sky-lines', id: 'sky-lines' }));
}

function drawSky() {
  const el = $('sky');
  if (!el) return;
  for (const n of el.querySelectorAll('.map-star,.map-area')) n.remove();
  const svg = $('sky-lines');
  svg.replaceChildren();
  const W = el.clientWidth;
  const areas = data.areas;
  const ph = phone();
  const cols = ph ? 1 : 3;
  /** @type {DOMRect[]} */
  const taken = [];
  let low = 0;
  let top = 0;
  areas.forEach((a, ai) => {
    const fs = data.features.filter((f) => f.area === a.id);
    if (ai % cols === 0) top = low + 22;  // a row starts under the last name of the row above, however many stars that had
    const cx = (ai % cols + 0.5) / cols * W;
    const label = h('div', { class: 'map-area', style: `left:${cx}px;top:${top + 8}px` }, a.label);
    el.append(label);
    taken.push(label.getBoundingClientRect());
    let prev = null;
    fs.forEach((f, i) => {
      const rows = ph || fs.length > RING_MAX;  // too many for a ring: their names would lie on each other
      const at = rows ? inRow(i, fs.length, W / cols) : onRing(i, fs.length, W / cols, ai);
      const x = cx + at[0];
      let y = top + 42 + at[1];
      const [tone] = STATE[f.state] || STATE.unwatched;
      const star = h('button', {
        class: `map-star ${tone}${f.flow ? ' lit' : ''}`, style: `left:${x}px;top:${y}px`, type: 'button',
        'aria-label': `${f.title}: ${(STATE[f.state] || STATE.unwatched)[1]}`,
        onclick: () => zoom(star, f.id),
      }, h('i', { 'aria-hidden': 'true' }), h('b', {}, f.title, SHORT[f.state] ? h('small', {}, SHORT[f.state]) : null));
      el.append(star);
      y += clear(star, taken, y);
      if (prev && !(rows && i % 3 === 0)) svg.append(s('line', { x1: prev[0], y1: prev[1], x2: x, y2: y, class: 'map-sky-line' }));
      prev = [x, y];
      low = Math.max(low, y + star.offsetHeight);
    });
  });
  el.style.height = `${low + 22}px`;
}

// Where star i of n sits under its area's name, from the area's middle: three to a row, or on a ring as tall as it has stars.
const RING_MAX = 8;
const inRow = (i, n, w) => {
  const across = Math.min(3, n - Math.floor(i / 3) * 3);
  return [((i % 3 + 0.5) / across - 0.5) * w, Math.floor(i / 3) * 78 + (i % 3 === 1 ? 12 : 0)];
};
const onRing = (i, n, w, turn) => {
  if (n === 1) return [0, 0];
  const ry = n < 4 ? 34 : 92, ang = i / n * Math.PI * 2 + (n < 4 ? 0.35 : turn * 0.9);
  return [Math.cos(ang) * Math.min(w * 0.34, 125), ry + Math.sin(ang) * ry];
};

/** Move a star down until its name touches no other name; returns by how much.
 * @param {HTMLElement} star @param {DOMRect[]} taken the names already placed @param {number} y */
function clear(star, taken, y) {
  const name = /** @type {HTMLElement} */ (star.querySelector('b'));
  const at = name.getBoundingClientRect();
  const dot = star.classList.contains('lit') ? 34 : 20;  // how far the star reaches above its name, a lit one's ring too
  let down = 0;
  /** @param {DOMRect} o */
  const hits = (o) => at.left < o.right + 3 && at.right > o.left - 3 && at.top + down - dot < o.bottom && at.bottom + down > o.top - 2;
  for (let o = taken.find(hits); o && down < 240; o = taken.find(hits)) down = o.bottom - at.top + dot + 1;
  star.style.top = `${y + down}px`;
  taken.push(new DOMRect(at.x, at.y + down - dot + 6, at.width, at.height + dot - 6));  // with its star, so no later name lands on that
  return down;
}

function zoom(star, id) {
  const el = $('sky');
  const r = star.getBoundingClientRect();
  const b = el.getBoundingClientRect();
  el.style.transformOrigin = `${r.left + r.width / 2 - b.left}px ${r.top + 10 - b.top}px`;
  el.classList.add('map-zooming');
  setTimeout(() => render(id, true), 380);
}

// ------------------------------------------------------------------ one feature

function detail(f) {
  const [tone, word] = STATE[f.state] || STATE.unwatched;
  const live = f.live;
  const vitals = [h('span', { class: `map-vital ${tone}` }, h('i', { class: 'map-dot' }), word)];
  if (live) {
    vitals.push(h('span', { class: `map-vital ${live.tasks.stuck ? 'bad' : 'ok'}` }, h('b', {}, num(live.tasks.stuck)), 'stuck'));
    vitals.push(h('span', { class: `map-vital ${live.tasks.queue ? 'ok' : 'warn'}` }, h('b', {}, num(live.tasks.queue)), 'in queue'));
  }
  vitals.push(h('span', { class: 'map-vital plain' }, '👆 ', used(f.used)));
  return h('div', { class: 'map-detail' },
    h('button', { class: 'map-back', type: 'button', onclick: () => render(null, false) }, '← All of Beacon'),
    h('section', { class: 'map-card glass' },
      h('div', { class: 'map-head' },
        h('div', { class: 'map-head-t' }, h('h2', {}, f.title), h('p', {}, f.what)),
        h('div', { class: 'map-vitals' }, ...vitals)),
      f.flow ? h('div', { class: 'map-space', id: 'space' }, s('svg', { class: 'map-edges', id: 'edges' })) : noFlow(f),
      f.flow ? h('p', { class: 'map-hint' }, 'Moving dots: work flowing now. A grey dashed line: nothing flowing. Red: where work piles up.') : null),
    live ? knobs(live) : null,
    watched(f),
    f.feeds?.length && data.feeds.length ? feedsSec(data.feeds.filter((x) => f.feeds.includes(x.id)), 'one') : null,
    under(f));
}

const used = (u) => !u.measured ? 'use not measured here yet' : u.last_tap ? `you tapped it ${ago(u.last_tap)}` : u.last_seen ? `on your screen ${ago(u.last_seen)}` : 'not used yet';

function noFlow(f) {
  // a star read from the workflow registry: its drawn flow lives on the machines page
  if (f.auto) {
    return h('div', { class: 'map-noflow' }, h('span', { 'aria-hidden': 'true' }, '⚙️'),
      h('p', {}, h('b', {}, 'Runs by itself. '), 'Read live from the list of everything that runs. ',
        h('a', { href: f.link }, f.auto === 'pipeline' ? 'Open its flow' : 'See them on Workflows')));
  }
  return h('div', { class: 'map-noflow' }, h('span', { 'aria-hidden': 'true' }, '🌑'),
    h('p', {}, h('b', {}, 'No flow drawn yet. '), `This star still needs its diagram: ${f.jobs.length ? 'its jobs are below' : 'it runs inside the hub when a page asks'}.`));
}

function knobs(live) {
  const c = live.caps;
  const k = (label, value, note, tone) => h('div', { class: `map-knob glass ${tone || ''}` },
    h('span', { class: 'map-knob-l' }, label), h('b', {}, value), h('small', {}, note));
  const pips = h('div', { class: 'map-pips', 'aria-hidden': 'true' },
    ...Array.from({ length: live.workers.count }, (_, i) => h('i', { class: i < live.workers.bad ? 'bad' : live.tasks.queue ? 'busy' : '' })));
  const w = k('Workers', `${live.workers.count}`, live.tasks.queue ? `${live.workers.ok} running fine` : 'all asleep: the queue is empty', live.workers.bad ? 'bad' : '');
  w.insertBefore(pips, w.querySelector('small'));
  return h('section', { class: 'map-sec' },
    h('h3', {}, '🎛️ Knobs, as they really run'),
    live.prs.path_unread ? h('p', { class: 'map-note' }, `${num(live.prs.path_unread)} of the open PRs are not read yet: whether anything can merge them shows in a while.`) : null,
    h('div', { class: 'map-knobs' },
      w,
      k('Runs a day', c.runs_a_day ? `${c.runs_a_day}` : 'No cap', c.runs_a_day ? `set in ${c.runs_from === 'units' ? 'the worker units' : 'the code'}`
        : `the code says ${c.runs_code_default}, the worker units lift it${c.week_pct ? `; only your week quota (up to ${c.week_pct} %) stops them` : ''}`, c.runs_a_day ? '' : 'warn'),
      k('Worker model', live.model.pinned || 'Not pinned', live.model.pinned ? 'set in the code' : 'runs on Claude Code\'s default for the box', live.model.pinned ? '' : 'warn'),
      k('Router model', cap(live.router.model || '?'), `${live.router.per_run || '?'} tasks a run, every ${live.router.every}`),
      k('Gives up after', c.timeout_min ? `${c.timeout_min} min` : '?', 'then the task goes back with a note'),
      k('Open PRs', live.prs.read ? num(live.prs.open) : '…', live.prs.read ? `${num(live.prs.no_path)} in repos where nothing can merge them` : 'still reading GitHub', live.prs.no_path ? 'warn' : '')),
    h('p', { class: 'map-note' }, 'Read live from the agent\'s code and its worker units. Changing a knob spends your weekly limit, so it comes as a decision card, not a slider.'));
}
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

function watched(f) {
  const rows = [];
  const byName = {};
  for (const j of f.jobs_live || []) {
    const key = j.name.replace(/-\d+$/, '');
    byName[key] = byName[key] || [];
    byName[key].push(j);
  }
  for (const [name, js] of Object.entries(byName)) rows.push(jobRow(name, js));
  for (const n of f.jobs_missing || []) rows.push(card('👻', n, 'no machine reports this job any more', 'warn'));
  if (f.stuck?.stuck_all) rows.push(card('⚠️', 'Work still piles up', `${f.stuck.stuck_all} tasks untouched ${f.stuck.stuck_hours} h+ although the sweep runs`, 'warn'));
  if (f.live?.tasks.stuck) rows.push(card('⚠️', 'Nothing alarms on stuck tasks', `${f.live.tasks.stuck} agent tasks untouched ${f.live.tasks.stuck_hours} h+, ${f.live.tasks.stuck_all} across all work`, 'warn'));
  if (!rows.length) rows.push(card('🫥', 'Nothing watches it yet', 'it runs inside the hub when a page asks; no job reports on it', 'warn'));
  return h('section', { class: 'map-sec' }, h('h3', {}, '🛡️ Watched by'), h('div', { class: 'map-watch' }, ...rows));
}
function jobRow(name, js) {
  const quiet = quietRow(name, js);
  if (quiet) return quiet;
  const bad = js.filter((j) => !['ok', 'running', 'unwatched', 'missing'].includes(j.status)).length;
  const last = Math.max(...js.map((j) => j.last_run || 0));
  return card(bad ? '🚨' : '🩺', js.length > 1 ? `${name} × ${js.length}` : name,
    `${bad ? `${bad} failing` : 'all fine'} · ran ${last ? ago(last) : 'never'} · on ${[...new Set(js.map((j) => j.machine))].join(', ')}`, bad ? 'bad' : '');
}

// A registry job with no live check, or one no machine reports: said as such, never drawn as failing.
function quietRow(name, js) {
  if (js.every((j) => j.status === 'unwatched')) return card('🫥', name, `no live check · ${js[0].machine || 'by hand'}`, '');
  if (js.every((j) => j.status === 'missing')) return card('👻', name, `${js[0].machine || 'its machine'} does not report this job`, 'warn');
  return null;
}
const card = (icon, title, sub, tone) => h('div', { class: `map-w glass ${tone}` }, h('span', { class: 'map-w-ic', 'aria-hidden': 'true' }, icon),
  h('div', {}, h('b', {}, title), h('small', {}, sub)));

function under(f) {
  const pages = [...new Map((f.parts || []).map((p) => [pageOf(p).id, pageOf(p)])).values()];
  return h('section', { class: 'map-sec' },
    h('h3', {}, '🧩 Underneath'),
    h('details', { class: 'map-under glass' }, h('summary', {}, `${f.code.length} file${f.code.length === 1 ? '' : 's'} · ${f.jobs.length} job${f.jobs.length === 1 ? '' : 's'} · ${pages.length} page${pages.length === 1 ? '' : 's'}`),
      h('div', { class: 'map-code' }, ...f.code.map((c) => h('code', {}, c)), ...f.jobs.map((j) => h('code', { class: 'job' }, `⏱ ${j}`)))),
    pages.length ? h('div', { class: 'map-where' }, h('span', { class: 'map-where-l' }, 'Shows on'),
      ...pages.map((p) => p.href ? h('a', { href: p.href }, p.label) : h('span', {}, p.label))) : null);
}

// ------------------------------------------------------------------ the data feeds

const PEN = { stroke: 'currentColor', 'stroke-width': '2', fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };
const FEED = {
  ok: ['ok', ''], agents: ['warn', 'Only agents read it: no page shows it'], unplugged: ['bad', 'Plugged into nothing'],
};
const OUTSIDE = { wall: '📺', desk: '🎛️', labs: '🧪', shell: '🧭' };

/** A page chip: the page's own nav icon, its name, a link when it lives in Beacon. */
function pageChip(v) {
  const page = PAGES.find((p) => p.id === v.id);
  const g = page && GROUPS.find((x) => x.key === page.group);
  const ic = OUTSIDE[v.id] ? h('span', { 'aria-hidden': 'true' }, OUTSIDE[v.id])
    : g ? s('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('g', { ...PEN, html: g.icon })) : h('span', { 'aria-hidden': 'true' }, '📄');
  const href = v.href || page?.href || '';
  return href ? h('a', { class: 'map-chip', href }, ic, v.label) : h('span', { class: 'map-chip' }, ic, v.label);
}

function feedRow(fd, where) {
  const [tone, word] = FEED[fd.state] || FEED.unplugged;
  const maker = data.features.find((x) => x.id === fd.from);
  const to = fd.views.length ? fd.views.map(pageChip)
    : [h('span', { class: `map-plug ${tone}` }, h('i', { 'aria-hidden': 'true' }), word)];
  if (fd.views.length === 0 && fd.agents.length) to.push(h('small', { class: 'map-feed-who' }, `agents that read it: ${fd.agents.join(', ')}`));
  return h('div', { class: `map-feed glass ${tone}` },
    where === 'all' && maker ? h('button', { class: 'map-feed-from', type: 'button', onclick: () => render(maker.id, true) },
      h('i', { class: `map-dot ${(STATE[maker.state] || STATE.unwatched)[0]}`, 'aria-hidden': 'true' }), maker.title) : null,
    h('div', { class: 'map-feed-t' },
      h('b', {}, fd.title),
      h('small', {}, fd.what),
      h('span', { class: 'map-feed-kept' }, fd.stored === 'memory' ? '🧠 kept in memory' : `🗄️ ${fd.tables.length} table${fd.tables.length === 1 ? '' : 's'}`)),
    h('span', { class: 'map-feed-arrow', 'aria-hidden': 'true' }, '→'),
    h('div', { class: 'map-feed-to' }, ...to));
}

function feedsSec(feeds, where) {
  const order = { unplugged: 0, agents: 1, ok: 2 };
  const rows = [...feeds].sort((a, b) => order[a.state] - order[b.state]);
  const off = feeds.filter((x) => x.state !== 'ok').length;
  return h('section', { class: 'map-sec', id: where === 'all' ? 'feeds' : null },
    h('h3', {}, where === 'all' ? '🔌 Data Beacon makes, and where it shows' : '🔌 Data it makes'),
    where === 'all' ? h('p', { class: 'map-note map-feeds-lede' }, off
      ? `${off} of ${feeds.length} feeds reach no page. Who reads each one is found in the code itself, not written down.`
      : `Every one of the ${feeds.length} feeds reaches a page. Who reads each one is found in the code itself.`) : null,
    h('div', { class: 'map-feeds' }, ...rows.map((fd) => feedRow(fd, where))));
}

// ------------------------------------------------------------------ the flow

const LIVE = {
  router: (n, L) => ({ label: n.label, sub: `${cap(L.router.model || '?')} · every ${L.router.every}`, badge: null, kind: 'violet' }),
  queue: (n, L) => ({ label: n.label, sub: L.tasks.queue ? 'most urgent first' : 'empty right now', badge: L.tasks.queue, kind: L.tasks.queue ? '' : 'idle' }),
  workers: (_n, L) => ({ label: `${L.workers.count} workers`, sub: L.workers.machines.length ? `on ${L.workers.machines.join(', ')}` : 'no machine reports them', badge: L.workers.count, kind: L.workers.bad ? 'bad' : '' }),
  gate: (n, L) => ({ label: n.label, sub: L.prs.read ? `${num(L.prs.open)} open · ${num(L.prs.no_path)} can never merge` : 'reading GitHub…', badge: L.prs.read ? L.prs.open : null, kind: L.prs.no_path ? 'warn' : 'ok' }),
  stuck: (n, L) => ({ label: n.label, sub: `untouched ${L.tasks.stuck_hours} h or more`, badge: L.tasks.stuck, kind: L.tasks.stuck ? 'bad' : 'idle' }),
};
function nodeText(f, n) {
  const fill = f.live && LIVE[n.live];
  return fill ? fill(n, f.live) : { label: n.label, sub: n.sub || '', badge: null, kind: n.kind || '' };
}

// node positions, in % of the space: wide screens flow left to right, phones top to bottom
const POS = {
  filed: [[7, 50], [50, 6]], router: [[22, 50], [50, 18]], agent: [[40, 18], [18, 32]], yours: [[40, 50], [50, 32]],
  ask: [[40, 84], [79, 32]], queue: [[57, 18], [24, 48]], workers: [[73, 40], [50, 63]], gate: [[91, 18], [24, 86]], stuck: [[89, 76], [76, 86]],
};

// an edge's look from its declared kind and the live counts: [kind, the words on it]
function edgeKind(e, texts) {
  const declared = e[2];
  if (declared === 'queue') return texts.queue?.badge ? ['flow', ''] : ['idle', 'queue empty'];
  if (declared === 'stuck') return texts.stuck?.badge ? ['bad', 'never moves on'] : ['idle', ''];
  if (declared === 'loop') return ['loop', e[3] || ''];
  return ['flow', declared === 'PR' ? 'PR' : ''];
}

function curve(kind, ph, [x1, y1], [x2, y2]) {
  if (kind === 'loop') return ph ? `M${x1},${y1} C${x1 + 30},${y1 + 140} ${x2 + 140},${y2 - 30} ${x2},${y2}` : `M${x1},${y1} C${x1 + 140},${y1 + 30} ${x2 - 40},${y2 + 200} ${x2},${y2}`;
  if (ph) { const my = (y1 + y2) / 2; return `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`; }
  const mx = (x1 + x2) / 2;
  return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
}

function drawEdge(el, svg, e, P, texts, ph) {
  const [a, b] = e;
  const [kind, text] = edgeKind(e, texts);
  const id = `e-${a}-${b}`;
  const path = /** @type {SVGPathElement} */ (s('path', { d: curve(kind, ph, P[a], P[b]), id, class: `map-edge ${kind}` }));
  svg.append(path);
  if (kind !== 'idle') {
    const n = { bad: 5, loop: 2 }[kind] || 3;
    const dur = { bad: 7, loop: 6 }[kind] || 3.2;
    for (let k = 0; k < n; k++) {
      svg.append(s('circle', { r: kind === 'bad' ? 4 : 3, class: `map-dot-flow ${kind}` },
        s('animateMotion', { dur: `${dur}s`, repeatCount: 'indefinite', begin: `${-k * dur / n}s` }, s('mpath', { href: `#${id}` }))));
    }
  }
  if (text) {
    const pt = path.getPointAtLength(path.getTotalLength() / 2);
    el.append(h('span', { class: `map-elabel ${kind}`, style: `left:${pt.x}px;top:${pt.y}px` }, text));
  }
}

function ring(count) {
  const r = s('svg', { class: 'map-ring', viewBox: '0 0 128 128', 'aria-hidden': 'true' });
  const n = Math.min(count, 120);
  for (let k = 0; k < n; k++) {
    const a = k / n * Math.PI * 2;
    r.append(s('rect', { x: 64 + Math.cos(a) * 58 - 2.5, y: 64 + Math.sin(a) * 58 - 2.5, width: 5, height: 5, rx: 1 }));
  }
  return r;
}

function drawFlow(f) {
  const el = $('space');
  const svg = $('edges');
  if (!el || !svg) return;
  for (const n of el.querySelectorAll('.map-node,.map-elabel')) n.remove();
  svg.replaceChildren();
  const ph = phone();
  /** @type {Record<string, number[]>} */
  const P = {};
  const texts = {};
  for (const n of f.flow.nodes) {
    const [x, y] = (POS[n.id] || [[50, 50], [50, 50]])[ph ? 1 : 0];
    P[n.id] = [x / 100 * el.clientWidth, y / 100 * el.clientHeight];
    texts[n.id] = nodeText(f, n);
  }
  for (const e of f.flow.edges) drawEdge(el, svg, e, P, texts, ph);
  f.flow.nodes.forEach((n, i) => {
    const t = texts[n.id];
    const orb = h('div', { class: 'map-orb' }, n.icon, t.badge == null ? null : h('span', { class: 'map-badge' }, num(t.badge)));
    if (n.id === 'stuck' && t.badge) orb.append(ring(t.badge));
    el.append(h('div', { class: `map-node ${t.kind}`, style: `left:${P[n.id][0]}px;top:${P[n.id][1]}px;animation-delay:${-i * 0.7}s` },
      orb, h('b', {}, t.label), h('small', {}, t.sub)));
  });
}

let resizing = 0;
addEventListener('resize', () => {
  clearTimeout(resizing);
  resizing = setTimeout(() => {
    if (!data) return;
    if (open) { const f = data.features.find((x) => x.id === open); if (f?.flow) drawFlow(f); } else drawSky();
  }, 150);
});
addEventListener('keydown', (e) => { if (e.key === 'Escape' && open) render(null, false); });

data = snap.get('beacon-map');
try { if (data) paint(); } catch { data = null; }  // an old shape: wait for the hub
void load();

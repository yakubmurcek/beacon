// Today (/today): did the day go to his pillars? A pillar is one tap; the hours fill themselves in from the sessions he
// drove and a tap says whose hour it was; outward acts go to the one sales counter; one line about the day makes the
// diary. Reads GET /api/today?date= and saves with POST /api/today/{mark,hour,note,sales} (hub/today.py).
import { $, api, clock, dayLong, dayName, emptyState, h, keepFresh, pragueToday, s, showError, snap, toast } from './shared.js';

const EVERY = 60e3;
const DAY_FROM = 8, DAY_TO = 22;   // the hours always drawn; earlier and later ones when something is in them
const ACTS = [['sent', 'Messaged'], ['call', 'Talked or showed'], ['reply', 'Got a reply']];
const ICONS = {
  strength: ['M6.5 7v10', 'M3.5 9.5v5', 'M17.5 7v10', 'M20.5 9.5v5', 'M6.5 12h11'],
  posture: ['M12 3.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6Z', 'M12 9v6', 'M5 10.5 12 9l7 1.5', 'M12 15l-3.5 6', 'M12 15l3.5 6'],
  sales: ['M4 5h11v8H9l-4 3v-3H4Z', 'M18 9h2v8h-1v3l-4-3h-4v-1'],
  food: ['M7 3v7', 'M4.5 3v4.5a2.5 2.5 0 0 0 5 0V3', 'M7 10v11', 'M17 13V3c-2.5 1-3.5 4-3.5 7v3Z', 'M17 13v8'],
  tech: ['M7 7h10v10H7Z', 'M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4'],
  star: ['m12 4 2.5 5.2 5.5.7-4 3.9 1 5.7-5-2.8-5 2.8 1-5.7-4-3.9 5.5-.7Z'],
  check: ['m5 12.5 4.5 4.5L19 7.5'], left: ['m14.5 6-6 6 6 6'], right: ['m9.5 6 6 6-6 6'], plus: ['M12 6v12', 'M6 12h12'],
};

let date = '';                       // the day shown; '' = today, so a page left open moves on at midnight
let openHour = -1;                   // the hour whose pillars are offered
let saving = Promise.resolve();      // one tap at a time: a second one waits for the first
let writes = 0;                      // a read asked for before a tap is no answer after it
/** @type {any} */
let data = snap.get('today');
if (data?.date !== pragueToday()) data = null;   // kept from another day

const ic = (/** @type {string} */ name) => s('svg', { viewBox: '0 0 24 24', class: 'ic', fill: 'none', stroke: 'currentColor',
  'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
(ICONS[name] || ICONS.star).map((d) => s('path', { d })));
const pillar = (key) => data.pillars.find((p) => p.key === key);
const hue = (p) => `--pc:var(--${p?.color || 'other'})`;
const mins = (m) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`);
const hourWord = (n) => `${String(n).padStart(2, '0')}:00`;

// ------------------------------------------------------------------ saving

/** Saves one tap; the hub answers with the day as it is now. @returns {Promise<boolean>} */
function save(what, body) {
  const mine = saving.then(async () => {
    writes += 1;
    try {
      const got = await api(`/api/today/${what}`, { date: data.date, ...body });
      if (got.date === data.date) show(got);
      return true;
    } catch (e) {
      toast(`Not saved: ${e.message}`);
      return false;
    }
  });
  saving = mine.then(() => undefined);
  return mine;
}

async function tapPillar(p) {
  const by = p.done.at(-1);
  if (by === 'hour') return toast(`${p.name} is done: you gave it an hour below`);
  if (by === 'count') return toast(`${p.name} is done: it counts from what you logged`);
  const on = !by;
  if (await save('mark', { pillar: p.key, on })) toast(on ? `${p.name} done` : `${p.name} not done`, () => void save('mark', { pillar: p.key, on: !on }));
  return undefined;
}

async function tagHour(hour, key) {
  const before = data.hours.find((r) => r.hour === hour)?.tag || '';
  openHour = -1;
  if (await save('hour', { hour, pillar: key })) {
    toast(key ? `${hourWord(hour)} was ${pillar(key).name}` : `${hourWord(hour)} cleared`, () => void save('hour', { hour, pillar: before }));
  }
}

async function logAct(kind, word) {
  const who = /** @type {HTMLInputElement} */ ($('td-who')).value.trim();
  if (!(await save('sales', { kind, note: who }))) return;
  /** @type {HTMLInputElement} */ ($('td-who')).value = '';
  const last = data.sales?.acts[0];
  toast(`${word}${who ? `: ${who}` : ''}`, last && (() => void save('sales', { undo: last.id })));
}

// ------------------------------------------------------------------ the parts

function step(by, label, icon, off) {
  return h('button', { type: 'button', class: 'td-step', 'aria-label': label, disabled: off, onclick: () => {
    const d = new Date(`${data.date}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() + by);
    const to = d.toISOString().slice(0, 10);
    date = to === pragueToday() ? '' : to;
    openHour = -1;
    void load();
  } }, ic(icon));
}

function head() {
  const today = data.date === data.today;
  return h('header', { class: 'td-head' }, h('h1', null, today ? 'Today' : dayLong(data.date)),
    today ? h('p', null, dayLong(data.date)) : null,
    h('div', { class: 'td-steps' }, step(-1, 'The day before', 'left', false), step(1, 'The day after', 'right', today)));
}

/** The last 7 days of one pillar, the shown day last. */
const strip = (p) => h('span', { class: 'td-week', 'aria-hidden': 'true' }, data.dates.map((d, i) => h('i', {
  class: `${p.done[i] ? 'on' : ''}${i === data.dates.length - 1 ? ' now' : ''}` }, dayName(d).slice(0, 1))));

function tile(p) {
  if (p.cap != null) {
    const over = p.share != null && p.share > p.cap;
    return h('div', { class: `td-tile td-cap${over ? ' over' : ''}`, style: hue(p) }, h('span', { class: 'td-ring' }, ic(p.icon)),
      h('b', null, p.name), h('span', { class: 'td-why' }, p.why || ''),
      h('span', { class: 'td-share' }, h('strong', null, p.share == null ? '–' : `${p.share}%`), ` of 7 days, aim under ${p.cap}%`));
  }
  const by = p.done.at(-1), n = p.done.filter(Boolean).length;
  return h('button', { type: 'button', class: `td-tile${by ? ' on' : ''}`, style: hue(p), 'aria-pressed': String(Boolean(by)),
    'aria-label': `${p.name}: ${by ? 'done' : 'not done'}, ${n} of the last 7 days`, onclick: () => void tapPillar(p) },
  h('span', { class: 'td-ring' }, ic(by ? 'check' : p.icon)), h('b', null, p.name), h('span', { class: 'td-why' }, p.why || ''), strip(p));
}

/** Where the logged time went: one bar, each pillar's name and share written on or under it. */
function balance() {
  const parts = data.pillars.filter((p) => p.minutes > 0).sort((a, b) => b.minutes - a.minutes);
  if (!parts.length) return null;
  return h('div', { class: 'td-balance' },
    h('div', { class: 'td-bar', 'aria-hidden': 'true' }, parts.map((p) => h('i', { style: `${hue(p)};flex-grow:${p.minutes}` }))),
    h('p', null, parts.map((p) => h('span', { style: hue(p) }, h('i', { 'aria-hidden': 'true' }), `${p.name} ${mins(p.minutes)}`))));
}

function choices(hour, row) {
  return h('div', { class: 'td-choose', role: 'group', 'aria-label': `What was ${hourWord(hour)}?` },
    data.pillars.map((p) => h('button', { type: 'button', class: row?.tag === p.key ? 'on' : '', style: hue(p), 'aria-pressed': String(row?.tag === p.key),
      onclick: () => void tagHour(hour, p.key) }, ic(p.icon), p.name)),
    row?.tag ? h('button', { type: 'button', class: 'td-clear', onclick: () => void tagHour(hour, '') }, 'Clear') : null);
}

function hourRow(hour, row) {
  const p = row && pillar(row.pillar), open = openHour === hour;
  const what = row?.projects.length ? row.projects.map((x) => `${x.name} ${x.minutes} min`).join(' · ') : '';
  return h('li', { class: `td-hour${row ? '' : ' empty'}${open ? ' open' : ''}`, style: p ? hue(p) : null },
    h('button', { type: 'button', class: 'td-row', 'aria-expanded': String(open), 'aria-label': `${hourWord(hour)}: ${p ? p.name : 'nothing yet'}${what ? `, ${what}` : ''}`,
      onclick: () => { openHour = open ? -1 : hour; paint(); } },
    h('time', null, hourWord(hour)),
    h('span', { class: 'td-fill', 'aria-hidden': 'true' }, row ? h('i', { style: `width:${row.tag ? 100 : Math.max(6, Math.min(100, Math.round((row.minutes / 60) * 100)))}%` }) : null),
    row ? h('span', { class: 'td-what' }, h('b', null, p?.name || 'Other'), what ? h('small', null, what) : null) : h('span', { class: 'td-add' }, ic('plus'), 'Add')),
    open ? choices(hour, row) : null);
}

function hours() {
  const by = new Map(data.hours.map((r) => [r.hour, r])), seen = [...by.keys()];
  const now = data.date === data.today ? Number(clock(new Date()).slice(0, 2)) : DAY_TO;
  const from = Math.min(DAY_FROM, now, ...seen), to = Math.max(Math.min(now, 23), ...seen);
  const list = Array.from({ length: to - from + 1 }, (_, i) => from + i).reverse();  // the hour he is in comes first
  return h('section', { class: 'panel td-hours', id: 'td-hours' },
    h('div', { class: 'td-sec' }, h('h2', null, 'Your hours'), h('span', null, data.minutes ? mins(data.minutes) : 'nothing yet')),
    data.hours_ok ? null : h('p', { class: 'td-off' }, 'Your sessions cannot be read right now, so only the hours you tagged show.'),
    balance(), h('ol', null, list.map((n) => hourRow(n, by.get(n)))),
    h('p', { class: 'td-hint' }, 'Work with Claude fills in by itself. Tap an hour to say what it really was.'));
}

function sales() {
  if (!data.pillars.some((p) => p.counter === 'sales')) return null;
  const x = data.sales, live = data.date === data.today;
  return h('section', { class: 'panel td-sales', id: 'td-sales' },
    h('div', { class: 'td-sec' }, h('h2', null, 'People reached'), x ? h('span', null, `${ACTS.reduce((n, [k]) => n + x.week[k], 0)} in 7 days`) : null),
    x ? null : h('p', { class: 'td-off' }, 'The sales counter is not answering.'),
    live && x ? h('input', { id: 'td-who', type: 'text', maxlength: 140, placeholder: 'Who? (optional)', 'aria-label': 'Who it was', autocomplete: 'off' }) : null,
    x ? h('div', { class: 'td-acts' }, ACTS.map(([k, word]) => h('button', { type: 'button', disabled: !live, onclick: () => void logAct(k, word) },
      h('strong', null, String(x.day[k])), h('span', null, word)))) : null,
    x?.acts.length ? h('ul', null, x.acts.map((a) => h('li', null, h('time', null, clock(new Date(a.at))),
      h('span', null, ACTS.find(([k]) => k === a.kind)?.[1], a.note ? h('b', null, ` ${a.note}`) : null),
      h('button', { type: 'button', 'aria-label': 'Take it back', onclick: () => void save('sales', { undo: a.id }) }, 'Undo')))) : null);
}

function diary() {
  const box = h('textarea', { id: 'td-note', rows: 3, maxlength: 500, placeholder: 'What mattered? What gets in the way?', 'aria-label': 'One line about the day',
    onchange: async (e) => { if (await save('note', { text: e.target.value })) toast('Saved'); } });
  box.value = data.note;
  return h('section', { class: 'panel td-diary', id: 'td-diary' }, h('div', { class: 'td-sec' }, h('h2', null, 'One line about the day')), box,
    data.diary.length ? h('ul', null, data.diary.map((d) => h('li', null, h('time', null, dayLong(d.date)), h('p', null, d.note)))) : null);
}

// ------------------------------------------------------------------ painting

let painted = '';

function paint() {
  const view = $('view');
  if (!data.pillars.length) {
    view.replaceChildren(emptyState('🎯', 'No pillars are set up yet.', 'Name them in the settings, section "today".'));
    return;
  }
  const key = JSON.stringify([data, openHour, clock(new Date()).slice(0, 2)]);
  if (key === painted) return;
  const typing = document.activeElement?.id || '', keep = {};
  for (const id of ['td-who', 'td-note']) if (typing === id) keep[id] = /** @type {any} */ ($(id)).value;
  painted = key;
  view.replaceChildren(head(), h('section', { class: 'td-tiles', id: 'td-pillars', 'aria-label': 'Your pillars' }, data.pillars.map(tile)),
    h('div', { class: 'td-cols' }, hours(), h('div', { class: 'td-side' }, sales(), diary())));
  for (const [id, text] of Object.entries(keep)) {  // what he is typing stays under his cursor
    const el = /** @type {any} */ ($(id));
    if (el) { el.value = text; el.focus(); }
  }
}

function show(got) {
  data = got;
  if (got.date === got.today) snap.set('today', got);
  paint();
}

async function load() {
  const asked = date, before = writes;
  try {
    const got = await api(`/api/today${asked ? `?date=${asked}` : ''}`);
    if (asked !== date || before !== writes) return;  // he moved on or tapped meanwhile: a newer answer is coming
    show(got);
    showError(null);
  } catch (e) { showError(e); }
}

if (data) paint();
void load();
keepFresh(load, EVERY);

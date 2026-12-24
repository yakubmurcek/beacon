// Events (/events): where to go in the next weeks and what it takes. The best three, six weeks at a glance, the whole
// list, and folded at the foot how the list was made (events-how.js). Reads GET /api/eventscout and saves Going and
// Not for me with POST /api/eventscout/mark (hub/eventscout.py); signing up and the calendar stay his own clicks.
import { $, ago, api, date, dayLong, dayShort, emptyState, h, num, pragueToday, showError, snap, toast } from './shared.js';
import { best, howParts, ic, isPlaying, pausePlay, plural } from './events-how.js';

/** @type {any} */
let data = snap.get('events');
if (!data?.list) data = null;                      // kept by an older page
const painted = { list: '', how: '' };
let old = /** @type {any} */ (null);               // a past run opened in the folded section, or null
let saved = 0;                                     // marks saved so far: an answer asked for before one is stale
let saving = Promise.resolve(false);  // the tap being saved; the next one waits for it
let waiting = 0;
const st = { show: 'all', city: 'all', sort: 'best', day: '', all: false };
const picked = new Map();                          // club -> the start of the date chosen on its card
const FIRST = 8;                                   // event cards drawn before "Show all"
const WEEKS = 6;
const GOOD = 6;                                    // the scout's own bar for the phone
const DAY_MARKS = 7;  // what a day of the calendar has room for
const HOURS = 2;                                   // no event says when it ends: the calendar draft takes this long

const day = (e) => e.start.slice(0, 10);
const hour = (e) => (!e.start.includes('T') || e.start.includes('T00:00') ? '' : e.start.slice(11, 16));

// ------------------------------------------------------------------ the list as cards: a club's dates share one

/** @returns {{club: number, dates: any[], hidden: boolean}[]} best first, as the hub sorted them */
function clubs() {
  const by = new Map(), today = pragueToday();
  for (const e of data.list.events) {
    if (day(e) < today) continue;  // the page stayed open over midnight
    if (!by.has(e.club)) by.set(e.club, { club: e.club, dates: [], hidden: e.hidden });
    by.get(e.club).dates.push(e);
  }
  for (const c of by.values()) c.dates.sort((a, b) => a.start.localeCompare(b.start));
  return [...by.values()];
}

/** The date a card stands on: the one he tapped, the chosen day's, the one he goes to, else the next. */
const onDate = (c) => c.dates.find((e) => e.start === picked.get(c.club)) || c.dates.find((e) => day(e) === st.day)
  || c.dates.find((e) => e.going) || c.dates[0];

// ------------------------------------------------------------------ his taps

/** One tap at a time: a second one waits for the first. */
function save(e, mark, on) {
  waiting += 1;
  const mine = saving.then(() => send(e, mark, on)).finally(() => { waiting -= 1; });
  saving = mine;
  return mine;
}

async function send(e, mark, on) {
  try {
    const got = await api('/api/eventscout/mark', { url: e.url, start: e.start, mark, on });
    saved += 1;
    Object.assign(data, got);
    snap.set('events', data);
    paintList();
    return true;
  } catch (err) {
    toast(`Not saved: ${err.message}`);
    return false;
  }
}

async function going(c, e) {
  const on = !e.going;
  picked.set(c.club, e.start);  // the card stays on the date he tapped
  if (await save(e, 'going', on)) toast(on ? `Going on ${dayLong(day(e))}` : 'Not going', () => void save(e, 'going', !on));
}

async function hide(c, e) {
  const more = c.dates.length > 1 ? ` with its ${plural(c.dates.length - 1, 'other date')}` : '';
  if (await save(e, 'hidden', true)) toast(`Hidden${more}`, () => void save(e, 'hidden', false));
}

/** Google Calendar's own form, filled in: nothing is in the calendar until he saves it there. */
function calendarLink(e) {
  const flat = (/** @type {Date} */ d) => d.toISOString().slice(0, 19).replaceAll(/[-:]/g, '');
  const from = new Date(`${day(e)}T${hour(e) || '00:00'}:00Z`);  // wall-clock time; `ctz` says whose
  const dates = hour(e) ? `${flat(from)}/${flat(new Date(+from + HOURS * 3600e3))}`
    : `${flat(from).slice(0, 8)}/${flat(new Date(+from + 86400e3)).slice(0, 8)}`;
  const details = [e.url, e.price, e.note, hour(e) ? 'End time not known.' : ''].filter(Boolean).join('\n');
  return `https://calendar.google.com/calendar/render?${new URLSearchParams({ action: 'TEMPLATE', text: e.title, dates,
    ctz: window.BEACON.timezone, location: e.city === '?' ? '' : e.city, details })}`;
}

// ------------------------------------------------------------------ one event

const scoreBar = (word, n) => h('div', { class: `ev-score${n >= GOOD ? ' hi' : ''}` }, h('span', null, word),
  h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${n * 10}%` })), h('b', null, String(n)));

function warningsOf(e) {
  const mark = (cls, icon, text) => h('span', { class: `ev-mark ${cls}` }, ic(icon), text);
  return [
    e.gone ? mark('bad', 'alert', 'Not on the new list, check its page') : null,
    e.access === 'closed' ? mark('warn', 'alert', 'Write to the organizer first') : null,
    e.access === 'waitlist' ? mark('warn', 'alert', 'Full, join the waitlist') : null,
    e.link === 'dead' ? mark('bad', 'ban', 'Its page is gone') : null,
  ].filter(Boolean);
}

/** A club's dates; the chosen one is what Going and Calendar are about. */
function datePills(c, e) {
  if (c.dates.length < 2) return null;
  return h('div', { class: 'ev-dates', role: 'group', 'aria-label': 'Dates' }, c.dates.map((o) => h('button', { type: 'button',
    class: `ev-pill${o === e ? ' on' : ''}${o.going ? ' going' : ''}`, 'aria-pressed': String(o === e), 'data-k': `date:${c.club}:${o.start}`,
    'aria-label': `${dayLong(day(o))}${o.going ? ', going' : ''}`,
    onclick: () => { picked.set(c.club, o.start); paintList(); } }, o.going ? ic('check') : null, dayShort(day(o)))));
}

function actions(c, e) {
  if (c.hidden) return h('div', { class: 'ev-act' }, h('button', { type: 'button', onclick: () => void save(e, 'hidden', false) }, ic('eye'), 'Show again'));
  return h('div', { class: 'ev-act' },
    h('button', { type: 'button', class: `ev-go${e.going ? ' on' : ''}`, 'aria-pressed': String(e.going), 'data-k': `go:${c.club}`, onclick: () => void going(c, e) }, ic('check'), 'Going'),
    h('a', { class: 'ev-cal', href: calendarLink(e), target: '_blank', rel: 'noopener noreferrer', title: 'Opens a filled-in Google Calendar event' }, ic('calendar'), 'Calendar'),
    h('button', { type: 'button', class: 'ev-no', onclick: () => void hide(c, e) }, ic('cross'), 'Not for me'));
}

function eventCard(c, big = false) {
  const e = onDate(c), marks = warningsOf(e);
  return h('article', { class: `ev-card${big ? ' big' : ''}${e.going ? ' going' : ''}` },
    h('div', { class: 'ev-date' }, h('span', null, date(day(e), { month: 'short' })), h('b', null, date(day(e), { day: 'numeric' })),
      h('small', null, `${date(day(e), { weekday: 'short' })} ${hour(e)}`)),
    h('div', { class: 'ev-body' },
      h('h3', null, h('a', { href: e.url, target: '_blank', rel: 'noopener noreferrer' }, e.title, ic('out'))),
      h('p', { class: 'ev-meta' }, h('span', null, ic('pin'), e.city), e.price ? h('span', null, ic('ticket'), e.price) : null),
      e.why ? h('p', { class: 'ev-why' }, ic('people'), h('span', null, e.why)) : null,
      e.note ? h('p', { class: 'ev-note' }, e.note) : null,
      datePills(c, e),
      marks.length ? h('div', { class: 'ev-marks' }, marks) : null),
    h('div', { class: 'ev-scores' }, scoreBar('Clients', e.clients), scoreBar('Job', e.job)),
    actions(c, e));
}

// ------------------------------------------------------------------ the page, top to bottom

/** What is wrong with the weekly job, in one line, or ''. */
function trouble(x) {
  const last = x.runs[0];
  if (last?.failed) return `The run on ${dayLong(last.at)} failed: ${last.failed}`;
  if (last && Date.now() / 1000 - last.at > x.late_days * 86400) return `A week is missing, the last run was ${ago(last.at)}`;
  if (x.job?.status === 'failed') return 'The weekly job failed';
  if (x.job?.status === 'down') return 'The weekly job is down';
  return '';
}

function head(x) {
  const bad = trouble(x), next = x.job?.next_run, at = x.list.at;
  const words = [bad, at ? `List from ${dayLong(at)}` : 'No list yet', next && next > Date.now() / 1000 ? `next ${dayLong(next)}` : 'every Monday'];
  return h('header', { class: 'ev-head' }, h('h1', null, 'Events'),
    h('a', { class: `ev-status${bad ? ' bad' : ''}`, href: x.job?.machine ? `/machines#/m/${encodeURIComponent(x.job.machine)}` : '/machines#/jobs' },
      bad ? ic('alert') : null, h('span', null, words.filter(Boolean).join(' · '))),
    x.marks_ok ? null : h('p', { class: 'ev-status bad' }, ic('alert'), 'Your marks could not be read. New ones will save.'));
}

const topThree = (all) => all.filter((c) => !c.hidden && c.dates.some((e) => e.link !== 'dead' && !e.gone)).slice(0, 3);

const worth = (top) => (top.length ? h('section', { id: 'worth', class: 'ev-block' }, h('h2', { class: 'ev-h2' }, 'Worth going'),
  h('div', { class: 'ev-top' }, top.map((c) => eventCard(c, true)))) : null);

function pickDay(iso) {
  Object.assign(st, { day: st.day === iso ? '' : iso, show: 'all', city: 'all', all: false });
  picked.clear();
  paintList();
  if (st.day) $('events').scrollIntoView({ block: 'start', behavior: 'smooth' });
}

function dayMark(e) {
  if (e.going) return ic('check');
  return h('i', { class: best(e) >= GOOD ? 's3' : best(e) >= 4 ? 's2' : 's1' });
}

/** A day's marks, best at the bottom; a full day shows its best ones and how many more there are. */
function dayMarks(events) {
  const sorted = [...events].sort((p, q) => Number(Boolean(q.going)) - Number(Boolean(p.going)) || best(q) - best(p));
  const shown = sorted.length > DAY_MARKS ? sorted.slice(0, DAY_MARKS - 1) : sorted, more = sorted.length - shown.length;
  return h('span', { class: 'ev-dots' }, shown.map(dayMark), more ? h('small', null, `+${more}`) : null);
}

/** One day of the calendar: a mark per event, brighter for a better score, a tick where he goes. */
function dayCell(iso, events, today) {
  const n = h('span', null, date(iso, { day: 'numeric' })), when = `${iso < today ? ' past' : ''}${iso === today ? ' today' : ''}`;
  if (!events.length) return h('div', { class: `ev-day${when}` }, n);
  const goes = events.some((e) => e.going), on = st.day === iso;
  return h('button', { type: 'button', class: `ev-day has${on ? ' on' : ''}${goes ? ' going' : ''}${when}`, 'aria-pressed': String(on), 'data-k': `day:${iso}`,
    title: events.map((e) => `${best(e)}/10 ${e.title}`).join('\n'), 'aria-label': `${dayLong(iso)}: ${plural(events.length, 'event')}${goes ? ', going' : ''}`,
    onclick: () => pickDay(iso) }, n, dayMarks(events));
}

function calendar(all) {
  const today = pragueToday(), by = new Map();
  for (const e of all.filter((c) => !c.hidden).flatMap((c) => c.dates)) by.set(day(e), [...(by.get(day(e)) || []), e]);
  const from = (new Date(`${today}T12:00:00Z`).getUTCDay() + 6) % 7;  // days since Monday
  const isos = Array.from({ length: (WEEKS + 1) * 7 }, (_, i) => pragueToday(i - from));
  const weeks = Array.from({ length: WEEKS + 1 }, (_, w) => isos.slice(w * 7, w * 7 + 7))
    .filter((week, w) => w < WEEKS || week.some((iso) => by.has(iso)));  // the week that began before today may push the last days out
  return h('section', { id: 'weeks', class: 'panel ev-weeks', 'aria-label': 'The next six weeks' }, weeks.map((week) => h('div', { class: 'ev-week' },
    h('h3', null, dayShort(week[0])), h('div', { class: 'ev-days' }, week.map((iso) => dayCell(iso, by.get(iso) || [], today))))));
}

/** A town with a single event is no filter of its own: those share "Elsewhere". */
function places(list) {
  const n = new Map();
  for (const c of list) n.set(c.dates[0].city, (n.get(c.dates[0].city) || 0) + 1);
  return (c) => (n.get(c.dates[0].city) > 1 ? c.dates[0].city : 'Elsewhere');
}

const isGoing = (c) => c.dates.some((e) => e.going);

function chips(open, hidden, place) {
  const chip = (key, on, label, icon, n, then) => h('button', { type: 'button', class: `chip${on ? ' on' : ''}`, 'aria-pressed': String(on), 'data-k': key,
    onclick: () => { Object.assign(st, { show: 'all', city: 'all', day: '', all: false }, on ? {} : then); paintList(); } },
  icon ? ic(icon) : null, label, n == null ? null : h('b', null, num(n)));
  const count = new Map(), mine = open.filter(isGoing).length, plain = st.show === 'all' && !st.day;
  for (const c of open) count.set(place(c), (count.get(place(c)) || 0) + 1);
  const cities = [...count].sort(([a, x], [b, y]) => Number(a === 'Elsewhere') - Number(b === 'Elsewhere') || y - x || a.localeCompare(b));
  return h('div', { class: 'ev-chips' },
    h('div', { class: 'filters', role: 'group', 'aria-label': 'Where' }, chip('city:all', plain && st.city === 'all', 'All', 'pin', open.length, {}),
      cities.map(([c, n]) => chip(`city:${c}`, plain && st.city === c, c, null, n, { city: c }))),
    h('div', { class: 'filters', role: 'group', 'aria-label': 'Mine' },
      st.day ? chip('day', true, dayLong(st.day), 'cross', null, {}) : null,
      chip('show:going', st.show === 'going', 'Going', 'check', mine, { show: 'going' }),
      hidden.length || st.show === 'hidden' ? chip('show:hidden', st.show === 'hidden', 'Hidden', 'eye', hidden.length, { show: 'hidden' }) : null));
}

/** What the list shows now: its title, its cards, and the words when there are none. */
function chosenList(all, top, place) {
  const open = all.filter((c) => !c.hidden);
  if (st.show === 'going') return ['Going', open.filter(isGoing), 'Nothing marked Going yet.'];
  if (st.show === 'hidden') return ['Hidden', all.filter((c) => c.hidden), 'Nothing hidden.'];
  if (st.day) return [dayLong(st.day), open.filter((c) => c.dates.some((e) => day(e) === st.day)), 'Nothing left on this day.'];
  if (st.city !== 'all') return [st.city, open.filter((c) => place(c) === st.city), 'Nothing left here.'];
  return ['More events', open.filter((c) => !top.includes(c)), 'No more events.'];  // the best three stand on top already
}

function eventsSection(all, top) {
  const open = all.filter((c) => !c.hidden), place = places(open);
  const [title, fit, none] = chosenList(all, top, place);
  if (st.sort === 'soon') fit.sort((a, b) => onDate(a).start.localeCompare(onDate(b).start));
  const shown = st.all ? fit : fit.slice(0, FIRST);
  return h('section', { id: 'events', class: 'ev-block' },
    h('div', { class: 'ev-sec' }, h('h2', { class: 'ev-h2' }, title),
      h('div', { class: 'seg', role: 'group', 'aria-label': 'Order' }, [['best', 'Best'], ['soon', 'Soonest']].map(([v, label]) =>
        h('button', { type: 'button', class: st.sort === v ? 'on' : null, 'aria-pressed': String(st.sort === v), 'data-k': `sort:${v}`,
          onclick: () => { st.sort = v; paintList(); } }, label)))),
    chips(open, all.filter((c) => c.hidden), place),
    fit.length ? h('div', { class: 'ev-list' }, shown.map((c) => eventCard(c))) : h('p', { class: 'ev-none' }, none),
    fit.length > shown.length ? h('button', { type: 'button', class: 'ev-more', onclick: () => { st.all = true; paintList(); } }, `Show all ${num(fit.length)}`) : null);
}

// ------------------------------------------------------------------ painting: the list and the folded section apart

/** A tap repaints the list only: the folded replay keeps its place, and the tapped button keeps the focus. */
function paintList() {
  const key = document.activeElement?.getAttribute('data-k'), all = clubs(), top = topThree(all), box = $('ev-plan');
  const parts = all.length ? [head(data), worth(top), calendar(all), eventsSection(all, top)]
    : [head(data), emptyState('🎟️', data.list.at ? 'Nothing ahead on this list.' : 'No list yet.', 'A new one comes every Monday morning.')];
  box.replaceChildren(...parts.filter((el) => el !== null));
  if (key) /** @type {HTMLElement | null} */ (box.querySelector(`[data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}

const howBody = h('div', { class: 'ev-how-in' });
const how = /** @type {HTMLDetailsElement} */ (h('details', { id: 'how', class: 'ev-how', ontoggle: () => paintHow() },
  h('summary', null, ic('chevron'), 'How this list was made'), howBody));

function paintHow() {
  if (!how.open) { pausePlay(); return; }
  const run = old || data.run;
  if (run) howBody.replaceChildren(...howParts(data, run, Boolean(old), (id) => void openRun(id)));
}

async function openRun(id) {
  try {
    old = id && id !== data.run?.id ? (await api(`/api/eventscout?run=${encodeURIComponent(id)}`)).run : null;
    paintHow();
    how.scrollIntoView({ block: 'start', behavior: 'smooth' });
  } catch (e) {
    toast(e.message);
  }
}

function render() {
  if (!data) return;
  if (!$('ev-plan')) $('view').replaceChildren(h('div', { id: 'ev-plan' }), how);
  how.hidden = !data.run;
  const list = JSON.stringify([pragueToday(), data.list, data.marks_ok, data.job, data.runs[0]]), made = JSON.stringify([data.runs, data.run]);
  if (list !== painted.list) paintList();
  if (made !== painted.how) paintHow();
  Object.assign(painted, { list, how: made });
}

async function load() {
  const before = saved;
  try {
    const x = await api('/api/eventscout');
    if (before !== saved || waiting) return;  // he tapped meanwhile: this answer is from before it
    showError(null);
    snap.set('events', x);
    data = x;
    render();
  } catch (e) {
    showError(e);
  }
}

render();
void load();
setInterval(() => { if (!document.hidden && !isPlaying()) void load(); }, 60000);

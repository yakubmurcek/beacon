// Events (/events): where to go in the next weeks and what it takes. What he goes to and its next step, the best three
// others, six weeks at a glance, the rest as one-line rows, and folded at the foot how the list was made
// (events-how.js). events-one.js words one event. Reads GET /api/eventscout and saves Going, Signed up and Not for me
// with POST /api/eventscout/mark (hub/eventscout.py); signing up and his calendar stay his own clicks.
import { $, ago, api, date, dayLong, dayShort, emptyState, h, num, pragueToday, showError, snap, toast } from './shared.js';
import { GOOD, fit, howParts, ic, isPlaying, pausePlay, plural } from './events-how.js';
import { openTrip, townOf, trips } from './events-map.js';
import { calendarLink, countdown, dateBox, day, formOf, hour, isAfterWork, isFree, isLate, isNear, marksOf, metaOf, rowWords, scoreBar } from './events-one.js';

/** @type {any} */
let data = snap.get('events');
if (!data?.list) data = null;                      // kept by an older page
const painted = { list: '', how: '' };
let old = /** @type {any} */ (null);               // a past run opened in the folded section, or null
let saved = 0;                                     // marks saved so far: an answer asked for before one is stale
let saving = Promise.resolve(false);  // the tap being saved; the next one waits for it
let waiting = 0;
const NEARBY = '~near';                            // the Near filter among the towns
const LANES = { all: 'Both', clients: 'Clients', job: 'Job' };
const st = { show: 'all', day: '', all: false, open: -1, ...kept() };  // `open`: the club whose row is unfolded
const picked = new Map();                          // club -> the start of the date chosen on its card
const FIRST = 12;                                  // rows drawn before "Show all"
const WEEKS = 6;
const WORTH_ADDING = 3;                            // the lowest score that is still worth a stop on the same trip
const ROW_PRICE = 16;                              // a longer price is cut in a phone's row, so the open row repeats it
const DAY_MARKS = 7;  // what a day of the calendar has room for

/** What he is after, the order and the town stay as he left them on this device. */
function kept() {
  const k = snap.get('events-view') || {};
  return { lane: Object.hasOwn(LANES, k.lane) ? k.lane : 'all', sort: k.sort === 'soon' ? 'soon' : 'best', city: typeof k.city === 'string' ? k.city : 'all',
    free: k.free === true, late: k.late === true };
}

function choose(change) {
  Object.assign(st, change);
  snap.set('events-view', { lane: st.lane, sort: st.sort, city: st.city, free: st.free, late: st.late });
  paintList();
}

/** How good an event is for what he is after now. */
const rank = (e) => (st.lane === 'all' ? Math.max(e.clients, e.job) : e[st.lane]);
const FAR = 99;  // a town nobody measured goes after the measured ones
/** Better first; of two as good, the one that takes less of his day, then the sooner one. */
const better = (a, b) => rank(b) - rank(a) || (a.trip ?? FAR) - (b.trip ?? FAR) || a.start.localeCompare(b.start);

// ------------------------------------------------------------------ the list as cards: a club's dates share one

/** @returns {{club: number, dates: any[], hidden: boolean}[]} best first */
function clubs() {
  const by = new Map(), today = pragueToday();
  for (const e of data.list.events) {
    if (day(e) < today) continue;  // the page stayed open over midnight
    if (!by.has(e.club)) by.set(e.club, { club: e.club, dates: [], hidden: e.hidden });
    by.get(e.club).dates.push(e);
  }
  for (const c of by.values()) c.dates.sort((a, b) => a.start.localeCompare(b.start));
  return [...by.values()].sort((a, b) => better(a.dates[0], b.dates[0]));
}

/** The date a card stands on: the one he tapped, the chosen day's, the one he goes to, else the next. */
const onDate = (c) => c.dates.find((e) => e.start === picked.get(c.club)) || c.dates.find((e) => day(e) === st.day)
  || c.dates.find((e) => e.going) || c.dates[0];
/** After work and Free: a club stays while one of its dates fits, and its row stands on that one. */
const fits = (e) => (!st.free || isFree(e)) && (!st.late || isAfterWork(e));
const inList = (c) => { const e = onDate(c); return picked.has(c.club) || fits(e) ? e : c.dates.find(fits) || e; };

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
  const on = !e.going, was = e.signed;
  picked.set(c.club, e.start);  // the card stays on the date he tapped
  const undo = async () => { if (await save(e, 'going', !on) && was) await save(e, 'signed', true); };
  // one the new list no longer has cannot be marked again
  if (await save(e, 'going', on)) toast(on ? `Going on ${dayLong(day(e))}` : 'Not going', e.gone ? undefined : () => void undo());
}

async function signed(e) {
  const on = !e.signed;
  if (await save(e, 'signed', on)) toast(on ? 'Signed up' : 'Not signed up', () => void save(e, 'signed', !on));
}

/** How it was, once it is over. */
async function tell(e, result) {
  if (await save(e, result, true)) toast('Saved', () => void save(e, result, false));
}

async function hide(c, e) {
  const more = c.dates.length > 1 ? ` with its ${plural(c.dates.length - 1, 'other date')}` : '';
  if (await save(e, 'hidden', true)) toast(`Hidden${more}`, () => void save(e, 'hidden', false));
}

// ------------------------------------------------------------------ one event

/** A club's dates; the chosen one is what Going and Calendar are about. */
function datePills(c, e, at) {
  if (c.dates.length < 2) return null;
  return h('div', { class: 'ev-dates', role: 'group', 'aria-label': 'Dates' }, c.dates.map((o) => h('button', { type: 'button',
    class: `ev-pill${o === e ? ' on' : ''}${o.going ? ' going' : ''}`, 'aria-pressed': String(o === e), 'data-k': `${at}:date:${c.club}:${o.start}`,
    'aria-label': `${dayLong(day(o))}${o.going ? ', going' : ''}`,
    onclick: () => { picked.set(c.club, o.start); paintList(); } }, o.going ? ic('check') : null, dayShort(day(o)))));
}

const pageLink = (e) => h('a', { href: e.url, target: '_blank', rel: 'noopener noreferrer' }, ic('out'), 'Its page');

function actions(c, e, page = false) {
  if (c.hidden) return h('div', { class: 'ev-act' }, h('button', { type: 'button', onclick: () => void save(e, 'hidden', false) }, ic('eye'), 'Show again'));
  return h('div', { class: 'ev-act' },
    h('button', { type: 'button', class: `ev-go${e.going ? ' on' : ''}`, 'aria-pressed': String(e.going), 'data-k': `${page ? 'row' : 'top'}:go:${c.club}`, onclick: () => void going(c, e) }, ic('check'), 'Going'),
    h('a', { class: 'ev-cal', href: calendarLink(e), target: '_blank', rel: 'noopener noreferrer', title: 'Adds it to your calendar, with alerts' }, ic('calendar'), 'Calendar'),
    page ? pageLink(e)  // a row has its own cross
      : h('button', { type: 'button', class: 'ev-no', onclick: () => void hide(c, e) }, ic('cross'), 'Not for me'));
}

/** What else is on in that town the same day, when getting there takes a good part of it: one trip, two rooms. */
function alsoThere(e) {
  if (isNear(e)) return null;
  const others = clubs().filter((c) => !c.hidden).flatMap((c) => c.dates).filter((o) => o.city === e.city && day(o) === day(e) && o.url !== e.url && rank(o) >= WORTH_ADDING);
  if (!others.length || e.city === '?') return null;
  others.sort(better);
  const [o] = others, more = others.length - 1;
  return h('button', { type: 'button', class: 'ev-also', onclick: () => { if (st.day !== day(e)) pickDay(day(e)); } }, ic('plus'),
    h('span', null, h('b', null, 'Same day there: '), [hour(o), o.title].filter(Boolean).join(' '), more ? `, +${more}` : ''));
}

/** Opens the rides to it on the map. */
function wayThere(e) {
  const town = townOf(e, data.map);
  return town && town !== data.map.home ? h('button', { type: 'button', class: 'ev-also', onclick: () => openTrip(e, data.map, paintList) }, ic('train'), h('b', null, 'How to get there')) : null;
}

/** Who will be there, what to know, its dates and marks. */
function facts(c, e, at) {
  const marks = marksOf(e);
  return [e.why ? h('p', { class: 'ev-why' }, ic('people'), h('span', null, e.why)) : null,
    e.note ? h('p', { class: 'ev-note' }, e.note) : null,
    datePills(c, e, at),
    marks.length ? h('div', { class: 'ev-marks' }, marks) : null, alsoThere(e), wayThere(e)];
}

const scores = (e) => h('div', { class: 'ev-scores' }, scoreBar('Clients', e.clients), scoreBar('Job', e.job));

function eventCard(c) {
  const e = onDate(c);
  return h('article', { class: 'ev-card big' }, dateBox(e),
    h('div', { class: 'ev-body' }, h('h3', null, h('a', { href: e.url, target: '_blank', rel: 'noopener noreferrer' }, e.title, ic('out'))), metaOf(e), facts(c, e, 'top')),
    scores(e), actions(c, e));
}

/** What an unfolded row adds to its line: nothing the line already says. */
function rowMore(c) {
  const e = onDate(c);
  return h('div', { class: 'ev-open' }, h('div', { class: 'ev-body' }, e.price.length > ROW_PRICE ? h('p', { class: 'ev-meta' }, h('span', null, ic('ticket'), e.price)) : null, facts(c, e, 'row')),
    scores(e), actions(c, e, true));
}

/** The word under a row's score: which of the two it is. */
const laneOf = (e) => LANES[st.lane !== 'all' ? st.lane : e.job > e.clients ? 'job' : 'clients'];

/** An event in one line: enough to pass it or open it. The cross is Not for me without opening. */
function eventRow(c) {
  const e = inList(c), open = st.open === c.club;
  return h('div', { class: `ev-item${open ? ' open' : ''}` },
    h('div', { class: 'ev-row' },
      h('button', { type: 'button', class: 'ev-line', 'aria-expanded': String(open), 'data-k': `row:${c.club}`, onclick: () => { st.open = open ? -1 : c.club; paintList(); } },
        h('span', { class: 'ev-when' }, h('b', null, dayShort(day(e))), h('small', null, date(day(e), { weekday: 'short' }))),
        h('span', { class: 'ev-what' }, h('b', null, e.going ? h('i', { class: 'ev-new yes' }, 'Going') : e.new ? h('i', { class: 'ev-new' }, 'New') : null, e.title), h('small', null, rowWords(c, e))),
        h('span', { class: `ev-rank${rank(e) >= GOOD ? ' hi' : ''}` }, h('b', null, fit(rank(e))), h('small', null, laneOf(e)))),
      c.hidden ? null : h('button', { type: 'button', class: 'ev-x', title: 'Not for me', 'aria-label': `Not for me: ${e.title}`, 'data-k': `no:${c.club}`, onclick: () => void hide(c, e) }, ic('cross'))),
    open ? rowMore(c) : null);
}

// ------------------------------------------------------------------ what he goes to, and the next step to get in

const DOOR = { closed: 'Write to them', waitlist: 'Join the waitlist' };
const isIn = (e) => e.signed || (e.signup?.required === false && !DOOR[e.access]);

function nextStep(e) {
  const key = `signed:${e.url}${e.start}`;
  if (e.signed) return h('button', { type: 'button', class: 'ev-go on', 'aria-pressed': 'true', 'data-k': key, onclick: () => void signed(e) }, ic('check'), 'Signed up');
  if (isIn(e)) return h('span', { class: 'ev-mark good' }, ic('door'), 'Just come');
  const word = DOOR[e.access] || (isLate(e) ? DOOR.closed : 'Sign up'), leads = e.link !== 'dead' || e.signup?.url;  // no button to a page that is gone
  return [
    leads ? h('a', { class: 'ev-do', href: formOf(e), target: '_blank', rel: 'noopener noreferrer' }, ic('out'), word) : null,
    h('button', { type: 'button', 'aria-pressed': 'false', 'data-k': key, onclick: () => void signed(e) }, ic('check'), 'I signed up')];
}

function planCard(c, e) {
  const marks = marksOf({ ...e, new: false });
  return h('article', { class: `ev-card plan ${isIn(e) ? 'going' : 'todo'}` }, dateBox(e),
    h('div', { class: 'ev-body' }, h('p', { class: 'ev-in' }, countdown(day(e))),
      h('h3', null, h('a', { href: e.url, target: '_blank', rel: 'noopener noreferrer' }, e.title, ic('out'))), metaOf(e),
      marks.length ? h('div', { class: 'ev-marks' }, marks) : null, alsoThere(e), wayThere(e)),
    h('div', { class: 'ev-act' }, nextStep(e),
      h('a', { href: calendarLink(e), target: '_blank', rel: 'noopener noreferrer', title: 'Adds it to your calendar, with alerts' }, ic('calendar'), 'Calendar')),
    h('button', { type: 'button', class: 'ev-x', title: 'Not going', 'aria-label': `Not going: ${e.title}`, 'data-k': `off:${e.url}${e.start}`, onclick: () => void going(c, e) }, ic('cross')));
}

/** What he went to and has not said how it was: his answer stays with the club's next dates. */
function after() {
  const list = data.after || [];
  const button = (e, result, icon, word) => h('button', { type: 'button', onclick: () => void tell(e, result) }, ic(icon), word);
  return list.length ? h('section', { id: 'after', class: 'ev-block' }, h('h2', { class: 'ev-h2' }, 'How was it?'),
    h('div', { class: 'ev-list' }, list.map((e) => h('article', { class: 'ev-card plan' }, dateBox(e),
      h('div', { class: 'ev-body' }, h('h3', null, e.title), metaOf(e)),
      h('div', { class: 'ev-act' }, button(e, 'good', 'check', 'Good room'), button(e, 'poor', 'ban', 'Not worth it'), button(e, 'missed', 'cross', "Didn't go")))))) : null;
}

function plan(all) {
  const mine = all.filter((c) => !c.hidden).flatMap((c) => c.dates.filter((e) => e.going).map((e) => ({ c, e })))
    .sort((a, b) => a.e.start.localeCompare(b.e.start));
  return mine.length ? h('section', { id: 'plan', class: 'ev-block' }, h('h2', { class: 'ev-h2' }, 'Your plan'),
    h('div', { class: 'ev-list' }, mine.map(({ c, e }) => planCard(c, e)))) : null;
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
  const words = [bad, at ? `List from ${dayLong(at)}` : 'No list yet', next && next > Date.now() / 1000 ? `next ${dayLong(next)}` : 'every Monday', x.went ? `been to ${num(x.went)}` : ''];
  return h('header', { class: 'ev-head' }, h('h1', null, 'Events'),
    h('a', { class: `ev-status${bad ? ' bad' : ''}`, href: x.job?.machine ? `/machines#/m/${encodeURIComponent(x.job.machine)}` : '/machines#/jobs' },
      bad ? ic('alert') : null, h('span', null, words.filter(Boolean).join(' · '))),
    x.marks_ok ? null : h('p', { class: 'ev-status bad' }, ic('alert'), 'Your marks could not be read. New ones will save.'));
}

/** The best three he has not decided on. */
const topThree = (all) => all.filter((c) => !c.hidden && !isGoing(c) && !c.dates.some((e) => e.been === 'poor') && c.dates.some((e) => e.link !== 'dead' && !e.gone)).slice(0, 3);

/** Buttons for one choice of a few, kept for his next visit. */
const seg = (label, options, now, key) => h('div', { class: 'seg', role: 'group', 'aria-label': label }, options.map(([v, word]) =>
  h('button', { type: 'button', class: now === v ? 'on' : null, 'aria-pressed': String(now === v), 'data-k': `${key}:${v}`, onclick: () => choose({ [key]: v }) }, word)));

/** The best three for what he is after: the choice beside them orders the whole page. */
const worth = (top) => h('section', { id: 'worth', class: 'ev-block' },
  h('div', { class: 'ev-sec' }, h('h2', { class: 'ev-h2' }, 'Worth going'), seg('Looking for', Object.entries(LANES), st.lane, 'lane')),
  top.length ? h('div', { class: 'ev-top', 'data-x': 'top' }, top.map(eventCard)) : null);

function pickDay(iso) {
  Object.assign(st, { day: st.day === iso ? '' : iso, show: 'all', all: false, open: -1, late: false, free: false });  // all of that day
  picked.clear();
  paintList();
  if (st.day) $('events').scrollIntoView({ block: 'start', behavior: 'smooth' });
}

function dayMark(e) {
  if (e.going) return ic('check');
  return h('i', { class: rank(e) >= GOOD ? 's3' : rank(e) >= 4 ? 's2' : 's1' });
}

/** A day's marks, best at the bottom; a full day shows its best ones and how many more there are. */
function dayMarks(events) {
  const sorted = [...events].sort((p, q) => Number(Boolean(q.going)) - Number(Boolean(p.going)) || rank(q) - rank(p));
  const shown = sorted.length > DAY_MARKS ? sorted.slice(0, DAY_MARKS - 1) : sorted, more = sorted.length - shown.length;
  return h('span', { class: 'ev-dots' }, shown.map(dayMark), more ? h('small', null, `+${more}`) : null);
}

/** One day of the calendar: a mark per event, brighter for a better score, a tick where he goes. */
function dayCell(iso, events, today) {
  const n = h('span', null, date(iso, { day: 'numeric' })), when = `${iso < today ? ' past' : ''}${iso === today ? ' today' : ''}`;
  if (!events.length) return h('div', { class: `ev-day${when}` }, n);
  const goes = events.some((e) => e.going), on = st.day === iso;
  return h('button', { type: 'button', class: `ev-day has${on ? ' on' : ''}${goes ? ' going' : ''}${when}`, 'aria-pressed': String(on), 'data-k': `day:${iso}`,
    title: events.map((e) => `${fit(rank(e))}: ${e.title}`).join('\n'), 'aria-label': `${dayLong(iso)}: ${plural(events.length, 'event')}${goes ? ', going' : ''}`,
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
const isNew = (c) => c.dates.some((e) => e.new);

function chips(open, hidden, place) {
  const chip = (key, on, label, icon, n, then) => h('button', { type: 'button', class: `chip${on ? ' on' : ''}`, 'aria-pressed': String(on), 'data-k': key,
    onclick: () => choose({ show: 'all', city: 'all', day: '', all: false, open: -1, ...(on ? {} : then) }) },
  icon ? ic(icon) : null, label, n == null ? null : h('b', null, num(n)));
  /** Narrows whatever the other chips chose. */
  const also = (key, label, icon) => h('button', { type: 'button', class: `chip${st[key] ? ' on' : ''}`, 'aria-pressed': String(st[key]), 'data-k': `also:${key}`,
    onclick: () => choose({ [key]: !st[key], all: false, open: -1 }) }, ic(icon), label);
  const count = new Map(), plain = st.show === 'all' && !st.day, near = open.filter((c) => isNear(c.dates[0])).length, fresh = open.filter(isNew).length;
  for (const c of open) count.set(place(c), (count.get(place(c)) || 0) + 1);
  if (![NEARBY, 'all'].includes(st.city) && !count.has(st.city)) count.set(st.city, 0);  // the chosen town keeps its chip
  const cities = [...count].sort(([a, x], [b, y]) => Number(a === 'Elsewhere') - Number(b === 'Elsewhere') || y - x || a.localeCompare(b));
  return h('div', { class: 'ev-chips' },
    h('div', { class: 'filters', role: 'group', 'aria-label': 'Where', 'data-x': 'where' }, chip('city:all', plain && st.city === 'all', 'All', 'pin', open.length, {}),
      near || st.city === NEARBY ? chip(`city:${NEARBY}`, plain && st.city === NEARBY, 'Near', 'home', near, { city: NEARBY }) : null,
      cities.map(([c, n]) => chip(`city:${c}`, plain && st.city === c, c, null, n, { city: c }))),
    h('div', { class: 'filters', role: 'group', 'aria-label': 'Which', 'data-x': 'which' },
      st.day ? chip('day', true, dayLong(st.day), 'cross', null, {}) : null,
      also('late', 'After work', 'clock'), also('free', 'Free', 'ticket'),
      fresh ? chip('show:new', st.show === 'new', 'New', 'spark', fresh, { show: 'new' }) : null,
      hidden.length || st.show === 'hidden' ? chip('show:hidden', st.show === 'hidden', 'Hidden', 'eye', hidden.length, { show: 'hidden' }) : null));
}

/** What the list shows now: its title, its events, and the words when there are none. */
function chosenList(all, open, place) {
  if (st.show === 'new') return ['New this week', open.filter(isNew), 'Nothing new.'];
  if (st.show === 'hidden') return ['Hidden', all.filter((c) => c.hidden), 'Nothing hidden.'];
  if (st.day) return [dayLong(st.day), open.filter((c) => c.dates.some((e) => day(e) === st.day)), 'Nothing left on this day.'];
  if (st.city === NEARBY) return ['Near', open.filter((c) => isNear(c.dates[0])), 'Nothing near.'];
  if (st.city !== 'all') return [st.city, open.filter((c) => place(c) === st.city), 'Nothing left here.'];
  return ['All events', open, 'Nothing left.'];
}

function eventsSection(all) {
  const open = all.filter((c) => !c.hidden && c.dates.some(fits)), place = places(all.filter((c) => !c.hidden));
  if (st.city !== 'all' && !all.some((c) => !c.hidden && (st.city === NEARBY ? isNear(c.dates[0]) : place(c) === st.city))) st.city = 'all';  // the kept town has no event now
  const [title, list, none] = chosenList(all, open, place);
  if (st.sort === 'soon') list.sort((a, b) => inList(a).start.localeCompare(inList(b).start));
  const shown = st.all || list.length <= FIRST + 3 ? list : list.slice(0, FIRST);  // no button for a last few
  return h('section', { id: 'events', class: 'ev-block' },
    h('div', { class: 'ev-sec' }, h('h2', { class: 'ev-h2' }, title),
      seg('Order', [['best', 'Best'], ['soon', 'Soonest']], st.sort, 'sort')),
    chips(open, all.filter((c) => c.hidden), place),
    list.length ? h('div', { class: 'panel ev-rows' }, shown.map(eventRow)) : h('p', { class: 'ev-none' }, none),
    list.length > shown.length ? h('button', { type: 'button', class: 'ev-more', onclick: () => { st.all = true; paintList(); } }, `Show all ${num(list.length)}`) : null);
}

// ------------------------------------------------------------------ painting: the list and the folded section apart

/** A tap repaints the list only: the folded replay keeps its place, and the tapped button keeps the focus. */
function paintList() {
  const key = document.activeElement?.getAttribute('data-k'), all = clubs(), top = topThree(all), box = $('ev-plan');
  const parts = all.length ? [head(data), after(), plan(all), worth(top), trips(all, data.map, rank, paintList), calendar(all), eventsSection(all)]
    : [head(data), after(), emptyState('🎟️', data.list.at ? 'Nothing ahead on this list.' : 'No list yet.', 'A new one comes every Monday morning.')];
  const were = new Map([...box.querySelectorAll('[data-x]')].map((el) => [el.getAttribute('data-x'), el.scrollLeft]));  // rows that swipe sideways stay put
  box.replaceChildren(...parts.filter((el) => el !== null));
  for (const el of box.querySelectorAll('[data-x]')) el.scrollLeft = were.get(el.getAttribute('data-x')) || 0;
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
  const list = JSON.stringify([pragueToday(), Math.floor(Date.now() / 3600e3), data.list, data.map, data.after, data.marks_ok, data.job, data.runs[0]]), made = JSON.stringify([data.runs, data.run]);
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

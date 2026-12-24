// One event of /events in words and marks: when, how far, what it takes to get in, its scores. No state and no taps:
// events.js owns those.
import { date, dayShort, h, num, pragueToday } from './shared.js';
import { ic, plural } from './events-how.js';

export const GOOD = 6;                             // the scout's own bar for the phone
const NEAR = 1.5;                                  // hours one way that still leave a day for work
const SOON = 7;                                    // days before a sign-up ends when its mark turns to a warning
const HOURS = 2;                                   // no event says when it ends: the calendar draft takes this long

export const day = (e) => e.start.slice(0, 10);
export const hour = (e) => (!e.start.includes('T') || e.start.includes('T00:00') ? '' : e.start.slice(11, 16));
export const isNear = (e) => e.trip != null && e.trip <= NEAR;

const daysTo = (iso) => Math.round((Date.parse(iso) - Date.parse(pragueToday())) / 86400e3);
export function countdown(iso) {
  const n = daysTo(iso);
  if (n <= 0) return 'Today';
  return n === 1 ? 'Tomorrow' : `In ${num(n)} days`;
}

/** "3.5 h away"; nothing for the home town or a town nobody measured. */
export function tripWords(e) {
  if (!e.trip) return '';
  return e.trip < 1 ? `${Math.round(e.trip * 60)} min away` : `${e.trip} h away`;
}

/** Where its sign-up form is: the scout's link to it, else the event's own page. */
export const formOf = (e) => e.signup?.url || e.url;

/** Google Calendar's own form, filled in: nothing is in the calendar until he saves it there. */
export function calendarLink(e) {
  const flat = (/** @type {Date} */ d) => d.toISOString().slice(0, 19).replaceAll(/[-:]/g, '');
  const from = new Date(`${day(e)}T${hour(e) || '00:00'}:00Z`);  // wall-clock time; `ctz` says whose
  const dates = hour(e) ? `${flat(from)}/${flat(new Date(+from + HOURS * 3600e3))}`
    : `${flat(from).slice(0, 8)}/${flat(new Date(+from + 86400e3)).slice(0, 8)}`;
  const details = [e.url, e.price, e.note, hour(e) ? 'End time not known.' : ''].filter(Boolean).join('\n');
  return `https://calendar.google.com/calendar/render?${new URLSearchParams({ action: 'TEMPLATE', text: e.title, dates,
    ctz: window.BEACON.timezone, location: e.city === '?' ? '' : e.city, details })}`;
}

export const scoreBar = (word, n) => h('div', { class: `ev-score${n >= GOOD ? ' hi' : ''}` }, h('span', null, word),
  h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${n * 10}%` })), h('b', null, String(n)));

const mark = (cls, icon, text) => h('span', { class: `ev-mark ${cls}` }, ic(icon), text);

/** The last day to sign up is over. */
export const isLate = (e) => Boolean(e.signup?.deadline) && daysTo(e.signup.deadline) < 0;

/** How long the door stays open: the last day to sign up, and a cap on places. Nothing once he is signed up. */
function doorMarks(e) {
  const last = e.signup?.deadline;
  if (e.signed || e.access === 'closed' || e.access === 'waitlist') return [];
  const left = last ? daysTo(last) : 0;
  if (isLate(e)) return [mark('bad', 'ban', `Sign-up ended ${dayShort(last)}`)];
  return [last ? mark(left <= SOON ? 'warn' : '', 'clock', `Sign up by ${dayShort(last)}`) : null,
    e.signup?.limited ? mark('', 'people', 'Limited places') : null];
}

export function marksOf(e) {
  return [
    e.new ? mark('new', 'spark', 'New') : null,
    e.gone ? mark('bad', 'alert', 'Not on the new list, check its page') : null,
    e.access === 'closed' ? mark('warn', 'alert', 'Write to the organizer first') : null,
    e.access === 'waitlist' ? mark('warn', 'alert', 'Full, join the waitlist') : null,
    e.link === 'dead' ? mark('bad', 'ban', 'Its page is gone') : null,
    ...doorMarks(e),
  ].filter(Boolean);
}

export const dateBox = (e) => h('div', { class: 'ev-date' }, h('span', null, date(day(e), { month: 'short' })), h('b', null, date(day(e), { day: 'numeric' })),
  h('small', null, `${date(day(e), { weekday: 'short' })} ${hour(e)}`));

/** The price in his words, or '' when the scout only says that it does not know. */
const priceOf = (e) => (/^(unknown|not (stated|listed|known|given)|no (fee|price) (listed|stated|given)|\?)$/i.test(e.price) ? '' : e.price);

/** Town, the way there and the price, in one line. */
export const metaOf = (e) => h('p', { class: 'ev-meta' }, h('span', null, ic('pin'), [e.city, tripWords(e)].filter(Boolean).join(' · ')),
  priceOf(e) ? h('span', null, ic('ticket'), priceOf(e)) : null);

/** What could keep him out, in two or three words: a row has no marks. */
function doorWords(e) {
  if (e.signed) return '';
  if (e.access === 'closed') return 'write first';
  if (e.access === 'waitlist') return 'full';
  if (!e.signup?.deadline) return '';
  return isLate(e) ? 'sign-up ended' : `sign up by ${dayShort(e.signup.deadline)}`;
}

/** The same facts for a one-line row, with how many dates a club has. */
export const rowWords = (c, e) => [e.city, tripWords(e), doorWords(e), c.dates.length > 1 ? plural(c.dates.length, 'date') : '', priceOf(e)].filter(Boolean).join(' · ');

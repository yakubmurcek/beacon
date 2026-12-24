// "Trips" on /events: a map of the towns with events, and for the chosen trip the train or bus there and back, what it
// costs and where to sleep. Good events on days in a row in one far town make one trip. Rides and prices come from
// GET /api/eventscout/way (hub/trips.py) when a trip is opened; every ride and bed is a link, nothing is booked here.
import { $, api, date, dayShort, h, num, toast } from './shared.js';
import { ic, plural } from './events-how.js';
import { day, hour } from './events-one.js';

const GOOD_DAY = 6;                                // a day worth a trip of its own
const CHAIN_DAY = 5;                               // a day worth staying for once he is there
const HOME_AGAIN = 1.5;                            // hours one way: nearer than this he sleeps at home
const MAX_DAYS = 3;
const PER_TOWN = 3, PILLS = 8;
const FRESH = 3600e3;
const WAYS = { best: 'Best', cheapest: 'Cheapest', fastest: 'Fastest' };

let chosen = '', pick = 'best', adding = false;
/** @type {any} */
let asked = null;                                  // the trip of an event he opened from its card
/** @type {Map<string, any>} */
const ways = new Map();

const next = (iso) => new Date(Date.parse(iso) + 86400e3).toISOString().slice(0, 10);
const keyOf = (t) => `${t.town}|${t.events[0].start}|${t.events.at(-1).start}|${t.events[0].url}`;
const time = (iso) => iso.slice(11).replace(/^0/, '');
const lasts = (min) => [Math.floor(min / 60) ? `${Math.floor(min / 60)} h` : '', min % 60 ? `${min % 60} m` : ''].filter(Boolean).join(' ');
const out = (href, ...kids) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, kids, ic('out'));

function money(n, map) {
  const sign = new Intl.NumberFormat('en', { style: 'currency', currency: map.currency, currencyDisplay: 'narrowSymbol' }).formatToParts(1).find((p) => p.type === 'currency');
  return `${num(n)} ${sign?.value}`;
}

/** The map's name of an event's town: "Town 7", "Town-Quarter" and "Town (place)" are the town, as in the hub's trip(). */
export function townOf(e, map) {
  const city = e.city.toLowerCase();
  return Object.keys(map?.towns || {}).find((t) => city.startsWith(t.toLowerCase()) && !/^[\p{L}\p{N}_]/u.test(city.slice(t.length))) || '';
}

/** The events of a day in one town: all he goes to, else the best one. */
function bestDays(clubs, map, rank) {
  const days = new Map();
  for (const e of clubs.filter((c) => !c.hidden).flatMap((c) => c.dates)) {
    const town = townOf(e, map), key = `${town}|${day(e)}`, had = days.get(key) || [];
    if (!town || town === map.home || e.link === 'dead' || (!e.going && rank(e) < CHAIN_DAY)) continue;
    if (e.going) days.set(key, [...had.filter((x) => x.going), e].sort((a, b) => a.start.localeCompare(b.start)));
    else if (!had.length || (!had[0].going && rank(e) > rank(had[0]))) days.set(key, [e]);
  }
  return days;
}

/** Days in a row as trips: every day he goes to in one, else the best two neighbours; the rest stand alone. */
function split(run, rank) {
  if (run.length < 2) return run.length ? [run] : [];
  const best = (d) => Math.max(...d.map(rank));
  const mine = run.map((d, i) => (d[0].going ? i : -1)).filter((i) => i >= 0), first = mine[0] ?? 0;
  let from = first, to = Math.min(mine.at(-1) ?? first, first + MAX_DAYS - 1);
  if (from === to) {
    const pairs = run.slice(1).map((d, i) => ({ i, worth: best(run[i]) + best(d) })).filter(({ i }) => !mine.length || i === first || i + 1 === first);
    from = pairs.sort((a, b) => b.worth - a.worth)[0].i;
    to = from + 1;
  }
  return [...split(run.slice(0, from), rank), run.slice(from, to + 1), ...split(run.slice(to + 1), rank)];
}

/** The trips worth a look, best first. Good days in a row in a far town are one trip with a night there. */
export function tripsOf(clubs, map, rank) {
  const runs = [];
  for (const [key, events] of [...bestDays(clubs, map, rank)].sort((a, b) => a[1][0].start.localeCompare(b[1][0].start))) {
    const [town, iso] = key.split('|'), last = runs.findLast((t) => t.town === town), [{ trip }] = events;
    if (last && (trip == null || trip > HOME_AGAIN) && next(day(last.days.at(-1)[0])) === iso) last.days.push(events);
    else runs.push({ town, days: [events] });
  }
  const trips = runs.flatMap(({ town, days }) => split(days, rank).map((x) => ({ town, nights: x.length - 1, events: x.flat() })));
  const worth = (t) => (t.events.some((e) => e.going) ? 100 : 0) + t.events.reduce((n, e) => n + rank(e), 0);
  const seen = new Map();
  return trips.filter((t) => t.nights || t.events[0].going || rank(t.events[0]) >= GOOD_DAY)
    .sort((a, b) => worth(b) - worth(a) || a.events[0].start.localeCompare(b.events[0].start))
    .filter((t) => { const n = seen.get(t.town) || 0; seen.set(t.town, n + 1); return n < PER_TOWN; }).slice(0, PILLS);
}

/** Opens the way to one event, from its card. */
export function openTrip(e, map, paint) {
  asked = { town: townOf(e, map), nights: 0, events: [e] };
  chosen = keyOf(asked);
  paint();
  $('trips')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

// ------------------------------------------------------------------ the map

/** Places on the map in percent, so the names keep their size on a phone. */
function frame(map) {
  const spots = [...map.outline, ...Object.values(map.towns).map((t) => t.at)], lats = spots.map((p) => p[0]), lons = spots.map((p) => p[1]);
  const [south, north, west, east] = [Math.min(...lats), Math.max(...lats), Math.min(...lons), Math.max(...lons)];
  const squeeze = Math.cos(((south + north) / 2) * (Math.PI / 180)), wide = (east - west) * squeeze || 1, high = north - south || 1;
  return { high: (high / wide) * 100, at: ([lat, lon]) => [((lon - west) * squeeze * 100) / wide, ((north - lat) * 100) / wide] };
}

function mapPicture(map, count, trip, go) {
  const { high, at } = frame(map), home = map.towns[map.home], start = home ? at(home.at) : null;
  const towns = Object.entries(map.towns).filter(([t]) => t !== map.home && count.get(t));
  const line = ([t, x]) => {
    const [ax, ay] = /** @type {number[]} */ (start), [bx, by] = at(x.at);
    return h('path', { svg: true, class: t === trip?.town ? 'on' : '', d: `M${ax} ${ay}Q${(ax + bx) / 2} ${(ay + by) / 2 - Math.abs(ax - bx) / 8} ${bx} ${by}` });
  };
  const lines = towns.sort(([a], [b]) => Number(a === trip?.town) - Number(b === trip?.town));  // the chosen one on top
  // a name goes above its town when another town sits right under it
  const crowded = ([t, x]) => {
    const [a, b] = at(x.at);
    return towns.some(([o, y]) => { const [c, d] = at(y.at); return o !== t && y.ways && Math.abs(c - a) < 14 && d > b && d - b < 14; });
  };
  const spot = (x) => { const [a, b] = at(x.at); return `left:${a}%;top:${(b * 100) / high}%`; };
  return h('div', { class: 'tr-map', style: `aspect-ratio:100/${high}` },
    h('svg', { svg: true, viewBox: `0 0 100 ${high}`, 'aria-hidden': 'true' },
      h('path', { svg: true, class: 'land', d: `M${map.outline.map((p) => at(p).map((n) => n.toFixed(2)).join(' ')).join('L')}Z` }), start ? lines.map(line) : null),
    home ? h('span', { class: 'tr-home', style: spot(home), title: `Home: ${map.home}` }, ic('home')) : null,
    towns.map(([t, x]) => h('button', { type: 'button', class: `tr-town${t === trip?.town ? ' on' : ''}${x.ways ? '' : ' small'}${crowded([t, x]) ? ' up' : ''}`, style: spot(x), 'data-k': `town:${t}`,
      'aria-label': `${t}, ${plural(count.get(t), 'event')}`, 'aria-pressed': String(t === trip?.town), onclick: () => go(t) },
    h('b', null, num(count.get(t))), h('span', null, t))));
}

// ------------------------------------------------------------------ one trip

async function load(t, paint) {
  const key = keyOf(t);
  ways.set(key, { ...ways.get(key), at: Date.now(), loading: true });  // the old prices stay up meanwhile
  try {
    const q = new URLSearchParams({ town: t.town, in: t.events[0].start, out: t.events.at(-1).start });
    ways.set(key, { at: Date.now(), way: await api(`/api/eventscout/way?${q}`) });
  } catch (e) {
    ways.set(key, { at: Date.now(), error: e.message });
  }
  paint();
}

const weekday = (iso) => date(iso.slice(0, 10), { weekday: 'short' });

/** One way: the chosen ride with its own weekday, or where to look when there is none. */
function rideRow(word, iso, leg, map, link) {
  const local = !map.towns[link.town].ways;
  if (!leg) return h('div', { class: 'tr-leg' }, ic('clock'), h('div', null, h('b', null, `${word} ${weekday(iso)}`), h('small', null, local ? 'A local line: its price is in the timetable.' : 'No ride on sale fits this event yet.')), out(link.href, 'Timetable'));
  const r = leg[pick], stops = r.changes ? ` · ${plural(r.changes, 'change')}` : '';
  return h('div', { class: 'tr-leg' }, ic(r.kind === 'train' ? 'train' : 'bus'),
    h('div', null, h('b', null, `${word} ${weekday(r.dep)} ${time(r.dep)} to ${time(r.arr)}`), h('small', null, `${r.carrier} ${r.kind} · ${lasts(r.minutes)}${stops}`),
      r.from ? h('small', null, `${r.from} to ${r.to}`) : null),
    out(r.link, money(r.price, map)));
}

const cheapestBed = (way) => (way.friends.length ? 0 : way.stay.places[0]?.price ?? null);

/** Is a bed cheaper than going home and back, his hours counted? null when there is nothing to compare. */
function staying(t, way, map) {
  const bed = cheapestBed(way);
  return t.nights && way.between && bed != null ? bed <= way.between.price + (way.between.minutes / 60) * map.hour_worth : null;
}

/** Why to stay or not, in one line with the numbers it rests on. */
function verdict(t, way, map) {
  const bed = cheapestBed(way), late = way.back?.[pick], sleep = staying(t, way, map);
  if (sleep != null) {
    return `${sleep ? 'Stay the night' : 'Go home between'}: a bed is ${bed ? `about ${money(bed, map)}` : 'free'}, going home and back is ${money(way.between.price, map)} and ${lasts(way.between.minutes)} of travel.`;
  }
  if (!way.back && way.morning) return 'No ride home found for that evening, so this counts with a night. The timetable may have one.';
  if (way.morning && late && bed != null) {
    const all = bed + way.morning[pick].price;
    return `Home at ${time(late.arr)}. Sleeping there and riding at ${time(way.morning[pick].dep)} is ${money(all, map)} instead of ${money(late.price, map)}.`;
  }
  return '';
}

async function friend(town, name, on, paint) {
  try {
    const got = await api('/api/eventscout/friend', { town, name, on });
    for (const [k, w] of ways) if (w.way && k.startsWith(`${town}|`)) w.way.friends = got.friends;
    adding = false;
    paint();
  } catch (e) {
    toast(`Not saved: ${e.message}`);
  }
}

function friendForm(town, paint) {
  if (!adding) return h('button', { type: 'button', class: 'tr-add', 'data-k': 'friend', onclick: () => { adding = true; paint(); $('tr-friend')?.focus(); } }, ic('plus'), `Friend in ${town}`);
  return h('form', { class: 'tr-form', onsubmit: (ev) => { ev.preventDefault(); const name = /** @type {HTMLInputElement} */ ($('tr-friend')).value.trim(); if (name) void friend(town, name, true, paint); } },
    h('input', { id: 'tr-friend', type: 'text', maxlength: '60', 'aria-label': `A friend you can stay with in ${town}`, placeholder: 'Name' }), h('button', { type: 'submit' }, 'Save'));
}

function sleepPart(t, way, map, paint) {
  const why = verdict(t, way, map);
  if (!t.nights && !way.morning) return null;
  const { stay } = way;
  return h('div', { class: 'tr-sleep' }, h('div', { class: 'tr-leg' }, ic('bed'), h('div', null, h('b', null, staying(t, way, map) === false ? 'Home between' : plural(stay.nights, 'night')), why ? h('small', null, why) : null)),
    h('div', { class: 'tr-beds' },
      way.friends.map((name) => h('span', { class: 'tr-bed friend' }, h('b', null, name), h('small', null, 'friend, free'),
        h('button', { type: 'button', 'aria-label': `Remove ${name}`, onclick: () => void friend(t.town, name, false, paint) }, ic('cross')))),
      stay.places.map((p) => h('a', { class: 'tr-bed', href: p.link, target: '_blank', rel: 'noopener noreferrer' }, h('b', null, p.name),
        h('small', null, `${p.kind === 'bed' ? 'bed' : 'own room'} · about ${money(p.price, map)} · rated ${p.score}`))),
      h('div', { class: 'tr-more' }, out(stay.booking, 'Cheapest on Booking'), out(stay.airbnb, 'Airbnb'), friendForm(t.town, paint))));
}

/** What the trip costs the way it is advised. */
const cost = (t, way, map) => {
  const home = way.back || way.morning, nights = t.nights ? way.stay.nights : Number(!way.back), bed = cheapestBed(way);
  if (!way.there || !home) return null;
  const sum = way.there[pick].price + home[pick].price, min = way.there[pick].minutes + home[pick].minutes;
  if (staying(t, way, map) === false) return { sum: sum + way.between.price, min: min + way.between.minutes, with: ', going home between included' };
  return { sum: sum + nights * (bed || 0), min, with: !nights ? '' : bed == null ? ', without the bed' : ', bed included' };
};

function rides(t, way, map, paint) {
  const legs = [way.there, way.back || way.morning].filter(Boolean), sum = cost(t, way, map);
  const differ = Object.keys(WAYS).filter((w) => w === 'best' || legs.some((l) => JSON.stringify(l[w]) !== JSON.stringify(l.best)));
  if (!differ.includes(pick)) pick = 'best';
  const first = day(t.events[0]), last = day(t.events.at(-1));
  return [h('div', { class: 'tr-sum' }, sum ? h('p', null, h('b', null, `about ${money(sum.sum, map)}`), h('span', null, `${lasts(sum.min)} of travel${sum.with}`)) : null,
    legs.length && differ.length > 1 ? h('div', { class: 'seg', role: 'group', 'aria-label': 'Which ride' }, differ.map((w) => h('button', { type: 'button', class: w === pick ? 'on' : '', 'aria-pressed': String(w === pick), 'data-k': `ride:${w}`, onclick: () => { pick = w; paint(); } }, WAYS[w]))) : null),
  rideRow('There', first, way.there, map, { town: t.town, href: way.links.there }),
  rideRow('Back', last, way.back || way.morning, map, { town: t.town, href: way.links.back }),
  sleepPart(t, way, map, paint),
  way.missing.length ? h('p', { class: 'tr-note' }, `${way.missing.join(' and ')} did not answer now, so a cheaper ride may be missing.`) : null,
  h('p', { class: 'tr-note' }, `${t.events.some((e) => !hour(e)) ? 'The hour is not known, so this counts with 9:00 to 17:00.' : `The way home counts with the end at ${time(way.over)}.`}${way.at ? ` Prices from ${time(way.at)}.` : ''}`),
  !legs.length ? null : h('div', { class: 'tr-more' }, h('span', null, 'Other carriers'), out(way.links.there, 'There'), out(way.links.back, 'Back'))];
}

function tripPart(t, map, paint) {
  const got = ways.get(keyOf(t)), first = day(t.events[0]), last = day(t.events.at(-1));
  if (!got || (Date.now() - got.at > FRESH && !got.loading)) void load(t, paint);
  return h('div', { class: 'tr-trip' },
    h('h3', null, t.town, h('span', null, first === last ? dayShort(first) : `${dayShort(first)} to ${dayShort(last)}`)),
    h('ul', { class: 'tr-events' }, t.events.map((e) => h('li', null, h('span', null, `${date(day(e), { weekday: 'short' })} ${hour(e)}`), out(e.url, e.title)))),
    got?.way ? rides(t, got.way, map, paint) : h('p', { class: 'tr-note', role: 'status' }, got?.error ? `No rides now: ${got.error}` : 'Asking the carriers…'));
}

/** The section: which trip, the map, and the trip itself. */
export function trips(clubs, map, rank, paint) {
  if (!map?.outline?.length || !Object.keys(map.towns).length) return null;
  const list = tripsOf(clubs, map, rank), count = new Map();
  for (const e of clubs.filter((c) => !c.hidden).flatMap((c) => c.dates)) { const t = townOf(e, map); if (t) count.set(t, (count.get(t) || 0) + 1); }
  if (asked && !clubs.some((c) => c.dates.some((e) => e.start === asked.events[0].start && e.url === asked.events[0].url && !c.hidden))) asked = null;
  const all = asked && !list.some((t) => keyOf(t) === keyOf(asked)) ? [asked, ...list] : list;
  const trip = all.find((t) => keyOf(t) === chosen) || all[0];
  if (!trip) return null;
  const choose = (t) => { chosen = keyOf(t); if (ways.get(chosen)?.error) ways.delete(chosen); adding = false; paint(); };
  const go = (town) => {
    const known = all.find((t) => t.town === town);
    if (known) return choose(known);
    const [e] = clubs.filter((c) => !c.hidden).flatMap((c) => c.dates).filter((x) => townOf(x, map) === town).sort((a, b) => rank(b) - rank(a));
    asked = { town, nights: 0, events: [e] };
    return choose(asked);
  };
  const span = (t) => { const a = day(t.events[0]), b = day(t.events.at(-1)); return a === b ? dayShort(a) : `${date(a, { day: 'numeric' })}-${dayShort(b)}`; };
  return h('section', { id: 'trips', class: 'ev-block' }, h('h2', { class: 'ev-h2' }, 'Trips'),
    h('div', { class: 'filters tr-pills', role: 'group', 'aria-label': 'Which trip', 'data-x': 'trips' }, all.map((t) => h('button', { type: 'button', class: `chip${t === trip ? ' on' : ''}`, 'aria-pressed': String(t === trip), 'data-k': `trip:${keyOf(t)}`, onclick: () => choose(t) },
      t.nights ? ic('bed') : null, h('b', null, t.town), span(t)))),
    h('div', { class: 'tr-box' }, mapPicture(map, count, trip, go), tripPart(trip, map, paint)));
}

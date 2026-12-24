# pyright: strict
"""The way to an event and back: which train or bus, what it costs, and where to sleep when it takes a night.

GET  /api/eventscout/way?town=&in=&out= (his login or the token): `in` is the start of the first event there, `out` of
     the last one (the same for one event) -> {"there", "back", "morning" (after a night there, when the evening's ride is
     late or missing): each {"best", "cheapest", "fastest"} or None, "between": what going home for the night costs instead,
     "over": when the last event counts as over, "at": when the oldest of these prices was read, "stay", "links",
     "missing": carriers that did not answer}.
POST /api/eventscout/friend (his login only): {"town", "name", "on"}: somebody he can stay with there -> {"friends"}.

Prices are the carriers' own, asked when he opens a trip (never by a timer), kept CACHE seconds and at most DAILY
questions a day. Nothing is booked: every ride and stay is a link with the date filled in. A carrier without open
prices is only a link to the timetable. Friends live in the hub's data folder, towns and stays in settings `events.towns`.
"""
import datetime
import http.client
import json
import logging
import os
import threading
import time
import urllib.parse
import zoneinfo
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast

from eventscout import whole
from settings import CONFIG, TIMEZONE

log = logging.getLogger('beacon.trips')
Obj = dict[str, Any]
Ask = Callable[[str, dict[str, str]], Any]

CONF: Obj = cast(Obj, CONFIG).get('events') or {}
TOWNS: dict[str, Obj] = {k: v for k, v in cast(dict[str, Obj], CONF.get('towns') or {}).items() if not k.startswith('_')}
HOME: str = CONF.get('home') or ''
CURRENCY: str = CONF.get('currency') or 'CZK'
HOUR = float(CONF.get('hour_worth') or 100)  # what an hour of his is worth when a cheap ride meets a quick one
CACHE = 3600
DAILY = 300
TIMEOUT = 8
STAYS_AT_LEAST = 80          # guest score out of 100 in the booking link
WALK = datetime.timedelta(minutes=40)   # between the station and the room
LASTS = datetime.timedelta(hours=2)     # no event says when it ends
WAITS = datetime.timedelta(hours=5)     # a ride further from the event than this is offered only when nothing is closer
LINGERS = datetime.timedelta(hours=3)   # the same for the way home
NIGHT = 400                  # what coming home between two and six costs him on top: the night's sleep
EARLY = 5                    # nobody leaves home before this hour if there is another way
NAMES = {'regiojet': 'RegioJet', 'flixbus': 'FlixBus'}
REGIOJET = 'https://brn-ybus-pubapi.sa.cz/restapi'
FLIXBUS = 'https://global.api.flixbus.com/search/service/v4/search'


def ask(url: str, headers: dict[str, str]) -> Any:
    head = {'User-Agent': 'Mozilla/5.0 (compatible; trip planner)', 'Accept': 'application/json', **headers}
    u = urllib.parse.urlsplit(url)
    con = http.client.HTTPSConnection(u.netloc, timeout=TIMEOUT)
    try:
        con.request('GET', f'{u.path}?{u.query}', headers=head)
        r = con.getresponse()
        body = r.read()
    except http.client.HTTPException as e:
        raise OSError(f'{u.netloc}: {e!r}') from e
    finally:
        con.close()
    if r.status != 200:
        raise OSError(f'{u.netloc} answered {r.status}')
    return json.loads(body)


def rows(v: Any) -> list[Obj]:
    return cast(list[Obj], v or [])


def now() -> datetime.datetime:
    return datetime.datetime.now(zoneinfo.ZoneInfo(TIMEZONE)).replace(tzinfo=None)


def today() -> datetime.date:
    return now().date()


def hours_of(first: str, last: str) -> tuple[datetime.datetime, datetime.datetime]:
    """When the first event starts and the last one ends. A day without a known hour is taken from nine to five."""
    def known(iso: str) -> bool:
        return len(iso) >= 16 and iso[11:16] != '00:00'
    start = local(first) if known(first) else local(first[:10] + 'T09:00')
    return start, local(last) + LASTS if known(last) else local(last[:10] + 'T17:00')


def local(iso: str) -> datetime.datetime:
    """The carriers and the events both speak local time; the offset only gets in the way."""
    return datetime.datetime.fromisoformat(iso[:16])


def ride(who: tuple[str, str], times: tuple[str, str], price: float, changes: int, stops: tuple[str, str]) -> Obj:
    """`who`: the carrier and what it rides on. The link is added by the carrier's own function."""
    (carrier, kind), (dep, arr) = who, times
    # the offsets count here: a night bus on the day the clocks change
    minutes = (datetime.datetime.fromisoformat(arr) - datetime.datetime.fromisoformat(dep)).total_seconds() / 60
    return {'carrier': carrier, 'kind': kind, 'dep': dep[:16], 'arr': arr[:16], 'minutes': round(minutes),
            'price': round(price), 'changes': changes, 'from': stops[0], 'to': stops[1]}


def regiojet(a: Obj, b: Obj, day: datetime.date, get: Ask, stops: dict[int, str]) -> list[Obj]:
    towns = {'tariffs': 'REGULAR', 'fromLocationType': 'CITY', 'fromLocationId': a['regiojet'], 'toLocationType': 'CITY',
             'toLocationId': b['regiojet'], 'departureDate': f'{day}'}
    query = urllib.parse.urlencode(towns)
    d: Obj = get(f'{REGIOJET}/routes/search/simple?{query}', {'X-Currency': CURRENCY, 'X-Lang': 'en'})
    out: list[Obj] = []
    for r in rows(d.get('routes')):
        if r.get('bookable') and r.get('freeSeatsCount'):
            kinds = {str(k).lower() for k in cast(list[str], r['vehicleTypes'])}
            kind = 'train' if kinds == {'train'} else 'bus' if kinds == {'bus'} else 'train and bus'
            names = stops.get(r['departureStationId'], ''), stops.get(r['arrivalStationId'], '')
            got = ride(('RegioJet', kind), (r['departureTime'], r['arrivalTime']), r['priceFrom'], r['transfersCount'], names)
            out.append({**got, 'link': f'https://regiojet.cz/?{query}'})
    return out


def flixbus(a: Obj, b: Obj, day: datetime.date, get: Ask) -> list[Obj]:
    d: Obj = get(f'{FLIXBUS}?' + urllib.parse.urlencode({
        'from_city_id': a['flixbus'], 'to_city_id': b['flixbus'], 'departure_date': f'{day:%d.%m.%Y}', 'products': '{"adult":1}',
        'currency': CURRENCY, 'locale': 'en', 'search_by': 'cities', 'include_after_midnight_rides': 1}), {})
    link = 'https://shop.flixbus.cz/search?' + urllib.parse.urlencode(
        {'departureCity': a['flixbus'], 'arrivalCity': b['flixbus'], 'rideDate': f'{day:%d.%m.%Y}', 'adult': 1})
    names = {k: str(s['name']) for k, s in cast(dict[str, Obj], d.get('stations') or {}).items()}
    out: list[Obj] = []
    for trip in rows(d.get('trips')):
        for r in cast(dict[str, Obj], trip['results']).values():
            if r['status'] == 'available':
                a_end, b_end = r['departure'], r['arrival']
                stops = names.get(a_end['station_id'], ''), names.get(b_end['station_id'], '')
                got = ride(('FlixBus', 'bus'), (a_end['date'], b_end['date']), r['price']['total_with_platform_fee'],
                           max(0, len(rows(r.get('legs'))) - 1), stops)
                out.append({**got, 'link': link})
    return out


def three(rides: list[Obj], away: Callable[[Obj], float]) -> Obj | None:
    """The one to take, the cheapest and the quickest. `away`: hours a ride takes out of his day, the waiting included."""
    if not rides:
        return None

    def worth(r: Obj) -> float:
        return r['price'] + HOUR * away(r) + (NIGHT if 2 <= local(r['arr']).hour < 6 else 0)
    return {'best': min(rides, key=worth), 'cheapest': min(rides, key=lambda r: (r['price'], worth(r))),
            'fastest': min(rides, key=lambda r: (r['minutes'], worth(r)))}


def there(rides: list[Obj], start: datetime.datetime) -> Obj | None:
    fit = [r for r in rides if local(r['arr']) + WALK <= start and local(r['dep']).date() == start.date()]
    fit = [r for r in fit if local(r['dep']).hour >= EARLY] or fit
    near = [r for r in fit if start - local(r['arr']) <= WAITS]
    return three(near or fit, lambda r: (start - local(r['dep'])).total_seconds() / 3600)


def back(rides: list[Obj], end: datetime.datetime, eve: datetime.date) -> Obj | None:
    over = datetime.datetime.combine(eve + datetime.timedelta(days=1), datetime.time(2))  # later is the next morning
    fit = [r for r in rides if end + WALK <= local(r['dep']) < over]
    near = [r for r in fit if local(r['dep']) - end <= LINGERS]
    return three(near or fit, lambda r: (local(r['arr']) - end).total_seconds() / 3600)


def timetable(a: str, b: str, when: datetime.datetime, arrive: bool) -> str:
    """Every carrier, also the ones without open prices."""
    query = {'date': f'{when.day}.{when.month}.{when.year}', 'time': f'{when:%H:%M}', 'f': a, 't': b}
    if arrive:
        query['arr'] = 'true'
    return 'https://idos.cz/vlakyautobusymhdvse/spojeni/vysledky/?' + urllib.parse.urlencode(query)


def stays(town: str, first: datetime.date, last: datetime.date) -> Obj:
    """Places seen once with their price then (settings), and today's offer for these nights as links."""
    dates = {'checkin': f'{first}', 'checkout': f'{last}'}

    def booking(what: str, more: Obj) -> str:
        return 'https://www.booking.com/searchresults.html?' + urllib.parse.urlencode(
            {'ss': what, **dates, 'group_adults': 1, 'no_rooms': 1, 'group_children': 0, 'selected_currency': CURRENCY, **more})
    conf = TOWNS[town]
    return {'nights': (last - first).days, 'seen': conf.get('stays_seen'),
            'places': [{**p, 'link': booking(f"{p['name']}, {town}", {})} for p in rows(conf.get('stays'))],
            'booking': booking(town, {'order': 'price', 'nflt': f'review_score={STAYS_AT_LEAST}'}),
            'airbnb': f'https://www.airbnb.cz/s/{urllib.parse.quote(town)}/homes?'
                      + urllib.parse.urlencode({**dates, 'adults': 1})}


class Trips:
    def __init__(self, folder: str, get: Ask = ask) -> None:
        self.path = os.path.join(folder, 'friends.json')
        self.get = get
        self.lock = threading.Lock()
        self.kept: dict[tuple[str, str, str, str], tuple[float, list[Obj]]] = {}
        self.stops: dict[int, str] = {}
        self.asked = ('', 0)

    def towns(self) -> Obj:
        """What the page draws its map from."""
        return {'home': HOME, 'currency': CURRENCY, 'hour_worth': HOUR, 'outline': CONF.get('outline') or [],
                'towns': {k: {'at': t['at'], 'ways': self.served(k)} for k, t in TOWNS.items() if t.get('at')}}

    @staticmethod
    def served(town: str) -> bool:
        a, b = TOWNS.get(HOME) or {}, TOWNS.get(town) or {}
        return town != HOME and any(a.get(c) and b.get(c) for c in ('regiojet', 'flixbus'))

    def count(self) -> None:
        day = f'{today()}'
        with self.lock:
            n = self.asked[1] if self.asked[0] == day else 0
            if n >= DAILY:
                raise OSError(f'{DAILY} questions to the carriers today, no more until tomorrow')
            self.asked = (day, n + 1)

    def names(self) -> dict[int, str]:
        """RegioJet's station names, read once; without them a ride still shows."""
        if not self.stops:
            try:
                self.count()
                got = rows(self.get(f'{REGIOJET}/consts/locations', {'X-Lang': 'cs'}))
                self.stops = {s['id']: f"{t['name']} {s['name']}"
                              for c in got for t in rows(c['cities']) for s in rows(t['stations'])}
            except (OSError, ValueError, KeyError, TypeError) as e:
                log.warning('station names: %s', e)
        return self.stops

    def rides(self, carrier: str, a: str, b: str, day: datetime.date) -> list[Obj] | None:
        """One carrier's rides of one day, None when it did not answer."""
        key = (carrier, a, b, f'{day}')
        with self.lock:
            at, had = self.kept.get(key, (0.0, []))
        if time.time() - at < CACHE:
            return had
        try:
            self.count()
            if carrier == 'regiojet':
                got = regiojet(TOWNS[a], TOWNS[b], day, self.get, self.names())
            else:
                got = flixbus(TOWNS[a], TOWNS[b], day, self.get)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning('%s %s-%s %s: %s', carrier, a, b, day, e)
            return None
        with self.lock:
            self.kept = {k: v for k, v in self.kept.items() if time.time() - v[0] < CACHE}
            self.kept[key] = (time.time(), got)
        return got

    def way(self, town: str, first: str, last: str) -> Obj:
        """There before the first event, back after the last one; with a night between, what going home would cost."""
        if town not in TOWNS or town == HOME or HOME not in TOWNS:
            raise ValueError('this town is not on the map')
        start, end = hours_of(first, last)
        nights = (local(last[:10]).date() - start.date()).days
        if not 0 <= nights <= 7 or start.date() < today():
            raise ValueError('expected two starts, at most a week apart, not in the past')
        first_end, last_start = hours_of(last, first)[1], hours_of(last, first)[0]
        eve = last_start.date()  # the evening he goes home: an event from 22:00 ends on the next day but is still this evening
        tomorrow = eve + datetime.timedelta(days=1)
        legs = {'there': (HOME, town, start.date()), 'back': (town, HOME, eve), 'next': (town, HOME, tomorrow)}
        if nights == 1:
            legs |= {'home': (town, HOME, start.date()), 'again': (HOME, town, eve)}
        carriers = [c for c in NAMES if TOWNS[HOME].get(c) and TOWNS[town].get(c)]
        with ThreadPoolExecutor(8) as pool:  # a town without open prices asks nobody and still gets its links
            jobs = {(leg, c): pool.submit(self.rides, c, *where) for leg, where in legs.items() for c in carriers}
            got = {k: j.result() for k, j in jobs.items()}
        clock = now()

        def leg(*names: str) -> list[Obj]:
            """The rides that have not left yet."""
            return [r for name in names for c in carriers for r in got[name, c] or [] if local(r['dep']) > clock]
        late = back(leg('back', 'next'), end, eve)  # RegioJet lists a ride after midnight under the next day
        # nothing goes home any more that evening, or only past midnight: the morning's ride after a night there
        morning = None
        if not late or (not nights and local(late['best']['arr']).date() > eve):
            morning = back(leg('next'), datetime.datetime.combine(tomorrow, datetime.time(7)), tomorrow)
        out: Obj = {'there': there(leg('there'), start), 'back': late, 'morning': morning, 'over': f'{end:%Y-%m-%dT%H:%M}',
                    'at': self.oldest([(c, *where) for where in legs.values() for c in carriers]),
                    'missing': sorted({NAMES[c] for (_, c), r in got.items() if r is None}),
                    'links': {'there': timetable(HOME, town, start - WALK, True),
                              'back': timetable(town, HOME, end + WALK, False)},
                    'between': None, 'friends': self.friends().get(town, [])}
        if nights == 1:
            home, again = back(leg('home', 'back'), first_end, start.date()), there(leg('again'), last_start)
            if home and again:
                out['between'] = {'price': home['best']['price'] + again['best']['price'],
                                  'minutes': home['best']['minutes'] + again['best']['minutes']}
        sleeps = nights + (bool(morning) and not late) or 1
        out['stay'] = stays(town, start.date(), start.date() + datetime.timedelta(days=sleeps))
        return out

    def oldest(self, asked: list[tuple[str, str, str, datetime.date]]) -> str | None:
        """When the oldest of these prices was read."""
        with self.lock:
            ats = [self.kept[k][0] for c, a, b, day in asked if (k := (c, a, b, f'{day}')) in self.kept]
        return f'{datetime.datetime.fromtimestamp(min(ats), zoneinfo.ZoneInfo(TIMEZONE)):%Y-%m-%dT%H:%M}' if ats else None

    def friends(self) -> dict[str, list[str]]:
        try:
            with open(self.path, encoding='utf-8') as f:
                return {str(k): [str(n) for n in v] for k, v in cast(dict[str, list[str]], json.load(f)).items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError, TypeError) as e:
            log.warning('friends: %s', e)
            return {}

    def friend(self, body: object) -> Obj:
        b = cast(Obj, body) if isinstance(body, dict) else {}
        town, name, on = b.get('town'), b.get('name'), b.get('on')
        if town not in TOWNS or not isinstance(name, str) or not 0 < len(name.strip()) <= 60 or not isinstance(on, bool):
            raise ValueError('expected {"town": one on the map, "name", "on": true or false}')
        with self.lock:
            all_ = self.friends()
            left = [n for n in all_.get(town, []) if n != name.strip()]
            all_[town] = [*left, name.strip()] if on else left
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            whole(self.path, all_)
            return {'friends': all_[town]}

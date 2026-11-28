#!/usr/bin/env python3
# pyright: strict
"""New Steam hits with no Roblox copy yet: the list behind Labs `steam_hits` (task 2071).

Runs on the home server as the steam-hits timer (every 6 hours). Plain rules, no model, about 100-130
light public requests a run.

  1. Steam's top 100 games by players right now (ISteamChartsService/GetGamesByConcurrentPlayers, no key).
  2. Each game's store details (name, release date, genres, co-op), cached in the state file, so a game is
     fetched once a week at most.
  3. Kept: games out at most NEW_DAYS days with at least MIN_CCU playing.
  4. For each kept game, Roblox search for its title (the same omni-search the Roblox home page uses); the
     closest Roblox game is the result that shares the most title words with the Steam name, and its players now.
  5. Open = no closest Roblox game with COPY_CCU or more playing. Only indie games count (Steam genre Indie,
     not Massively Multiplayer): the copies that won were small games, never Football Manager or an MMO.
     A game that turns open for the first time pings him once (telegram-alarm, normal level: Beacon batches
     it into the digest), at most MAX_PING a run.

The top 100 starts at roughly 15-20K playing, so a small hit (a few thousand players) is not seen yet.
Matching is by name only: a copy under a different name ("Sweep The Moon" for Moon Sweepers) is missed.

POSTs {"at", "games", "error"} to /api/steamhits. Steam failing fails the run (the unit's OnFailure alarm);
a Roblox search failing for one game marks only that game as unknown.

  steam_hits.py          check, POST, ping
  steam_hits.py --dry    print what it would post and ping, change nothing
"""
import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse
from collections.abc import Callable, Iterable
from typing import Any, cast

J = dict[str, Any]

HUB = os.environ.get('HUB_URL', 'http://beacon')
STATE = os.environ.get('STEAM_HITS_STATE', '/var/lib/steam-hits/state.json')
TOP = 'https://api.steampowered.com/ISteamChartsService/GetGamesByConcurrentPlayers/v1/'
DETAILS = 'https://store.steampowered.com/api/appdetails?appids={}&cc=us&l=english'
ROBLOX = 'https://apis.roblox.com/search-api/omni-search?searchQuery={}&sessionId=steam-hits&pageType=all'
NEW_DAYS = 60            # "new": out at most this long
MIN_CCU = 3000           # "hit": at least this many playing now
COPY_CCU = 1000          # a Roblox game this big already serves it
DETAILS_TTL = 7 * 86400  # store details are refetched this often
MAX_PING = 3             # pings per run, at most
UA = 'beacon-steam-hits/1'
STOP = frozenset({'the', 'a', 'an', 'of', 'and', 'or', 'to', 'in', 'on', 'for', 'at', 'by', 'with', 'game',
                  'simulator', 'sim', 'online', 'edition', 'demo', 'vr'})
COOP = frozenset({'Online Co-op', 'Co-op', 'LAN Co-op', 'Shared/Split Screen Co-op'})


# ---------------------------------------------------------------- I/O

def obj(x: Any) -> J:
    """A JSON object from an answer, or {} when the field is missing or not an object."""
    return cast(J, x) if isinstance(x, dict) else {}


def objs(x: Any) -> list[J]:
    """The objects in a JSON list from an answer ([] when missing)."""
    return [obj(i) for i in cast(list[Any], x)] if isinstance(x, list) else []


def fetch(url: str, body: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    """JSON from one of the fixed Steam, Roblox or hub addresses above (GET, or POST with a body)."""
    u = urllib.parse.urlsplit(url)
    cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    conn = cls(u.hostname or '', u.port, timeout=timeout)
    path = u.path + ('?' + u.query if u.query else '')
    try:
        conn.request('POST' if body is not None else 'GET', path, body=body,
                     headers={'User-Agent': UA, 'Accept': 'application/json', **(headers or {})})
        res = conn.getresponse()
        data = res.read()
        if res.status != 200:
            raise http.client.HTTPException(f'{u.hostname} answered {res.status}')
        return json.loads(data)
    finally:
        conn.close()


def secret(name: str) -> str:
    v = os.environ.get(name)
    if v:
        return v
    return subprocess.run(['secrets', 'get', name], capture_output=True, text=True, check=True).stdout.strip()


def post(path: str, body: J, token: str) -> Any:
    return fetch(HUB + path, json.dumps(body).encode(),
                 {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token}, timeout=30)


def load_state() -> J:
    try:
        with open(STATE, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {'details': {}, 'pinged': []}


def save_state(state: J) -> None:
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


# ---------------------------------------------------------------- rules

def words(name: str | None) -> set[str]:
    s = unicodedata.normalize('NFKD', str(name or '').lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    out: set[str] = set()
    for w in re.findall(r'[a-z0-9]+', s):
        if w in STOP or len(w) < 2:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith('s') else w)
    return out


def released(text: str) -> datetime.date | None:
    """Steam's release date text ('Oct 28, 2026', '28 Oct, 2026', ...) as a date, or None."""
    for fmt in ('%b %d, %Y', '%d %b, %Y', '%B %d, %Y', '%d %B, %Y', '%b %Y', '%B %Y'):
        try:
            return datetime.datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    return None


def details(raw: J | None) -> J | None:
    """The few store fields kept from an appdetails answer, or None when it is not a released game."""
    if not raw or not raw.get('success'):
        return None
    d = obj(raw.get('data'))
    rd = obj(d.get('release_date'))
    if d.get('type') != 'game' or rd.get('coming_soon'):
        return None
    day = released(str(rd.get('date') or ''))
    cats = {str(c.get('description', '')) for c in objs(d.get('categories'))}
    price = obj(d.get('price_overview'))
    return {'name': d.get('name') or '', 'released': day.isoformat() if day else None,
            'genres': [str(g.get('description', '')) for g in objs(d.get('genres'))][:4],
            'coop': bool(cats & COOP),
            'price': price.get('final_formatted') or ('Free' if d.get('is_free') else None)}


def title(name: str) -> str:
    """The name without its subtitle: 'Probably Stolen - Cyberpunk Shopkeeper Sim' -> 'Probably Stolen'."""
    return re.split('\\s+[-\N{EN DASH}\N{EM DASH}|]\\s+|:\\s+', name, maxsplit=1)[0].strip() or name


def indie(d: J) -> bool:
    genres: list[str] = d.get('genres') or []
    return 'Indie' in genres and 'Massively Multiplayer' not in genres


def closest(name: str, results: Iterable[J]) -> J | None:
    """The biggest Roblox result that shares the Steam title's words (all of a 1-2 word title, else half), or None.

    Not just one: "Melvor Idle 2" is not served by "Idle Mafia Game". The price: a copy under a reworded name
    ("Sweep The Moon" for Moon Sweepers) counts as no copy, so at worst a ping he can check. A title with no usable words
    (R.E.P.O., a title only in Chinese) has nothing to match on: build() calls that unknown, not open.
    """
    want = words(title(name))
    need = len(want) if len(want) <= 2 else -(-len(want) // 2)
    best: J | None = None
    for r in results:
        if len(want & words(r.get('name'))) >= need and (best is None or r.get('playing', 0) > best.get('playing', 0)):
            best = r
    return best


def roblox_results(answer: J | None) -> list[J]:
    out: list[J] = []
    for group in objs(obj(answer).get('searchResults')):
        for c in objs(group.get('contents')):
            if c.get('contentType', 'Game') == 'Game' and c.get('name'):
                out.append({'name': c['name'], 'playing': int(c.get('playerCount') or 0),
                            'place': c.get('rootPlaceId')})
    return out


def build(ranks: list[J], info: dict[str, J], search: Callable[[str], list[J] | None], today: datetime.date) -> list[J]:
    """The games list: ranks from Steam, info = appid -> details(), search = title -> Roblox results or None."""
    games: list[J] = []
    for r in ranks:
        d = info.get(str(r['appid']))
        if not d or not d.get('released'):
            continue
        age = (today - datetime.date.fromisoformat(d['released'])).days
        if age < 0 or age > NEW_DAYS or r.get('concurrent_in_game', 0) < MIN_CCU:
            continue
        # A title with no usable words can't be matched: unknown, like a failed search.
        results = search(title(d['name'])) if words(title(d['name'])) else None
        rb = closest(d['name'], results) if results is not None else None
        games.append({'appid': r['appid'], 'name': d['name'], 'ccu': r['concurrent_in_game'],
                      'peak_today': r.get('peak_in_game'), 'age_days': age, 'released': d['released'],
                      'genres': d['genres'], 'coop': d['coop'], 'price': d['price'], 'indie': indie(d),
                      'url': f"https://store.steampowered.com/app/{r['appid']}/",
                      'roblox': ({'name': rb['name'], 'playing': rb['playing'],
                                  'url': f"https://www.roblox.com/games/{rb.get('place')}"} if rb else None),
                      'roblox_checked': results is not None,
                      'open': indie(d) and results is not None and (rb is None or rb['playing'] < COPY_CCU)})
    return games


def ping_text(g: J) -> str:
    rb: J | None = g['roblox']
    near = (f"closest Roblox game by name: {rb['name']}, {rb['playing']:,} playing" if rb
            else 'none by that name; a copy under another name is not seen')
    # The name leads, with no emoji before it: Beacon folds notices whose first five words match into one
    # (hub/notify.py topic()), so only two games sharing their first five words would fold (--from carries the 🎮).
    return (f"{g['name']}: new Steam hit, no big Roblox game by this name yet. {g['ccu']:,} playing, out {g['age_days']} days; "
            f"{near}. {g['url']}")


def to_ping(games: list[J], pinged: Iterable[int]) -> list[J]:
    """Open games not pinged before, biggest first, at most MAX_PING."""
    seen = set(pinged)
    fresh = [g for g in games if g['open'] and g['appid'] not in seen]
    return sorted(fresh, key=lambda g: -g['ccu'])[:MAX_PING]


# ---------------------------------------------------------------- run

def main(dry: bool = False) -> None:
    state = load_state()
    now = time.time()
    ranks: list[J] = fetch(TOP)['response']['ranks']
    info: dict[str, J] = state.setdefault('details', {})
    for r in ranks:
        key = str(r['appid'])
        if key in info and now - info[key].get('fetched', 0) < DETAILS_TTL:
            continue
        try:
            raw = obj(obj(fetch(DETAILS.format(r['appid']))).get(key))
        except (OSError, ValueError, http.client.HTTPException) as e:  # one store page failing keeps its old copy
            print(f'details {key}: {e}', file=sys.stderr)
            continue
        if not isinstance(raw.get('success'), bool):  # an empty or throttled answer: try again next run
            print(f'details {key}: no answer', file=sys.stderr)
            continue
        info[key] = {**(details(raw) or {}), 'fetched': now}
        time.sleep(1.2)  # the store allows ~200 a 5 minutes

    def search(name: str) -> list[J] | None:
        try:
            return roblox_results(fetch(ROBLOX.format(urllib.parse.quote(name))))
        except (OSError, ValueError, http.client.HTTPException) as e:
            print(f'roblox {name}: {e}', file=sys.stderr)
            return None

    games = build(ranks, info, search, datetime.date.today())
    unknown = sum(not g['roblox_checked'] for g in games)
    body: J = {'at': now, 'games': games,
               'error': f'Roblox not checked for {unknown} game(s)' if unknown else None}
    pings = to_ping(games, state.get('pinged', []))
    if dry:
        print(json.dumps(body, indent=1))
        for g in pings:
            print('PING', ping_text(g))
        return
    post('/api/steamhits', body, secret('TASKS_TOKEN'))
    save_state(state)
    for g in pings:
        sent = subprocess.run(['telegram-alarm', '--from', '🎮 Roblox', ping_text(g)], check=False).returncode == 0
        if sent:  # a failed send is tried again next run
            state.setdefault('pinged', []).append(g['appid'])
            save_state(state)
        else:
            print(f"ping {g['name']}: telegram-alarm failed", file=sys.stderr)
    print(f"{len(games)} new hits, {sum(g['open'] for g in games)} open, {len(pings)} pinged")


if __name__ == '__main__':
    main(dry='--dry' in sys.argv)

#!/usr/bin/env python3
# pyright: strict
"""New Steam hits with no Roblox copy yet: the list behind Labs `steam_hits` (task 2071).

Runs on the home server as the steam-hits timer (every 6 hours).

  1. Candidates: Steam's top 100 by players now (ISteamChartsService, no key) plus the store's "popular new
     releases" (store.steampowered.com/explore/new/), whose players come from GetNumberOfCurrentPlayers. The
     second list is what finds small hits (Playrooms peaked at 3.6K on Steam; its Roblox copy reached 26.8K).
  2. Store details and tags for each, cached a week. Kept: games out at most NEW_DAYS days, MIN_CCU+ playing.
  3. Not new: an early-access game reaching 1.0 reads as days old (Enshrouded, "44 days", 106K reviews). Its store
     page still shows "Early Access Release" (a long-wishlisted new game's doesn't): marked `relaunch`, never open.
  4. Blocked: Roblox bans simulated gambling, drugs and sexual content (Rules of Conduct): those tags, or Steam's
     sexual-content descriptors, are `blocked`.
  5. Roblox search: the title, plus up to four phrases a Roblox copy would be called, written once per game by
     Haiku (`claude -p`, at most MAX_PHRASES_RUN new games a run, cached for good): copies are usually renamed
     ("Sweep The Moon" for Moon Sweepers, "Own a Pawn Shop" for Probably Stolen).
     A result is a copy by name when it has every distinctive word of a 1-2 word title, else half (not GENERIC
     ones like idle or heroes: 'Blue Lock' is no copy of Blue Prince); a similar game when it shares two
     distinctive words of a phrase. Visits (games.roblox.com) count
     as well as players now: a copy that peaked and faded still served the wave (CLIMB: 11.8K peak, 30 live).
  6. Open = indie, not blocked, not a relaunch, fully searched (title, phrases, visits: any part failing makes
     it unknown, retried next run), and no copy or similar game with COPY_CCU+ playing or COPY_VISITS+ visits.
     A game that turns open pings him once (telegram-alarm), at most MAX_PING a run.

POSTs {"at", "games", "error"} to /api/steamhits. Steam's chart failing fails the run (the unit's OnFailure
alarm); one store page or Roblox search failing marks only that game as unknown.

  steam_hits.py                 check, POST, ping
  steam_hits.py --dry           print what it would post and ping, change nothing
  steam_hits.py --backtest      score the Roblox step on Steam hits with known Roblox copies (steam_hits_cases.json)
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
CLAUDE = os.environ.get('STEAM_HITS_CLAUDE') or os.path.expanduser('~/.local/bin/claude')
CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'steam_hits_cases.json')
TOP = 'https://api.steampowered.com/ISteamChartsService/GetGamesByConcurrentPlayers/v1/'
PLAYERS = 'https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={}'
NEW_PAGE = 'https://store.steampowered.com/explore/new/?cc=us&l=english'
DETAILS = 'https://store.steampowered.com/api/appdetails?appids={}&cc=us&l=english'
STORE_PAGE = 'https://store.steampowered.com/app/{}/?cc=us&l=english'
ROBLOX = 'https://apis.roblox.com/search-api/omni-search?searchQuery={}&sessionId=steam-hits&pageType=all'
VISITS = 'https://games.roblox.com/v1/games?universeIds={}'
NEW_DAYS = 60            # "new": out at most this long
MIN_CCU = 2000           # "hit": at least this many playing now
COPY_CCU = 1000          # a Roblox game this big now already serves it
COPY_VISITS = 1_000_000  # ... or one that got this many visits, even if it faded
DETAILS_TTL = 7 * 86400  # store details are refetched this often
MAX_PING = 3             # pings per run, at most
MAX_PHRASES_RUN = 10     # new Haiku calls per run, at most
UA = 'beacon-steam-hits/2'
STOP = frozenset({'the', 'a', 'an', 'of', 'and', 'or', 'to', 'in', 'on', 'for', 'at', 'by', 'with', 'my', 'your',
                  'is', 'it', 'be', 'up', 'vr', 'demo', 'edition', 'online', 'them', 'all', 'you', 'we', 'me', 'out',
                  'down', 'away', 'off', 'into', 'from', 'this', 'that', 'not', 'no', 'get', 'go', 'make', 'vs', 'as',
                  'am', 'are', 'who', 'what', 'how', 'they', 'our'})
# Words that say what kind of game it is, not which one: sharing only these is not a copy.
GENERIC = frozenset({'game', 'simulator', 'sim', 'idle', 'hero', 'heroes', 'tycoon', 'shop', 'store', 'obby',
                     'clicker', 'survival', 'survive', 'adventure', 'battle', 'world', 'legend', 'quest', 'tower',
                     'defense', 'escape', 'run', 'rpg', 'story', 'life', 'new', 'super', 'mega', 'ultimate', 'pro',
                     'party', 'together', 'friend', 'friends', 'online', 'multiplayer', 'co', 'op', 'coop', 'upd',
                     'update', 'beta', 'alpha', 'release', 'event', 'free', 'player', 'players', 'mode', '2x', '3x'})
BLOCKED_TAGS = frozenset({'Gambling', 'Casino', 'Pachinko', 'Drugs', 'Sexual Content', 'Nudity', 'NSFW', 'Hentai',
                          'Mature'})
SEXUAL_DESCRIPTORS = frozenset({3, 4})  # Steam: adult-only sexual content, frequent nudity or sexual content
COOP = frozenset({'Online Co-op', 'Co-op', 'LAN Co-op', 'Shared/Split Screen Co-op'})
PHRASES_PROMPT = '''A Roblox developer is making a Roblox version of this new Steam game. Roblox copies are
usually renamed after what you do in them ("Sweep The Moon" for Moon Sweepers, "Own a Pawn Shop" for a
shopkeeper sim, "Paint Or Seek" for a paint-to-hide game). Give 4 short Roblox game titles (2-4 words, English)
that such a copy would likely use, as JSON: {{"phrases": ["...", "...", "...", "..."]}}. Nothing else.

Steam game: {name}
Tags: {tags}
About: {about}'''


# ---------------------------------------------------------------- I/O

def obj(x: Any) -> J:
    """A JSON object from an answer, or {} when the field is missing or not an object."""
    return cast(J, x) if isinstance(x, dict) else {}


def objs(x: Any) -> list[J]:
    """The objects in a JSON list from an answer ([] when missing)."""
    return [obj(i) for i in cast(list[Any], x)] if isinstance(x, list) else []


def request(url: str, body: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 20) -> bytes:
    """One GET (or POST with a body) to one of the fixed addresses above."""
    u = urllib.parse.urlsplit(url)
    cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    conn = cls(u.hostname or '', u.port, timeout=timeout)
    path = u.path + ('?' + u.query if u.query else '')
    try:
        conn.request('POST' if body is not None else 'GET', path, body=body,
                     headers={'User-Agent': UA, 'Accept': 'application/json, text/html', **(headers or {})})
        res = conn.getresponse()
        data = res.read()
        if res.status != 200:
            raise http.client.HTTPException(f'{u.hostname} answered {res.status}')
        return data
    finally:
        conn.close()


def fetch(url: str, body: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    return json.loads(request(url, body, headers, timeout))


def page(url: str) -> str:
    # The age gate cookie: a mature game's page shows its tags instead of the gate.
    return request(url, headers={'Cookie': 'birthtime=0; mature_content=1; wants_mature_content=1'}).decode('utf-8', 'replace')


def secret(name: str) -> str:
    v = os.environ.get(name)
    if v:
        return v
    return subprocess.run(['secrets', 'get', name], capture_output=True, text=True, check=True).stdout.strip()


def post(path: str, body: J, token: str) -> Any:
    return fetch(HUB + path, json.dumps(body).encode(),
                 {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token}, timeout=30)


def ask_haiku(prompt: str) -> J | None:
    """One Haiku answer as a JSON object, or None. Runs on his subscription like the hub's titles."""
    try:
        r = subprocess.run([CLAUDE, '-p', prompt, '--model', 'haiku', '--setting-sources', '', '--tools', '',
                            '--strict-mcp-config', '--no-chrome', '--output-format', 'json'],
                           capture_output=True, text=True, timeout=120, cwd=os.path.expanduser('~'), stdin=subprocess.DEVNULL,
                           env={**os.environ, 'HOME': os.path.expanduser('~'), 'TASKS_HOOKS': '0'}, check=False)
        out = str(obj(json.loads(r.stdout)).get('result') or '')
        m = re.search(r'\{.*\}', out, re.S)
        return obj(json.loads(m.group(0))) if m else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def load_state() -> J:
    try:
        with open(STATE, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {'details': {}, 'pinged': [], 'phrases': {}}


def save_state(state: J) -> None:
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


# ---------------------------------------------------------------- rules

def word_list(name: str | None) -> list[str]:
    """The words in order, lower case, accents and plural s dropped."""
    s = unicodedata.normalize('NFKD', str(name or '').lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return [w[:-1] if len(w) > 3 and w.endswith('s') and not w.endswith('ss') else w
            for w in re.findall(r'[a-z0-9]+', s.replace('.', ''))  # R.E.P.O. -> repo
            if w not in STOP and len(w) >= 2]


def words(name: str | None) -> set[str]:
    return set(word_list(name))


def distinct(name: str | None) -> set[str]:
    """The words that say which game it is: not generic (compared after the same plural cut), not a bare number."""
    return {w for w in words(name) if w not in GENERIC_WORDS and not w.isdigit()}


GENERIC_WORDS = frozenset(w for g in GENERIC for w in words(g)) | GENERIC  # 'heroes' is cut to 'heroe'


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
            'coop': bool(cats & COOP), 'reviews': int(obj(d.get('recommendations')).get('total') or 0),
            'about': str(d.get('short_description') or '')[:400], 'sexual': sexual(d),
            'price': price.get('final_formatted') or ('Free' if d.get('is_free') else None)}


def sexual(d: J) -> bool:
    ids = cast(list[Any], obj(d.get('content_descriptors')).get('ids') or [])
    return bool(SEXUAL_DESCRIPTORS & {int(i) for i in ids if str(i).isdigit()})


def store_tags(html: str) -> list[str]:
    """The store page's player tags, most used first."""
    return [re.sub(r'\s+', ' ', t).strip() for t in re.findall(r'class="app_tag"[^>]*>\s*([^<]+?)\s*<', html)][:15]


def new_release_ids(html: str) -> list[int]:
    """App ids on the store's popular new releases page, in its order."""
    seen: list[int] = []
    for a in re.findall(r'store\.steampowered\.com/app/(\d+)/', html):
        if int(a) not in seen:
            seen.append(int(a))
    return seen


def title(name: str) -> str:
    """The name without its subtitle: 'Probably Stolen - Cyberpunk Shopkeeper Sim' -> 'Probably Stolen'."""
    return re.split('\\s+[-\N{EN DASH}\N{EM DASH}|]\\s+|:\\s+', name, maxsplit=1)[0].strip() or name


def indie(d: J) -> bool:
    genres: list[str] = d.get('genres') or []
    return 'Indie' in genres and 'Massively Multiplayer' not in genres


def blocked(d: J) -> list[str]:
    return sorted((set(d.get('tags') or []) & BLOCKED_TAGS) | ({'Sexual Content'} if d.get('sexual') else set()))


def early_access_before(html: str) -> bool:
    """The store page of a game that left early access still names its "Early Access Release" date."""
    return 'Early Access Release' in html


def shares(want: set[str], name: str | None) -> bool:
    """At least two of a phrase's distinctive words appear in the name (all of them for a 2-word phrase).
    One shared word is too little: 'Station Shop Tycoon' is not served by 'Gas Station Simulator'."""
    return len(want) >= 2 and len(want & distinct(name)) >= 2


def copies(name: str, phrases: list[str], results: dict[str, list[J]]) -> list[J]:
    """The Roblox games that look like this Steam game: by its title (every distinctive word of a 1-2 word
    title, else half), or by one of the phrases (two of its distinctive words); a game sharing only the 6+ letter
    last word of a two-word title is kept as 'word', shown but not counted. results: query -> search results."""
    want = distinct(title(name))
    need = len(want) if len(want) <= 2 else -(-len(want) // 2)  # 'Blue Lock' is no copy of Blue Prince
    head = [w for w in word_list(title(name)) if w in want][-1:] if len(want) == 2 else []
    head = [w for w in head if len(w) >= 6]  # 'Might Be Stolen' copies Probably Stolen
    found: dict[Any, J] = {}
    for query, rs in results.items():
        for r in rs:
            got = distinct(r.get('name'))
            by_name = bool(want) and len(want & got) >= need
            by_word = not by_name and bool(head and head[0] in got)
            by_phrase = query != title(name) and shares(distinct(query), r.get('name'))
            how = 'name' if by_name else 'similar' if by_phrase else 'word' if by_word else ''
            if how:
                key = r.get('universe') or r.get('name')
                prev = found.get(key)
                if not prev or RANK[how] < RANK[prev['how']]:
                    found[key] = {**r, 'how': how}
    return sorted(found.values(),
                  key=lambda r: (r['how'] == 'word', -int(r.get('playing') or 0), -int(r.get('visits') or 0)))


RANK = {'name': 0, 'similar': 1, 'word': 2}


def served(found: Iterable[J]) -> bool:
    """A copy or similar game big enough to have taken the wave. A game sharing only the last word of a
    two-word title ('Stolen Car Tycoon' for Probably Stolen) is shown but never counts."""
    return any(r.get('how') != 'word' and (int(r.get('playing') or 0) >= COPY_CCU
                                           or int(r.get('visits') or 0) >= COPY_VISITS) for r in found)


def biggest(found: list[J]) -> J | None:
    """The one to show: the most played now, unless a faded one has far more visits."""
    if not found:
        return None
    by_visits = max(found, key=lambda r: int(r.get('visits') or 0))
    return by_visits if int(by_visits.get('visits') or 0) >= COPY_VISITS and not served([found[0]]) else found[0]


def roblox_results(answer: J | None) -> list[J]:
    out: list[J] = []
    for group in objs(obj(answer).get('searchResults')):
        for c in objs(group.get('contents')):
            if c.get('contentType', 'Game') == 'Game' and c.get('name'):
                out.append({'name': c['name'], 'playing': int(c.get('playerCount') or 0),
                            'place': c.get('rootPlaceId'), 'universe': c.get('universeId')})
    return out


def game(r: J, d: J, today: datetime.date, look: Callable[[str, list[str]], list[J] | None],
         phrases: list[str]) -> J | None:
    """One kept game with its Roblox look, or None when it is not new or not a hit."""
    if not d.get('released'):
        return None
    age = (today - datetime.date.fromisoformat(d['released'])).days
    if age < 0 or age > NEW_DAYS or r.get('ccu', 0) < MIN_CCU:
        return None
    again = bool(d.get('early_access'))
    bad = blocked(d)
    # A partial look (no phrases yet, a search or the visits call failed) is unknown, not open: tried again next run.
    found = look(d['name'], phrases) if phrases else None
    rb = biggest(found or [])
    checked = found is not None
    return {'appid': r['appid'], 'name': d['name'], 'ccu': r['ccu'], 'peak_today': r.get('peak'), 'age_days': age,
            'released': d['released'], 'genres': d['genres'], 'tags': (d.get('tags') or [])[:6], 'coop': d['coop'],
            'price': d['price'], 'indie': indie(d), 'relaunch': again, 'blocked': bad, 'phrases': phrases,
            'url': f"https://store.steampowered.com/app/{r['appid']}/",
            'roblox': ({'name': rb['name'], 'playing': rb['playing'], 'visits': rb.get('visits'), 'how': rb.get('how'),
                        'url': f"https://www.roblox.com/games/{rb.get('place')}"} if rb else None),
            'roblox_found': len(found or []), 'roblox_checked': checked,
            'open': indie(d) and not again and not bad and checked and not served(found or [])}


TITLE_CHARS = 70  # line 1 is the notice's headline: what a lock screen shows


def ping_text(g: J) -> str:
    """Line 1, the headline: 🎮, the game, "new Steam hit" in at most TITLE_CHARS; line 2 the numbers and the link."""
    rb: J | None = g['roblox']
    if rb:
        visits = f", {int(rb['visits']):,} visits" if rb.get('visits') else ''
        near = f"no big Roblox copy; the biggest similar Roblox game: {rb['name']} ({rb['playing']:,} playing{visits})"
    else:
        near = 'no similar Roblox game found'
    # The name comes right after the emoji: Beacon folds notices whose first five words (the emoji not counted)
    # match into one (hub/notify.py topic()), so only two games sharing their first five words would fold.
    tail = ': new Steam hit'
    name = ' '.join(str(g['name']).split())
    room = TITLE_CHARS - len('🎮 ') - len(tail)
    if len(name) > room:
        name = (name[:room - 1].rsplit(' ', 1)[0] if ' ' in name[:room - 1] else name[:room - 1]).rstrip(' -:,;') + '…'
    return (f"🎮 {name}{tail}\n{g['ccu']:,} playing, out {g['age_days']} days; "
            f"{near}. Check before building. {g['url']}")


def to_ping(games: list[J], pinged: Iterable[int]) -> list[J]:
    """Open games not pinged before, biggest first, at most MAX_PING."""
    seen = set(pinged)
    fresh = [g for g in games if g['open'] and g['appid'] not in seen]
    return sorted(fresh, key=lambda g: -g['ccu'])[:MAX_PING]


# ---------------------------------------------------------------- live steps

def roblox_look(name: str, phrases: list[str]) -> list[J] | None:
    """Search Roblox for the title and each phrase; the copies with their visits. None when any part failed."""
    if not words(title(name)):  # a title in another script can't be searched by name: unknown, never open
        return None
    results: dict[str, list[J]] = {}
    for q in [title(name), *phrases[:4]]:
        if not words(q) or q in results:
            continue
        try:
            results[q] = roblox_results(fetch(ROBLOX.format(urllib.parse.quote(q))))
        except (OSError, ValueError, http.client.HTTPException) as e:
            print(f'roblox {q}: {e}', file=sys.stderr)
            return None
        time.sleep(0.5)
    found = copies(name, phrases, results)
    ids = [str(r['universe']) for r in found if r.get('universe')][:50]
    if ids:
        try:
            visits = {g.get('id'): int(g.get('visits') or 0) for g in objs(obj(fetch(VISITS.format(','.join(ids)))).get('data'))}
            found = [{**r, 'visits': visits.get(r.get('universe'))} for r in found]
        except (OSError, ValueError, http.client.HTTPException) as e:
            print(f'roblox visits {name}: {e}', file=sys.stderr)
            return None
    return found


def phrases_for(appid: int, d: J, cache: dict[str, list[str]], budget: list[int]) -> list[str]:
    key = str(appid)
    if key in cache:
        return cache[key]
    if budget[0] <= 0:
        return []
    budget[0] -= 1
    answer = ask_haiku(PHRASES_PROMPT.format(name=d['name'], tags=', '.join(d.get('tags') or []), about=d.get('about', '')))
    raw = (answer or {}).get('phrases')
    got = [str(p).strip() for p in cast(list[Any], raw) if str(p).strip()][:4] if isinstance(raw, list) else []
    if got:
        cache[key] = got
    return got


def store_info(appid: int, info: dict[str, J], now: float) -> J | None:
    """Store details plus tags, from the cache while fresh. None while it can't be read."""
    key = str(appid)
    fresh = key in info and 'early_access' in info[key]  # entries cached before the page fields count as stale
    if fresh and now - info[key].get('fetched', 0) < DETAILS_TTL:
        return info[key]
    try:
        raw = obj(obj(fetch(DETAILS.format(appid))).get(key))
        if not isinstance(raw.get('success'), bool):  # an empty or throttled answer: try again next run
            return info.get(key)
        d = details(raw) or {}
        if d:  # the page's tags and early-access mark: without them the game can't be judged, so nothing is cached
            html = page(STORE_PAGE.format(appid))
            d['tags'], d['early_access'] = store_tags(html), early_access_before(html)
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f'details {key}: {e}', file=sys.stderr)
        return info.get(key)
    finally:
        time.sleep(1.2)  # the store allows ~200 a 5 minutes, failures included
    info[key] = {**d, 'fetched': now}
    return info[key]


def candidates() -> list[J]:
    """Top 100 by players, then the popular new releases not in it (their players asked one by one)."""
    ranks = [{'appid': int(r['appid']), 'ccu': int(r.get('concurrent_in_game') or 0), 'peak': r.get('peak_in_game')}
             for r in objs(obj(obj(fetch(TOP)).get('response')).get('ranks'))]
    if not ranks:
        raise ValueError("Steam's chart came back empty")
    have = {r['appid'] for r in ranks}
    try:
        extra = [a for a in new_release_ids(page(NEW_PAGE)) if a not in have][:100]
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f'new releases: {e}', file=sys.stderr)
        extra = []
    for a in extra:
        try:
            n = int(obj(obj(fetch(PLAYERS.format(a))).get('response')).get('player_count') or 0)
        except (OSError, ValueError, http.client.HTTPException):
            continue
        ranks.append({'appid': a, 'ccu': n, 'peak': None})
        time.sleep(0.3)
    return ranks


def backtest() -> None:
    """How many Steam hits with a known Roblox copy the Roblox step calls served (the copy found, or another)."""
    with open(CASES, encoding='utf-8') as f:
        cases = cast(list[J], json.load(f))
    state = load_state()
    budget = [len(cases)]
    hit = named = 0
    for c in cases:
        d = store_info(int(c['appid']), state.setdefault('details', {}), time.time()) or {}
        ph = phrases_for(int(c['appid']), d, state.setdefault('phrases', {}), budget) if d else []
        looked = roblox_look(d.get('name') or c['name'], ph)
        if looked is None:
            print(f"FAILED            {c['name']}: a Roblox search failed")
        found = looked or []
        known = [r for r in found if any(k.lower() in r['name'].lower() for k in c['copies'])]
        hit += served(found)
        named += bool(known)
        top = biggest(found)
        print(f"{'served' if served(found) else 'OPEN  '} {'copy found' if known else '          '} {c['name']}: "
              f"{top and (top['name'], top['playing'], top.get('visits'))} | phrases {ph}")
    save_state(state)
    print(f'served {hit} of {len(cases)}; the known copy itself found for {named} of {len(cases)}')


# ---------------------------------------------------------------- run

def main(dry: bool = False) -> None:
    state = load_state()
    now = time.time()
    ranks = candidates()
    info: dict[str, J] = state.setdefault('details', {})
    cache: dict[str, list[str]] = state.setdefault('phrases', {})
    budget = [MAX_PHRASES_RUN]
    today = datetime.date.today()
    games: list[J] = []
    for r in ranks:
        if r['ccu'] < MIN_CCU:
            continue
        d = store_info(r['appid'], info, now)
        if not d or not d.get('name'):
            continue
        age_ok = d.get('released') and 0 <= (today - datetime.date.fromisoformat(d['released'])).days <= NEW_DAYS
        worth = age_ok and indie(d) and not blocked(d) and not d.get('early_access')
        ph = phrases_for(r['appid'], d, cache, budget) if worth else []
        g = game(r, d, today, roblox_look, ph)
        if g:
            games.append(g)
    unknown = sum(not g['roblox_checked'] for g in games if g['indie'] and not g['relaunch'] and not g['blocked'])
    body: J = {'at': now, 'games': games,
               'error': f'Roblox not checked for {unknown} game(s)' if unknown else None}
    pings = to_ping(games, state.get('pinged', []))
    if dry:
        print(json.dumps(body, indent=1))
        for g in pings:
            print('PING', ping_text(g))
        save_state(state)  # the cache only: nothing is posted or pinged
        return
    save_state(state)  # the store and phrase caches survive a failed POST
    post('/api/steamhits', body, secret('TASKS_TOKEN'))
    for g in pings:
        sent = subprocess.run(['telegram-alarm', '--from', '🎮 Roblox', ping_text(g)], check=False).returncode == 0
        if sent:  # a failed send is tried again next run
            state.setdefault('pinged', []).append(g['appid'])
            save_state(state)
        else:
            print(f"ping {g['name']}: telegram-alarm failed", file=sys.stderr)
    print(f"{len(games)} new hits, {sum(g['open'] for g in games)} open, {len(pings)} pinged")


if __name__ == '__main__':
    if '--backtest' in sys.argv:
        backtest()
    else:
        main(dry='--dry' in sys.argv)

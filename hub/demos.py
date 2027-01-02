# pyright: strict
"""Demos at http://beacon/demos: every website demo in one place, to pull up on a phone when he walks into a firm.

A demo's site stays in its own repo. That repo says what it holds in one file on its default branch, `demos.json`:

  {"demos": [{
    "id": "shop",                     required, unique in the repo
    "name": "Example Shop",           required: the firm, or the made-up firm of a sample
    "trade": "barber", "town": "Brno",
    "url": "https://…",               the public link; left out = the page says there is none yet
    "preview": "http://…",            where it opens on his own network only
    "offer": "https://…",             the page with the offer for the owner
    "shot": "demos/shop.webp",        a phone screenshot in the repo
    "sample": true,                   a sample for a trade, made for no firm: nobody to show it to
    "shown": "2026-12-16",            the day the owner saw it
    "lead": "Example Shop s.r.o."     the firm's name on Outreach, when it is not `name`
  }]}

The hub asks GitHub for that file in every repo of the owner (settings `owner.github`) with the box's own `gh` login, so
a new demo, or a new repo with one, appears by itself. Nothing is copied here and no list is kept.

Shown to the owner or not: the file's `shown`, else the firm's status on Outreach (a firm he met, or that answered, has seen
it). The page only reads both, so neither has a second copy here.

GET  /api/demos                    the list (his login or the token: it names whom he is about to approach)
GET  /api/demos/shot?id=           one screenshot
"""
import json
import logging
import re
import subprocess
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast
from urllib.parse import quote

import pictures
from apps import NET_ERRORS
from settings import CONFIG
from swr import SWR

log = logging.getLogger('beacon.demos')

Obj = dict[str, Any]
FILE = 'demos.json'
QUERY = """query($owner: String!, $after: String) {
  repositoryOwner(login: $owner) {
    repositories(first: 100, after: $after, isArchived: false, isFork: false, ownerAffiliations: OWNER) {
      pageInfo { hasNextPage endCursor }
      nodes { nameWithOwner
        defaultBranchRef { target { oid } }
        file: object(expression: "HEAD:demos.json") { ... on Blob { text } } } } } }"""
PAGES = 10
SHOTS_KEPT = 200
TEXTS = ('name', 'trade', 'town', 'lead')
LINKS = ('url', 'preview', 'offer')
SENT = ('id', 'repo', 'name', 'trade', 'town', 'sample', 'opens', 'shown_on', *LINKS)  # what the page gets as it is
SEEN_BY_OWNER = ('replied', 'meeting', 'client', 'rejected')  # Outreach statuses of a firm he met or that answered
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
SHOT = re.compile(r'(?!.*\.\.)[\w.-]+(?:/[\w.-]+)*\.(?:png|jpe?g|webp)', re.I)
TYPES = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp', 'gif': 'image/gif'}


def dicts(v: object) -> list[Obj]:
    rows = cast('list[object]', v) if isinstance(v, list) else []
    return [cast('Obj', r) for r in rows if isinstance(r, dict)]


def repos(owner: str, run: Callable[..., Any] = subprocess.run) -> list[Obj]:
    """Every repo of the owner as GitHub's nodes. Raises on a failed or partial read."""
    found: list[Obj] = []
    after = ''
    for _ in range(PAGES):
        cmd = ['gh', 'api', 'graphql', '-F', f'owner={owner}', '-f', f'query={QUERY}']
        cmd += ['-F', f'after={after}'] if after else []
        out = run(cmd, capture_output=True, text=True, timeout=60, check=True)
        page = json.loads(out.stdout)['data']['repositoryOwner']['repositories']
        found += dicts(page['nodes'])
        if not page['pageInfo']['hasNextPage']:
            return found
        after = str(page['pageInfo']['endCursor'])
    raise ValueError(f'more than {PAGES * 100} repos')


def web_only() -> urllib.request.OpenerDirector:
    """An opener that speaks http and https alone: a link, or where it redirects, can never read a file here."""
    opener = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler, urllib.request.UnknownHandler, urllib.request.HTTPHandler, urllib.request.HTTPSHandler,
              urllib.request.HTTPDefaultErrorHandler, urllib.request.HTTPRedirectHandler, urllib.request.HTTPErrorProcessor):
        opener.add_handler(h())
    opener.addheaders = [('User-Agent', 'Mozilla/5.0 (link check)')]
    return opener


WEB = web_only()


def opens(url: str) -> bool:
    """Does the public link answer somebody who is not signed in?"""
    try:
        with WEB.open(url, timeout=5) as r:
            return 200 <= r.status < 300
    except (*NET_ERRORS, ValueError):
        return False


def normal(repo: str, commit: str, raw: Obj) -> Obj | None:
    """One demo as the page draws it, or None without an id and a name. A link that is no web address is left out."""
    key = str(raw.get('id') or '')
    if not re.fullmatch(r'[\w-]+', key) or not str(raw.get('name') or '').strip():
        return None
    shot, day = str(raw.get('shot') or ''), str(raw.get('shown') or '')
    return {'id': f'{repo}/{key}', 'repo': repo, 'sample': raw.get('sample') is True,
            'shown_on': day if DAY.fullmatch(day) else '',
            **{k: ' '.join(str(raw.get(k) or '').split()) for k in TEXTS},
            **{k: str(raw.get(k) or '') if re.match(r'https?://', str(raw.get(k) or '')) else '' for k in LINKS},
            'shot': shot if SHOT.fullmatch(shot) else '', 'commit': commit}


def listed(node: Obj) -> tuple[list[Obj], str]:
    """(the demos of one repo, what is wrong with its file in words or '')."""
    repo, text = str(node['nameWithOwner']), cast('Obj', node.get('file') or {}).get('text')
    if text is None:
        return [], ''
    commit = str(cast('Obj', cast('Obj', node.get('defaultBranchRef') or {}).get('target') or {}).get('oid') or '')
    try:
        raw: object = json.loads(text)
    except ValueError:
        return [], f'{FILE} in {repo} is not valid JSON, so its demos are missing here.'
    held = cast('Obj', raw).get('demos') if isinstance(raw, dict) else None
    if not isinstance(held, list):
        return [], f'{FILE} in {repo} has no "demos" list, so its demos are missing here.'
    rows = dicts(cast('object', held))
    good = {d['id']: d for d in (normal(repo, commit, r) for r in rows) if d}
    lost = len(cast('list[object]', held)) - len(good)
    wrong = f'{lost} in {FILE} of {repo} left out: each needs its own id and a name.' if lost else ''
    return list(good.values()), wrong


class Demos:
    def __init__(self, leads: Callable[[], list[Obj]] = list, read: Callable[[str], list[Obj]] = repos,
                 check: Callable[[str], bool] = opens, fetch: Callable[..., bytes | None] = pictures.gh) -> None:
        self.leads, self.read, self.check, self.fetch = leads, read, check, fetch
        self.cache: Any = SWR()
        self.last: Obj | None = None  # the newest good read: a GitHub that is down empties no page
        self.shots: dict[tuple[str, str], tuple[str, bytes]] = {}

    def _build(self) -> Obj:
        try:
            nodes = self.read(str(CONFIG['owner']['github']))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
            log.warning('demos not read: %s', type(e).__name__)
            return {**(self.last or {'demos': [], 'problems': [], 'at': None}), 'failed': True}
        got = [listed(n) for n in nodes]
        rows = [d for demos, _ in got for d in demos]
        urls = sorted({d['url'] for d in rows if d['url']})
        with ThreadPoolExecutor(8) as pool:
            answers = dict(zip(urls, pool.map(self.check, urls), strict=True))
        for d in rows:
            d['opens'] = answers.get(d['url'])
        self.last = {'demos': rows, 'problems': [w for _, w in got if w], 'at': time.time(), 'failed': False}
        return self.last

    def _list(self) -> Obj:
        return cast('Obj', self.cache.get('list', self._build, fresh=120, stale=86400))

    def view(self) -> Obj:
        """GET /api/demos. GitHub is asked behind the page; the firms' statuses are read fresh."""
        got = self._list()
        status = {str(x.get('name') or '').casefold(): str(x.get('status') or '') for x in self.leads()}
        rows: list[Obj] = []
        for d in got['demos']:
            shown = bool(d['shown_on']) or status.get((d['lead'] or d['name']).casefold()) in SEEN_BY_OWNER
            shot = f"/api/demos/shot?id={quote(d['id'], safe='')}&v={d['commit'][:12]}" if d['shot'] else ''
            rows.append({**{k: d[k] for k in SENT}, 'shown': shown, 'shot': shot})
        rows.sort(key=lambda d: (d['sample'], d['shown'], not d['url'], (d['trade'] if d['sample'] else d['name']).casefold()))
        return {**got, 'demos': rows}

    def shot(self, key: str) -> tuple[str, bytes]:
        """(content type, bytes) of one demo's screenshot, read from its repo once per commit."""
        demo = next((d for d in self._list()['demos'] if d['id'] == key and d['shot']), None)
        if demo is None:
            raise LookupError('no screenshot')
        at = (key, str(demo['commit']))
        if at not in self.shots:
            body = self.fetch(f"repos/{demo['repo']}/contents/{quote(demo['shot'])}?ref={at[1]}", raw=True)
            kind = pictures.kind(body) if body else None
            if not body or not kind:
                raise LookupError('the screenshot could not be read')
            self.shots[at] = (TYPES[kind], body)
            for old in list(self.shots)[:-SHOTS_KEPT]:
                self.shots.pop(old, None)
        return self.shots[at]

    def items(self) -> Obj:
        """The Labs source: counts only, because the names say whom he is about to approach (the page needs his login)."""
        got = self.view()
        demos = got['demos']

        def row(title: str, rows: list[Obj], said: str) -> Obj:
            links = sum(1 for d in rows if d['opens'])
            return {'title': title, 'tone': 'good' if links == len(rows) else 'warn', 'href': '/demos',
                    'sub': f'{len(rows)} in all · {said}{links} of {len(rows)} have a working public link'}
        firms, samples = [d for d in demos if not d['sample']], [d for d in demos if d['sample']]
        seen = sum(1 for d in firms if d['shown'])
        rows = [row('Made for a firm', firms, f'{seen} of {len(firms)} shown to the owner · ')] if firms else []
        rows += [row('Samples by trade', samples, '')] if samples else []
        gaps: list[Obj] = []
        if got['failed']:
            known = 'the counts are from an earlier read' if got['at'] else 'so how many demos there are is unknown'
            gaps.append({'title': 'GitHub did not answer', 'tone': 'warn', 'href': '/demos', 'sub': known})
        if got['problems']:
            gaps.append({'title': 'Some demos are missing here', 'tone': 'warn', 'href': '/demos',
                         'sub': f"{len(got['problems'])} repos with a fault in their {FILE}"})
        count = {} if got['failed'] and not got['at'] else {'count': len(demos)}  # never a 0 nobody counted
        return {'kind': 'items', **count, 'items': gaps + rows}

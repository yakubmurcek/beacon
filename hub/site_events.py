# pyright: strict
"""Site events: bookings, sign-ups and briefs the public websites store, fetched by the hub and posted as notices.

Beacon stays private (tailnet only), so no website can reach it. Each site only stores its events (a private
Vercel Blob store, a Cloudflare KV namespace, or a token-guarded JSON endpoint on the site), and this loop lists each
store every `every` seconds, posts every event it has not seen yet as a normal notice (hub/notify.py: the inbox keeps
the history, the digest rules decide what buzzes) and remembers it, so nothing repeats or is lost across restarts.

Settings `site_events.sources`: {name: {
    "kind": "vercel_blob" | "cloudflare_kv" | "json_feed",
    "label": what the machines page calls it, "source": the notice's sender line, "link": where a tap goes,
    "token_env": the env var holding the store's read token (the hub's .env, from the vault),
    "every": seconds between two looks (default 60; cloudflare_kv 300, since a Workers Free account has 1,000
             KV list calls a day for everything on it),
    "backfill": seconds; on a source's very first look, events older than this are remembered without a notice,
    vercel_blob:   "prefix" (pathname prefix)
    cloudflare_kv: "account", "namespace", "prefix"
    json_feed:     "url" (GET url?since=<ISO time> answers {"events": [{"id", "at", ...}]}, oldest first),
    "events": [{"match": an id prefix, "title": "…{field}…", "body": "…{field}…", "labels": {field: {value: text}}}]}}
An event's fields are its stored JSON record's (plus `id`); the first `events` entry whose `match` starts the id
renders it, an id no entry matches is remembered quietly. The inbox folds notices whose first five words are the same
within six hours, so a title puts what tells two events apart (a name, an address, a time) up front.

GET /api/site-events   {"sources": [{"name", "label", "kind", "status", "last_ok", "last_try", "error", "posted"}]}
                       (503 while any source is failing, for the workflow's own check)

The machines page lists each source as a job of the hub's machine (jobs()), so a source that keeps failing alarms
like any job of his (hub/machines.py: failing 20 min, then a quiet line a day, then 🟢 when it works again).
"""
import http.client
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, cast

from settings import CONFIG

log = logging.getLogger('beacon.site_events')

Obj = dict[str, Any]
Fetch = Callable[[str, dict[str, str]], tuple[int, bytes]]
Item = tuple[str, float | None, Callable[[], Any]]


def configured(section: Obj) -> dict[str, Obj]:
    """The sources a settings section names; a key starting with _ is a note or an example, never fetched."""
    return {k: cast('Obj', v) for k, v in section.items() if not k.startswith('_') and isinstance(v, dict)}


SOURCES = configured(cast('Obj', cast('Obj', CONFIG.get('site_events') or {}).get('sources') or {}))
KINDS = ('vercel_blob', 'cloudflare_kv', 'json_feed')
EVERY: dict[str, int] = {'cloudflare_kv': 300}
DEFAULT_EVERY = 60
BACKFILL_SEC = 86400
TIMEOUT = 20
STALL_SEC = 300          # a source not tried for 3 of its rounds and this long: the loop itself stopped
BLOB_API = 'https://blob.vercel-storage.com/'
BLOB_API_VERSION = '11'
BLOB_HOST = '.blob.vercel-storage.com'
CF_API = 'https://api.cloudflare.com/client/v4'
FIELD_MAX = 300
SEPS = re.compile(r'(?:\s*·\s*)+')  # an empty field between two dots leaves one dot

SCHEMA = """
CREATE TABLE IF NOT EXISTS site_events_seen (
  source TEXT NOT NULL, item TEXT NOT NULL, at REAL NOT NULL, posted INTEGER NOT NULL,
  PRIMARY KEY (source, item));
CREATE TABLE IF NOT EXISTS site_events_state (
  source TEXT PRIMARY KEY,
  first_at REAL,      -- its first look (the backfill line)
  cursor TEXT,        -- json_feed: the newest `at` seen
  tried_at REAL, ok_at REAL,
  fail_since REAL,    -- first failure of the current run of failures; NULL while it works
  error TEXT);
"""


class Fail(Exception):
    """A source that could not be read: the message is short, plain and never carries a token."""


def https_get(url: str, headers: dict[str, str], timeout: int = TIMEOUT) -> tuple[int, bytes]:
    """(status, body bytes) of one GET over https only (http.client takes no file: or custom schemes, unlike urlopen):
    a token never goes out in the clear. Raises Fail on a network error, never with the headers in it."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or not u.hostname:
        raise Fail('not an https address')
    con = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout)
    try:
        con.request('GET', f'{u.path or "/"}?{u.query}' if u.query else u.path or '/',
                    headers={**headers, 'User-Agent': 'beacon-site-events'})
        res = con.getresponse()
        return res.status, res.read()
    except (OSError, http.client.HTTPException) as e:
        raise Fail(f'{u.hostname} not answering ({type(e).__name__})') from None
    finally:
        con.close()


def as_epoch(v: object) -> float | None:
    """An ISO time or epoch number as epoch seconds; None when it is neither."""
    if isinstance(v, (int, float)):
        return float(v / 1000 if v > 1e11 else v)
    try:
        return datetime.fromisoformat(str(v).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def one_line(v: object) -> str:
    """A field as one short line: a message can't fake a second event in the notice."""
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    return ' '.join(str('' if v is None else v).split())[:FIELD_MAX]


class Fields(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return ''


def render(rule: Obj, item: Obj) -> tuple[str, str]:
    """(title, body) of one event by its rule; empty parts and dangling separators dropped."""
    labels = cast('dict[str, dict[str, str]]', rule.get('labels') or {})
    vals = Fields({k: one_line((labels.get(k) or {}).get(str(v), v)) for k, v in item.items()})

    def fill(template: object) -> str:
        lines = (SEPS.sub(' · ', ' '.join(str(x).format_map(vals).split())) for x in str(template or '').split('\n'))
        return '\n'.join(x.strip(' ·:,') for x in lines if x.strip(' ·:,'))
    return fill(rule.get('title')), fill(rule.get('body'))


class Source:
    """One store's settings, read once; `items()` lists what is there as [(id, at or None, loader)]."""

    def __init__(self, name: str, cfg: Obj, fetch: Fetch = https_get, env: Mapping[str, str] = os.environ):
        self.name, self.cfg, self.fetch = name, cfg, fetch
        self.kind = str(cfg.get('kind'))
        if self.kind not in KINDS:
            raise ValueError(f'site_events.{name}: kind must be one of {", ".join(KINDS)}')
        self.label = str(cfg.get('label') or name)
        self.every = int(cfg.get('every') or EVERY.get(self.kind, DEFAULT_EVERY))
        self.token = env.get(str(cfg.get('token_env') or '')) or ''

    def get_json(self, url: str, headers: dict[str, str]) -> Any:
        status, body = self.fetch(url, headers)
        if status == 401 or status == 403:
            raise Fail(f'the read token was refused ({status})')
        if status != 200:
            raise Fail(f'answered {status}')
        try:
            return json.loads(body)
        except ValueError:
            raise Fail('answered something that is not JSON') from None

    def items(self, cursor: str | None = None) -> list[Item]:
        if not self.token:
            raise Fail(f'no read token (env {self.cfg.get("token_env") or "token_env unset"})')
        if self.kind == 'vercel_blob':
            return self.vercel_blob()
        return self.cloudflare_kv() if self.kind == 'cloudflare_kv' else self.json_feed(cursor)

    def pages(self, url: str, headers: dict[str, str], more: Callable[[Obj], str]) -> list[Obj]:
        """Every page of a list API: `more(page)` is the next page's cursor, '' at the end."""
        out: list[Obj] = []
        cursor = ''
        while True:
            q = {'limit': '1000', 'prefix': str(self.cfg.get('prefix') or '')} | ({'cursor': cursor} if cursor else {})
            d = self.get_json(url + '?' + urllib.parse.urlencode(q), headers)
            if not isinstance(d, dict):
                raise Fail('answered a list that is not a JSON object')
            out.append(cast('Obj', d))
            cursor = more(cast('Obj', d))
            if not cursor or len(out) >= 50:  # 50,000 entries: far past any site's events, never an endless loop
                return out

    def vercel_blob(self) -> list[Item]:
        auth = {'Authorization': f'Bearer {self.token}', 'x-api-version': BLOB_API_VERSION}
        out: list[Item] = []
        for d in self.pages(BLOB_API, auth, lambda d: str(d.get('cursor') or '') if d.get('hasMore') else ''):
            for b in cast('list[Obj]', d.get('blobs') or []):
                url = str(b.get('url') or '')
                if not b.get('pathname') or not (urllib.parse.urlsplit(url).hostname or '').endswith(BLOB_HOST):
                    continue  # the token only ever goes to the store's own host
                fetch_one = self.loader(url, {'Authorization': f'Bearer {self.token}'})
                out.append((str(b['pathname']), as_epoch(b.get('uploadedAt')), fetch_one))
        return out

    def loader(self, url: str, headers: dict[str, str]) -> Callable[[], Any]:
        return lambda: self.get_json(url, headers)

    def cloudflare_kv(self) -> list[Item]:
        base = f"{CF_API}/accounts/{self.cfg.get('account')}/storage/kv/namespaces/{self.cfg.get('namespace')}"
        auth = {'Authorization': f'Bearer {self.token}'}
        out: list[Item] = []
        for d in self.pages(f'{base}/keys', auth, lambda d: str(cast('Obj', d.get('result_info') or {}).get('cursor') or '')):
            if not d.get('success', True):
                raise Fail('Cloudflare refused the key list')
            for k in cast('list[Obj]', d.get('result') or []):
                key = str(k.get('name') or '')
                if key:
                    out.append((key, None, self.loader(f'{base}/values/' + urllib.parse.quote(key, safe=''), auth)))
        return out

    def json_feed(self, cursor: str | None) -> list[Item]:
        url = str(self.cfg.get('url') or '')
        sep = '&' if '?' in url else '?'
        d = self.get_json(url + sep + urllib.parse.urlencode({'since': cursor or ''}), {'Authorization': f'Bearer {self.token}'})
        if not isinstance(d, dict):
            raise Fail('answered something that is not a JSON object')
        out: list[Item] = []
        for e in cast('list[Any]', cast('Obj', d).get('events') or []):
            if isinstance(e, dict) and cast('Obj', e).get('id'):
                ev = cast('Obj', e)
                out.append((str(ev['id']), as_epoch(ev.get('at')), lambda ev=ev: ev))
        return out


class SiteEvents:
    def __init__(self, store: Any, post: Callable[[Obj], object], sources: dict[str, Obj] | None = None,
                 fetch: Fetch = https_get, env: Mapping[str, str] = os.environ):
        """post(notice) files one notice (Handler.notify.post); sources: the settings' (tests pass their own)."""
        self.store, self.post = store, post
        self.sources = [Source(k, v, fetch, env) for k, v in (SOURCES if sources is None else sources).items()]
        self.started: float | None = None  # when the loop began; a source untried long after it is a stalled loop
        with store.connect() as con:
            con.executescript(SCHEMA)

    # ------------------------------------------------------------ one look

    def poll(self, now: float | None = None) -> int:
        """Every source whose turn it is; one failing never stops the others. Returns notices posted."""
        now = now or time.time()
        posted = 0
        for s in self.sources:
            st = self.state(s.name)
            if st and st['tried_at'] and now - st['tried_at'] < s.every - 1:
                continue
            posted += self.poll_one(s, st, now)
        return posted

    def poll_one(self, s: Source, st: Obj | None, now: float) -> int:
        first_at = st['first_at'] if st and st['first_at'] else now
        try:
            n = self._poll(s, first_at, st['cursor'] if st else None, now)
        except Exception as e:  # a bad answer of any shape is this source's failure, never the loop's
            why = str(e) if isinstance(e, Fail) else f'{type(e).__name__} while fetching or posting'
            log.warning('site events %s: %s', s.name, why)
            with self.store.connect() as con:
                con.execute('INSERT INTO site_events_state(source, first_at, tried_at, fail_since, error) '
                            'VALUES (?, ?, ?, ?, ?) ON CONFLICT(source) DO UPDATE SET tried_at = excluded.tried_at, '
                            'fail_since = COALESCE(site_events_state.fail_since, excluded.fail_since), '
                            'error = excluded.error', (s.name, None, now, now, why[:200]))
            return 0
        with self.store.connect() as con:
            con.execute('INSERT INTO site_events_state(source, first_at, tried_at, ok_at) VALUES (?, ?, ?, ?) '
                        'ON CONFLICT(source) DO UPDATE SET first_at = COALESCE(site_events_state.first_at, '
                        'excluded.first_at), tried_at = excluded.tried_at, ok_at = excluded.ok_at, '
                        'fail_since = NULL, error = NULL', (s.name, first_at, now, now))
        return n

    def _poll(self, s: Source, first_at: float, cursor: str | None, now: float) -> int:
        with self.store.connect() as con:
            seen: set[str] = {r[0] for r in con.execute('SELECT item FROM site_events_seen WHERE source = ?', (s.name,))}
        n = 0
        newest = cursor
        rules = cast('list[Obj]', s.cfg.get('events') or [])
        backfill = float(s.cfg.get('backfill') or BACKFILL_SEC)
        for item, listed_at, load in s.items(cursor):
            if item in seen:
                continue
            rule = next((r for r in rules if item.startswith(str(r.get('match') or ''))), None)
            got: Any = load() if rule else {}
            record: Obj = cast('Obj', got) if isinstance(got, dict) else {'value': got}
            at = listed_at or as_epoch(record.get('at'))
            old = first_at == now and (at is None or at < now - backfill)  # first look: history stays quiet
            if rule and not old:
                title, body = render(rule, dict(record, id=item))
                self.post({'title': title or f'New {s.label}', 'body': body, 'level': 'normal',
                           'source': s.cfg.get('source') or s.label, 'link': s.cfg.get('link') or '',
                           'key': f'site:{s.name}:{item}'[:120]})
                n += 1
            with self.store.connect() as con:  # after the post: a crash in between repeats, never loses
                con.execute('INSERT OR IGNORE INTO site_events_seen(source, item, at, posted) VALUES (?, ?, ?, ?)',
                            (s.name, item, now, int(bool(rule and not old))))
            if s.kind == 'json_feed' and record.get('at') and str(record['at']) > str(newest or ''):
                newest = str(record['at'])
        if newest != cursor:
            with self.store.connect() as con:
                con.execute('INSERT INTO site_events_state(source, cursor) VALUES (?, ?) ON CONFLICT(source) '
                            'DO UPDATE SET cursor = excluded.cursor', (s.name, newest))
        return n

    # ------------------------------------------------------------ what it shows

    def state(self, name: str) -> Obj | None:
        with self.store.connect() as con:
            r = con.execute('SELECT * FROM site_events_state WHERE source = ?', (name,)).fetchone()
        return dict(r) if r else None

    def status(self, s: Source, st: Obj | None, now: float) -> str:
        if st and st['fail_since']:
            return 'failed'
        last = st['tried_at'] if st and st['tried_at'] else self.started
        if self.started and last and now - last > max(3 * s.every, STALL_SEC):
            return 'overdue'
        return 'ok' if st and st['ok_at'] else 'never'

    def jobs(self, now: float | None = None) -> list[Obj]:
        """Each source as a job of the hub's machine, in the shape hub/machines.py lists and alarms."""
        now = now or time.time()
        out: list[Obj] = []
        for s in self.sources:
            st: Obj = self.state(s.name) or {}
            status = self.status(s, st, now)
            why = st.get('error') or ('the fetch loop stopped' if status == 'overdue' else None)
            out.append({'id': f'site-events-{s.name}', 'name': f'site-events-{s.name}', 'kind': 'daemon',
                        'desc': f'Fetches new {s.label} events into the inbox', 'state': status, 'status': status,
                        'own': True, 'last_run': st.get('ok_at'), 'why': why,
                        'next_run': (st['tried_at'] + s.every) if st.get('tried_at') else None,
                        'bad_since': st.get('fail_since') if status == 'failed' else
                        (st.get('tried_at') or self.started) if status == 'overdue' else None})
        return out

    def view(self, now: float | None = None) -> Obj:
        now = now or time.time()
        out: list[Obj] = []
        for s in self.sources:
            st: Obj = self.state(s.name) or {}
            with self.store.connect() as con:
                posted = con.execute('SELECT COUNT(*) FROM site_events_seen WHERE source = ? AND posted = 1',
                                     (s.name,)).fetchone()[0]
            out.append({'name': s.name, 'label': s.label, 'kind': s.kind, 'status': self.status(s, st, now),
                        'last_ok': st.get('ok_at'), 'last_try': st.get('tried_at'), 'error': st.get('error'),
                        'posted': posted})
        return {'sources': out}

    # ------------------------------------------------------------ the loop

    def watch(self, every: int = 60, delay: int = 30) -> threading.Thread | None:
        """The fetch loop in a daemon thread (the live hub only: a second hub would post every event twice)."""
        if not self.sources:
            return None
        self.started = time.time()

        def loop() -> None:
            time.sleep(delay)
            while True:
                try:
                    self.poll()
                except Exception:  # one bad pass must not end the loop
                    log.exception('a site events pass failed')
                time.sleep(every)
        t = threading.Thread(target=loop, name='site-events', daemon=True)
        t.start()
        return t


if __name__ == '__main__':  # one look by hand, notices printed instead of posted: python3 hub/site_events.py
    import sys
    import tempfile

    from store import Store
    logging.basicConfig(level=logging.INFO)
    db = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.mkdtemp(), 'site-events.db')
    se = SiteEvents(Store(db), lambda n: print(json.dumps(n, ensure_ascii=False)))
    print(f'{se.poll()} notice(s); state in {db}')
    print(json.dumps(se.view(), ensure_ascii=False, indent=1))

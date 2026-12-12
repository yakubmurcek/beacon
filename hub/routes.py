# pyright: strict
"""Where the hub's neighbour apps (power, budget, Lighthouse, the build log) run, found from what the machines report.

Settings `apps` name each app's systemd unit, never its machine: {"power": {"unit": "hal-power"}}. Every collector
reports which of its units listen on which ports and which of those other machines can reach at
http://<machine>:port (collector/host.py `listen`). The hub sends each app's traffic to the machine that reports its
unit, so moving an app to another box (linux-setup `appctl move`, a rebuild, a hand install) needs no edit here.

Which machine wins:
  1. an env override (POWER_URL, BUDGET_URL, LIGHTHOUSE_URL, BUILDLOG_URL): a test or a one-off, always;
  2. the machine with a fresh report (10 min) that runs the unit and serves it; on the hub's own box over loopback;
  3. the last machine that reported it, however old: a hung box keeps its route, it does not fall to a guess;
  4. a plain URL in the settings (`"power": "http://box:8095"` or `{"unit": ..., "url": ...}`), for a box whose
     collector is too old to say.
A machine whose report has no `listen` block (an old collector) is unknown, never "not running it".
"""
import json
import os
import threading
import time
from typing import Any, cast

from settings import APPS, HUB

Route = dict[str, Any]
Host = tuple[str, float, dict[str, Any]]  # (machine, seen_at, its newest report)

FRESH_SEC = 600    # a report this recent is the box as it is now (the same as machines.SILENT_SEC)
CACHE_SEC = 30     # the hosts table is read at most this often
PATHS = {'budget': '/budget', 'lighthouse': '/lighthouse', 'power': '/power', 'buildlog': '/buildlog'}  # the hub page
OWN: str | None = HUB.get('machine')  # the hub's own box: its apps are reached over loopback
ENV = {'budget': 'BUDGET_URL', 'lighthouse': 'LIGHTHOUSE_URL', 'power': 'POWER_URL', 'buildlog': 'BUILDLOG_URL'}


def as_dict(v: object) -> dict[str, Any]:
    return cast('dict[str, Any]', v) if isinstance(v, dict) else {}


def as_list(v: object) -> list[Any]:
    return cast('list[Any]', v) if isinstance(v, list) else []


def spec(app: str) -> dict[str, Any]:
    """The settings entry of an app as a dict: {"unit", "port", "url"}, any of them missing."""
    v: object = APPS.get(app)
    if isinstance(v, str):
        return {'url': v}
    out = dict(as_dict(v))
    unit = out.get('unit')
    if isinstance(unit, str) and unit and not unit.endswith('.service'):
        out['unit'] = unit + '.service'
    return out


def locate(app: str, hosts: list[Host], now: float, own: str | None = None) -> Route | None:
    """The route for one app from the machines' reports, or None."""
    own = OWN if own is None else own
    s = spec(app)
    unit = s.get('unit')
    if not unit:
        return None
    best: Route | None = None
    for machine, seen_at, data in hosts:
        for item in as_list(data.get('listen')):
            u = as_dict(item)
            if u.get('unit') != unit:
                continue
            here = machine == own  # the hub's own box: loopback, not its own tailnet name (which may not answer here)
            ports = [p for p in as_list(u.get('ports' if here else 'tailnet')) if isinstance(p, int)]
            if not ports:
                continue  # it runs there, but nothing outside that box can reach it
            port = s['port'] if s.get('port') in ports else ports[0]  # several ports: settings `port` picks one
            route: Route = {'app': app, 'unit': unit, 'machine': machine, 'seen_at': seen_at,
                            # Sonar S5332 (NOSONAR below): loopback or a tailnet name; WireGuard encrypts the hop
                            'url': f"http://{'127.0.0.1' if here else machine}:{port}",  # NOSONAR
                            'fresh': now - (seen_at or 0) <= FRESH_SEC, 'via': 'report'}
            if best is None or (route['fresh'], seen_at or 0) > (best['fresh'], best['seen_at'] or 0):
                best = route
    return best


def resolve(app: str, hosts: list[Host], now: float, own: str | None = None) -> Route | None:
    """The route for one app, whatever it takes (see the module doc); None when nothing names one."""
    env = os.environ.get(ENV.get(app, ''))
    if env:
        return {'app': app, 'url': env, 'machine': None, 'via': 'env', 'fresh': None}
    route = locate(app, hosts, now, own)
    if route:
        return route
    url = spec(app).get('url')
    return {'app': app, 'url': url, 'machine': None, 'via': 'settings', 'fresh': None} if url else None


class Routes:
    """Every app's route, read from the hosts table (machines.Machines keeps each collector's newest report)."""

    def __init__(self, store: Any = None):
        self.store: Any = store
        self._lock = threading.Lock()
        self._cache: tuple[float, dict[str, Route | None]] = (0.0, {})

    def all(self, now: float | None = None) -> dict[str, Route | None]:
        now = now or time.time()
        with self._lock:
            at, routes = self._cache
            if 0 <= now - at < CACHE_SEC:
                return routes
            hosts = self._hosts()
            routes = {app: resolve(app, hosts, now) for app in as_dict(APPS)}
            self._cache = (now, routes)
            return routes

    def url(self, app: str) -> str | None:
        route = self.all().get(app)
        return route['url'] if route else None

    def _hosts(self) -> list[Host]:
        if self.store is None:
            return []
        out: list[Host] = []
        try:
            with self.store.connect() as con:
                rows = as_list(con.execute('SELECT machine, seen_at, data FROM hosts').fetchall())
        except Exception:  # no hosts table yet (a fresh hub): settings only
            return []
        for r in rows:
            try:
                data: object = json.loads(r['data'])
            except (TypeError, ValueError):
                continue
            report = as_dict(data)
            if report:
                out.append((str(r['machine']), float(r['seen_at'] or 0), report))
        return out


ROUTES = Routes()  # the hub sets ROUTES.store at start; tests make their own

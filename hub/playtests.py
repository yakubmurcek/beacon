# pyright: strict
"""Playtest numbers from the game's own server, for Labs ("How are the playtests going?").

The game uploads each opted-in playtest run to its website's worker; the worker keeps the runs and answers
GET <stats_url>?days=N with counts only (no tester or run ids, no log rows, no notes). Beacon never stores
runs: it reads those counts when a Labs card needs them and keeps them a few minutes in memory.

Settings: `playtests.stats_url` (config) and the PLAYTESTS_TOKEN env secret. Without either, every source
answers None and Labs leaves playtests out.
"""
import datetime
import http.client
import json
import logging
import os
import threading
import time
import urllib.parse
from collections.abc import Callable
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from settings import TIMEZONE

log = logging.getLogger('beacon.playtests')

CACHE_SECONDS = 300
GOAL = 10  # default: how many strangers must play before anything new is built


def fetch_http(url: str, token: str) -> dict[str, Any]:
    """GET over http(s) only: http.client takes no file: or custom schemes, unlike urlopen."""
    u = urllib.parse.urlsplit(url)
    local = u.hostname in ('127.0.0.1', 'localhost', '::1')
    if not u.hostname or not (u.scheme == 'https' or (u.scheme == 'http' and local)):
        raise ValueError('playtests.stats_url must be https (http only on this machine): it carries a token')
    kind = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    con = kind(u.hostname, u.port, timeout=8)
    try:
        con.request('GET', f'{u.path}?{u.query}' if u.query else u.path or '/',
                    headers={'Authorization': f'Bearer {token}', 'User-Agent': 'beacon-hub'})
        res = con.getresponse()
        body = res.read()
        if res.status != 200:
            raise OSError(f'stats answered {res.status}')
        return cast(dict[str, Any], json.loads(body))
    finally:
        con.close()


class Playtests:
    def __init__(self, url: str | None, token: str | None,
                 fetch: Callable[[str, str], dict[str, Any]] = fetch_http, goal: int = GOAL) -> None:
        self.goal = goal
        self.tz = TIMEZONE
        self.url = (url or '').strip()
        self.token = (token or os.environ.get('PLAYTESTS_TOKEN') or '').strip()
        self.fetch = fetch
        self.cache: dict[int, tuple[float, dict[str, Any] | None]] = {}
        self.lock = threading.Lock()

    def stats(self, days: int) -> dict[str, Any] | None:
        if not self.url or not self.token:
            return None
        days = max(1, min(int(days), 90))
        with self.lock:
            hit = self.cache.get(days)
            if hit and time.time() - hit[0] < CACHE_SECONDS:
                return hit[1]
        try:
            sep = '&' if '?' in self.url else '?'
            data: dict[str, Any] | None = self.fetch(f'{self.url}{sep}days={days}', self.token)
            if not data.get('ok'):
                data = None
        except Exception:
            log.exception('playtest stats failed')
            data = None
        with self.lock:
            self.cache[days] = (time.time(), data)
        return data

    # ------------------------------------------------------------ Labs sources

    def overview(self) -> dict[str, Any] | None:
        s = self.stats(30)
        if s is None:
            return None
        runs = int(s.get('runs') or 0)
        return {'kind': 'metric', 'value': f"{runs} {'run' if runs == 1 else 'runs'}",
                'next': f"{s.get('players') or 0} of {self.goal} players so far" if runs else
                        f'No playtest runs yet: 0 of {self.goal} players',
                'runs': runs, 'finished': s.get('finished'), 'finish_rate_pct': s.get('finish_rate'),
                'crashed': s.get('crashed'), 'lost': s.get('lost'), 'playing_now': s.get('playing'),
                'players': s.get('players'), 'goal_players': self.goal, 'median_minutes': s.get('median_minutes'),
                'median_seconds_to_first_move': s.get('median_first_move_s'),
                'median_seconds_to_first_action': s.get('median_first_action_s'),
                'runs_into_radiation': s.get('radiation_runs'), 'runs_with_suit_alarm': s.get('alarm_runs'),
                'runs_that_report_radiation_and_alarm': s.get('danger_known_runs'),
                'builds': s.get('builds'), 'span': 'last 30 days'}

    def days(self, days: int) -> dict[str, Any] | None:
        s = self.stats(min(days * 2, 90))
        if s is None:
            return None
        per_day = cast(list[dict[str, Any]], s.get('per_day') or [])
        now, before = per_day[-days:], per_day[:-days][-days:]
        values = [int(d.get('runs') or 0) for d in now]
        pts = [{'label': self.day_label(str(d['date']), days), 'value': v} for d, v in zip(now, values, strict=True)]
        return {'kind': 'series', 'unit': 'runs', 'points': pts, 'total': sum(values),
                'prev': sum(int(d.get('runs') or 0) for d in before) if len(before) == days else None,
                'span': f'last {days} days'}

    @staticmethod
    def day_label(iso: str, days: int) -> str:
        d = datetime.date.fromisoformat(iso)
        return d.strftime('%a') if days <= 7 else f'{d.day}.{d.month}.'

    def breakdown(self, key: str, unit: str, prefix: str = '') -> dict[str, Any] | None:
        s = self.stats(30)
        if s is None:
            return None
        items = [{'label': prefix + str(x.get('label')), 'value': x.get('value') or 0}
                 for x in cast(list[dict[str, Any]], s.get(key) or [])]
        return {'kind': 'breakdown', 'unit': unit, 'items': items, 'span': 'last 30 days'}

    def pace(self) -> dict[str, Any] | None:
        """Median minutes per goal, in goal order, each label saying how many runs reached that goal."""
        s = self.stats(30)
        if s is None:
            return None
        items: list[dict[str, Any]] = []
        for x in cast(list[dict[str, Any]], s.get('pace') or []):
            runs = int(x.get('runs') or 0)
            items.append({'label': f"{x.get('label')} · {runs} {'run' if runs == 1 else 'runs'}",
                          'value': x.get('value') or 0})
        return {'kind': 'breakdown', 'unit': 'min', 'items': items, 'span': 'last 30 days'}

    def feedback(self) -> dict[str, Any] | None:
        mood = self.breakdown('mood', 'answers', 'Felt: ')
        vote = self.breakdown('vote', 'answers', 'Wants next: ')
        if mood is None or vote is None:
            return None
        return {**mood, 'items': mood['items'] + vote['items']}

    def recent(self) -> dict[str, Any] | None:
        s = self.stats(30)
        if s is None:
            return None
        tone = {'finished': 'good', 'crashed or killed': 'bad'}
        items: list[dict[str, Any]] = []
        for r in cast(list[dict[str, Any]], s.get('recent') or []):
            where = f" · stopped at {r['stopped_at']}" if r.get('stopped_at') else ''
            mood = f" · felt \"{r['mood']}\"" if r.get('mood') else ''
            items.append({'title': f"{r.get('outcome')} after {r.get('minutes')} min",
                          'sub': f"{self.when(str(r.get('at') or ''))}{where}{mood}",
                          'tone': tone.get(str(r.get('outcome')), 'warn')})
        return {'kind': 'items', 'items': items, 'count': len(items), 'span': 'last 30 days'}

    def when(self, at: str) -> str:
        """The server's UTC minute as the hub's own clock: "1.12. 12:34"."""
        try:
            t = datetime.datetime.fromisoformat(at).replace(tzinfo=datetime.UTC).astimezone(ZoneInfo(self.tz))
        except (ValueError, KeyError, ZoneInfoNotFoundError):
            return at.replace('T', ' ') + ' UTC'
        return f'{t.day}.{t.month}. {t:%H:%M}'

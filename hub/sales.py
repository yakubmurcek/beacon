# pyright: strict
"""Sales scoreboard: four numbers a week for the client and job lanes, filled by itself (task 2394).

  sent     mail he sent from his mailbox (the iCloud Sent folder)       rank_days `emails_sent`  source `mail`
  replies  mail that answered one of his (In-Reply-To / References)    rank_days `replies`      source `replies`
  calls    recorded calls (transcribe's CALLS.md)                      rank_days `calls`        source `calls`
  money    Kč other people paid him (the budget's income rows)          rank_days `bank_in`      source `bank`

Nothing is logged by hand: collector/rank.py (hourly on the home server, the AI Rank's own job) sends these with the
rank's other numbers, so this module only adds them up per local Monday-Sunday week. A week its source never read
is None ("not read"), never a 0; a source that failed says so on the card.

Shown as a saved Labs view (hub/labs.py SALES_VIEW: http://beacon/labs?q=Weekly+sales+scoreboard) and, once a week on
Friday afternoon, as one notice in the inbox (`friday_notice`, posted from the rank ingest on the live hub).
"""
import datetime
import json
import sqlite3
from typing import Any

Row = dict[str, Any]
WEEKS = 9  # this week + the 8 before it
FRIDAY_HOUR = 15  # local hour on Friday from which the week's notice goes out (it rides the next digest)
QUESTION = 'Weekly sales scoreboard'
LINK = '/labs?q=Weekly+sales+scoreboard'

# name -> (rank_days key, rank source, unit, what it counts, short word for the notice)
METRICS: dict[str, tuple[str, str, str, str, str]] = {
    'sent': ('emails_sent', 'mail', 'messages', 'mail he sent', 'sent'),
    'replies': ('replies', 'replies', 'replies', 'replies to his mail', 'replies'),
    'calls': ('calls', 'calls', 'calls', 'recorded calls', 'calls'),
    'money': ('bank_in', 'bank', 'Kč', 'Kč paid to him', 'Kč'),
}
KEYS = tuple(m[0] for m in METRICS.values())  # four, one per ? in Sales.read


def monday(day: datetime.date) -> datetime.date:
    return day - datetime.timedelta(days=day.weekday())


def week_label(start: datetime.date, this_monday: datetime.date) -> str:
    """Short enough for nine columns on a phone: 'Now', else the Monday as day/month."""
    return 'Now' if start == this_monday else f'{start.day}/{start.month}'


def shown(v: float | None, word: str) -> str:
    return f'{word} not read' if v is None else f"{v:,.0f} {word}".replace(',', ' ')


class Sales:
    def __init__(self, store: Any):
        self.store: Any = store  # the rank tables live in the hub's own database (hub/rank.py creates them)

    def read(self, today: datetime.date) -> tuple[dict[str, dict[str, float]], dict[str, Row]]:
        """{key: {day: value}} for the scoreboard's keys over the window, and the rank's source states."""
        first = monday(today) - datetime.timedelta(weeks=WEEKS - 1)
        vals: dict[str, dict[str, float]] = {k: {} for k in KEYS}
        try:
            with self.store.connect() as con:
                rows: list[Any] = con.execute(
                    'SELECT day, key, value FROM rank_days WHERE day >= ? AND key IN (?, ?, ?, ?)',
                    (first.isoformat(), *KEYS)).fetchall()
                meta: Any = con.execute("SELECT v FROM rank_meta WHERE k = 'sources'").fetchone()
        except sqlite3.OperationalError:  # a hub without the rank tables yet: nothing was ever read
            return vals, {}
        for day, key, value in rows:
            vals[str(key)][str(day)] = float(value)
        sources: dict[str, Row] = json.loads(meta[0]) if meta else {}
        return vals, sources

    def weeks(self, today: datetime.date | None = None) -> dict[str, Row]:
        """Per metric: the weeks oldest first ({label, from, value}), this week's and last week's value, the source state."""
        today = today or datetime.date.fromisoformat(self.store.today())
        this = monday(today)
        vals, sources = self.read(today)
        out: dict[str, Row] = {}
        for name, (key, src, unit, what, _) in METRICS.items():
            days = vals[key]
            pts: list[Row] = []
            for i in range(WEEKS - 1, -1, -1):
                start = this - datetime.timedelta(weeks=i)
                span = [(start + datetime.timedelta(days=d)).isoformat() for d in range(7)]
                got = [days[d] for d in span if d in days]
                pts.append({'label': week_label(start, this), 'from': start.isoformat(),
                            'value': round(sum(got), 1) if got else None})
            s: Row = sources.get(src) or {}
            out[name] = {'unit': unit, 'what': what, 'points': pts, 'now': pts[-1]['value'], 'prev': pts[-2]['value'],
                         'ok': bool(s.get('ok')), 'why': str(s.get('why') or ''), 'read': bool(s),
                         'through': str(s.get('through') or '')}
        return out

    def series(self, name: str, today: datetime.date | None = None) -> Row:
        """One metric as a Labs series source: nine weekly columns, this week (so far) against last week."""
        w = self.weeks(today)[name]
        span = 'this week so far (since Monday), against last week'
        if w['read'] and not w['ok']:
            span = f"{w['what']}: not read on the last run ({w['why'][:80] or 'the collector failed'})"
        elif not w['read']:
            span = f"{w['what']}: never read yet"
        elif w['now'] is None and w['through']:
            span = f"{w['what']}: not in yet, read up to {w['through']}"
        points: list[Row] = [{'label': p['label'], 'value': p['value']} for p in w['points']]
        return {'kind': 'series', 'unit': w['unit'], 'points': points, 'total': w['now'], 'prev': w['prev'], 'span': span}

    def friday_notice(self, now: float) -> Row | None:
        """The week's notice, from Friday FRIDAY_HOUR to Sunday (local), else None; None too once this week's is
        in the inbox, so the hourly ingests after it add nothing (its key and `every` stop a race at notify)."""
        local = datetime.datetime.fromtimestamp(now, self.store.tz)
        if local.weekday() < 4 or (local.weekday() == 4 and local.hour < FRIDAY_HOUR):
            return None
        key = f'sales-week:{monday(local.date()).isoformat()}'
        try:
            with self.store.connect() as con:
                if con.execute('SELECT 1 FROM notices WHERE key = ? LIMIT 1', (key,)).fetchone():
                    return None
        except sqlite3.OperationalError:  # no inbox table: a hub without notices, nothing posted yet
            pass
        w = self.weeks(local.date())

        def line(i: int) -> str:
            return ' · '.join(shown(w[name]['points'][i]['value'], m[4]) for name, m in METRICS.items())
        return {'title': '📊 Sales week: ' + line(-1), 'body': 'Last week: ' + line(-2), 'link': LINK,
                'source': 'Sales scoreboard', 'level': 'normal', 'key': key,
                'every': 8 * 86400}

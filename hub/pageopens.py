# pyright: strict
"""Page opens (task 2436, step 8): which Beacon pages he actually opens, counted per page and day.

The audit could not say which pages are used: Caddy logs nothing and the hub logged no GETs. The hub now counts every
page load (a page's HTML, 200 or 304), never its API calls, scripts or pictures, and never a headless browser (the
layout check, the UI reviewer, screenshots). The counts decide what goes on top of a page or the nav, never which page
is removed (his words, 2026-12-12: "don't remove pages from Beacon").

GET /api/page-opens?days=14   {days: [...], pages: [{page, opens, last_day}], total}
"""
import datetime
import logging
import time
from typing import Any

log = logging.getLogger('beacon.pageopens')

SCHEMA = """
CREATE TABLE IF NOT EXISTS page_opens (
  day TEXT NOT NULL,      -- local date, YYYY-MM-DD
  page TEXT NOT NULL,     -- the path he opened (/decisions, /inbox, /)
  opens INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, page)
);
"""
BOTS = ('headless', 'playwright', 'puppeteer', 'lighthouse', 'bot', 'curl', 'python', 'wget')
KEEP_DAYS = 400


def by_person(agent: str) -> bool:
    """A person's browser, not a check's or a script's."""
    a = (agent or '').lower()
    return bool(a) and not any(b in a for b in BOTS)


class PageOpens:
    def __init__(self, store: Any):
        self.store: Any = store
        with store.connect() as con:
            con.executescript(SCHEMA)

    def day(self, now: float) -> str:
        return datetime.datetime.fromtimestamp(now, self.store.tz).date().isoformat()

    def count(self, page: str, agent: str = '', now: float | None = None) -> bool:
        """One open of `page`; a failure only loses the count, never the page."""
        if not by_person(agent):
            return False
        page = (page or '/').rstrip('/') or '/'
        try:
            with self.store.connect() as con:
                con.execute('INSERT INTO page_opens (day, page, opens) VALUES (?, ?, 1) '
                            'ON CONFLICT(day, page) DO UPDATE SET opens = opens + 1', (self.day(now or time.time()), page[:120]))
        except Exception:  # counting must never break a page load
            log.exception('counting an open of %s failed', page)
            return False
        return True

    def view(self, days: int = 14, now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        days = max(1, min(int(days), KEEP_DAYS))
        since = self.day(now - (days - 1) * 86400)
        with self.store.connect() as con:
            rows: list[tuple[str, str, int]] = [(r[0], r[1], int(r[2])) for r in con.execute(
                'SELECT day, page, opens FROM page_opens WHERE day >= ? ORDER BY day', (since,))]
            con.execute('DELETE FROM page_opens WHERE day < ?', (self.day(now - KEEP_DAYS * 86400),))
        opens: dict[str, int] = {}
        last: dict[str, str] = {}
        per_day: dict[str, int] = {}
        for day, page, n in rows:
            opens[page] = opens.get(page, 0) + n
            last[page] = max(last.get(page, day), day)
            per_day[day] = per_day.get(day, 0) + n
        pages = [{'page': p, 'opens': n, 'last_day': last[p]} for p, n in sorted(opens.items(), key=lambda x: (-x[1], x[0]))]
        return {'since': since, 'total': sum(per_day.values()),
                'days': [{'day': d, 'opens': n} for d, n in sorted(per_day.items())], 'pages': pages}

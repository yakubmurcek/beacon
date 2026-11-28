# pyright: strict
"""New Steam hits and the closest Roblox game for each, for Labs (`steam_hits`) and GET /api/steamhits.

The bet behind it (task 2071, 2026-11-28): in the studio's Roblox research the copies that won were simple
Steam hits copied within 0-3 days (median winning copy ~50K CCU), so the edge is hearing about a new hit
before Roblox has a copy. scripts/steam_hits.py (a timer on the home server) builds the list from Steam's
public charts and Roblox search, POSTs it here and pings when a new open one shows up.

POST /api/steamhits (TASKS_TOKEN): the checker's snapshot, stored as is.
GET  /api/steamhits: {"at": epoch | null, "games": [...], "error": str | None} (see scripts/steam_hits.py).
"""
import json
import time
from typing import Any, cast

SCHEMA = 'CREATE TABLE IF NOT EXISTS steamhits_snapshot (id INTEGER PRIMARY KEY CHECK (id = 1), at REAL, data TEXT)'


class SteamHits:
    def __init__(self, store: Any) -> None:
        self.store = store
        with store.connect() as con:
            con.execute(SCHEMA)

    def save(self, body: object) -> dict[str, Any]:
        snap = cast(dict[str, Any], body) if isinstance(body, dict) else None
        if snap is None or not isinstance(snap.get('games'), list):
            raise ValueError('expected {"games": [...]}')
        games: list[Any] = snap['games']
        at = float(snap.get('at') or time.time())
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO steamhits_snapshot(id, at, data) VALUES (1, ?, ?)',
                        (at, json.dumps({**snap, 'at': at})))
        return {'ok': True, 'games': len(games)}

    def view(self) -> dict[str, Any]:
        with self.store.connect() as con:
            r = con.execute('SELECT data FROM steamhits_snapshot WHERE id = 1').fetchone()
        return json.loads(r['data']) if r else {'at': None, 'games': [], 'error': None}

    def items(self) -> dict[str, Any]:
        """The Labs list: indie games only, open gaps first, then by Steam players now."""
        v = self.view()
        games: list[dict[str, Any]] = v['games']
        shown = sorted((g for g in games if g.get('indie')), key=lambda g: (not g.get('open'), -int(g.get('ccu') or 0)))
        items: list[dict[str, str]] = []
        for g in shown[:15]:
            rb: dict[str, Any] = g.get('roblox') or {}
            visits = f", {int(rb['visits']):,} visits" if rb.get('visits') else ''
            kind = 'Roblox copy' if rb.get('how') == 'name' else 'similar Roblox game'
            near = (f"{kind}: {rb.get('name', '?')} ({int(rb.get('playing') or 0):,} playing{visits})" if rb
                    else 'no similar Roblox game found')
            if g.get('relaunch'):
                near += ' · an early-access game reaching 1.0, not new'
            elif g.get('blocked'):
                near += ' · not allowed on Roblox (' + ', '.join(g['blocked']) + ')'
            items.append({'title': str(g.get('name') or '?'),
                          'sub': f"{int(g.get('ccu') or 0):,} playing on Steam, out {g.get('age_days', '?')} days · {near}",
                          'tone': 'good' if g.get('open') else ''})
        return {'kind': 'items', 'items': items, 'count': len(items),
                'open': sum(bool(g.get('open')) for g in games), 'at': v['at'], 'error': v.get('error')}

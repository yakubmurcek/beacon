# pyright: strict
"""The X feed for the TV wall: on-niche posts from the accounts he picked, for GET /api/xfeed and Labs `x_feed`.

scripts/x_feed.py (a timer on the home server) fetches the accounts' newest posts through Apify, keeps the ones a
Haiku pass calls on-niche (AI and model releases, building, SaaS and app business, sales, outreach; never sports
or politics) and POSTs the list here. The wall (beacon-tv) reads GET /api/xfeed and rotates the posts.

POST /api/xfeed (TASKS_TOKEN): {"at", "status", "posts": [...], "error"}, stored as is.
GET  /api/xfeed: the same, or {"at": None, "status": "never run", "posts": [], "error": None}.
A post: {"id", "url", "text", "name", "handle", "avatar", "photo" (a video's still when "video"), "video", "verified",
"at" (epoch), "replies", "reposts", "likes", "views", "topic" ("ai" | "business")}.
"""
import json
import time
from typing import Any, cast

SCHEMA = 'CREATE TABLE IF NOT EXISTS xfeed_snapshot (id INTEGER PRIMARY KEY CHECK (id = 1), at REAL, data TEXT)'
EMPTY: dict[str, Any] = {'at': None, 'status': 'never run', 'posts': [], 'error': None}


class XFeed:
    def __init__(self, store: Any) -> None:
        self.store = store
        with store.connect() as con:
            con.execute(SCHEMA)

    def save(self, body: object) -> dict[str, Any]:
        snap = cast(dict[str, Any], body) if isinstance(body, dict) else None
        if snap is None or not isinstance(snap.get('posts'), list):
            raise ValueError('expected {"posts": [...]}')
        posts: list[Any] = [p for p in cast(list[Any], snap['posts']) if isinstance(p, dict)]
        try:
            at = float(snap.get('at') or time.time())
        except (TypeError, ValueError) as e:
            raise ValueError('at must be a number') from e
        snap = cast(dict[str, Any], {**snap, 'posts': posts})
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO xfeed_snapshot(id, at, data) VALUES (1, ?, ?)',
                        (at, json.dumps({**snap, 'at': at})))
        return {'ok': True, 'posts': len(posts)}

    def view(self) -> dict[str, Any]:
        with self.store.connect() as con:
            r = con.execute('SELECT data FROM xfeed_snapshot WHERE id = 1').fetchone()
        return json.loads(r['data']) if r else dict(EMPTY)

    def items(self) -> dict[str, Any]:
        """The Labs list: newest first, each with who posted it and its topic."""
        v = self.view()
        posts: list[dict[str, Any]] = v.get('posts') or []
        items: list[dict[str, str]] = []
        for p in posts[:15]:
            text = ' '.join(str(p.get('text') or '').split())
            items.append({'title': text[:117] + '…' if len(text) > 118 else text,
                          'sub': f"{p.get('name') or '?'} (@{p.get('handle') or '?'}) · "
                                 f"{'AI' if p.get('topic') == 'ai' else 'business'}",
                          'tone': 'good' if p.get('topic') == 'business' else ''})
        return {'kind': 'items', 'items': items, 'count': len(items), 'at': v.get('at'),
                'status': v.get('status'), 'error': v.get('error')}

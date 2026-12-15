# pyright: strict
"""Where his data lives, disk by disk: the Storage tab on Machines (`/api/storage`, Labs `storage`).

A hand-measured map: someone walks every disk's file list, sorts the bytes into kinds and writes the result into one
JSON file (settings `storage.file`, a path under `paths.brain` unless absolute). That file is the one copy of what is
on each disk; this module only reads it again when it changes. Empty setting or no file = the tab says so.

What can be read live is not trusted to the hand map (2026-12-15: a vault rescue put 0.9 TB on two USB disks and the
tab still showed their old free space). A disk with `live: {machine, mount}` gets its free space now from that
machine's collector (hub/machines.py; USB disks are reported too) as `now: {free, size}` in GB, and a `drift` line
when the map's free space is off by more than DRIFT_GB; the view counts those in `drifted`, the page says it loudly.

The file's shape (every key optional): measured, headline, lead, stats [{value, label, tone}], kinds {key: {label,
color}}, disks [{icon, name, sub, gb, warn, parts [[kind, gb, label?]]}], plan [{icon, name, now, to, why, copies,
done}], overlap, old_backups, growth, cards, mac, next [{who, text, question}], table {head, rows}, sources; a disk may
also name `live` {machine, mount}.
"""
import json
import os
from collections.abc import Callable
from typing import Any, cast

from settings import CONFIG

Doc = dict[str, Any]
Live = Callable[[], dict[str, dict[str, Any]]]  # {machine: {online, disks: plain_disks() rows}}

DRIFT_GB = 20  # the map's free space this far from the disk's own = the map is out of date for that disk


def brain() -> str:
    """The brain checkout, settings `paths.brain`."""
    return os.path.expanduser(str(cast(dict[str, Any], CONFIG.get('paths') or {}).get('brain') or ''))


def path() -> str | None:
    """The map's file from settings `storage.file`: absolute, ~, or relative to the brain checkout."""
    name = str(cast(dict[str, Any], CONFIG.get('storage') or {}).get('file') or '')
    if not name:
        return None
    name = os.path.expanduser(name)
    return name if os.path.isabs(name) else os.path.join(brain(), name)


def as_list(v: object) -> list[Any]:
    return cast(list[Any], v) if isinstance(v, list) else []


def gb_text(gb: float) -> str:
    return f'{gb / 1000:.1f} TB' if gb >= 1000 else f'{gb:.0f} GB'


def free_gb(disk: Doc) -> float:
    """The map's free space on a disk: its `free` parts added up."""
    return sum(float(cast(list[Any], x)[1]) for x in as_list(disk.get('parts'))
               if isinstance(x, list) and len(cast(list[Any], x)) >= 2 and cast(list[Any], x)[0] == 'free')


def overlay(disk: Doc, machines: dict[str, dict[str, Any]]) -> Doc:
    """A map disk with its live free space (`now`), a `drift` line when the map is off, or `live_note` when it can't
    be read now (machine offline, disk unplugged). A disk without `live` comes back as it is."""
    want = disk.get('live')
    if not isinstance(want, dict):
        return disk
    want = cast(dict[str, Any], want)
    name, mount = str(want.get('machine') or ''), str(want.get('mount') or '')
    m = machines.get(name)
    if not m or not m.get('online'):
        return {**disk, 'now': None, 'live_note': f'{name} is offline: free space not read now'}
    rows = [cast(Doc, d) for d in as_list(m.get('disks')) if isinstance(d, dict)]
    row = next((d for d in rows if d.get('mount') == mount), None)
    if row is None:
        return {**disk, 'now': None, 'live_note': f'not plugged into {name} now'}
    now = {'free': round(float(row.get('free') or 0) / 1e9), 'size': round(float(row.get('size') or 0) / 1e9)}
    out = {**disk, 'now': now}
    mapped = free_gb(disk)
    if abs(now['free'] - mapped) > DRIFT_GB:
        out['drift'] = f"{gb_text(now['free'])} free now; the map says {gb_text(mapped)}"
    return out


class Storage:
    def __init__(self, file: str | None = None, live: Live | None = None):
        self.file = file
        self.live = live  # the machines' disks now; None = the map alone
        self._doc: Doc | None = None
        self._key: tuple[str, float] | None = None
        self._err = ''

    def read(self) -> tuple[Doc | None, str]:
        """The map, read again only when the file changed; (None, why) when there is none."""
        f = self.file or path()
        if not f:
            return None, 'No storage map set up (settings storage.file).'
        try:
            key = (f, os.stat(f).st_mtime)
        except OSError:
            return None, f'The storage map file is missing: {os.path.basename(f)}'
        if key != self._key:
            try:
                with open(f, encoding='utf-8') as fh:
                    doc: object = json.load(fh)
                ok = isinstance(doc, dict)
                self._doc, self._err = (cast(Doc, doc), '') if ok else (None, 'The storage map is not a JSON object.')
            except (OSError, ValueError) as e:
                self._doc, self._err = None, f'The storage map does not read: {e}'
            self._key = key
        return self._doc, self._err

    def machines(self) -> dict[str, dict[str, Any]]:
        if not self.live:
            return {}
        try:
            return self.live()
        except Exception:  # the machines view failing must not take the map down with it
            return {}

    def current(self) -> tuple[Doc | None, str]:
        """The map with every `live` disk's free space read now (see overlay)."""
        doc, err = self.read()
        if doc is None:
            return None, err
        machines = self.machines()
        disks = [overlay(cast(Doc, d), machines) if isinstance(d, dict) else d for d in as_list(doc.get('disks'))]
        return {**doc, 'disks': disks, 'drifted': sum(1 for d in disks if isinstance(d, dict) and cast(Doc, d).get('drift'))}, ''

    def view(self) -> Doc:
        """GET /api/storage: the map, its live disks read now, or {error} for the tab's empty state."""
        doc, err = self.current()
        return {'map': doc} if doc is not None else {'map': None, 'error': err}

    def items(self) -> dict[str, Any]:
        """Labs `storage`: one row per disk with its size, what fills it and what is free."""
        doc, err = self.current()
        if doc is None:
            return {'kind': 'items', 'count': 0, 'items': [], 'note': err}
        kinds = cast(dict[str, Any], doc.get('kinds') or {})
        rows: list[dict[str, Any]] = []
        for d in as_list(doc.get('disks')):
            if not isinstance(d, dict):
                continue
            disk = cast(dict[str, Any], d)
            parts = [cast(list[Any], x) for x in as_list(disk.get('parts'))
                     if isinstance(x, list) and len(cast(list[Any], x)) >= 2]
            now = disk.get('now')
            free = float(cast(Doc, now)['free']) if isinstance(now, dict) else free_gb(disk)
            fill = sorted((x for x in parts if x[0] != 'free'), key=lambda x: -float(x[1]))
            what = ', '.join(f"{x[2] if len(x) > 2 else cast(dict[str, Any], kinds.get(x[0]) or {}).get('label', x[0])} "
                             f'{gb_text(float(x[1]))}' for x in fill[:3])
            rows.append({'icon': disk.get('icon') or '💽', 'title': disk.get('name') or '',
                         'sub': f"{disk.get('sub') or ''} · {gb_text(free)} free{' now' if now else ''}",
                         'note': ' · '.join(x for x in (str(disk.get('drift') or ''), what) if x),
                         'tone': 'warn' if disk.get('warn') or disk.get('drift') else 'good'})
        return {'kind': 'items', 'count': len(rows), 'items': rows, 'note': f"measured {doc.get('measured') or '?'}"}

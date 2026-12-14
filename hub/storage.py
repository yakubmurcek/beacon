# pyright: strict
"""Where his data lives, disk by disk: the Storage tab on Machines (`/api/storage`, Labs `storage`).

A hand-measured map, not a live read: someone walks every disk's file list, sorts the bytes into kinds and writes the
result into one JSON file (settings `storage.file`, a path under `paths.brain` unless absolute). That file is the one
copy of the numbers; this module only reads it again when it changes and hands it to the page as it is. Empty
setting or no file = the tab says so.

The file's shape (every key optional): measured, headline, lead, stats [{value, label, tone}], kinds {key: {label,
color}}, disks [{icon, name, sub, gb, warn, parts [[kind, gb, label?]]}], plan [{icon, name, now, to, why, copies,
done}], overlap, old_backups, growth, cards, mac, next [{who, text, question}], table {head, rows}, sources.
"""
import json
import os
from typing import Any, cast

from settings import CONFIG

Doc = dict[str, Any]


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


class Storage:
    def __init__(self, file: str | None = None):
        self.file = file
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

    def view(self) -> Doc:
        """GET /api/storage: the map as written, or {error} for the tab's empty state."""
        doc, err = self.read()
        return {'map': doc} if doc is not None else {'map': None, 'error': err}

    def items(self) -> dict[str, Any]:
        """Labs `storage`: one row per disk with its size, what fills it and what is free."""
        doc, err = self.read()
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
            free = sum(float(x[1]) for x in parts if x[0] == 'free')
            fill = sorted((x for x in parts if x[0] != 'free'), key=lambda x: -float(x[1]))
            what = ', '.join(f"{x[2] if len(x) > 2 else cast(dict[str, Any], kinds.get(x[0]) or {}).get('label', x[0])} "
                             f'{gb_text(float(x[1]))}' for x in fill[:3])
            rows.append({'icon': disk.get('icon') or '💽', 'title': disk.get('name') or '',
                         'sub': f"{disk.get('sub') or ''} · {gb_text(free)} free", 'note': what,
                         'tone': 'warn' if disk.get('warn') else 'good'})
        return {'kind': 'items', 'count': len(rows), 'items': rows, 'note': f"measured {doc.get('measured') or '?'}"}

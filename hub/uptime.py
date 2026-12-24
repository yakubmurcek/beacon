# pyright: strict
"""Each always-on machine's uptime and outages, shown on its Machines card.

The box that probes a machine keeps its outage log (the owner's uptime-watch); settings `uptime_commands`
name, per machine, the command that prints it as JSON:
  {uptime: {7d, 30d}, uptime_unplanned: {7d, 30d}, outages: [{start, end, minutes, kind, note}], down_now}
The hub reads it live and keeps no copy. A command can take seconds (an ssh hop), so the page never waits:
get() answers from the last read and refreshes in the background once it is older than MAX_AGE.
"""
import json
import logging
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any, cast

from settings import CONFIG

log = logging.getLogger('beacon.uptime')

MAX_AGE = 120
TIMEOUT = 15
SHOWN = 5  # outages listed on a card, newest first
OUTAGE_KEYS = ('start', 'end', 'minutes', 'kind', 'note')

Summary = dict[str, Any]


def commands() -> dict[str, list[str]]:
    raw: dict[str, Any] = CONFIG.get('uptime_commands') or {}
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        if not k.startswith('_') and isinstance(v, list):
            parts: list[Any] = cast(list[Any], v)
            out[k] = [str(x) for x in parts]
    return out


def read(cmd: list[str]) -> Summary:
    """The command's summary trimmed for a card, or {'error': ...} when it fails."""
    try:
        d: dict[str, Any] = json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT,
                                                      check=True).stdout)
        out: Summary = {'uptime': d['uptime'], 'uptime_unplanned': d['uptime_unplanned']}
    except Exception as e:  # a down prober or a bad log must not break the page
        log.warning('uptime command failed: %s: %s', ' '.join(cmd), e)
        return {'error': 'outage log unreadable'}
    listed: list[Any] = d.get('outages') or []
    rows: list[dict[str, Any]] = [o for o in listed if isinstance(o, dict)]
    out['down_now'] = bool(d.get('down_now'))
    out['probed_since'] = d.get('probed_since') or ''
    out['outages'] = [{k: o.get(k) for k in OUTAGE_KEYS} for o in reversed(rows)][:SHOWN]
    out['outages_30d'] = len(rows)
    out['days'] = d.get('days') or []
    return out


class Uptime:
    def __init__(self, run: Callable[[list[str]], Summary] = read) -> None:
        self.run = run
        self.cache: dict[str, tuple[float, Summary]] = {}  # machine -> (read at, summary)
        self.busy: set[str] = set()
        self.lock = threading.Lock()

    def get(self, machine: str, wait: bool = False) -> Summary | None:
        cmd = commands().get(machine)
        if not cmd:
            return None
        at, val = self.cache.get(machine, (0.0, None))
        if time.time() - at > MAX_AGE:
            with self.lock:
                start = machine not in self.busy
                self.busy.add(machine)
            if start:
                job = threading.Thread(target=self._refresh, args=(machine, cmd), daemon=True)
                job.start()
                if wait:
                    job.join(TIMEOUT + 1)
                    val = self.cache.get(machine, (0.0, None))[1]
        return val

    def warm(self) -> None:
        """Read every machine's log in the background at start, so the first page already has them."""
        for machine in commands():
            self.get(machine)

    def _refresh(self, machine: str, cmd: list[str]) -> None:
        try:
            self.cache[machine] = (time.time(), self.run(cmd))
        finally:
            with self.lock:
                self.busy.discard(machine)

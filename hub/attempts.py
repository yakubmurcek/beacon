# pyright: strict
"""Trying again, once for every job: which errors deserve it, how long to wait, when to stop. hub/repair.py runs every
job of the workflow registry through it; a job gets it from one line there (`repair = { retry = … }`), with no code of its
own. Pure rules, no state and no clock, so anything else in the hub that calls out may use them too.

  retry = true         the usual pauses (WAITS)
  retry = [10, 60]     its own pauses in minutes, each longer than the one before, at most MOST of them
  no retry             running it twice is not known to be harmless: never tried again by itself"""
import re
from collections.abc import Iterable, Sequence
from email.utils import parsedate_to_datetime
from typing import Any, cast

WAITS = (5 * 60, 20 * 60)  # the pause before each plain retry; when they are used up it is not tried again
MOST = 3                   # no job gets more plain retries than this, whatever its line says
LONGEST = 6 * 3600         # ...nor a longer pause of its own
ASKED_MAX = 2 * 3600       # a service that asks for a longer wait than this: he hears at once, nobody waits in silence
FAR = 30 * 86400           # the longest wait believed at all: the number comes from a log, so it may be any nonsense

# Causes that pass by themselves (hub/jobruns.py CAUSES sentences). Everything else would fail the same way again: a
# refused login, a bad request, a missing program, and also an error nobody knows, which is looked at, not repeated.
PASSING = frozenset({
    'It had no network connection.',
    'The service it talks to did not answer.',
    'It took too long and was stopped.',
    'The outside service had an error of its own.',
    'The outside service said it was asked too often.',
    'The machine ran out of memory.',
    'What it asks for is not published yet.',
})
_ASKED = re.compile(r'retry[-_ ]after["\']?\s*[:=]?\s*["\']?(\d+|\w{3}, \d\d \w{3} \d{4} [\d:]{8} GMT)', re.I)


def waits(setting: object) -> tuple[int, ...]:
    """The pauses in seconds a registry line allows. A line that is not understood allows none."""
    if setting is True:
        return WAITS
    if not isinstance(setting, list):
        return ()
    said = cast(list[Any], setting)
    if not 0 < len(said) <= MOST or not all(type(m) is int and 0 < m * 60 <= LONGEST for m in said):
        return ()
    return tuple(m * 60 for m in said) if said == sorted(set(said)) else ()


def asked(text: str, now: float) -> float:
    """The seconds a service asked to be left alone for (the last Retry-After in the text, seconds or a date), or 0."""
    said = cast(list[str], _ASKED.findall(text))
    if not said:
        return 0
    try:
        wait = float(said[-1]) if said[-1].isdigit() else parsedate_to_datetime(said[-1]).timestamp() - now
        return min(max(0.0, wait), float(FAR))
    except (ValueError, OverflowError):
        return 0


def pause(allowed: Sequence[int], tried: int, text: str = '', now: float = 0) -> float | None:
    """How long to wait before the next plain retry, or None when there is no next one."""
    if tried >= len(allowed):
        return None
    own, said = float(allowed[tried]), asked(text, now)
    return None if said > max(own, ASKED_MAX) else max(own, said)


def spent(runs: Iterable[dict[str, Any]], worst: float) -> float:
    """What these runs cost. One that has not said yet, or never did, counts as the most it could have cost."""
    return sum(worst if r.get('usd') is None else float(r['usd']) for r in runs)

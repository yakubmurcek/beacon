# pyright: strict
"""Each firm's mail thread told as a short story for its card (2026-12-15: the same "They: Re: <role>" subject line
five times "brings no valuable information"; the owner wants "they asked you to update CV → I sent it → they asked
location").

A card's mails (oldest first, their own words: no quotes, no signature) go to a cheap model, which answers with
2-6 short steps, each tied to one mail, and, when the last mail is theirs and asks something, what to answer.
The answer is kept in a JSON file per thread and its mails; a new mail asks again. Until it is there, or when the
model is missing, over its cap or answers nonsense, the card shows the plain subject lines.

The model runs in the hub (hub/server.py calls start()): `claude -p` with Haiku on his subscription, like
hub/titles.py, batched (up to BATCH threads per call) in a background thread, at most DAILY_CALLS calls a day.
"""
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol, cast

log = logging.getLogger('beacon.jobsearch.story')

BATCH = 6
MAILS = 10  # the newest this many mails of a thread go to the model
DAILY_CALLS = int(os.environ.get('MAIL_STORY_DAILY_CALLS', '40'))

Mail = dict[str, Any]
Told = dict[str, Any]  # {'steps': [[mail index, text]], 'answer': str, 'at': unix time}
Model = Callable[[str], Any]

PROMPT = '''Below are email threads between {owner} (a developer looking for a job, "YOU") and a company or
recruiter ("THEM"). For each thread, tell the story in 2 to 6 short steps, oldest first, so he gets it at a
glance: who did what, in plain English, 3 to 9 words each, starting with "They" or "You", naming the real thing
(the CV, a call, the salary, days in the office), never the subject line. Merge mails that say the same thing.
Good: "They asked you to update your CV", "You sent the updated CV", "They asked how often you could be in the
office", "They thanked you, nothing to answer". Each step names the number of the mail it comes from, and the
last step always tells the last mail.
Then "answer": only when the LAST mail is THEM and asks him something, say what to answer in 3 to 10 words
starting with a verb ("Tell them which office days work for you"); otherwise "".
Czech mails: still answer in English.
Reply with JSON only: {{"1": {{"steps": [{{"mail": 1, "text": "..."}}], "answer": "..."}}, "2": ...}}

{items}'''


class Bodies(Protocol):
    def bodies(self, ids: list[Any]) -> dict[int, str]: ...


def as_dict(x: object) -> dict[str, Any]:
    return cast(dict[str, Any], x) if isinstance(x, dict) else {}


def as_list(x: object) -> list[Any]:
    return cast(list[Any], x) if isinstance(x, list) else []


def default_path() -> str:
    explicit = os.environ.get('JOB_SEARCH_MAIL_STORY')
    if explicit is not None:
        return explicit
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    db = os.environ.get('USAGE_DB') or os.path.join(root, 'data', 'usage.db')
    return os.path.join(os.path.dirname(db), 'mail-stories.json')


def key_of(firm: str, mails: list[Mail]) -> str:
    """Per firm, its mails and the prompt: a new mail or a reworded prompt asks the model again."""
    raw = PROMPT + '\0' + firm + '\0' + ','.join(str(m.get('id')) for m in mails)
    return hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()[:20]


def tidy(text: object, most: int = 90) -> str:
    t = re.sub(r'\s+', ' ', str(text or '')).strip().strip('"\'').rstrip('.').strip()
    return t[:most].rsplit(' ', 1)[0] + '…' if len(t) > most else t


def parse(got: object, n: int) -> Told | None:
    """The model's answer for one thread of n mails -> {'steps': [[mail index 0..n-1, text]], 'answer'}, or None."""
    one = as_dict(got)
    steps: list[list[Any]] = []
    for s in as_list(one.get('steps'))[:6]:
        step = as_dict(s)
        try:
            i = int(step.get('mail') or 0) - 1
        except (TypeError, ValueError):
            continue
        text = tidy(step.get('text'))
        if 0 <= i < n and len(text) >= 3:
            steps.append([i, text])
    return {'steps': steps, 'answer': tidy(one.get('answer'))} if steps else None


class Story:
    def __init__(self, path: str, model: Model, owner: str = 'the owner', background: bool = True):
        self.path, self.model, self.owner = path, model, owner
        self.lock = threading.Lock()
        self.pending: dict[str, tuple[str, list[Mail]]] = {}
        self.calls: list[float] = []
        self.cache: dict[str, Told] = self.load()
        if background:
            threading.Thread(target=self.loop, daemon=True, name='mail-story').start()

    def load(self) -> dict[str, Told]:
        try:
            with open(self.path, encoding='utf-8') as f:
                return as_dict(json.load(f))
        except (OSError, ValueError):
            return {}

    def watched(self) -> list[str]:
        return [self.path] if self.path else []

    def get(self, firm: str, mails: list[Mail], box: Bodies) -> Told | None:
        """The story of these mails, or None (then queued for the model). `box` reads the bodies (Mailbox)."""
        mails = mails[-MAILS:]
        k = key_of(firm, mails)
        with self.lock:
            hit = self.cache.get(k)
            if hit is None and k not in self.pending:
                bodies = box.bodies([m.get('id') for m in mails])
                self.pending[k] = (firm, [dict(m, body=bodies.get(m.get('id') or 0, '')) for m in mails])
        return hit

    def budget_left(self) -> bool:
        now = time.time()
        self.calls = [t for t in self.calls if now - t < 86400]
        return len(self.calls) < DAILY_CALLS

    def run_once(self) -> int:
        with self.lock:
            batch = list(self.pending.items())[:BATCH]
        if not batch or not self.budget_left():
            return 0
        self.calls.append(time.time())
        items: list[str] = []
        for t, (_k, (firm, mails)) in enumerate(batch):
            lines = [f'Thread {t + 1} ({firm}):']
            for i, m in enumerate(mails):
                who = 'YOU' if m['mine'] else 'THEM'
                lines.append(f"  mail {i + 1}, {str(m['when'])[:10]}, {who}: {m['subject']} | {m['body']}")
            items.append('\n'.join(lines))
        got = as_dict(self.model(PROMPT.format(owner=self.owner, items='\n\n'.join(items))))
        done = 0
        with self.lock:
            for t, (k, (_firm, mails)) in enumerate(batch):
                told = parse(got.get(str(t + 1)), len(mails))
                if told:
                    self.cache[k] = dict(told, at=round(time.time()))
                    done += 1
                self.pending.pop(k, None)  # a failed one comes back the next time the cards are built
            if done:
                self.save()
        return done

    def save(self) -> None:
        if not self.path:
            return
        folder = os.path.dirname(self.path) or '.'
        os.makedirs(folder, exist_ok=True)
        keep = dict(sorted(self.cache.items(), key=lambda kv: kv[1].get('at', 0))[-500:])
        fd, tmp = tempfile.mkstemp(dir=folder, suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(keep, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)  # the cards watch this file: a new story rebuilds them

    def loop(self) -> None:
        while True:
            try:
                while self.run_once():
                    time.sleep(2)
            except Exception:  # a bad batch must not stop the thread; the cards keep subject lines
                log.exception('mail story')
            time.sleep(20)


RUNNING: list[Story] = []  # the hub's Story; none (tests, scripts): cards show subject lines


def start(model: Model, owner: str) -> Story:
    RUNNING[:] = [Story(default_path(), model, owner)]
    return RUNNING[0]


def shared() -> Story | None:
    return RUNNING[0] if RUNNING else None

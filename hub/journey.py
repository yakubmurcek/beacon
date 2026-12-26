# pyright: strict
"""One agent task from his ask to live, step by step (http://beacon/journey): who did each step (you, an AI, plain
code), when, and how long it waited for whom.

Nothing here is typed by hand and no model is called. Every step is read from what the work left behind:
  - the task's notes: the router's choice, the pickup, the hand-off to the merge gate, the gate's no, how it closed;
  - his questions on the task: asked and answered at (hub/questions.py);
  - the run's own session: its minutes and actions (hub/store.py);
  - its pull request on GitHub: checks, size, merged at. GitHub takes a second, so a page never waits for it: the
    first look shows the rest and says `github: "reading"`, the next one has it.

  GET /api/journey        who works on what now, what waits on him, the latest journeys, the limits, and which task the
                          page opens on (`open`): the one an agent works on, else one that waits on him, else the last
  GET /api/journey/<id>   one task's journey

The limits (hub/guards.py) are read from the files that hold them each time the page asks.
"""
import datetime
import json
import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any, cast
from zoneinfo import ZoneInfo

import guards
import limits
import safety
from featuremap import unit_env, units_dir
from settings import OWNER_ID, OWNER_NAME, TIMEZONE
from tasks import IDEA_TAG, PICKUP

log = logging.getLogger('beacon.journey')
Obj = dict[str, Any]

YOU, AI, CODE, IDLE = 'you', 'ai', 'code', 'idle'
AGENT, ROUTER, SESSION = 'task-agent', 'task-router', 'Claude Code'
RECENT, RECENT_DAYS = 8, 30  # finished journeys on the page
WAITS = 6             # waiting tasks on the page; Decisions has them all
WAIT_MIN = 45 * 60    # nothing happened this long: the gap is a step of its own
LEG_GAP = 12 * 3600   # a wait this long starts the clock anew: "from ask to live" counts from the ask after it
SAME = 10 * 60        # his answer and his merge click this close are one act
OPEN_PR_AGE = 120     # an open pull request is read again after this
PR_MAX, DAY = 3, 86400

PR_URL = re.compile(r'https://github\.com/([\w.-]+/([\w.-]+))/pull/(\d+)')
RUN_NOTE = re.compile(r'\(session ([0-9a-f]{8})(?:, ([\w.-]+))?\)')
READY = re.compile(r'^🟢 Ready for the merge gate')
GATE_NO = re.compile(r'^⏳\s*Needs you: (?:merge https://|press Merge on )')
GATE_WHY = re.compile(r"(?:The merge gate can't|leaves it to you): (.+)", re.S)
LIVE = re.compile(r'(?:^(?:✅\s*)?(?:shipped|live)\b)|(?:\bis live\b)|(?:\bdeployed\b)', re.I)
REVIEWED = re.compile(r'\b(?:fresh|independent) review', re.I)
VOICE = re.compile(r'\bby voice\b', re.I)
STOPPED = re.compile(r"^⚠️ (?:The agent stopped without finishing: |The agent's run died|Agent skončil)")
HANDS_OVER = re.compile(r'👉|🟢|⏳|Built|PR ')
PR_QUERY = """query($o: String!, $r: String!, $n: Int!) { repository(owner: $o, name: $r) { pullRequest(number: $n) {
  title state createdAt mergedAt closedAt additions deletions changedFiles
  commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
    ... on CheckRun { conclusion } ... on StatusContext { state } } } } } } } } } }"""


def clock_of(iso: object) -> float | None:
    try:
        return datetime.datetime.fromisoformat(str(iso).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def sentence(text: str, n: int = 170) -> str:
    """The first sentence of a note without its addresses and marks, at most n characters."""
    s = re.sub(r'\(?https?://\S+', '', text)
    s = re.sub(r'[*`#]+', '', re.sub(r'\s+', ' ', s)).strip()
    m = re.search(r'[.!?](?=\s+[A-ZÁ-Ž])', s)
    s = s[:m.end()] if m else s
    s = s[:1].upper() + s[1:]
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0].rstrip(' ,;:') + '…'


def goal_of(body: str) -> str:
    """The first sentence under `## Goal`."""
    lines = iter((body or '').splitlines())
    if not any(re.fullmatch(r'##\s*Goal\s*', x) for x in lines):
        return ''
    para: list[str] = []
    for x in lines:  # the lines after the heading, up to the first gap
        if x.startswith('##') or (para and not x.strip()):
            break
        para += [x.strip()] if x.strip() else []
    return sentence(' '.join(para))


def gate_reason(text: str) -> str:
    """Why the gate left a merge to him, without file names: `it touches hub/server.py` -> `It changes the server`."""
    m = GATE_WHY.search(text)
    why = m.group(1) if m else ''
    if touched := re.search(r'touches (\S+)', why):
        return f'It changes {guards.area_of(touched.group(1))}. That part is yours to merge.'
    if 'too big' in why:
        return 'It is bigger than code may merge alone.'
    if 'test' in why:
        return 'It takes something out of a test, so a person has to look.'
    return 'This kind of change is yours to merge.'


def step(who: str, kind: str, at: float, short: str, title: str, detail: str = '', **more: Any) -> Obj:
    return {'who': who, 'kind': kind, 'at': at, 'until': None, 'short': short, 'title': title, 'detail': detail,
            'chips': [], 'note': '', **more}


class GitHub:
    """Pull requests as the timeline needs them, read behind the page; a merged or closed one is read once."""

    def __init__(self, run: Callable[..., Any] = subprocess.run):
        self.run = run
        self.got: dict[str, tuple[float, Obj]] = {}
        self.reading: set[str] = set()
        self.lock = threading.Lock()

    def pr(self, url: str) -> Obj | None:
        """What is known now; a read is started when there is nothing, or an open one is old."""
        at, pr = self.got.get(url, (0.0, None))
        if pr is None or (pr.get('state') == 'OPEN' and time.time() - at > OPEN_PR_AGE):
            with self.lock:
                start = url not in self.reading
                self.reading.add(url)
            if start:
                threading.Thread(target=self.read, args=(url,), daemon=True).start()
        return pr

    def read(self, url: str) -> None:
        m = PR_URL.match(url)
        try:
            owner, repo = (m.group(1) if m else '/').split('/')
            r = self.run(['gh', 'api', 'graphql', '-f', f'query={PR_QUERY}', '-f', f'o={owner}', '-f', f'r={repo}',
                          '-F', f'n={m.group(3) if m else 0}'], capture_output=True, text=True, timeout=30, check=False)
            raw = cast(Obj, json.loads(r.stdout or '{}'))
            self.got[url] = (time.time(), self.shape(cast(Obj, raw['data']['repository']['pullRequest'])))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
            log.warning('journey: %s not read: %s', url, type(e).__name__)
            old = self.got.get(url)
            self.got[url] = (time.time(), old[1] if old else {'state': 'OPEN', 'failed': True})
        finally:
            with self.lock:
                self.reading.discard(url)

    @staticmethod
    def shape(p: Obj) -> Obj:
        commits = cast(list[Obj], cast(Obj, p.get('commits') or {}).get('nodes') or [])
        roll = cast(Obj, (commits[0]['commit'].get('statusCheckRollup') if commits else None) or {})
        checks = cast(list[Obj], cast(Obj, roll.get('contexts') or {}).get('nodes') or [])
        said = [str(c.get('conclusion') or c.get('state') or '') for c in checks]
        return {'title': p.get('title'), 'state': p.get('state'), 'created': clock_of(p.get('createdAt')),
                'merged': clock_of(p.get('mergedAt')), 'closed': clock_of(p.get('closedAt')),
                'lines': int(p.get('additions') or 0) + int(p.get('deletions') or 0), 'files': p.get('changedFiles') or 0,
                'green': said.count('SUCCESS'), 'red': sum(x in ('FAILURE', 'TIMED_OUT', 'ERROR') for x in said)}


class Journey:
    def __init__(self, store: Any, tasks: Any, questions: Any, machines: Any = None, github: GitHub | None = None,
                 units: Callable[[], str] = units_dir):
        self.store, self.tasks, self.questions, self.machines = store, tasks, questions, machines
        self.github, self.units = github or GitHub(), units

    # ------------------------------------------------------------ one task

    def one(self, tid: int, light: bool = False) -> Obj | None:
        """The journey of a task; `light` leaves GitHub out (the list's little tracks)."""
        t = cast('Obj | None', self.tasks.get(tid))
        if t is None:
            return None
        now = time.time()
        asked = [q for q in cast(list[Obj], self.questions.list('all', task=tid)) if q['status'] != 'withdrawn']
        urls = [] if light else pr_urls(t)
        prs = {u: self.github.pr(u) for u in urls}
        steps = [ask_step(t), *self.note_steps(t), *question_steps(asked),
                 *[merge_step(t, u, p) for u, p in prs.items() if p and p.get('merged')]]
        steps = tidy(steps)
        gate_checks(steps, [p for p in prs.values() if p])
        close_up(steps, t, now)
        steps = with_waits(steps, t, now)
        for i, s in enumerate(steps):
            s['id'] = i
        return {'id': tid, 'title': t['title'], 'project': t['project'], 'status': t['status'], 'kind': kind_of(t),
                'steps': steps, 'sum': totals(steps, t, now), 'prs': urls,
                'parked': 'parked' in t['tags'],
                'github': github_state(list(prs.values()))}

    def note_steps(self, t: Obj) -> list[Obj]:
        live = {str(x['id']): x for m in self.store.live_now()['machines'] for x in m['sessions']}
        ids = {short_id(s['session_id']): str(s['session_id']) for s in t['sessions']}
        comments = cast(list[Obj], t['comments'])
        out: list[Obj] = []
        runs: set[str] = set()
        allowed, tries = guards.run_limits(), 0
        for i, c in enumerate(comments):
            text, author = str(c['text']), str(c['author'])
            if is_pickup(c):
                m = RUN_NOTE.search(text)
                sid, worker = (m.group(1), worker_no(m.group(2))) if m else ('', 1)
                runs.add(sid)
                tries += 1
                pick, work = self.run_steps(c, ids.get(sid, ''), worker, comments[i + 1:], live)
                work['meters'] = meters(work, tries, allowed, time.time())
                out += [pick, work]
            elif s := read_note(c):
                tries = 0 if s['who'] == YOU else tries  # his word starts the count anew
                out.append(s)
            elif author.startswith(SESSION) and PR_URL.search(text) and not runs:
                runs.add(short_id(author))  # the first version came from a chat of his, not from a worker
                out.append(self.chat_step(c, ids.get(short_id(author), ''), comments[i:], t['created_at']))
        return out

    def run_steps(self, c: Obj, session: str, worker: int, after: list[Obj],
                  live: dict[str, Obj]) -> tuple[Obj, Obj]:
        """A worker's pickup and the work after it."""
        of = worker_count(self.units())
        pick = step(CODE, 'pickup', c['at'], 'Picked up', 'A free worker takes it',
                    chips=[['👷', f'worker {worker} of {of}' if of else f'worker {worker}']])
        work = step(AI, 'work', c['at'] + 1, 'Builds', 'An AI builds it and tests it')
        self.measure(work, session, live)
        mine = [x for x in after if session and str(x['author']).endswith(short_id(session))]
        ends = [x['at'] for x in after if (x in mine and READY.match(x['text'])) or (x['author'] == AGENT and not is_pickup(x))]
        again = next((i for i, x in enumerate(after) if is_pickup(x)), len(after))
        stops = [x['at'] for x in after[:again] if x['author'] == AGENT and STOPPED.match(str(x['text']))]
        if ends and not work['running']:  # told stopped twice: a sweep took it for dead while it still worked
            last = stops[-1] if stops else ends[0]
            work['until'] = min(work['until'] or last, last)
        said = [str(x['text']) for x in mine]
        if any(REVIEWED.search(x) for x in said):
            work['chips'].append(['👀', 'read by a second AI'])
        plain = [x for x in said if not x.startswith(('🟢', '👉', '⏳'))]
        work['note'] = plain[-1][:1200] if plain else ''
        return pick, work

    def chat_step(self, c: Obj, session: str, after: list[Obj], asked: float) -> Obj:
        work = step(AI, 'work', c['at'], 'First version', 'An AI builds a first version', note=str(c['text'])[:1200])
        self.measure(work, session, {})
        ends = [x['at'] for x in after if READY.match(str(x['text'])) and x['author'] == c['author']]
        work['at'] = min(max(work['began'] or 0, asked + 1), c['at'])  # the chat files the task a little after it starts
        work['until'] = max([c['at'], *ends])
        return work

    def measure(self, work: Obj, session: str, live: dict[str, Obj]) -> None:
        """What the run's session logged: minutes at work, actions; and whether it still works."""
        got = cast(Obj, (self.store.session(None, session) if session else None) or {})
        running = (live.get(session) or {}).get('state') == 'working'
        work.update(running=running, began=got.get('start'), until=None if running else got.get('end'),
                    minutes=got.get('active_min'), actions=got.get('tools'), usd=got.get('cost'))
        if running:
            work['title'] = 'An AI is on it now'
        if work['actions']:
            work['chips'].append(['🔧', f"{work['actions']} actions"])

    # ------------------------------------------------------------ the page around it

    def board(self, now: float | None = None) -> Obj:
        now = now or time.time()
        picked = self.picked(now)
        done = self.picked(now, done=True)
        recent = [self.small(j) for tid in done[:RECENT] if (j := self.one(tid, light=True))]
        running = self.running()
        waits = self.waiting_tasks({r['id'] for r in running})
        first = [*[r['id'] for r in running[-1:]], *[w['id'] for w in waits], *done, *picked]
        return {'now': now, 'workers': worker_count(self.units()), 'running': running, 'queue': self.queued(),
                'waiting': {**self.questions.on_him(), 'team': len(self.waiting(picked))},
                'waits': waits[:WAITS], 'waits_all': len(waits), 'days': self.days(now), 'recent': recent,
                'open': next(iter(first), None),
                'guards': guards.view(self.gate_state(), self.units())}

    def labs(self) -> Obj:
        """The latest finished journeys as rows for a Labs card."""
        rows: list[Obj] = []
        for j in self.board()['recent']:
            by = {p['who']: p['minutes'] for p in j['sum']['parts']}
            sub = f"AI {by[AI]} min · you {by[YOU]} min · {j['sum']['minutes']} min in all"
            rows.append({'title': j['title'], 'sub': sub, 'tone': 'good'})
        return {'kind': 'items', 'items': rows, 'count': len(rows)}

    @staticmethod
    def small(j: Obj) -> Obj:
        return {**{k: j[k] for k in ('id', 'title', 'project', 'status', 'kind', 'sum')},
                'track': [s['who'] for s in j['steps'] if s['kind'] != 'wait'],
                'running': any(s.get('running') for s in j['steps'])}

    def picked(self, now: float, done: bool = False) -> list[int]:
        """The tasks a worker took lately, newest first; `done`: only finished ones, by when they closed."""
        sql = ('SELECT c.task_id, max(c.at) AS at, t.status, t.closed_at FROM task_comments c JOIN tasks t ON t.id = c.task_id '
               'WHERE c.author = ? AND c.text LIKE ? AND c.at > ? GROUP BY c.task_id ORDER BY at DESC')
        with self.store.connect() as con:
            rows = con.execute(sql, (AGENT, PICKUP + '%', now - RECENT_DAYS * DAY)).fetchall()
        if done:
            rows = sorted((r for r in rows if r['status'] == 'done'), key=lambda r: -(r['closed_at'] or 0))
        return [int(r['task_id']) for r in rows]

    def waiting(self, picked: list[int]) -> list[Obj]:
        """What the team itself asked him and he has not answered: questions of the router, the gate and the workers'
        runs (a card of a chat he drives himself is not the team's)."""
        with self.store.connect() as con:
            rows = con.execute('SELECT text FROM task_comments WHERE author = ? AND text LIKE ?',
                               (AGENT, PICKUP + '%')).fetchall()
        runs = {m.group(1) for r in rows if (m := RUN_NOTE.search(r['text']))}
        mine = set(picked)
        return [q for q in cast(list[Obj], self.questions.awake()) if q.get('task_id') in mine
                and (q.get('asked_by') in (AGENT, ROUTER) or short_id(q.get('asked_by')) in runs)]

    def waiting_tasks(self, busy: set[int]) -> list[Obj]:
        """The open tasks that wait for his answer, the newest question first, each with that question. One an agent
        works on right now (`busy`) is not stuck."""
        out: dict[int, Obj] = {}
        for q in sorted(cast(list[Obj], self.questions.awake()), key=lambda q: -q['created_at']):
            tid = q.get('task_id')
            t = cast('Obj | None', self.tasks.get(tid)) if tid and tid not in out and tid not in busy else None
            if t and t['status'] not in ('done', 'dropped'):
                out[t['id']] = {'id': t['id'], 'title': t['title'], 'kind': kind_of(t), 'since': q['created_at'],
                                'question': q['question'], 'question_id': q['id']}
        return list(out.values())

    def running(self) -> list[Obj]:
        """Every worker at work: its number, its task and since when."""
        live = {short_id(x['id']) for m in self.store.live_now()['machines'] for x in m['sessions']
                if x.get('state') == 'working'}
        out: list[Obj] = []
        for t in cast(list[Obj], self.tasks.list('doing', limit=2000)):
            mine = {short_id(s) for s in cast(list[str], t['sessions'])} & live  # a list's tasks carry bare ids
            notes = cast(list[Obj], self.tasks.get(t['id'])['comments']) if mine else []
            for c in reversed([c for c in notes if is_pickup(c)]):
                if (m := RUN_NOTE.search(c['text'])) and m.group(1) in mine:
                    out.append({'id': t['id'], 'title': t['title'], 'project': t['project'], 'kind': kind_of(t),
                                'worker': worker_no(m.group(2)), 'since': c['at']})
                    break
        return sorted(out, key=lambda r: r['since'])

    def queued(self) -> int:
        """Tasks handed to the agent that a worker may take now: not the ones held for a later day or minute."""
        waits = {'parked', 'needs-spec'}
        bodies = [str(t['body'] or '') for t in cast(list[Obj], self.tasks.list('todo', limit=5000))
                  if 'claude' in t['tags'] and not waits & set(t['tags'])]
        return len(bodies) - safety.for_later(bodies)

    def days(self, now: float) -> list[Obj]:
        """Agent tasks finished on each of the last 30 local days, today last."""
        tz = ZoneInfo(TIMEZONE)
        today = datetime.datetime.fromtimestamp(now, tz).date()
        out = {(today - datetime.timedelta(days=i)).isoformat(): 0 for i in range(RECENT_DAYS - 1, -1, -1)}
        with self.store.connect() as con:
            rows = con.execute("SELECT closed_at FROM tasks WHERE status = 'done' AND closed_at > ? AND id IN "
                               '(SELECT task_id FROM task_comments WHERE author = ? AND text LIKE ?)',
                               (now - (RECENT_DAYS + 1) * DAY, AGENT, PICKUP + '%')).fetchall()
        for r in rows:
            day = datetime.datetime.fromtimestamp(r['closed_at'], tz).date().isoformat()
            if day in out:
                out[day] += 1
        return [{'day': d, 'n': n} for d, n in out.items()]

    def gate_state(self) -> Obj:
        """The merge gate right now, in the words of the Jobs tab (hub/limits.py)."""
        gate, seen = self.machines.gate() if self.machines else (None, None)
        now = time.time()
        hour = datetime.datetime.fromtimestamp(now, ZoneInfo(TIMEZONE)).hour
        got = limits.merge_gate(hour, {'now': now, 'gate': gate, 'gate_seen': seen})
        return dict(got[0]) if got else {}


# ---------------------------------------------------------------- notes to steps

def short_id(session: object) -> str:
    """`Claude Code:ed1a4298-…` or `Claude Code ed1a4298` -> `ed1a4298`."""
    return re.split(r'[: ]', str(session))[-1][:8]


def worker_no(name: str | None) -> int:
    """`task-agent-4` -> 4, the first worker (`task-agent`) -> 1."""
    m = re.search(r'-(\d+)$', name or '')
    return int(m.group(1)) if m else 1


def worker_count(folder: str) -> int:
    """How many workers share the queue: n of `TASK_AGENT_SHARD=i/n` in the units systemd runs; 0 when unknown."""
    shards = [e['TASK_AGENT_SHARD'] for e in unit_env(folder).values() if '/' in e.get('TASK_AGENT_SHARD', '')]
    return max((int(x.split('/')[1]) for x in shards), default=0)


def is_pickup(c: Obj) -> bool:
    return c['author'] == AGENT and str(c['text']).startswith(PICKUP)


def pr_urls(t: Obj) -> list[str]:
    """The task's own pull requests: those of its repo that a note opens or hands over, oldest first."""
    found: dict[str, None] = {}
    for c in cast(list[Obj], t['comments']):
        if HANDS_OVER.match(str(c['text'])):
            for m in PR_URL.finditer(str(c['text'])):
                if m.group(2).lower() == str(t['project']).lower():
                    found[m.group(0)] = None
    return list(found)[-PR_MAX:]


def github_state(prs: list[Obj | None]) -> str:
    if any(p is None for p in prs):
        return 'reading'
    return 'failed' if any(p and p.get('failed') for p in prs) else 'read'


def ask_step(t: Obj) -> Obj:
    body = str(t.get('body') or '')
    if IDEA_TAG in t['tags']:
        return step(AI, 'ask', t['created_at'], 'Suggested', 'An AI suggests it', goal_of(body))
    tested = re.search(r'^##\s*Done[- ]?(?:test|when)', body, re.M | re.I)
    return step(YOU, 'ask', t['created_at'], 'You ask', 'You say what you want', goal_of(body),
                chips=[['🎯', 'with a test for “done”']] if tested else [])


def question_steps(asked: list[Obj]) -> list[Obj]:
    out: list[Obj] = []
    for q in asked:
        of_the_gate = q.get('asked_by') == AGENT and GATE_NO.match('⏳ Needs you: ' + str(q['question']))
        if not of_the_gate:  # that one is the gate's own step
            out.append(step(AI, 'question', q['created_at'], 'Asks you', 'It asks you one question', f"“{q['question']}”",
                            open=q['status'] == 'open', question_id=q['id']))
        if q['status'] == 'answered' and q.get('answered_at'):
            out.append(step(YOU, 'answer', q['answered_at'], 'You answer', 'You answer', f"“{sentence(str(q['answer']), 120)}”"))
    return out


def merge_step(t: Obj, url: str, pr: Obj) -> Obj:
    size = [['📄', f"{pr['files']} files"], ['✏️', f"{pr['lines']:,} lines"]] if pr.get('files') else []
    if any(c['author'] == AGENT and 'by itself' in c['text'] and url in [m.group(0) for m in PR_URL.finditer(c['text'])]
           for c in t['comments']):  # the whole address: pull/12 is also the start of pull/123
        return step(CODE, 'merge', pr['merged'], 'Merged', 'The gate merges it', chips=size)
    return step(YOU, 'merge', pr['merged'], 'You merge', 'You press Merge', chips=size)


def gate_checks(steps: list[Obj], prs: list[Obj]) -> None:
    """The last hand-off says what the gate had to see: how many checks were green on the pull request."""
    last = next((s for s in reversed(steps) if s['kind'] == 'ready'), None)
    pr = next((p for p in reversed(prs) if p.get('green') or p.get('red')), None)
    if last and pr:
        last['chips'].append(['🔴', f"{pr['red']} checks red"] if pr['red'] else ['✅', f"{pr['green']} checks green"])


def read_note(c: Obj) -> Obj | None:
    """The step one note stands for, None for a note that is only talk between agents."""
    text, author, at = str(c['text']), str(c['author']), float(c['at'])
    if author == ROUTER:
        return router_step(text, at)
    if author == AGENT:
        return agent_step(text, at)
    if author == OWNER_ID:
        return step(YOU, 'word', at, 'You add', 'You add a word', f'“{sentence(text)}”')
    if author.startswith(SESSION) and READY.match(text):
        return step(CODE, 'ready', at, 'Gate checks', 'The merge gate looks at it')
    if author.startswith(SESSION) and text.startswith(OWNER_NAME + ' '):
        said = text.split(':', 1)[1] if ':' in text[:60] else text
        return step(YOU, 'ask', at, 'You ask', 'You say what is still missing', sentence(said),
                    chips=[['🎙️', 'by voice']] if VOICE.search(text[:80]) else [])
    return None


def router_step(text: str, at: float) -> Obj | None:
    why = sentence(text.partition(':')[2])
    if text.startswith('🧭 To the agent'):
        return step(AI, 'route', at, 'AI decides', 'An AI decides who does it', why, chips=[['🤖', 'to the agent']])
    if text.startswith('🧭 Yours'):
        return step(AI, 'route', at, 'AI decides', 'An AI leaves it to you', why, chips=[['🙋', 'to you']])
    return None


def agent_step(text: str, at: float) -> Obj | None:
    if GATE_NO.match(text):
        return step(CODE, 'gate_no', at, 'Gate says no', 'The gate leaves the click to you', gate_reason(text))
    if STOPPED.match(text):
        return step(CODE, 'stopped', at, 'Run stops', 'The run stopped and gave the task back',
                    'The reason is on the task.', note=text[:400])
    if text.startswith('⏸️ The plan'):
        return step(CODE, 'stopped', at, 'Pauses', 'The usage limit is reached',
                    'The task keeps its place and starts again after the reset.')
    if text.startswith('⏰ Set for later'):
        return step(CODE, 'stopped', at, 'Waits', 'It is too early to go on', sentence(text.partition(':')[2]))
    if text.startswith('↩️ PR'):
        return step(CODE, 'stopped', at, 'Back to list', 'The change was closed, not merged', 'The task goes back on the list.')
    return None


def tidy(steps: list[Obj]) -> list[Obj]:
    """In time order, with repeats folded: a second hand-off right after the first, his answer next to his merge."""
    steps.sort(key=lambda s: s['at'])
    merges = [s['at'] for s in steps if s['kind'] == 'merge' and s['who'] == YOU]
    out: list[Obj] = []
    for s in steps:
        if s['kind'] == 'answer' and any(abs(s['at'] - m) < SAME for m in merges):
            continue
        if s['kind'] == 'ready' and out and out[-1]['kind'] == 'ready':
            out[-1] = s
            continue
        if s['kind'] == 'gate_no' and out and out[-1]['kind'] == 'gate_no':
            continue  # said again: he has waited since the first
        if s['kind'] == 'stopped' and out and out[-1]['kind'] == 'stopped':
            out[-1] = s
            continue
        out.append(s)
    return out


def meters(work: Obj, tries: int, allowed: Obj, now: float) -> list[Obj]:
    """What one run used of what it may use: which run, how long, how much. A limit that could not be read shows none;
    time a run stood still does not count for the limit, so more than all of it is not shown."""
    took = round(((work['until'] or now) - work['at']) / 60)
    used = (('Run', tries, allowed.get('tries'), ''), ('Time', took, allowed.get('minutes'), 'min'),
            ('Usage', round(float(work.get('usd') or 0), 2), allowed.get('usd'), '$'))
    return [{'label': label, 'used': n, 'of': of, 'unit': unit} for label, n, of, unit in used if of and 0 < n <= of]


def close_up(steps: list[Obj], t: Obj, now: float) -> None:
    """How a closed task ended, at its time: live, done or dropped, in the words of the note that closed it. What
    came later (his thanks, a merge) follows it."""
    if t['status'] not in ('done', 'dropped'):
        return
    at = float(t['closed_at'] or now)
    near = [c for c in cast(list[Obj], t['comments']) if at - 120 <= c['at'] <= at + 5]
    author, note = (near[-1]['author'], str(near[-1]['text'])) if near else (OWNER_ID, '')
    who = YOU if author == OWNER_ID else CODE if author == AGENT else AI
    if t['status'] == 'dropped':
        short, title = 'Dropped', 'Dropped'
    elif LIVE.search(note[:200]):
        short, title = 'Live', 'It is live, and an AI checked it' if who == AI else 'It is live'
    else:
        short, title = 'Done', 'Done'
    steps.append(step(who, 'end', at, short, title, note=note[:1200]))
    steps.sort(key=lambda s: s['at'])


def holder(s: Obj) -> str:
    """Who the task waits for after this step."""
    yours = s['kind'] in ('question', 'gate_no', 'stopped') or (s['kind'] == 'route' and 'leaves' in s['title'])
    return YOU if yours else CODE


def with_waits(steps: list[Obj], t: Obj, now: float) -> list[Obj]:
    """Long silences as steps of their own: whom it waited for and how long."""
    out: list[Obj] = []
    end = None if t['status'] in ('done', 'dropped') else now
    busy = 0.0  # until when an AI worked: it asks him and goes on with the rest
    for i, s in enumerate(steps):
        out.append(s)
        busy = max(busy, s['until'] or 0)
        since = max(busy, s['at'])
        till = steps[i + 1]['at'] if i + 1 < len(steps) else end
        if s['kind'] == 'end':
            return out + steps[i + 1:]  # it is over: nobody waits for what comes later
        if s.get('running') or not till or till - since < WAIT_MIN:
            continue
        yours = holder(s) == YOU
        title = 'It waits for you' if yours else 'Nobody works on it'
        out.append(step(YOU if yours else IDLE, 'wait', since, '', title, until=till))
    return out


def totals(steps: list[Obj], t: Obj, now: float) -> Obj:
    """From his last ask to the end: minutes, and whose they were. His ask after a wait of half a day starts it anew.
    What came after the end took no time of the task."""
    steps = steps[:next((i for i, s in enumerate(steps) if s['kind'] == 'end'), len(steps)) + 1]
    start = max([i + 1 for i, s in enumerate(steps[:-1]) if s['kind'] == 'wait' and s['until'] - s['at'] > LEG_GAP
                 and steps[i + 1]['kind'] in ('ask', 'word')], default=0)
    leg = steps[start:]
    end = leg[-1]['until'] or (leg[-1]['at'] if t['status'] in ('done', 'dropped') else now)
    spent = {YOU: 0.0, AI: 0.0, CODE: 0.0, IDLE: 0.0}
    worked = 0.0  # until when an AI worked: its minutes stay its own when it asks him on the way
    for i, s in enumerate(leg):
        till = max(s['at'], leg[i + 1]['at'] if i + 1 < len(leg) else end)
        if s['kind'] == 'work':
            worked = max(worked, s['until'] or till)
        busy = till if s['kind'] == 'wait' else min(max(worked, s['at']), till)
        spent[s['who'] if s['kind'] == 'wait' else AI] += busy - s['at']
        if till > busy:
            spent[IDLE if till - busy > WAIT_MIN and holder(s) == CODE else holder(s)] += till - busy
    return {'minutes': round((end - leg[0]['at']) / 60), 'from': leg[0]['at'], 'to': end, 'first': start,
            'parts': [{'who': w, 'minutes': round(v / 60)} for w, v in spent.items()],
            'actions': sum(int(s.get('actions') or 0) for s in leg),
            'usd': round(sum(float(s.get('usd') or 0) for s in leg), 2)}


KINDS = (('Bug fix', re.compile(r'\bfix(?:es|ed)?\b|\bbroken\b|\bbugs?\b|\bfails?\b', re.I)),
         ('Research', re.compile(r'\bresearch|\bcompare|\btested\b|\bplan\b|\blist of\b', re.I)),
         ('New feature', re.compile(r'\bpage\b|\bshows?\b|\bapp\b|\bbuild\b|\badd\b|\bnew\b', re.I)))


def kind_of(t: Obj) -> str:
    """What kind of work it is, never in the task's own words: it stands in for the title while names are hidden."""
    return next((name for name, rx in KINDS if rx.search(str(t['title']))), 'Task')

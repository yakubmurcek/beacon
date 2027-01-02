# pyright: strict
"""The factory map (http://beacon/factory, task 2565): how work moves through Beacon, stage by stage, and what is broken.

`web/factory.json` holds the words: six stages in one loop, the parts of each, and a line per hand-off with how it
happens. Everything that can change by itself is read here when the page asks, from the readers the other pages use, so
the map can't disagree with them: jobs (hub/featuremap.py), loose ends (hub/loose.py), the merge gate and the runs
(hub/journey.py), replies that never arrived (hub/endings.py), questions (hub/questions.py), the limits in the agents'
own files (hub/guards.py, hub/limits.py).

A part's lamp is `ok` (a fresh sign that it works), `bad` (something is wrong now, `now` says what), `unknown` (no
sign either way: a source that did not answer, a machine that did not report, a way nobody used lately) or `you` (a
step the owner does: no lamp). A source that fails turns its parts `unknown`, never green and never the page down.

The second view, how the pages connect, is read from the pages' own code (`page_links`): which page's own scripts
link to which page. What he tapped that did nothing (`dead_taps`, from hub/ux.py's events) is his use of Beacon, so
the server adds it only for his login or the agents' token.
"""
import collections
import datetime
import json
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast
from zoneinfo import ZoneInfo

import guards
import limits
from featuremap import REPORTED, unit_env
from journey import AGENT, ROUTER, RUN_NOTE, short_id
from loose import STALL_HOURS
from settings import CONFIG, TIMEZONE
from tasks import PICKUP

log = logging.getLogger('beacon.factory')
Obj = dict[str, Any]
Fact = list[str]  # [kind, words]: kind picks the chip's picture (ai | time | limit)

WEB = os.path.join(limits.ROOT, 'web')
WORDS = os.path.join(WEB, 'factory.json')
CLIENT = os.path.join(limits.ROOT, 'client')
DISPATCHER, CARDS_CHECK = 'answer-dispatcher', 'cards-check'
RELAY = 'decisions-reply'  # client/task-agent `reply` signs his answer to a run so
WORKER = re.compile(rf'{AGENT}(-\d+)?')
DAY, WEEK = 86400, 7 * 86400
NOT_PICKED = 15 * 60  # web/tasks.js QUEUE_GRACE: queued this long with nothing started since is "not picked up"
UNTAKEN = 2 * 3600  # client/answer-dispatcher QUEUED_ALARM: longer than any hold it makes on purpose
NOT_BEFORE = re.compile(r'not before:?\**\s*(\d{4}-\d{2}-\d{2})(?:[T ](\d{1,2}:\d{2}))?', re.I)  # as in client/tasks
DID_NOT_RUN = {'overdue': 'It did not run when it should', 'gone': 'It is gone from its machine'}
MISSED_MAX = 1000
# the part a stage can't work without: a stage is green only when this one is
HEART = {'chats': 'your-chats', 'tasks': 'for-agent', 'agents': 'workers', 'merging': 'gate',
         'decisions': 'deck', 'answers': 'dispatcher'}
DEAD_DAYS = 14
RUN_MODEL = r"^MODEL = .*'([\w-]+)'\)"  # client/agentrun.py: what every run starts with unless its unit says otherwise
QUEUED = """SELECT id, body, updated_at FROM tasks WHERE status = 'todo' AND tags LIKE '%"claude"%'
             AND tags NOT LIKE '%"parked"%' AND tags NOT LIKE '%"needs-spec"%'"""


def lamp(state: str, now: str, n: int | None = None) -> Obj:
    return {'lamp': state, 'now': now, 'n': n}


def count(n: int, one: str, many: str | None = None) -> str:
    return f'{n} {one if n == 1 else many or one + "s"}'


def used(n: int, words: str, none: str) -> Obj:
    """A way or an outcome: green when it happened lately, grey when nothing says whether it works."""
    return lamp('ok', words, n) if n else lamp('unknown', none, 0)


def stops_only(mode: str) -> str:
    """What a narrowed enforce stops, from the words after it: `enforce alone pay` is pay in chats nobody typed in."""
    words = mode.split()[1:]
    kinds = ', '.join(w for w in words if w != 'alone')
    return ' in '.join(x for x in (kinds, 'chats nobody typed in' if 'alone' in words else '') if x)


def not_yet(body: str, now: float) -> bool:
    """The task names a day or minute still ahead (hub time): the agents skip it until then."""
    at = datetime.datetime.fromtimestamp(now, ZoneInfo(TIMEZONE)).strftime('%Y-%m-%dT%H:%M')
    return any((f'{d}T{t.zfill(5)}' > at) if t else d > at[:10] for d, t in NOT_BEFORE.findall(body))


def model_name(raw: str) -> str:
    """`claude-sonnet-5-5` or `opus` as a person says it: Sonnet, Opus."""
    m = re.search(r'opus|sonnet|haiku|fable', raw, re.I)
    return m.group(0).capitalize() if m else ''


def in_code(path: str, pattern: str) -> str:
    return guards.found(pattern, limits.source_text(path))


@dataclass
class Sources:
    """The services other pages read too; one that is missing leaves its parts grey."""
    featuremap: Any = None
    loose: Any = None
    endings: Any = None
    journey: Any = None
    machines: Any = None


class Factory:
    def __init__(self, store: Any, tasks: Any, questions: Any, sources: Sources):
        self.store, self.tasks, self.questions, self.on = store, tasks, questions, sources

    def view(self, now: float | None = None) -> Obj:
        """GET /api/factory: the words of web/factory.json, each part with its lamp, number, facts and place."""
        with open(WORDS, encoding='utf-8') as f:
            doc = cast(Obj, json.load(f))
        read = Reads(self, now or time.time())
        parts: dict[str, Obj] = {}
        for pid, p in cast(dict[str, Obj], doc['parts']).items():
            parts[pid] = {**{k: v for k, v in p.items() if k != 'proof'}, **read.part(pid), 'facts': read.facts(pid),
                          'place': read.place(str(p['where']))}
        stages: list[Obj] = []
        for st in cast(list[Obj], doc['stages']):
            lamps = [str(parts[i]['lamp']) for col in cast(list[list[str]], st['cols']) for i in col]
            stages.append({**st, 'lamp': 'bad' if 'bad' in lamps else str(parts[HEART[str(st['id'])]]['lamp']),
                           'bad': lamps.count('bad'), 'unknown': lamps.count('unknown'), 'head': read.headline(str(st['id']))})
        return {'read_at': read.now, 'ring': doc['ring'], 'stages': stages, 'parts': parts, 'pages': page_links()}

    def dead_taps(self, now: float | None = None) -> Obj:
        """page path -> what he tapped there that did nothing, most first; `measured`: the pages he opened at all."""
        since = (now or time.time()) - DEAD_DAYS * DAY
        with self.store.connect() as con:
            rows = con.execute("SELECT page, part, json_extract(data, '$.what') AS what, count(*) AS n FROM ux_events "
                               "WHERE kind = 'dead' AND at > ? GROUP BY page, part, what ORDER BY n DESC", (since,)).fetchall()
            seen = con.execute("SELECT DISTINCT page FROM ux_events WHERE kind = 'view' AND at > ?", (since,)).fetchall()
        names = {str(p['id']): str(p['label']) for p in cast(list[Obj], json.loads(read_web('ux-map.json'))['parts'])}
        out: dict[str, list[Obj]] = {}
        for r in rows:
            tap: Obj = {'label': names.get(str(r['part']), ''), 'what': str(r['what'] or ''), 'n': int(r['n'])}
            out.setdefault(str(r['page']), []).append(tap)
        return {'days': DEAD_DAYS, 'pages': out, 'measured': sorted(str(r['page']) for r in seen)}

    def labs(self) -> Obj:
        """Labs source `factory`: every part that is broken now, then the stages with how they do."""
        v = self.view()
        bad: dict[str, Obj] = {}  # one row per problem: a part drawn in two flows is one
        for st in v['stages']:
            for p in (v['parts'][i] for col in st['cols'] for i in col):
                if p['lamp'] == 'bad':
                    row: Obj = {'icon': '🔴', 'title': f"{st['title']}: {p['title']}", 'sub': p['now'], 'tone': 'bad'}
                    bad.setdefault(str(p['reads']), row)
        items = list(bad.values())
        look = {'ok': ('🟢', 'good'), 'bad': ('🔴', 'bad'), 'unknown': ('⚪', 'warn')}
        items += [{'icon': look[st['lamp']][0], 'title': st['title'], 'sub': st['head'], 'tone': look[st['lamp']][1]}
                  for st in v['stages']]
        return {'kind': 'items', 'count': len(items), 'items': items}


class Reads:
    """One look at every source, for one view. Each source is read once; one that fails stays None and says so in the log."""

    def __init__(self, f: Factory, now: float):
        self.f, self.now = f, now
        on, fm = f.on, f.on.featuremap
        self.jobs: dict[str, list[Obj]] = self.safe('jobs', lambda: fm.jobs(fm.machine_list())) or {}
        self.agent: Obj | None = self.safe('agent', lambda: fm.task_agent(self.jobs, now))
        self.units: dict[str, dict[str, str]] = self.safe('units', lambda: unit_env(fm.units())) or {}
        self.loose: Obj | None = self.safe('loose', lambda: dict(on.loose.view()))
        self.gate: Obj | None = self.safe('gate', lambda: dict(on.journey.gate_state()))
        self.running: list[Obj] | None = self.safe('running', lambda: list(on.journey.running()))
        self.missed: int | None = self.safe('missed', lambda: len(on.endings.missed(24, MISSED_MAX)))
        self.switches: Obj = self.safe('switches', self.fresh_switches) or {}
        self.awake: list[Obj] | None = self.safe('awake', lambda: list(f.questions.awake()))
        self.cards: list[Obj] | None = self.safe('cards', self.week_cards)
        self.runs: set[str] | None = self.safe('runs', self.run_ids)
        self.live: list[Obj] | None = self.safe('live', lambda: f.store.live_now()['machines'])

    @staticmethod
    def safe(what: str, read: Callable[[], Any]) -> Any:
        try:
            return read()
        except Exception as e:  # one source down turns its own lamps grey, never the page
            log.warning('the factory map could not read %s: %s: %s', what, type(e).__name__, e)
            return None

    def one(self, sql: str, *args: Any) -> int:
        with self.f.store.connect() as con:
            return int(con.execute(sql, args).fetchone()[0] or 0)

    def part(self, pid: str) -> Obj:
        """A part's lamp. `reads`: the reading behind it, the same for a part that is drawn in two flows."""
        read = getattr(self, 'p_' + pid.replace('-', '_'))
        return {**(self.safe(pid, read) or lamp('unknown', 'Beacon could not read this now')), 'reads': read.__name__}

    # ------------------------------------------------------------ shared readings

    def fresh_switches(self) -> Obj:
        """What the agents' box says of its switches; nothing once that report is old."""
        gate, seen = self.f.on.machines.gate()
        return dict(gate) if gate and seen and self.now - seen < limits.GATE_FRESH else {}

    def run_ids(self) -> set[str]:
        """The short ids of the runs' own chats: they sign notes and questions as a chat, not as the agent."""
        with self.f.store.connect() as con:
            rows = con.execute('SELECT text FROM task_comments WHERE author = ? AND text LIKE ?',
                               (AGENT, PICKUP + '%')).fetchall()
        return {m.group(1) for r in rows if (m := RUN_NOTE.search(r['text']))}

    def by_worker(self, author: object) -> bool:
        return short_id(author) in (self.runs or ())

    def rows(self, job: str) -> list[Obj]:
        """A job's rows as its machines report it; `task-agent` stands for all its units."""
        if job != AGENT:
            return self.jobs.get(job, [])
        return [r for n, rs in self.jobs.items() if WORKER.fullmatch(n) for r in rs]

    def job(self, name: str, ok: str, n: int | None = None) -> Obj:
        """A background job's lamp: `ok` are the words when it runs."""
        rows = self.rows(name)
        said = [str(r.get('status')) for r in rows if r.get('online')]
        fresh = [REPORTED.get(s, 'bad') for s in said]
        if not fresh:
            return lamp('unknown', 'Its machine has not reported lately' if rows else 'No machine reports it', n)
        bad = fresh.count('bad')
        if bad:
            why = next((DID_NOT_RUN[s] for s in said if s in DID_NOT_RUN), 'Its last run failed')
            return lamp('bad', why if len(fresh) == 1 else f'{bad} of {len(fresh)} did not run well', n)
        if set(said) == {'never'}:
            return lamp('unknown', 'Has not run yet', n)
        return lamp('ok', ok, n) if 'ok' in fresh else lamp('unknown', "Its machine can't tell if it runs", n)

    def agents(self, ok: str, n: int | None = None) -> Obj:
        """A part the task agent carries out."""
        return self.job(AGENT, ok, n)

    def off(self) -> Obj | None:
        """The switches that keep a run from starting, as their box reports them."""
        return (lamp('bad', 'All agents are stopped') if self.switches.get('stopped')
                else lamp('bad', 'Paused: nothing starts by itself') if self.switches.get('paused') else None)

    def loose_count(self, key: str) -> int | None:
        n = None if self.loose is None else self.loose['counts'].get(key)
        return None if n is None else int(n)

    def prs(self, key: str) -> int | None:
        """A count of open PRs; None until GitHub answered, and when its last read failed (hub/loose.py keeps the old one)."""
        if self.loose is None or self.loose.get('error') or self.loose_count('unmerged') is None:
            return None
        return self.loose_count(key)

    def week_cards(self) -> list[Obj]:
        with self.f.store.connect() as con:
            rows = con.execute('SELECT kind, asked_by, lint FROM questions WHERE created_at > ?', (self.now - WEEK,)).fetchall()
        return [dict(r) for r in rows]

    def came_from(self, card: Obj) -> str:
        by = card['asked_by']
        return 'replies' if card['kind'] == 'ending' else 'agents' if by in (AGENT, ROUTER) or self.by_worker(by) else 'chats'

    def asked(self, *by: str, words: str = '{} this week') -> Obj | None:
        """This week's cards that came from `by`: agents (runs, gate), chats, replies."""
        if self.cards is None or self.runs is None:
            return None
        n = sum(self.came_from(c) in by for c in self.cards)
        return used(n, words.format(n), 'None this week')

    def noted(self, text: str) -> int:
        """Answers the dispatcher carried this way in a week, by the note it leaves on the task."""
        return self.one('SELECT count(*) FROM task_comments WHERE author = ? AND at > ? AND text LIKE ?',
                        DISPATCHER, self.now - WEEK, text)

    def taken(self, by: str) -> Obj:
        n = self.one('SELECT count(*) FROM questions WHERE applied_at > ? AND taken_by LIKE ?', self.now - WEEK, by)
        return used(n, f'{count(n, "answer")} this week', 'Not used this week')

    def open_by(self, who: str) -> int | None:
        return None if self.awake is None else sum(q.get('asked_by') == who for q in self.awake)

    # ------------------------------------------------------------ chats

    def p_your_chats(self) -> Obj | None:
        if self.live is None:
            return None
        if not any(m['online'] for m in self.live):
            return lamp('unknown', 'No machine has reported lately')
        n = max(0, sum(len(m['sessions']) for m in self.live) - len(self.running or []))
        return lamp('ok', f'{count(n, "chat")} open now', n)

    def p_agent_chats(self) -> Obj | None:
        if self.running is None:
            return None
        n = len(self.running)
        return self.agents(f'{n} working now' if n else 'None working now', n)

    def p_hooks(self) -> Obj:
        n = self.one('SELECT count(*) FROM endings WHERE updated_at > ?', self.now - DAY)
        return used(n, f'{count(n, "chat")} sent a reply in the last day', 'No reply arrived in the last day')

    def p_new_task(self) -> Obj:
        n = self.one('SELECT count(*) FROM tasks WHERE created_at > ?', self.now - DAY)
        return used(n, f'{n} new in the last day', 'None in the last day')

    def p_question(self) -> Obj | None:
        return self.asked('agents', 'chats')

    def p_ending(self) -> Obj | None:
        if self.missed is None:
            return None
        if self.missed:
            return lamp('bad', f'{count(self.missed, "reply", "replies")} never arrived in the last day', self.missed)
        return self.p_hooks()

    def p_risky(self) -> Obj:
        with self.f.store.connect() as con:
            rows = con.execute('SELECT machine, mode FROM gate_log WHERE ts > ? ORDER BY ts', (self.now - WEEK,)).fetchall()
        n, mode = len(rows), {str(r['machine']): str(r['mode']) for r in rows}  # each machine's newest word

        def where(some: int) -> str:
            return '' if some == len(mode) else f' on {some} of {len(mode)} machines'
        only = sum(not m.startswith('enforce') for m in mode.values())
        part = collections.Counter(stops_only(m) for m in mode.values() if m.startswith('enforce '))  # (`enforce delete alone`)
        says = [f'Only watches{where(only)}, stops nothing'] if only else []
        says += [f'Stops only {what}{where(some)}; the rest is only watched' for what, some in sorted(part.items())]
        if says:
            says[1:] = [x[0].lower() + x[1:] for x in says[1:]]
            return lamp('bad', f'{"; ".join(says)}: {count(n, "risky step")} this week', n)
        return used(n, f'{count(n, "risky step")} this week', 'No risky step seen this week')

    # ------------------------------------------------------------ tasks

    def p_task_list(self) -> Obj | None:
        stale = self.loose_count('stalled')
        if stale is None:
            return None
        if stale:
            return lamp('bad', f'{count(stale, "task")} in progress, untouched for {STALL_HOURS // 24} days', stale)
        n = self.one("SELECT count(*) FROM tasks WHERE status IN ('todo', 'doing')")
        return lamp('ok', f'{count(n, "open task")}, none left lying', n)

    @staticmethod
    def p_hand_over() -> Obj:
        return lamp('you', 'On every task that is not done')

    def p_queue(self) -> Obj | None:
        if self.agent is None:
            return None
        with self.f.store.connect() as con:
            rows = con.execute(QUEUED).fetchall()
        rows = [r for r in rows if not not_yet(str(r['body'] or ''), self.now)]
        held = limits.held_tasks(rows, (self.loose or {}).get('own_pr'))
        if held is None:
            return lamp('unknown', 'GitHub not read, so which tasks are held is not known')
        since = [float(r['updated_at']) for r in rows if int(r['id']) not in held]
        n, old = len(since), sum(at < self.now - NOT_PICKED for at in since)
        if old and self.running is None:
            return None
        if old and not self.running and self.now - (self.f.tasks.last_pickup() or 0) > NOT_PICKED:
            return lamp('bad', f'{count(old, "task")} waiting, and no agent picks them up', old)
        words = [f'{n} waiting for a run'] * bool(n) + [f'{len(held)} held until the open PRs are finished'] * bool(held)
        return lamp('ok', ', '.join(words) or 'Nothing waits', n)

    p_for_agent = p_queue

    def p_for_you(self) -> Obj:
        n = self.one("SELECT count(*) FROM tasks WHERE status = 'todo' AND tags NOT LIKE '%\"claude\"%' "
                     "AND tags NOT LIKE '%\"parked\"%'")
        return lamp('you', f'{count(n, "task")} on your list', n)

    # ------------------------------------------------------------ agents

    def p_workers(self) -> Obj | None:
        if self.running is None:
            return None
        n = len(self.running)
        return self.off() or self.agents(f'{n} working now', n)

    def p_sweeper(self) -> Obj:
        return self.agents('Looks every minute')

    def p_made_pr(self) -> Obj | None:
        if self.runs is None:
            return None
        with self.f.store.connect() as con:
            rows = con.execute("SELECT task_id, author FROM task_comments WHERE at > ? AND text LIKE '%/pull/%'",
                               (self.now - WEEK,)).fetchall()
        n = len({r['task_id'] for r in rows if self.by_worker(r['author'])})
        return used(n, f'{count(n, "task")} with a PR this week', 'None this week')

    def p_finished(self) -> Obj:
        n = self.one("SELECT count(*) FROM tasks WHERE status = 'done' AND closed_at > ? AND id IN "
                     '(SELECT task_id FROM task_comments WHERE author = ? AND text LIKE ?)', self.now - WEEK, AGENT, PICKUP + '%')
        return used(n, f'{n} finished this week', 'None finished this week')

    def p_asks_you(self) -> Obj | None:
        if self.awake is None or self.runs is None:
            return None
        n = sum(self.by_worker(q.get('asked_by')) for q in self.awake)
        return self.agents(f'{n or "None"} waiting for you', n)

    def p_stuck(self) -> Obj | None:
        if self.agent is None:
            return None
        n, days = int(self.agent['tasks']['stuck']), int(self.agent['tasks']['stuck_hours']) // 24
        return (lamp('bad', f'{count(n, "agent task")} untouched for {days} days', n) if n
                else lamp('ok', 'No agent task is stuck', 0))

    # ------------------------------------------------------------ merging

    def p_agent_pr(self) -> Obj:
        n, red = self.prs('unmerged'), self.prs('red')
        if n is None:
            return lamp('unknown', 'GitHub has not answered yet')
        return lamp('bad', f'{red} of {n} open PRs fail their checks', red) if red else lamp('ok', f'{count(n, "PR")} open', n)

    def p_chat_pr(self) -> Obj:
        n = self.one('SELECT count(DISTINCT task_id) FROM task_comments WHERE at > ? AND text LIKE ?',
                     self.now - WEEK, '🟢 Ready for the merge gate%')
        return used(n, f'{n} handed over this week', 'None handed over this week')

    def p_gate(self) -> Obj | None:
        if not self.gate:
            return None
        words = str(self.gate.get('now') or '')
        broken, silent = self.gate.get('state') == 'broken', 'not reported' in words
        return lamp('bad' if broken else 'unknown' if silent else 'ok', words)

    def p_merged(self) -> Obj:
        if not self.switches:
            return lamp('unknown', 'The gate has not reported lately')
        n = sum(int(r.get('merged_24h') or 0) for r in cast(dict[str, Obj], self.switches.get('repos') or {}).values())
        return used(n, f'{n} merged in the last day', 'None in the last day')

    def p_held(self) -> Obj | None:
        if self.awake is None:
            return None
        n = sum(q.get('asked_by') == AGENT and 'merge' in str(q.get('question')).lower() for q in self.awake)
        return lamp('you', f'{n or "None"} waiting for you', n)

    def p_no_way(self) -> Obj:
        n, unread = self.prs('no_path'), self.prs('path_unread')
        if n is None:
            return lamp('unknown', 'GitHub has not answered yet')
        if unread:
            stuck = f'{count(n, "PR")} nothing can merge, ' if n else ''
            return lamp('bad' if n else 'unknown', f'{stuck}{unread} not read yet', n)
        return lamp('bad', f'{count(n, "PR")} nothing can merge', n) if n else lamp('ok', 'Every open PR has a way in', 0)

    # ------------------------------------------------------------ decisions

    def p_from_chats(self) -> Obj | None:
        return self.asked('chats')

    def p_from_agents(self) -> Obj | None:
        return self.asked('agents')

    def p_from_replies(self) -> Obj | None:
        return self.asked('replies')

    def p_card_check(self) -> Obj | None:
        bad = sum((c['lint'] or '[]') != '[]' for c in self.cards or [])
        return self.asked('agents', 'chats', 'replies', words=f'{{}} checked this week, {bad} with something missing')

    def p_deck(self) -> Obj | None:
        if self.awake is None:
            return None
        n, hold = len(self.awake), sum(bool(q.get('blocking')) for q in self.awake)
        return lamp('ok', f'{count(n, "card")} waiting, {hold} stop an agent' if n else 'Empty', n)

    def p_relevance(self) -> Obj:
        return self.job(CARDS_CHECK, 'Its last run was fine')

    def p_your_answer(self) -> Obj:
        n = self.one("SELECT count(*) FROM questions WHERE status = 'answered' AND answered_at > ? AND answered_via != 'rule'",
                     self.now - DAY)
        return lamp('you', f'{count(n, "answer")} in the last day', n)

    p_answered = p_your_answer

    def p_your_rules(self) -> Obj:
        n = self.one("SELECT count(*) FROM questions WHERE answered_via = 'rule' AND answered_at > ?", self.now - WEEK)
        return used(n, f'Answered {n} for you this week', 'Answered nothing this week')

    # ------------------------------------------------------------ answers

    def p_dispatcher(self) -> Obj | None:
        """An answer waits on purpose while the chat that asked is open or every run is busy: late only after both."""
        if self.live is None:
            return None
        with self.f.store.connect() as con:
            rows = con.execute('SELECT session_id, answered_at FROM questions '
                               "WHERE status = 'answered' AND applied_at IS NULL").fetchall()
        is_open = {str(x['id']).split(':')[-1] for m in self.live for x in m['sessions']}
        late = sum(r['answered_at'] < self.now - UNTAKEN and r['session_id'] not in is_open for r in rows)
        if late:
            return lamp('bad', f'{count(late, "answer")} waiting over {UNTAKEN // 3600} hours', late)
        return self.job(DISPATCHER, f'{count(len(rows), "answer")} on the way' if rows else 'No answer waits')

    def p_live_chat(self) -> Obj:
        return self.taken('Beacon agent:%')

    def p_terminal(self) -> Obj:
        n = self.noted('📨 His answer%')
        return used(n, f'{count(n, "answer")} this week', 'Not used this week')

    def p_open_chat(self) -> Obj:
        return self.taken('Claude Code:%')

    def p_wakes(self) -> Obj:
        n = self.noted('🤖 The session carried on after%')  # the note does not say whether it was the chat or its copy
        return used(n, f'{count(n, "answer")} this week, woken or copied', 'Not used this week')

    p_copy = p_wakes

    def p_fresh(self) -> Obj:
        n = self.noted('🤖 Resumed after his answer%') + self.noted('🤖 His answer%went to a live agent%')
        with self.f.store.connect() as con:
            last = con.execute('SELECT text FROM task_comments WHERE author = ? AND at > ? AND text LIKE ? '
                               'ORDER BY at DESC LIMIT 1',
                               (DISPATCHER, self.now - WEEK, '🤖 Resumed after his answer%')).fetchone()
        if last and '):\n⚠️' in last['text']:
            return lamp('bad', 'The last one ended with a problem')
        return used(n, f'{count(n, "answer")} this week', 'Not used this week')

    def p_own_task(self) -> Obj:
        n = self.one('SELECT count(*) FROM task_comments WHERE author = ? AND at > ?', RELAY, self.now - WEEK)
        return used(n, f'{count(n, "answer")} this week', 'Not used this week')

    p_goes_on = p_hooks

    # ------------------------------------------------------------ what a part runs with, and where

    def facts(self, pid: str) -> list[Fact]:
        """Chips read from the file that holds each limit; one that can't be read is left out."""
        reads: dict[str, tuple[Callable[[], Fact], ...]] = {
            'agent-chats': (self.worker_model,),
            'workers': (self.worker_model, self.minutes),
            'gate': (lambda: self.ai(guards.AGENTRUN, r"^    'review': \{.*'model': '([\w-]+)'"), self.hours),
            'relevance': (lambda: self.ai(os.path.join(CLIENT, CARDS_CHECK), r"'CHECK_MODEL', '([\w-]+)'"),),
            'your-rules': (lambda: self.ai(os.path.join(limits.ROOT, 'hub', 'rules.py'), r"'RULES_MODEL', '([\w-]+)'"),),
            'fresh': (lambda: self.ai(guards.AGENTRUN, RUN_MODEL),),
            'dispatcher': (self.at_once, self.per_hour),
        }
        out: list[Fact] = []
        for read in reads.get(pid, ()):
            try:
                out.append(read())
            except (OSError, ValueError, KeyError, AttributeError, TypeError) as e:
                log.warning('a limit of %s was not read: %s', pid, e)
        return out

    @staticmethod
    def ai(path: str, pattern: str) -> Fact:
        name = model_name(in_code(path, pattern))
        if not name:
            raise ValueError('no model a person would know')
        return ['ai', name]

    def worker_model(self) -> Fact:
        """The model the agent's own unit sets, else the one every run starts with."""
        own = {e['TASK_AGENT_MODEL'] for n, e in self.units.items() if WORKER.fullmatch(n) and e.get('TASK_AGENT_MODEL')}
        return ['ai', model_name(own.pop())] if len(own) == 1 else self.ai(guards.AGENTRUN, RUN_MODEL)

    @staticmethod
    def minutes() -> Fact:
        return ['time', f"{guards.run_limits()['minutes']} min at most"]

    @staticmethod
    def hours() -> Fact:
        lo, hi = cast(list[int], guards.rules()['hours'])
        return ['time', f'{limits.hhmm(lo)} to {limits.hhmm(hi)}']

    @staticmethod
    def at_once() -> Fact:
        n = in_code(os.path.join(CLIENT, DISPATCHER), r"'DISPATCH_AT_ONCE', (\d+)")
        return ['limit', f'{n} at once']

    @staticmethod
    def per_hour() -> Fact:
        n = in_code(os.path.join(CLIENT, DISPATCHER), r"'APPLIER_RUNS_PER_HOUR', (\d+)")
        return ['limit', f'{n} an hour at most']

    def place(self, where: str) -> Obj:
        """Where a part runs: the machine that reports the agents' jobs, the hub's own, or a word."""
        if where in ('agents', 'hub'):
            names = sorted({str(r['machine']) for r in [*self.rows(AGENT), *self.rows(DISPATCHER)] if r.get('machine')})
            if where == 'hub':
                names = [str(CONFIG['hub']['machine'])]
            one = names[0] if len(names) == 1 else ''
            return {'kind': 'machine', 'name': one or (f'{len(names)} machines' if names else 'Not reported'),
                    'href': f'/machines#/m/{one}' if one else None}
        return {'kind': where, 'name': {'github': 'GitHub', 'you': 'You', 'every': 'Every machine'}[where], 'href': None}

    def headline(self, stage: str) -> str:
        """A stage's one line on the ring: the number that says how busy it is."""
        of = {'chats': 'your-chats', 'tasks': 'for-you', 'agents': 'workers', 'answers': 'answered'}
        if stage in of:
            return str(self.part(of[stage])['now'])
        if stage == 'decisions':
            return 'Not read' if self.awake is None else f'{count(len(self.awake), "card")} waiting'
        prs = self.prs('unmerged')
        return 'GitHub not read yet' if prs is None else count(prs, 'open PR')


# ---------------------------------------------------------------- how the pages connect, read from their code

IMPORT = re.compile(r"""(?:from|import)\s*\(?\s*['"]\./([\w.-]+\.js)['"]""")
MODULE = re.compile(r'type="module"[^>]*src="([\w.-]+\.js)')
DYNAMIC = re.compile(r"""\bhref:\s*(?!['"`]|undefined|null)""")
EVERY = 'nav-pages.js'  # a page that draws the list of all pages links to every one of them
SHARED = 3  # a script more pages than this load belongs to no page in particular
BODY = '</header>'  # what a page's own HTML links to starts after its menu
HTML = {'usage': 'index.html', 'decisions': 'questions.html'}  # the pages whose file is not named like them


def read_web(name: str) -> str:
    with open(os.path.join(WEB, name), encoding='utf-8') as f:
        return f.read()


def scripts_of(html: str) -> set[str]:
    """Every module a page loads, through its imports."""
    todo: list[str] = MODULE.findall(read_web(html))
    seen: set[str] = set()
    while todo:
        name = todo.pop()
        if name not in seen and os.path.exists(os.path.join(WEB, name)):
            seen.add(name)
            todo += IMPORT.findall(read_web(name))
    return seen


def page_links() -> list[Obj]:
    """[{path, to: [paths], every, data}]: the pages each page's own scripts link to. `every`: it lists all pages.
    `data`: some of its links come with the data, so its code alone can't say where they go. A page that is another
    app behind the hub is left out: nothing here can say where its taps lead."""
    listed = cast(dict[str, Obj], json.loads(read_web('ux-map.json'))['pages'])
    own: dict[str, set[str]] = {}
    body: dict[str, str] = {}
    for pid, p in listed.items():
        path, html = str(p['href']).split('#')[0], HTML.get(pid, f'{pid}.html')
        if path not in own and os.path.exists(os.path.join(WEB, html)):
            own[path], body[path] = scripts_of(html), read_web(html).split(BODY)[-1]
    loads = [m for mods in own.values() for m in mods]
    targets = sorted({str(p['href']).split('#')[0] for p in listed.values()}, key=len, reverse=True)
    link = re.compile(rf"""['"`]({'|'.join(map(re.escape, targets))})(?=['"`#?/$])""")
    out: list[Obj] = []
    for path, mods in own.items():
        text = '\n'.join([body[path], *(read_web(m) for m in sorted(mods) if loads.count(m) <= SHARED and m != EVERY)])
        out.append({'path': path, 'to': sorted(set(link.findall(text)) - {path}), 'every': EVERY in mods,
                    'data': bool(DYNAMIC.search(text))})
    return out

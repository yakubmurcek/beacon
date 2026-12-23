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
import json
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

import guards
import limits
from featuremap import REPORTED, unit_env
from journey import AGENT, ROUTER
from loose import STALL_HOURS
from settings import CONFIG
from tasks import PICKUP

log = logging.getLogger('beacon.factory')
Obj = dict[str, Any]
Fact = list[str]  # [kind, words]: kind picks the chip's picture (ai | time | limit)

WEB = os.path.join(limits.ROOT, 'web')
WORDS = os.path.join(WEB, 'factory.json')
CLIENT = os.path.join(limits.ROOT, 'client')
DISPATCHER, CARDS_CHECK = 'answer-dispatcher', 'cards-check'
WORKER = re.compile(rf'{AGENT}(-\d+)?')
DAY, WEEK = 86400, 7 * 86400
NOT_PICKED = 15 * 60  # web/tasks.js QUEUE_GRACE: queued this long with nothing started since is "not picked up"
UNTAKEN = 15 * 60  # client/answer-dispatcher WATCHDOG: an answer nobody took for this long is an alarm
MISSED_MAX = 1000
# the part a stage can't work without: a stage is green only when this one is
HEART = {'chats': 'your-chats', 'tasks': 'for-agent', 'agents': 'workers', 'merging': 'gate',
         'decisions': 'deck', 'answers': 'dispatcher'}
DEAD_DAYS = 14
RUN_MODEL = r"^MODEL = .*'([\w-]+)'\)"  # client/agentrun.py: what every run starts with unless its unit says otherwise
QUEUED = """SELECT updated_at FROM tasks WHERE status = 'todo' AND tags LIKE '%"claude"%'
             AND tags NOT LIKE '%"parked"%' AND tags NOT LIKE '%"needs-spec"%'"""


def lamp(state: str, now: str, n: int | None = None) -> Obj:
    return {'lamp': state, 'now': now, 'n': n}


def count(n: int, one: str, many: str | None = None) -> str:
    return f'{n} {one if n == 1 else many or one + "s"}'


def used(n: int, words: str, none: str) -> Obj:
    """A way or an outcome: green when it happened lately, grey when nothing says whether it works."""
    return lamp('ok', words, n) if n else lamp('unknown', none, 0)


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
        items: list[Obj] = [{'icon': '🔴', 'title': f"{st['title']}: {p['title']}", 'sub': p['now'], 'tone': 'bad'}
                            for st in v['stages'] for col in st['cols'] for p in (v['parts'][i] for i in col)
                            if p['lamp'] == 'bad']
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
        self.loose: Obj | None = self.safe('loose', lambda: on.loose.view()['counts'])
        self.gate: Obj | None = self.safe('gate', lambda: dict(on.journey.gate_state()))
        self.running: list[Obj] | None = self.safe('running', lambda: list(on.journey.running()))
        self.missed: int | None = self.safe('missed', lambda: len(on.endings.missed(24, MISSED_MAX)))
        self.switches: Obj = self.safe('switches', lambda: on.machines.gate()[0]) or {}
        self.awake: list[Obj] | None = self.safe('awake', lambda: list(f.questions.awake()))
        self.cards: list[Obj] = self.safe('cards', self.week_cards) or []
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
        got = self.safe(pid, getattr(self, 'p_' + pid.replace('-', '_')))
        return got or lamp('unknown', 'Beacon could not read this now')

    # ------------------------------------------------------------ shared readings

    def rows(self, job: str) -> list[Obj]:
        """A job's rows as its machines report it; `task-agent` stands for all the workers."""
        if job != AGENT:
            return self.jobs.get(job, [])
        return [r for n, rs in self.jobs.items() if WORKER.fullmatch(n) for r in rs]

    def job(self, name: str, ok: str, n: int | None = None) -> Obj:
        """A background job's lamp: `ok` are the words when it runs."""
        rows = self.rows(name)
        fresh = [REPORTED.get(str(r.get('status')), 'bad') for r in rows if r.get('online')]
        if not fresh:
            return lamp('unknown', 'Its machine has not reported lately' if rows else 'No machine reports it', n)
        bad = fresh.count('bad')
        if bad:
            return lamp('bad', 'Its last run failed' if len(fresh) == 1 else f'{bad} of {len(fresh)} failed their last run', n)
        return lamp('ok', ok, n) if 'ok' in fresh else lamp('unknown', "Its machine can't tell if it runs", n)

    def agents(self, ok: str, n: int | None = None) -> Obj:
        """The workers' lamp: their jobs, unless the box that runs them says they are switched off (by hand, or by the
        circuit breaker after a few failed runs)."""
        return lamp('bad', 'All agents are stopped', n) if self.switches.get('stopped') else self.job(AGENT, ok, n)

    def loose_count(self, key: str) -> int | None:
        return None if self.loose is None or self.loose.get(key) is None else int(self.loose[key])

    def prs(self, key: str) -> int | None:
        """A count of open PRs; None until GitHub answered (hub/loose.py says None only on `unmerged`)."""
        return None if self.loose_count('unmerged') is None else self.loose_count(key)

    def week_cards(self) -> list[Obj]:
        with self.f.store.connect() as con:
            rows = con.execute('SELECT kind, asked_by, lint FROM questions WHERE created_at > ?', (self.now - WEEK,)).fetchall()
        return [dict(r) for r in rows]

    def asked(self, by_agent: bool) -> int:
        """Questions of this week, from Beacon's own agents or from the chats."""
        return sum(c['kind'] != 'ending' and (c['asked_by'] in (AGENT, ROUTER)) == by_agent for c in self.cards)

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

    def p_agent_chats(self) -> Obj:
        n = len(self.running or [])
        return self.agents(f'{n} working now' if n else 'None working now', n)

    def p_hooks(self) -> Obj:
        n = self.one('SELECT count(*) FROM endings WHERE updated_at > ?', self.now - DAY)
        return used(n, f'{count(n, "chat")} sent a reply in the last day', 'No reply arrived in the last day')

    def p_new_task(self) -> Obj:
        n = self.one('SELECT count(*) FROM tasks WHERE created_at > ?', self.now - DAY)
        return used(n, f'{n} new in the last day', 'None in the last day')

    def p_question(self) -> Obj:
        n = self.asked(by_agent=True) + self.asked(by_agent=False)
        return used(n, f'{n} this week', 'None this week')

    def p_ending(self) -> Obj | None:
        if self.missed is None:
            return None
        if self.missed:
            return lamp('bad', f'{count(self.missed, "reply", "replies")} never arrived in the last day', self.missed)
        return self.p_hooks()

    def p_risky(self) -> Obj:
        with self.f.store.connect() as con:
            rows = con.execute('SELECT mode, count(*) AS n FROM gate_log WHERE ts > ? GROUP BY mode',
                               (self.now - WEEK,)).fetchall()
        n = sum(int(r['n']) for r in rows)
        if n and not any(r['mode'] == 'enforce' for r in rows):
            return lamp('bad', f'Only watches: {count(n, "risky step")} this week, none stopped', n)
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

    def p_router(self) -> Obj:
        n = self.one('SELECT count(DISTINCT task_id) FROM task_comments WHERE author = ? AND at > ?', ROUTER, self.now - DAY)
        return self.agents(f'{count(n, "task")} sorted in the last day', n)

    def p_queue(self) -> Obj | None:
        if self.agent is None:
            return None
        with self.f.store.connect() as con:
            since = [float(r['updated_at']) for r in con.execute(QUEUED)]
        n, old = len(since), sum(at < self.now - NOT_PICKED for at in since)
        if old and self.now - (self.f.tasks.last_pickup() or 0) > NOT_PICKED:
            return lamp('bad', f'{count(old, "task")} waiting, and no agent picks them up', old)
        return lamp('ok', f'{n} waiting for a free worker' if n else 'Nothing waits', n)

    p_for_agent = p_queue

    def p_for_you(self) -> Obj:
        n = self.one("SELECT count(*) FROM tasks WHERE status = 'todo' AND tags NOT LIKE '%\"claude\"%' "
                     "AND tags NOT LIKE '%\"parked\"%'")
        return lamp('you', f'{count(n, "task")} on your list', n)

    def p_ask_first(self) -> Obj | None:
        n = self.open_by(ROUTER)
        return None if n is None else self.agents(f'{n} waiting for you', n)

    # ------------------------------------------------------------ agents

    def p_workers(self) -> Obj:
        n = len(self.rows(AGENT))
        return self.agents(f'{len(self.running or [])} of {n} working now', n)

    def p_sweeper(self) -> Obj:
        return self.agents('Looks every minute')

    def p_made_pr(self) -> Obj:
        n = self.one("SELECT count(DISTINCT task_id) FROM task_comments WHERE author = ? AND at > ? AND text LIKE '%/pull/%'",
                     AGENT, self.now - WEEK)
        return used(n, f'{count(n, "task")} with a PR this week', 'None this week')

    def p_finished(self) -> Obj:
        n = self.one("SELECT count(*) FROM tasks WHERE status = 'done' AND closed_at > ? AND id IN "
                     '(SELECT task_id FROM task_comments WHERE author = ? AND text LIKE ?)', self.now - WEEK, AGENT, PICKUP + '%')
        return used(n, f'{n} finished this week', 'None finished this week')

    def p_asks_you(self) -> Obj | None:
        n = self.open_by(AGENT)
        return None if n is None else self.agents(f'{n or "None"} waiting for you', n)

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
            return lamp('unknown', 'The gate has not reported')
        n = sum(int(r.get('merged_24h') or 0) for r in cast(dict[str, Obj], self.switches.get('repos') or {}).values())
        return used(n, f'{n} merged in the last day', 'None in the last day')

    def p_held(self) -> Obj | None:
        if self.awake is None:
            return None
        n = sum(q.get('asked_by') == AGENT and 'merge' in str(q.get('question')).lower() for q in self.awake)
        return lamp('you', f'{n or "None"} waiting for you', n)

    def p_no_way(self) -> Obj:
        n = self.prs('no_path')
        if n is None:
            return lamp('unknown', 'GitHub has not answered yet')
        return lamp('bad', f'{count(n, "PR")} nothing can merge', n) if n else lamp('ok', 'Every open PR has a way in', 0)

    # ------------------------------------------------------------ decisions

    def p_from_chats(self) -> Obj:
        n = self.asked(by_agent=False)
        return used(n, f'{n} this week', 'None this week')

    def p_from_agents(self) -> Obj:
        n = self.asked(by_agent=True)
        return used(n, f'{n} this week', 'None this week')

    def p_from_replies(self) -> Obj:
        n = sum(c['kind'] == 'ending' for c in self.cards)
        return used(n, f'{n} this week', 'None this week')

    def p_card_check(self) -> Obj:
        n, bad = len(self.cards), sum((c['lint'] or '[]') != '[]' for c in self.cards)
        return used(n, f'{n} checked this week, {bad} with something missing', 'No card this week')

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

    def p_dispatcher(self) -> Obj:
        late = self.one("SELECT count(*) FROM questions WHERE status = 'answered' AND applied_at IS NULL AND answered_at < ?",
                        self.now - UNTAKEN)
        return lamp('bad', f'{count(late, "answer")} nobody has taken', late) if late else self.job(DISPATCHER, 'No answer waits')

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
        failed = self.noted('🤖 Resumed after his answer%\n⚠️%')
        if failed:
            return lamp('bad', f'{failed} of {n} this week ended with a problem', failed)
        return used(n, f'{count(n, "answer")} this week', 'Not used this week')

    @staticmethod
    def p_own_task() -> Obj:
        return lamp('unknown', 'Beacon keeps no count of these')

    p_goes_on = p_hooks

    # ------------------------------------------------------------ what a part runs with, and where

    def facts(self, pid: str) -> list[Fact]:
        """Chips read from the file that holds each limit; one that can't be read is left out."""
        reads: dict[str, tuple[Callable[[], Fact], ...]] = {
            'router': (lambda: self.ai(limits.TASK_AGENT, r"'TASK_AGENT_ROUTE_MODEL', '([\w-]+)'"),),
            'agent-chats': (self.worker_model,),
            'workers': (self.worker_model, self.minutes, self.breaker),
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
        """The model the workers' own units set, else the one every run starts with."""
        own = {e['TASK_AGENT_MODEL'] for n, e in self.units.items() if WORKER.fullmatch(n) and e.get('TASK_AGENT_MODEL')}
        return ['ai', model_name(own.pop())] if len(own) == 1 else self.ai(guards.AGENTRUN, RUN_MODEL)

    @staticmethod
    def minutes() -> Fact:
        return ['time', f"{guards.run_limits()['minutes']} min at most"]

    @staticmethod
    def breaker() -> Fact:
        fails = in_code(limits.TASK_AGENT, r'^FAILS_IN_A_ROW = (\d+)')
        return ['limit', f'{fails} failed runs stop them all']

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
    for pid, p in listed.items():
        path, html = str(p['href']).split('#')[0], HTML.get(pid, f'{pid}.html')
        if path not in own and os.path.exists(os.path.join(WEB, html)):
            own[path] = scripts_of(html)
    loads = [m for mods in own.values() for m in mods]
    targets = sorted({str(p['href']).split('#')[0] for p in listed.values()}, key=len, reverse=True)
    link = re.compile(rf"""['"`]({'|'.join(map(re.escape, targets))})(?=['"`#?/$])""")
    out: list[Obj] = []
    for path, mods in own.items():
        text = '\n'.join(read_web(m) for m in sorted(mods) if loads.count(m) <= SHARED and m != EVERY)
        out.append({'path': path, 'to': sorted(set(link.findall(text)) - {path}), 'every': EVERY in mods,
                    'data': bool(DYNAMIC.search(text))})
    return out

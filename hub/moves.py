# pyright: strict
"""Next moves on every page (task 1960): the one or two things a page's data says to do next, one tap away.

Outreach has its own per-lead moves (hub/outreach.py); this is the same idea for the other pages. Each page has a
source here that reads the hub's own data (broken jobs, cards waiting for days, jobs priced at $0…) and offers at
most two moves. A tap (POST /api/moves) files a task tagged `claude` for the task agent, built from the move the
source offers now (never from the page). The page then shows that agent live instead of the button: queued,
working with its session, done, or "needs you" when it sticks (its ⏳ note is a card on /decisions already).

A move's task ends with `Beacon move: <page>/<id>`: that line ties the task back to the move.
"""
import re
import threading
import time
from collections.abc import Callable
from typing import Any

Move = dict[str, Any]

MARK = 'Beacon move:'
RECENT = 600  # seconds a finished move stays hidden: the page's data may take a scan to show the result
KEEP_DONE = 2 * 86400  # a done move's line shows this long
MAX = 2  # moves a page shows at most: more is clutter
PAGES = ('tasks', 'decisions', 'machines', 'ai', 'knowledge', 'labs', 'money')
PROJECT = 'beacon'  # the agent's task is about Beacon's own data…
PROJECTS = {'money': 'budget'}  # …except a passed-through app's page: its moves are that repo's work

CARDS_OLD = 3 * 86400  # a card open this long is worth a fresh look
SOURCE_QUIET = 3 * 86400  # a Knowledge source with nothing newer than this has stopped
LABS_ASKS = 3  # a Labs answer asked this often wants to be a lasting view
COST_SHARE = 0.25  # one job taking this share of the week's AI spend is worth cutting
MONEY_MERCHANT = 300  # Kč a year: a merchant left in Other that took less is not worth naming
MONEY_NAMED = 12  # merchants a sorting brief names, biggest first
MONEY_OVER = 0.15  # the month on screen this far over a usual one by the same day is worth a look
MONEY_QUIET = 60  # seconds the Money page offers nothing after budget did not answer, instead of waiting on it again


def items(x: Any) -> list[Any]:
    """A list from a service's answer (None or missing: empty)."""
    return list(x or [])


def _n(n: int, word: str) -> str:
    return f'{n} {word}' + ('' if n == 1 else 's')


def slug(s: object) -> str:
    return re.sub(r'[^a-z0-9]+', '-', str(s).lower()).strip('-')[:60] or 'x'


def _move(mid: str, label: str, why: str, brief: str, icon: str = 'bot', title: str | None = None) -> Move:
    return {'id': mid, 'label': label, 'why': why, 'icon': icon, 'title': title or label, 'brief': brief.strip()}


# ------------------------------------------------------------ sources: one per page, each from the hub's own data

def tasks_moves(tasks: Any, now: float) -> list[Move]:
    """High-priority to-dos nobody handed to the agent: let it take what it can and ask about the rest."""
    rows = [t for t in tasks.list(status='todo', limit=2000)
            if t.get('priority') == 1 and 'claude' not in (t.get('tags') or [])]
    if not rows:
        return []
    names = '\n'.join(f"- #{t['id']} {t['title']}" for t in rows[:30])
    return [_move('hand-high', f'Hand {_n(len(rows), "urgent task")} to the agent',
                  'high priority, nobody on them', f"""
## Goal
The high-priority to-dos nobody handed to the task agent: each one is either worked by the agent or waits on him
with one clear question.

## Steps
1. Read each task below in full (`tasks show ID`).
2. One an agent can do alone (code, a check, research): add the `claude` tag and a Done-test if it has none.
3. One that needs him (a password, money, taste, a decision): one `⏳ Needs you:` note on that task, a question he
   answers in a word or two.
4. Never close, drop or re-prioritise one of his tasks here.

## Tasks
{names}
""", icon='bolt')]


def decisions_moves(questions: Any, now: float) -> list[Move]:
    """Cards waiting on him for days: re-check the facts, so the ones the world already settled are marked."""
    rows = [q for q in questions.awake(limit=500) if now - (q.get('created_at') or now) > CARDS_OLD]
    if not rows:
        return []
    names = '\n'.join(f"- card {q['id']}: {q['question'][:140]}" for q in rows[:30])
    return [_move('recheck-old', f'Re-check {_n(len(rows), "card")} older than 3 days',
                  'waiting on you for days', f"""
## Goal
Every decision card that has waited on him for 3+ days still asks the right question with today's facts.

## Steps
1. For each card below: read it and its task, and check whether the facts it rests on still hold (the PR is still
   open, the job still fails, the date is still ahead).
2. Facts changed: add a short note on the card's task saying what changed (one line, plain words).
3. The world already settled it (the PR merged, the thing happened): say so in that note, so he can clear it in
   one tap.
4. Never answer, withdraw or re-ask one of his cards: the answer is his.

## Cards
{names}
""", icon='check')]


def machine_problem(key: str, text: str) -> tuple[str, str]:
    """(label, why) from an alarm's text: '🔴 devbox: x keeps failing\\n👉 reply here: fix x on devbox'."""
    lines = text.splitlines()
    head = re.sub(r'^\W+\s*', '', lines[0] if lines else key)
    fix = next((m.group(1) for x in lines if (m := re.match(r'👉 reply here: (.+)$', x))), '')
    label = (fix[:1].upper() + fix[1:]) if fix else f'Fix {head}'
    why = head.split(': ', 1)[1] if ': ' in head else head
    return label[:80], why[:120]


def machines_moves(machines: Any, now: float) -> list[Move]:
    """The machine problems that are ready to tell (past their grace), longest broken first."""
    view = machines.view()
    probs = sorted(((k, v) for k, v in machines.problems(view).items() if v[2]), key=lambda kv: kv[1][1] or now)
    out: list[Move] = []
    for key, (text, _since, _ready) in probs[:MAX]:
        label, why = machine_problem(key, text)
        out.append(_move('fix-' + slug(key), label, why, f"""
## Goal
{label}: it shows fixed on the hub's /machines page (no alarm left for it).

## What the hub sees
{text}

## Steps
1. Load the `machines` skill first; find out why from the machine's own logs (journal, the unit's status).
2. Fix the cause, not the symptom; any change to a machine lands in the machine-setup repo the same session.
3. Wait for the next run and check it is green on /machines; then `tasks done` with what was wrong.
4. Needs him (a cable, a password, deleting his data): a `⏳ Needs you:` note.
""", icon='wrench'))
    return out


def ai_moves(aijobs: Any, now: float) -> list[Move]:
    """Jobs that ran but cost $0 on the page (the price is missing), and one job eating a big share of the spend."""
    view = aijobs.view()
    jobs = items(view.get('jobs'))
    out: list[Move] = []
    zero = [j for j in jobs if j.get('runs') and not j.get('cost') and (j.get('measured') or j.get('runs_logged'))]
    if zero:
        names = '\n'.join(f"- {j['name']} on {j['machine']} ({j['runs']} runs)" for j in zero[:20])
        out.append(_move('price-zero', f'Price {_n(len(zero), "job")} shown at $0', 'they ran, but cost nothing here', f"""
## Goal
Every AI job that ran this week shows what it really cost on /ai, none at $0.

## Steps
1. For each job below find why its cost is 0: its calls are not logged, not linked to the job, or its model has
   no price (hub/aijobs.py, hub/pricing.py, the collector).
2. Fix the cause in Beacon so the cost shows on its own; tests for it.
3. A job that truly calls no paid model: make the page say so instead of $0.

## Jobs
{names}
""", icon='coin'))
    top = next((j for j in jobs if (j.get('share') or 0) >= COST_SHARE and j.get('cost')), None)
    if top:
        out.append(_move('cut-' + slug(top['id']), f"Cut the cost of {top['name']}",
                         f"{round(top['share'] * 100)} % of this week's AI spend", f"""
## Goal
{top['name']} (on {top['machine']}) costs less per week for the same result: ${top['cost']:.2f} this week,
{round(top['share'] * 100)} % of all AI jobs.

## Steps
1. Read what it runs and on which model (/ai row, the job's script).
2. Propose the cheapest change that keeps the result (a smaller model, fewer runs, a cache, a cap): measure it on
   a few real inputs before switching.
3. A change that touches what he sees or pays: a `⏳ Needs you:` note with the numbers; else ship it as a PR.
""", icon='chart'))
    return out[:MAX]


def knowledge_moves(knowledge: Any, now: float) -> list[Move]:
    """A Knowledge source that stopped getting new items."""
    over = knowledge.overview()
    quiet = sorted((s for s in items(over.get('sources')) if s.get('newest') and now - s['newest'] > SOURCE_QUIET),
                   key=lambda s: s['newest'])
    out: list[Move] = []
    for s in quiet[:1]:
        days = round((now - s['newest']) / 86400)
        out.append(_move('feed-' + slug(s['source']), f"Find why {s['source']} stopped", f'nothing new for {days} days', f"""
## Goal
Knowledge's {s['source']} source gets new items again, or the page says why it no longer should.

## Steps
1. Find the job that feeds {s['source']} into the corpus (README, the corpus repo, /machines) and its last runs.
2. Fix it so new items arrive; check the newest item on /knowledge moves.
3. The source is retired on purpose: a `⏳ Needs you:` note asking to drop it from the page.
""", icon='book'))
    return out


def labs_moves(labs: Any, now: float) -> list[Move]:
    """A Labs answer he keeps asking for: make it a lasting data source, so it is fast and exact."""
    views = [v for v in labs.views() if (v.get('asks') or 0) >= LABS_ASKS]
    out: list[Move] = []
    for v in views[:1]:
        qs = '\n'.join(f'- {q}' for q in items(v.get('questions'))[:5])
        out.append(_move('keep-' + slug(v['key']), f"Make “{v['title']}” a lasting view", f"asked {v['asks']} times", f"""
## Goal
The Labs answer "{v['title']}" he asked {v['asks']} times comes from its own data source in hub/labs.py: exact
numbers, no model call each time.

## His questions
{qs}

## Steps
1. Read the saved view (Labs, key `{v['key']}`) and which numbers it shows.
2. Add a data source to hub/labs.py that returns exactly those numbers (no new page); tests for it.
3. A new page only with his OK: a `⏳ Needs you:` note.
""", icon='spark'))
    return out


def _kc(n: float) -> str:
    return f'{round(n):,}'.replace(',', ' ') + ' Kč'


class Money:
    """Budget's own facts for the Money page (its GET /budget/api/next, on the box it runs on): `fetch` returns them.

    Budget only states facts (merchants nobody named, the month against a usual one); which of them is worth a move
    and what the agent is told is decided here, like every other page. Budget not answering: no moves for a minute,
    so the row's 20 s poll never waits on a box that is down."""

    def __init__(self, fetch: Callable[[], dict[str, Any]]):
        self.fetch = fetch
        self.failed_at = 0.0

    def facts(self) -> dict[str, Any]:
        if time.time() - self.failed_at < MONEY_QUIET:
            return {}
        try:
            return self.fetch()
        except Exception:
            self.failed_at = time.time()
            raise


def money_moves(money: Any, now: float) -> list[Move]:
    """Merchants left in Other nobody named, and a month running well over a usual one: name them; find what grew."""
    facts: dict[str, Any] = money.facts()
    out: list[Move] = []
    unsorted: dict[str, Any] = facts.get('unsorted') or {}
    top: list[dict[str, Any]] = [u for u in items(unsorted.get('top')) if (u.get('spent') or 0) >= MONEY_MERCHANT]
    if top:
        total = float(sum(float(u['spent']) for u in top))
        names = '\n'.join(f"- {u['merchant']}: {_kc(u['spent'])} in {_n(u.get('count') or 0, 'payment')}"
                          + (f" (best guess: {u['guess']})" if u.get('guess') else '') for u in top[:MONEY_NAMED])
        out.append(_move('sort-other', f'Sort {_n(len(top), "merchant")} out of Other',
                         f'{_kc(total)} this year with no category', f"""
## Goal
The merchants below no longer sit in Other on the Money page (/budget): each has its real category, or waits on him
with one clear question.

## Steps
1. In the budget repo, read how categories work (README, src/lib/categorize.ts: the rules) first.
2. A merchant whose category is clear from its name or its payments: a rule in src/lib/categorize.ts (bump
   RULES_VERSION so the live data is re-sorted once), with a test; ship it as a PR.
3. Never change a merchant he already decided (picked in the dropdown, or *Keep in Other*): the rules never
   outrank those.
4. The ones you cannot name for sure: one `⏳ Needs you:` note listing them, a question he answers in a word each.

## Merchants in Other (last 12 months, {_kc(total)})
{names}
""", icon='tag', title=f'Sort {_n(len(top), "merchant")} out of Other on Money'))
    m: dict[str, Any] = facts.get('month') or {}
    typical = float(m.get('typical') or 0)
    spent = float(m.get('spent') or 0)
    if typical > 0 and spent >= typical * (1 + MONEY_OVER):
        over = round((spent / typical - 1) * 100)
        cut = f" by day {m['day']}" if m.get('partial') else ''
        moved: list[dict[str, Any]] = items(m.get('grew'))
        grew = '\n'.join(f"- {g['category']}: {_kc(g['now'])} against {_kc(g['before'])} the month before"
                         for g in moved) or '- (no category grew against the month before)'
        out.append(_move('grew-' + slug(m.get('month')), f"Find what grew in {m['label']}",
                         f'{over} % over a usual month{cut}', f"""
## Goal
He knows in two lines why {m['label']} cost {_kc(spent)}{cut}, {over} % over a usual month ({_kc(typical)}):
which payments made the difference, and whether any of them repeats.

## Steps
1. Read the month on the Money page (/budget?month={m['month']}) and its transactions in budget's data (the
   categories below grew most against the month before, cut at the same day).
2. Name the few payments that make the gap: one-off (a trip, a repair) or new and recurring (a subscription,
   a price rise). A payment sitting in the wrong category is a rule fix in src/lib/categorize.ts, as a PR.
3. Finish with `tasks done` and the answer in the message: the payments, their amounts, one-off or recurring.
   Never move money, cancel or contact anyone: that is his call.

## What grew
{grew}
""", icon='chart', title=f"Find what grew in {m['label']} on Money"))
    return out[:MAX]


SOURCES: dict[str, tuple[str, Callable[[Any, float], list[Move]]]] = {
    'tasks': ('tasks', tasks_moves),
    'decisions': ('questions', decisions_moves),
    'machines': ('machines', machines_moves),
    'ai': ('aijobs', ai_moves),
    'knowledge': ('knowledge', knowledge_moves),
    'labs': ('labs', labs_moves),
    'money': ('money', money_moves),
}


class Moves:
    def __init__(self, tasks: Any, live: Callable[[], dict[str, Any]] | None = None, **services: Any):
        self.tasks = tasks
        self.live = live  # () -> the live sessions view, to show the agent working a move
        self.services = services  # questions, machines, aijobs, knowledge, labs, money: whatever this box has
        self.lock = threading.Lock()  # two taps (two tabs) never file the same move twice

    def offered(self, page: str, now: float | None = None) -> list[Move]:
        """The moves a page's data implies right now (with their briefs: never sent to the page)."""
        if page not in SOURCES:
            raise LookupError(f'no page {page!r}')
        name, fn = SOURCES[page]
        svc = self.tasks if name == 'tasks' else self.services.get(name)
        if svc is None:
            return []
        try:
            return fn(svc, now or time.time())[:MAX]
        except Exception as e:  # a page never breaks on its moves
            print(f'moves: {page}: {e}', flush=True)
            return []

    def agents(self, page: str, now: float | None = None) -> dict[str, dict[str, Any]]:
        """The agent task on each of a page's moves (open, or done in the last 2 days), keyed by move id."""
        now = now or time.time()
        try:
            rows = self.tasks.list(status='todo,doing,done', q=f'{MARK} {page}/', limit=300)
            sessions: dict[str, Any] = {}
            if self.live:
                for m in items(self.live().get('machines')):
                    for x in items(m.get('sessions')):
                        sessions[x.get('id')] = {'state': x.get('state'), 'machine': m.get('machine'),
                                                 'doing': x.get('doing')}
        except Exception as e:  # the buttons still show without the task store
            print(f'moves: agents: {e}', flush=True)
            return {}
        out: dict[str, dict[str, Any]] = {}
        for t in rows:  # newest first
            keys = re.findall('^' + re.escape(MARK) + r' (\S+)$', t.get('body') or '', re.M)
            if not keys or not keys[-1].startswith(page + '/'):
                continue
            mid = keys[-1][len(page) + 1:]
            age = now - (t.get('updated_at') or 0)
            if t['status'] == 'done' and age > KEEP_DONE:
                continue
            if mid in out and not (out[mid]['status'] == 'done' and t['status'] != 'done'):
                continue  # the newest task wins, an open one over a finished one
            last: dict[str, Any] = t.get('last_note') or {}
            note = str(last.get('text') or '')
            live = next((sessions[x] for x in reversed(items(t.get('sessions'))) if x in sessions), None)
            waiting = t['status'] != 'done' and (bool(t.get('waiting_on_him')) or note.startswith('⏳'))  # done is done
            out[mid] = {'task': t['id'], 'title': t['title'], 'status': t['status'], 'handed': 'claude' in (t.get('tags') or []),
                        'waiting': waiting, 'note': note[:300], 'session': live, 'fresh': t['status'] == 'done' and age < RECENT}
        return out

    def view(self, page: str, now: float | None = None) -> dict[str, Any]:
        """What the page draws: each move offered now (no brief) with its agent, plus an agent still open on a move
        the data no longer offers (its work shows until it ends). At most MAX rows, open agents first."""
        now = now or time.time()
        agents = self.agents(page, now)
        rows: list[Move] = []
        for m in self.offered(page, now):
            a = agents.pop(m['id'], None)
            if a and a['fresh']:
                continue  # just done: the data catches up within minutes
            if a and a['status'] == 'done':
                a = None  # done a while ago and the data still asks for it: the button is back
            rows.append({k: m[k] for k in ('id', 'label', 'why', 'icon')} | ({'agent': a} if a else {}))
        for mid, a in agents.items():
            if a['status'] != 'done' or a['waiting']:
                rows.append({'id': mid, 'label': a['title'], 'why': '', 'icon': 'bot', 'agent': a})
        rows.sort(key=lambda r: 0 if r.get('agent') and r['agent']['status'] != 'done' else 1)
        return {'page': page, 'moves': rows[:MAX]}

    def hand(self, page: str, mid: str, note: object = '', author: str | None = None, now: float | None = None) -> dict[str, Any]:
        """A tap: the move becomes a task for the task agent, refused while another task on it is open."""
        with self.lock:
            mv = next((m for m in self.offered(page, now) if m['id'] == mid), None)
            if not mv:
                raise ValueError(f'{page} has no move {mid!r} now')
            cur = self.agents(page, now).get(mid)
            if cur and cur['status'] != 'done':
                raise ValueError(f'task {cur["task"]} is already on this')
            if cur and cur['fresh']:
                raise ValueError(f'task {cur["task"]} just did this; its result shows within minutes')
            body = mv['brief']
            note = str(note or '').strip()[:2000]
            if note:
                body += f'\n\n## His note (from the {page} page)\n{note}'
            body += f'\n\n{MARK} {page}/{mid}\n'
            fields = {'title': mv['title'], 'body': body, 'project': PROJECTS.get(page, PROJECT), 'tags': ['claude'],
                      'status': 'todo', 'priority': 2}
            return self.tasks.create(fields, author) if author else self.tasks.create(fields)

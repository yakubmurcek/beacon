# pyright: strict
"""Loose ends (task 2480): what his sessions left unfinished, as four counts on top of Team.

The owner runs many sessions at once and cannot remember what each left behind (2026-12-14: 209 open PRs, 189 tied to
no task, 138 tasks "doing" and 80 of them untouched for two days). Sessions said "done" while their PR sat unmerged, or
ended on "another session's test is broken". This module reads the truth from GitHub and the task list, never from
what a session said:

- unmerged: every open PR in his repos (one GitHub search), each marked with
  - its merge path: `gate` when its repo has CI and `.agent/automerge.json`, or is listed as the owner's own and a job
    runs its tests on this PR (the gate's built-in rule, settings `agent.merge_default`), so Beacon's merge gate can
    land it, else
    `none` (it waits for a person forever: the pile that grows), or `unread` until GitHub said whether a job runs its tests,
  - its task: a task id in its body or branch, or a task note that links it,
  - red: its checks fail.
- stalled: tasks marked doing that nobody touched for STALL_HOURS.
- released: doing means someone is on it now (task 2436, his "make it work for me"): a doing task nobody touched for
  IDLE_DAYS, with no open PR of its own and no session at work on it, goes back to todo with a note. The `claude` tag
  comes off, so the task agent never starts runs on a pile of old tasks by itself; Hand to agent hands it back. The
  note names the tag, and the log line lists every moved task with its old tags, so a whole move can be undone.
- waiting: decisions open on his deck.
- asks: his own asks of the last few days, one true state each (needs him, red, stuck, unmerged, working, done),
  which is what the page shows (2026-12-14, his pick over the four count tiles: "it's not really helping me").

Done means merged: `held(task)` names the open PRs of a task, and Tasks.update keeps a task with one open as doing
(tag `awaiting-merge`) instead of done; `settle()` closes it once GitHub shows the PR merged, or puts it back on his
list when the PR was closed unmerged.

GitHub takes seconds, so the page never waits: view() answers from the last read and refreshes in the background
once it is older than MAX_AGE, like hub/uptime.py.
"""
import json
import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from safety import for_later
from settings import OWNER, PROJECT_NAMES, TIMEZONE, runs_tests, whose_repo
from tasks import HOLD_TAG

log = logging.getLogger('beacon.loose')

MAX_AGE = 600
PAGE = 50  # a page of 100 with labels and checks times out on GitHub's side (2026-12-14)
PAGES = 10
STALL_HOURS = 48
NEW_READS = 20  # heads asked about their tests in one refresh, two calls each at most
SETTLED = 3600  # seconds with nothing new on a PR: no more jobs come for its head
RETRY = 60  # seconds after a failed read
OLD_DAYS = 7
ASK_DAYS = 3  # "Your asks": what he asked for in the last few days
IDLE_DAYS = 3  # doing and untouched this long, nobody at work on it: back to todo (task 2436)
RELEASE_NOTE = ('↩️ Nobody worked on it for 3 days, so it is back in todo: doing means someone is on it now. '
                'Hand to agent, or take it in a session, to pick it up again.')
AGENT_TAG = 'claude'  # the agent's queue
TAG_OFF = f' Tag taken off: {AGENT_TAG}.'
# never released: waits by design (task-agent WAITS, WAIT_TAG), and a job's own task (back in todo it would turn into an
# idea, and the nightly sweep would drop it)
KEEP_TAGS = ('parked', 'needs-spec', 'publish-wait', 'auto')
STUCK_HOURS = 6  # doing, no session at work and no news this long: stuck
NOT_ASKS = ('auto', 'decision', 'parked', 'idea')  # tags of tasks a job or a card filed, not his asks
# the order a row's state is picked in, and the page's order: what needs him first, done last
ASK_STATES = ('needs_you', 'red', 'stuck', 'unmerged', 'working', 'between', 'queued', 'done')

QUERY = """query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: PAGE, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number title url createdAt updatedAt isDraft headRefName headRefOid bodyText
      repository { name
        automerge: object(expression: "HEAD:.agent/automerge.json") { id }
        ci: object(expression: "HEAD:.github/workflows") { id } }
      commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
    } }
  }
}""".replace('PAGE', str(PAGE))

TASK_IN_TEXT = re.compile(r'/#/task/(\d+)|^[Tt]ask #(\d{3,6})\b', re.M)  # a task link, or a line that starts with it
TASK_IN_BRANCH = re.compile(r'(?:^|/)task-(\d{3,6})\b')
PR_URL = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/pull/\d+')
# A note that hands a PR in: the agent's own, or a session's `tasks ready`. A PR only mentioned is another task's.
OWN_PR = re.compile(r'(?:👉 PR|Ready for the merge gate:) (https://github\.com/[\w.-]+/[\w.-]+/pull/\d+)')
RED = ('FAILURE', 'ERROR')
WAIT_NOTE = '🔒 Waiting for merge: '  # never ⏳: a ⏳ note is a question for him (questions.task_note)

Run = Callable[..., Any]  # subprocess.run, or a fake in the tests


class PR(TypedDict):
    repo: str
    number: int
    title: str
    url: str
    draft: bool
    age_days: int
    path: str  # gate | none | unread
    red: bool
    tasks: list[int]
    marked: list[int]


def search(owner: str, run: Run = subprocess.run) -> list[dict[str, Any]]:
    """Every open PR in the owner's repos, as GitHub's search nodes. Raises on a failed or partial read."""
    nodes: list[dict[str, Any]] = []
    after: str | None = None
    for _ in range(PAGES):
        cmd = ['gh', 'api', 'graphql', '-F', f'q=is:pr is:open user:{owner}', '-f', f'query={QUERY}']
        if after:
            cmd += ['-F', f'after={after}']
        page = read_page(cmd, run)
        nodes += [n for n in page['nodes'] if n]
        if not page['pageInfo']['hasNextPage']:
            return nodes
        after = str(page['pageInfo']['endCursor'])
    raise RuntimeError(f'more than {PAGES * PAGE} open PRs: the read would be partial')


def read_page(cmd: list[str], run: Run, tries: int = 3) -> Any:
    """One search page; GitHub answers a heavy search with a 502 now and then (2026-12-14), so a page gets three tries."""
    for left in range(tries - 1, -1, -1):
        try:
            out = run(cmd, capture_output=True, text=True, timeout=60, check=True)
            return json.loads(out.stdout)['data']['search']
        except (subprocess.SubprocessError, ValueError, KeyError, TypeError):
            if not left:
                raise
            time.sleep(2)
    raise AssertionError('unreachable')


def pr_state(url: str, run: Run = subprocess.run) -> str | None:
    """OPEN, MERGED or CLOSED, or None when GitHub can't say."""
    try:
        out = run(['gh', 'pr', 'view', url, '--json', 'state', '-q', '.state'], capture_output=True, text=True,
                  timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    state = str(out.stdout).strip()
    return state if out.returncode == 0 and state in ('OPEN', 'MERGED', 'CLOSED') else None


def tasks_in(node: dict[str, Any]) -> set[int]:
    ids = {int(a or b) for a, b in TASK_IN_TEXT.findall(str(node.get('bodyText') or ''))}
    ids |= {int(x) for x in TASK_IN_BRANCH.findall(str(node.get('headRefName') or ''))}
    return ids


def built_in(node: dict[str, Any]) -> bool:
    """Only the gate's built-in rule could merge this PR: CI, no rules file, the owner's own repo. Then its tests decide."""
    repo: dict[str, Any] = node['repository']
    return bool(repo.get('ci') and not repo.get('automerge') and whose_repo(str(repo['name'])) == 'own')


def head_of(node: dict[str, Any]) -> tuple[str, str]:
    return str(node['url']).split('github.com/', 1)[1].split('/pull/')[0], str(node['headRefOid'])


class Tested:
    """Does a job run the tests of this PR's head (settings.runs_tests: running or failed counts, skipped never will)?
    Up to two calls a head, so an answer is kept for as long as the head is open: for good once its run is over (every
    job done, nothing new on the PR for SETTLED), else until it is asked again. At most NEW_READS heads are asked in one
    refresh, the longest unasked first; one with no answer yet is None, "not read yet"."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self.known: dict[tuple[str, str], bool] = {}
        self.over: set[tuple[str, str]] = set()
        self.asked: dict[tuple[str, str], float] = {}

    def refresh(self, nodes: list[dict[str, Any]], now: float) -> None:
        heads = {head_of(n): n for n in nodes if built_in(n)}
        self.known = {h: v for h, v in self.known.items() if h in heads}
        self.asked = {h: v for h, v in self.asked.items() if h in heads}
        self.over &= set(heads)
        for h in sorted((h for h in heads if h not in self.over), key=lambda h: self.asked.get(h, 0.0))[:NEW_READS]:
            self.asked[h] = now
            try:
                self.known[h], done = self.ask(*h)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as e:
                log.warning('loose ends: checks of %s at %s not read: %s', *h, e)
                continue
            if done and now - stamp(heads[h]['updatedAt']) > SETTLED:
                self.over.add(h)

    def ask(self, repo: str, head: str) -> tuple[bool, bool]:
        """(a job runs its tests, every job is done)."""
        def read(path: str) -> Any:
            return json.loads(self.run(['gh', 'api', f'repos/{repo}/{path}'], capture_output=True, text=True, timeout=60,
                                       check=True).stdout)
        jobs: list[Any] = read(f'commits/{head}/check-runs?per_page=100')['check_runs']
        names = [str(j['name']) for j in jobs
                 if j['app']['slug'] == 'github-actions' and j['conclusion'] not in ('skipped', 'neutral')]
        return (runs_tests(names, lambda: read(f'git/trees/{head}?recursive=1')),
                all(j['status'] == 'completed' for j in jobs))

    def path(self, node: dict[str, Any]) -> str:
        """The PR's merge path. Without the answer it is "unread": a stuck PR never hides among the fine ones."""
        if not built_in(node):
            return 'gate' if node['repository'].get('ci') and node['repository'].get('automerge') else 'none'
        return {True: 'gate', False: 'none', None: 'unread'}[self.known.get(head_of(node))]


def stamp(at: object) -> float:
    return datetime.fromisoformat(str(at).replace('Z', '+00:00')).timestamp()


def shape(node: dict[str, Any], linked: dict[str, set[int]], now: float, path: str) -> PR:
    """One open PR, in the words the page shows."""
    repo: dict[str, Any] = node['repository']
    commits: Any = node.get('commits') or {}
    found: list[Any] = commits.get('nodes') or []
    rolls: list[Any] = [c['commit'].get('statusCheckRollup') for c in found]
    last: Any = (rolls[-1] or {}) if rolls else {}
    checks: Any = last.get('state')
    created = stamp(node['createdAt'])
    marked = tasks_in(node)
    url = str(node['url'])
    return {'repo': str(repo['name']), 'number': int(node['number']), 'title': str(node['title']), 'url': url,
            'draft': bool(node.get('isDraft')), 'age_days': max(0, int((now - created) // 86400)),
            'path': path,
            'red': checks in RED, 'tasks': sorted(marked | linked.get(url, set())), 'marked': sorted(marked)}


def still_ahead(due: str, now: float) -> bool:
    """A due date (YYYY-MM-DD, or with THH:MM) that has not come yet, in his time zone."""
    return due > datetime.fromtimestamp(now, ZoneInfo(TIMEZONE)).strftime('%Y-%m-%dT%H:%M')[:len(due)]


class Loose:
    def __init__(self, store: Any, tasks: Any = None, questions: Any = None, run: Run = subprocess.run,
                 owner: str | None = None) -> None:
        self.store = store
        self.tasks = tasks
        self.questions = questions
        self.run = run
        self.owner: str = owner or str(OWNER.get('github') or '')
        self.prs: list[PR] | None = None  # the last good read
        self.tested = Tested(run)
        self.read_at = 0.0
        self.error: str | None = None
        self.busy = False
        self.lock = threading.Lock()

    def attach(self) -> None:
        """The task list asks held() before a task turns done (the first read starts with the hub's start-up jobs)."""
        if self.tasks is not None:
            self.tasks.hold = self.held

    def notes(self, tid: int) -> list[str]:
        task: Any = self.tasks.get(tid) if self.tasks is not None else None
        return [str(c['text']) for c in task['comments']] if task else []

    # ---- GitHub side

    def linked(self) -> dict[str, set[int]]:
        """PR url -> task ids whose notes or body name it (what the page shows as the PR's task)."""
        out: dict[str, set[int]] = {}
        with self.store.connect() as con:
            rows: list[Any] = con.execute(
                "SELECT task_id AS id, text FROM task_comments WHERE text LIKE '%/pull/%' "
                "UNION ALL SELECT id, body AS text FROM tasks WHERE body LIKE '%/pull/%'").fetchall()
        for r in rows:
            for url in PR_URL.findall(str(r['text'])):
                out.setdefault(url, set()).add(int(r['id']))
        return out

    def own_pr(self) -> list[int] | None:
        """The tasks whose own PR is open: its body or branch names the task, or a note on the task hands it in. None =
        GitHub is unread: an old list must not start an agent, nor say which tasks are held."""
        if self.prs is None or self.error:
            return None
        is_open = {p['url'] for p in self.prs}
        own = {tid for p in self.prs for tid in p['marked']}
        with self.store.connect() as con:
            rows: list[Any] = con.execute("SELECT task_id, text FROM task_comments WHERE text LIKE '%👉 PR http%' "
                                          "OR text LIKE '%Ready for the merge gate: http%'").fetchall()
        own |= {int(r['task_id']) for r in rows if is_open & set(OWN_PR.findall(str(r['text'])))}
        return sorted(own)

    def refresh(self) -> None:
        try:
            nodes = search(self.owner, self.run)
            now = time.time()
            linked = self.linked()
            self.tested.refresh(nodes, now)
            self.prs = sorted((shape(n, linked, now, self.tested.path(n)) for n in nodes), key=lambda p: -p['age_days'])
            self.read_at, self.error = now, None
        except Exception as e:  # GitHub down or a bad token: keep the last read, say so on the page
            log.warning('loose ends: GitHub read failed: %s', e)
            self.error = 'GitHub not read'
            self.read_at = time.time() - MAX_AGE + RETRY  # try again in a minute, not on every page view
        try:
            self.settle()
            if self.error is None:  # only on a fresh read: an open PR unseen must never let its task go
                self.release(time.time())
        except Exception:  # a failed write must not look like a failed GitHub read
            log.exception('loose ends: settling held tasks failed')
        finally:
            with self.lock:
                self.busy = False

    def kick(self, wait: bool = False) -> None:
        if not self.owner or time.time() - self.read_at < MAX_AGE:
            return
        with self.lock:
            if self.busy:
                return
            self.busy = True
        job = threading.Thread(target=self.refresh, daemon=True)
        job.start()
        if wait:
            job.join(120)

    # ---- done means merged

    def held(self, tid: int) -> list[str]:
        """The task's own PRs that GitHub says are open right now. Its own: named in its newest note (the PR its
        session reported, as the task agent's sync_prs reads it), or named anywhere on it while the PR's body or
        branch carries the task's marker. Each is checked live, so a PR merged a second ago never holds a close;
        GitHub unreadable holds nothing (never block on a blind spot)."""
        texts = [t for t in self.notes(tid) if not t.startswith(WAIT_NOTE)]
        newest = set(PR_URL.findall(texts[-1])) if texts else set[str]()
        named = {u for t in texts for u in PR_URL.findall(t)}
        marked = {p['url'] for p in self.prs or [] if tid in p['marked']}
        own = sorted(newest | (named & marked))
        return [u for u in own if pr_state(u, self.run) == 'OPEN']

    def settle(self) -> None:
        """A held task moves once every PR it waits on (its newest 🔒 note) has left OPEN on GitHub: one merged ->
        done, all closed unmerged -> back on his list. One GitHub can't read waits for the next pass."""
        if self.tasks is None:
            return
        with self.store.connect() as con:
            rows: list[Any] = con.execute("SELECT id FROM tasks WHERE status = 'doing' AND tags LIKE ?",
                                          (f'%"{HOLD_TAG}"%',)).fetchall()
        for r in rows:
            tid = int(r['id'])
            waits = [t for t in self.notes(tid) if t.startswith(WAIT_NOTE)]
            states = [pr_state(u, self.run) for u in (PR_URL.findall(waits[-1]) if waits else [])]
            if None in states or 'OPEN' in states:
                continue
            if 'MERGED' in states:  # done; the hold looks live again, so another open PR of its own holds it anew
                now = self.tasks.update(tid, {'status': 'done'})
                if not now or now['status'] != 'done':
                    continue  # held by its next PR: update() wrote that note, "done" here would be a lie
                self.tasks.comment(tid, '✅ Its PR merged on GitHub, so the task is done.', author='beacon')
            else:
                self.tasks.update(tid, {'status': 'todo'})
                self.tasks.comment(tid, '↩️ Its PR was closed without merging. Back on his list.', author='beacon')

    def working(self) -> set[str]:
        """The ids of the sessions at work right now, on any machine (the live snapshots)."""
        live_now: dict[str, Any] = self.store.live_now()
        machines: list[dict[str, Any]] = live_now.get('machines') or []
        out: set[str] = set()
        for m in machines:
            on: list[dict[str, Any]] = m.get('sessions') or []
            out |= {str(x['id']) for x in on if x.get('state') == 'working' and (x.get('idle_s') or 0) < 600}
        return out

    def release(self, now: float) -> list[int]:
        """Doing tasks idle for IDLE_DAYS go back to todo, minus the `claude` tag (see the module doc). Kept doing: a
        task held for its merge, one with an open PR of its own (named in its notes or body, or naming it), one waiting
        by design (KEEP_TAGS, a due date or a `Not before` day still ahead), one with a question open on his deck, one with a
        linked session at work right now. Returns the ids it moved."""
        if self.tasks is None or self.prs is None:
            return []
        open_prs = {p['url'] for p in self.prs}
        args = (now - IDLE_DAYS * 86400, f'%"{HOLD_TAG}"%')
        with self.store.connect() as con:
            rows: list[Any] = con.execute("SELECT id, body, tags, due FROM tasks WHERE status = 'doing' AND updated_at < ? "
                                          'AND tags NOT LIKE ?', args).fetchall()
            if not rows:
                return []
            sess: list[Any] = con.execute(
                "SELECT l.task_id, l.session_id FROM task_sessions l JOIN tasks t ON t.id = l.task_id "
                "WHERE t.status = 'doing' AND t.updated_at < ? AND t.tags NOT LIKE ?", args).fetchall()
            texts: list[Any] = con.execute(
                "SELECT c.task_id, c.text FROM task_comments c JOIN tasks t ON t.id = c.task_id WHERE "
                "c.text LIKE '%/pull/%' AND t.status = 'doing' AND t.updated_at < ? AND t.tags NOT LIKE ?", args).fetchall()
            asked: list[Any] = con.execute(
                "SELECT DISTINCT q.task_id FROM questions q JOIN tasks t ON t.id = q.task_id WHERE q.status = 'open' "
                "AND t.status = 'doing' AND t.updated_at < ? AND t.tags NOT LIKE ?", args).fetchall()
        working = self.working()
        busy = {int(r['task_id']) for r in sess if str(r['session_id']) in working}
        named: dict[int, set[str]] = {}
        for tid_, text in [(r['task_id'], r['text']) for r in texts] + [(r['id'], r['body']) for r in rows]:
            named.setdefault(int(tid_), set()).update(PR_URL.findall(str(text or '')))
        busy |= {t for t, urls in named.items() if urls & open_prs}
        busy |= {t for p in self.prs for t in p['tasks']}  # a PR that names the task in its body or branch
        busy |= {int(r['id']) for r in rows if set(json.loads(r['tags'] or '[]')) & set(KEEP_TAGS)}
        busy |= {int(r['id']) for r in rows if for_later([str(r['body'] or '')])}  # planned for a later day
        busy |= {int(r['id']) for r in rows if still_ahead(str(r['due'] or ''), now)}
        busy |= {int(r['task_id']) for r in asked}  # a question open on his deck: the pause is his, not abandonment
        mine = f'https://github.com/{self.owner}/'
        for t, urls in named.items():  # a PR outside his repos is not in the search: ask GitHub, keep it when unsure
            if t not in busy and any(pr_state(u, self.run) in ('OPEN', None) for u in urls if not u.startswith(mine)):
                busy.add(t)
        moved: dict[int, list[str]] = {}  # with the tags it had: the log line is the way back
        for r in rows:
            tid = int(r['id'])
            if tid in busy:
                continue
            old: list[str] = json.loads(r['tags'] or '[]')
            tags = [t for t in old if t != AGENT_TAG]
            try:  # only while still doing: a claim or a close since the read wins
                self.tasks.update(tid, {'status': 'todo', 'tags': tags, 'if_status': 'doing'})
            except ValueError:
                continue
            self.tasks.comment(tid, RELEASE_NOTE + (TAG_OFF if AGENT_TAG in old else ''), author='beacon')
            moved[tid] = old
        if moved:
            log.info('loose ends: %d idle doing tasks back to todo, with the tags they had: %s', len(moved), json.dumps(moved))
        return list(moved)

    # ---- the page

    def stalled(self, now: float) -> list[dict[str, Any]]:
        cut = now - STALL_HOURS * 3600
        with self.store.connect() as con:
            rows: list[Any] = con.execute(
                "SELECT id, project, title, updated_at FROM tasks WHERE status = 'doing' "
                "AND updated_at < ? AND tags NOT LIKE ? ORDER BY updated_at", (cut, f'%"{HOLD_TAG}"%')).fetchall()
        return [{'id': r['id'], 'project': r['project'], 'title': r['title'],
                 'idle_days': int((now - float(r['updated_at'])) // 86400)} for r in rows]

    def asks(self, now: float) -> list[dict[str, Any]]:
        """His asks of the last ASK_DAYS (tasks, minus the ones jobs and cards file), each with one true state and
        where a tap goes: needs_you (a decision open on it) > red (its PR fails checks) > stuck (doing, nothing at
        work, no news for STUCK_HOURS) > unmerged (its PR open) > working (a linked session at work) > between (doing,
        quiet less than STUCK_HOURS) > queued (not started) > done. Read from the task list, GitHub and the live
        sessions, never from what a session said."""
        with self.store.connect() as con:
            rows: list[Any] = con.execute(
                "SELECT id, project, title, status, tags, updated_at, closed_at FROM tasks WHERE created_at > ? "
                "AND status != 'dropped' ORDER BY id DESC", (now - ASK_DAYS * 86400,)).fetchall()
            mine = [r for r in rows if not set(json.loads(r['tags'] or '[]')) & set(NOT_ASKS)]
            cut = (now - ASK_DAYS * 86400,)
            sess: list[Any] = con.execute('SELECT l.task_id, l.session_id FROM task_sessions l JOIN tasks t ON t.id = l.task_id '
                                          'WHERE t.created_at > ? ORDER BY l.linked_at', cut).fetchall()
            asked: list[Any] = con.execute("SELECT q.task_id, q.id FROM questions q JOIN tasks t ON t.id = q.task_id "
                                           "WHERE q.status = 'open' AND t.created_at > ?", cut).fetchall()
        working = self.working()
        by_task: dict[int, list[str]] = {}
        for r in sess:
            by_task.setdefault(int(r['task_id']), []).append(str(r['session_id']))
        q = {int(r['task_id']): int(r['id']) for r in asked}
        prs: dict[int, list[PR]] = {}
        for p in self.prs or []:
            for t in p['tasks']:
                prs.setdefault(t, []).append(p)
        out: list[dict[str, Any]] = []
        for r in mine:
            tid = int(r['id'])
            ss = by_task.get(tid, [])
            live = [x for x in ss if x in working]
            own = prs.get(tid, [])
            red = [p for p in own if p['red']]
            quiet = (now - float(r['updated_at'])) / 3600
            if r['status'] == 'done':
                state = 'done'
            elif tid in q:
                state = 'needs_you'
            elif red:
                state = 'red'
            elif own or HOLD_TAG in (r['tags'] or ''):
                state = 'working' if live else 'unmerged'
            elif live:
                state = 'working'
            elif r['status'] == 'doing':
                state = 'stuck' if quiet >= STUCK_HOURS else 'between'
            else:
                state = 'queued'
            pr = (red or own or [None])[0]
            name = str(PROJECT_NAMES.get(r['project']) or r['project'])
            out.append({'id': tid, 'project': name, 'title': r['title'], 'state': state,
                        'hours': int(quiet), 'session': (live or ss or [None])[-1], 'question': q.get(tid),
                        'pr': pr['url'] if pr else None, 'pr_repo': pr['repo'] if pr else None})
        out.sort(key=lambda a: (ASK_STATES.index(a['state']), a['hours']))
        return out

    def waiting(self) -> int:
        return 0 if self.questions is None else len(self.questions.list(limit=500))

    def view(self) -> dict[str, Any]:
        self.kick()
        now = time.time()
        read = self.prs is not None
        prs = self.prs or []
        stalled = self.stalled(now)
        repos: dict[str, int] = {}
        for p in prs:
            if p['path'] == 'none':
                repos[p['repo']] = repos.get(p['repo'], 0) + 1
        return {
            'read_at': self.read_at if read else None, 'error': self.error,
            'counts': {'unmerged': len(prs) if read else None, 'no_path': sum(repos.values()),
                       'path_unread': sum(p['path'] == 'unread' for p in prs),
                       'no_task': sum(not p['tasks'] for p in prs), 'old': sum(p['age_days'] >= OLD_DAYS for p in prs),
                       'red': sum(p['red'] for p in prs) if read else None,
                       'stalled': len(stalled), 'waiting': self.waiting()},
            'no_path_repos': sorted(repos.items(), key=lambda kv: -kv[1]),
            'prs': prs,
            'own_pr': self.own_pr(),  # what the task agent may start while it only finishes open PRs
            'stalled': stalled,
            'asks': self.asks(now),
        }

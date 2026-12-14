"""Loose ends (task 2480): what his sessions left unfinished, as four counts on top of Team.

The owner runs many sessions at once and cannot remember what each left behind (2026-12-14: 209 open PRs, 189 tied to
no task, 138 tasks "doing" and 80 of them untouched for two days). Sessions said "done" while their PR sat unmerged, or
ended on "another session's test is broken". This module reads the truth from GitHub and the task list, never from
what a session said:

- unmerged: every open PR in his repos (one GitHub search), each marked with
  - its merge path: `gate` when its repo has `.agent/automerge.json` and CI (Beacon's merge gate can land it), else
    `none` (it waits for a person forever: the pile that grows),
  - its task: a task id in its body or branch, or a task note that links it,
  - red: its checks fail.
- stalled: tasks marked doing that nobody touched for STALL_HOURS.
- waiting: decisions open on his deck.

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

from settings import OWNER
from tasks import HOLD_TAG

log = logging.getLogger('beacon.loose')

MAX_AGE = 600
PAGE = 50  # a page of 100 with labels and checks times out on GitHub's side (2026-12-14)
PAGES = 10
STALL_HOURS = 48
RETRY = 60  # seconds after a failed read
OLD_DAYS = 7

QUERY = """query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: PAGE, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number title url createdAt updatedAt isDraft headRefName bodyText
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
RED = ('FAILURE', 'ERROR')
WAIT_NOTE = '🔒 Waiting for merge: '  # never ⏳: a ⏳ note is a question for him (questions.task_note)


def search(owner, run=subprocess.run):
    """Every open PR in the owner's repos, as GitHub's search nodes. Raises on a failed or partial read."""
    nodes, after = [], None
    for _ in range(PAGES):
        cmd = ['gh', 'api', 'graphql', '-F', f'q=is:pr is:open user:{owner}', '-f', f'query={QUERY}']
        if after:
            cmd += ['-F', f'after={after}']
        page = read_page(cmd, run)
        nodes += [n for n in page['nodes'] if n]
        if not page['pageInfo']['hasNextPage']:
            return nodes
        after = page['pageInfo']['endCursor']
    raise RuntimeError(f'more than {PAGES * PAGE} open PRs: the read would be partial')


def read_page(cmd, run, tries=3):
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


def pr_state(url, run=subprocess.run):
    """OPEN, MERGED or CLOSED, or None when GitHub can't say."""
    try:
        out = run(['gh', 'pr', 'view', url, '--json', 'state', '-q', '.state'], capture_output=True, text=True,
                  timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    state = out.stdout.strip()
    return state if out.returncode == 0 and state in ('OPEN', 'MERGED', 'CLOSED') else None


def tasks_in(node):
    ids = {int(a or b) for a, b in TASK_IN_TEXT.findall(node.get('bodyText') or '')}
    ids |= {int(x) for x in TASK_IN_BRANCH.findall(node.get('headRefName') or '')}
    return ids


def shape(node, linked, now):
    """One open PR, in the words the page shows."""
    repo = node['repository']
    rolls = [c['commit'].get('statusCheckRollup') for c in (node.get('commits') or {}).get('nodes') or []]
    checks = (rolls[-1] or {}).get('state') if rolls else None
    created = parse_time(node['createdAt'])
    marked = tasks_in(node)
    tasks = sorted(marked | linked.get(node['url'], set()))
    return {'repo': repo['name'], 'number': node['number'], 'title': node['title'], 'url': node['url'],
            'draft': bool(node.get('isDraft')), 'age_days': max(0, int((now - created) // 86400)),
            'path': 'gate' if repo.get('automerge') and repo.get('ci') else 'none',
            'red': checks in RED, 'tasks': tasks, 'marked': sorted(marked)}


def parse_time(iso):
    from datetime import datetime
    return datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()


class Loose:
    def __init__(self, store, tasks=None, questions=None, run=subprocess.run, owner=None):
        self.store = store
        self.tasks = tasks
        self.questions = questions
        self.run = run
        self.owner = owner or OWNER.get('github') or ''
        self.prs = None      # the last good read: list of shaped PRs
        self.read_at = 0.0
        self.error = None
        self.busy = False
        self.lock = threading.Lock()

    def attach(self):
        """The task list asks held() before a task turns done (the first read starts with the hub's start-up jobs)."""
        if self.tasks is not None:
            self.tasks.hold = self.held

    # ---- GitHub side

    def linked(self):
        """PR url -> task ids whose notes or body name it."""
        out = {}
        with self.store.connect() as con:
            rows = con.execute("SELECT task_id AS id, text FROM task_comments WHERE text LIKE '%/pull/%' "
                               "UNION ALL SELECT id, body AS text FROM tasks WHERE body LIKE '%/pull/%'").fetchall()
        for r in rows:
            for url in PR_URL.findall(r['text']):
                out.setdefault(url, set()).add(r['id'])
        return out

    def refresh(self):
        try:
            nodes = search(self.owner, self.run)
            now = time.time()
            linked = self.linked()
            self.prs = sorted((shape(n, linked, now) for n in nodes), key=lambda p: -p['age_days'])
            self.read_at, self.error = now, None
        except Exception as e:  # GitHub down or a bad token: keep the last read, say so on the page
            log.warning('loose ends: GitHub read failed: %s', e)
            self.error = 'GitHub not read'
            self.read_at = time.time() - MAX_AGE + RETRY  # try again in a minute, not on every page view
        try:
            self.settle()
        except Exception:  # a failed write must not look like a failed GitHub read
            log.exception('loose ends: settling held tasks failed')
        finally:
            with self.lock:
                self.busy = False

    def kick(self, wait=False):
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

    def held(self, tid):
        """The task's own PRs that GitHub says are open right now. Its own: named in its newest note (the PR its
        session reported, as the task agent's sync_prs reads it), or named anywhere on it while the PR's body or
        branch carries the task's marker. Each is checked live, so a PR merged a second ago never holds a close;
        GitHub unreadable holds nothing (never block on a blind spot)."""
        task = self.tasks.get(tid) if self.tasks is not None else None
        notes = task['comments'] if task else []
        texts = [c['text'] for c in notes if not c['text'].startswith(WAIT_NOTE)]
        newest = set(PR_URL.findall(texts[-1])) if texts else set()
        named = {u for t in texts for u in PR_URL.findall(t)}
        marked = {p['url'] for p in self.prs or [] if tid in p.get('marked', ())}
        own = sorted(newest | (named & marked))
        return [u for u in own if pr_state(u, self.run) == 'OPEN']

    def settle(self):
        """A held task moves once every PR it waits on (its newest 🔒 note) has left OPEN on GitHub: one merged ->
        done, all closed unmerged -> back on his list. One GitHub can't read waits for the next pass."""
        if self.tasks is None:
            return
        with self.store.connect() as con:
            rows = con.execute("SELECT id FROM tasks WHERE status = 'doing' AND tags LIKE ?",
                               (f'%"{HOLD_TAG}"%',)).fetchall()
        for r in rows:
            notes = [c['text'] for c in self.tasks.get(r['id'])['comments'] if c['text'].startswith(WAIT_NOTE)]
            urls = PR_URL.findall(notes[-1]) if notes else []
            states = [pr_state(u, self.run) for u in urls]
            if None in states or 'OPEN' in states:
                continue
            if 'MERGED' in states:  # done; the hold looks live again, so another open PR of its own holds it anew
                self.tasks.update(r['id'], {'status': 'done'})
                self.tasks.comment(r['id'], '✅ Its PR merged on GitHub, so the task is done.', author='beacon')
            else:
                self.tasks.update(r['id'], {'status': 'todo'})
                self.tasks.comment(r['id'], '↩️ Its PR was closed without merging. Back on his list.', author='beacon')

    # ---- the page

    def stalled(self, now):
        cut = now - STALL_HOURS * 3600
        with self.store.connect() as con:
            rows = con.execute("SELECT id, project, title, updated_at FROM tasks WHERE status = 'doing' "
                               "AND updated_at < ? AND tags NOT LIKE ? ORDER BY updated_at",
                               (cut, f'%"{HOLD_TAG}"%')).fetchall()
        return [{'id': r['id'], 'project': r['project'], 'title': r['title'],
                 'idle_days': int((now - r['updated_at']) // 86400)} for r in rows]

    def waiting(self):
        if self.questions is None:
            return []
        return [{'id': q['id'], 'question': q['question'], 'project': q['project']}
                for q in self.questions.list(limit=500)]

    def view(self):
        self.kick()
        now = time.time()
        prs = self.prs or []
        stalled = self.stalled(now)
        waiting = self.waiting()
        no_path = [p for p in prs if p['path'] == 'none']
        repos = {}
        for p in no_path:
            repos[p['repo']] = repos.get(p['repo'], 0) + 1
        return {
            'read_at': self.read_at if self.prs is not None else None, 'error': self.error,
            'counts': {'unmerged': len(prs) if self.prs is not None else None,
                       'no_path': len(no_path), 'no_task': sum(not p['tasks'] for p in prs),
                       'old': sum(p['age_days'] >= OLD_DAYS for p in prs),
                       'red': sum(p['red'] for p in prs) if self.prs is not None else None,
                       'stalled': len(stalled), 'waiting': len(waiting)},
            'no_path_repos': sorted(repos.items(), key=lambda kv: -kv[1]),
            'prs': prs,
            'stalled': stalled,
        }

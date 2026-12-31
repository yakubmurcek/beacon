"""Outdated copies (task 1886): every listed checkout and file on every machine, compared with its source.

Five times a bug traced back to one box running an old copy of a script, tool or config (the last: a CLI whose daily
GitHub refresh failed on an expired login, 2026-11-22). Each fix covered one copy; this watches all of them.

- The collector reports local facts only (collector/host.py `fresh`): each checkout's HEAD, commit time, branch and
  dirtiness, each file's sha256. It makes no network call for them, so a box whose login or network broke still
  reports what it has.
- The hub compares with the source on its own credentials: a GitHub repo's default-branch head (`gh api`, cached),
  or a file of the hub's own checkout. A copy older than the source past its grace is a machine problem: red on
  /machines and one alarm line in the inbox (hub/machines.py).
- The collector pulls a clean checkout the hub calls stale (`git pull --ff-only`), so he only hears when that failed.
- The hub itself: Python code its checkout got after the process started runs only after a restart (`Running`).
- Two checks need no list: a tool (Claude Code, Codex) far behind the newest version on another machine, and a
  machine whose sessions post no cards through their hook while the nightly backstop keeps filling them in.

The list lives in the settings (`freshness` in config.example.json): checkouts by path and repo, files by path and
the file they copy (in the hub's checkout, or `repo` on GitHub), each with the machines it applies to and a grace in hours; `strict` lists the
machines where a checkout must stay on its branch.
"""
import hashlib
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime

from settings import CONFIG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD_EVERY = 600          # seconds between GitHub head lookups per repo
DEFAULT_GRACE_H = 26      # a daily refresh plus slack
HISTORY = 50            # versions of a hub file read to date a copy (hub/freshness.py Sources.behind)
HOOK_WINDOW = 2 * 86400   # cards looked at for the hook check
HOOK_MIN_MISSED = 3       # backstop-filled turns, with no hook card, before a machine counts as deaf


def spec():
    return CONFIG.get('freshness') or {}


def applies(item, machine):
    ms = item.get('machines')
    return not ms or machine in ms


def inventory(machine):
    """What one machine should report: its checkouts and files, by name and path(s)."""
    s = spec()
    def paths(item):
        p = item.get('path')
        return [p] if isinstance(p, str) else list(p or [])
    return {'checkouts': [{'name': c['name'], 'paths': paths(c)} for c in s.get('checkouts') or [] if applies(c, machine)],
            'files': [{'name': f['name'], 'paths': paths(f)} for f in s.get('files') or [] if applies(f, machine)]}


class Running:
    """The code this process started from, against what its checkout holds now. A pull changes `web/` at once and the
    server only at its next restart: on 2026-12-26 the hub ran hours-old code while every page looked fine."""
    GRACE = 600                # a deploy restarts within this
    FOLDERS = ('hub', 'collector', 'jobsearch')
    LOOSE = ('client/tasks', 'collector/collect.py')  # loaded by path (hub/gate.py, hub/week.py), so not in sys.modules

    def __init__(self, root=ROOT, loaded=None):
        self.root = root
        self.loaded = loaded or self._loaded
        self._seen = {}        # path -> ((mtime, size), sha): a file is read again only once it changed
        self.since = None      # when the checkout was first seen to differ
        self.started_at = time.time()
        self.commit = self._commit()
        self.had = {p: self._sha(p) for p in self._python()}

    def _commit(self):
        try:
            return subprocess.check_output(['git', '-C', self.root, 'rev-parse', 'HEAD'], text=True, timeout=5,
                                           stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.SubprocessError):  # no git here, or a copy that is no checkout
            return None

    def _python(self):
        out: set[str] = set(self.LOOSE)
        for top in self.FOLDERS:
            for d, _, files in os.walk(os.path.join(self.root, top)):
                out.update(self._rel(os.path.join(d, f)) for f in files if f.endswith('.py'))
        return out

    def _rel(self, path):
        return os.path.relpath(path, self.root).replace(os.sep, '/')

    def _loaded(self):
        """The checkout's files this process runs: a changed collector or test file needs no restart."""
        files = [getattr(m, '__file__', None) for m in list(sys.modules.values())]
        return {self._rel(f) for f in files if f and os.path.abspath(f).startswith(self.root + os.sep)} | set(self.LOOSE)

    def _sha(self, path):
        full = os.path.join(self.root, path)
        try:
            st = os.stat(full)
            mark = (st.st_mtime_ns, st.st_size)
            if self._seen.get(path, (None,))[0] != mark:
                with open(full, 'rb') as f:
                    self._seen[path] = (mark, hashlib.sha256(f.read()).hexdigest())
        except OSError:
            return None
        return self._seen[path][1]

    def view(self, now):
        """GET /api/meta `code`: the commit it started from, and what changed under it since when."""
        changed = sorted(p for p in self.loaded() if p in self.had and self._sha(p) != self.had[p])
        self.since = (self.since or now) if changed else None
        return {'commit': self.commit, 'started_at': self.started_at, 'changed': changed, 'changed_since': self.since}

    def problem(self, machine, now):
        """The hub's own drift line once the grace is over, else None."""
        since = self.view(now)['changed_since']
        if since is None or now - since < self.GRACE:
            return None
        return {'key': f'drift:{machine}:hub-code', 'since': since, 'name': 'Beacon (restart its service)',
                'text': 'Beacon runs older code than its checkout holds: restart it'}


def version_tuple(text):
    m = re.search(r'(?<!\d)(\d+)\.(\d+)\.(\d+)', text or '')  # a number's start only: one try per digit run
    return tuple(int(x) for x in m.groups()) if m else None


class Sources:
    """The source side, on the hub's own credentials: repo heads (cached) and its checkout's files."""

    def __init__(self, gh=None):
        self._heads = {}   # repo -> (checked at, (sha, commit time) or None)
        self._lock = threading.Lock()
        self.gh = gh or self._gh
        self.failing = {}  # repo -> since when its head can't be read (the watcher's own blind spot)

    @staticmethod
    def _gh(repo):
        out = subprocess.run(['gh', 'api', f'repos/{repo}/commits/HEAD', '--jq', '.sha + " " + .commit.committer.date'],
                             capture_output=True, text=True, timeout=15, check=False)
        if out.returncode != 0:
            return None
        sha, _, date = out.stdout.strip().partition(' ')
        return sha, datetime.fromisoformat(date.replace('Z', '+00:00')).timestamp()

    def head(self, repo, now):
        with self._lock:
            at, got = self._heads.get(repo, (0, None))
            if now - at < HEAD_EVERY:
                return got
        try:
            got = self.gh(repo)
        except (OSError, subprocess.SubprocessError, ValueError):
            got = None
        with self._lock:
            if got:
                self.failing.pop(repo, None)
            else:
                self.failing.setdefault(repo, now)
                got = self._heads.get(repo, (0, None))[1]  # keep the last good head
            self._heads[repo] = (now, got)
        return got

    def missing_since(self, repo, sha, head, now):
        """When a checkout at `sha` started missing changes: the time of the oldest commit between it and `head`, through
        GitHub's compare. None when GitHub can't say (a commit it never saw, no answer). Measured from the newest commit
        instead, a repo that changes every day kept an old checkout inside its grace for good."""
        if not sha:
            return None
        key = f'since:{repo}:{sha}'
        with self._lock:
            at, got = self._heads.get(key, (0, None))
            if (got and got[0] == head) or now - at < HEAD_EVERY:
                return got[1] if got else None
        try:
            since = self.oldest(repo, sha, head)
        except (OSError, subprocess.SubprocessError, ValueError):
            since = None
        with self._lock:
            self._heads[key] = (now, (head, since) if since else None)
        return since

    @staticmethod
    def oldest(repo, sha, head):
        out = subprocess.run(['gh', 'api', f'repos/{repo}/compare/{sha}...{head}',
                              '--jq', '.commits[0].commit.committer.date // ""'],
                             capture_output=True, text=True, timeout=15, check=False)
        said = out.stdout.strip()
        return datetime.fromisoformat(said.replace('Z', '+00:00')).timestamp() if out.returncode == 0 and said else None

    def repo_file(self, repo, source, now):
        """(sha256, last commit time) of a file in another repo, through GitHub, cached like the heads."""
        key = f'{repo}:{source}'
        with self._lock:
            at, got = self._heads.get(key, (0, None))
            if now - at < HEAD_EVERY:
                return got
        try:
            raw = subprocess.run(['gh', 'api', f'repos/{repo}/contents/{source}', '-H', 'Accept: application/vnd.github.raw'],
                                 capture_output=True, timeout=15, check=False)
            when = subprocess.run(['gh', 'api', f'repos/{repo}/commits?path={source}&per_page=1',
                                   '--jq', '.[0].commit.committer.date'], capture_output=True, text=True, timeout=15, check=False)
            got = (hashlib.sha256(raw.stdout).hexdigest(),
                   datetime.fromisoformat(when.stdout.strip().replace('Z', '+00:00')).timestamp()) \
                if raw.returncode == 0 and when.returncode == 0 else None
        except (OSError, subprocess.SubprocessError, ValueError):
            got = None
        with self._lock:
            if got:
                self.failing.pop(key, None)
            else:
                self.failing.setdefault(key, now)
                got = self._heads.get(key, (0, None))[1]
            self._heads[key] = (now, got)
        return got

    @staticmethod
    def file(source):
        """(sha256, last commit time) of a file in the hub's checkout, or None."""
        path = os.path.join(ROOT, source)
        try:
            with open(path, 'rb') as f:
                digest = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            return None
        try:
            out = subprocess.run(['git', '-C', ROOT, 'log', '-1', '--format=%ct', '--', source],
                                 capture_output=True, text=True, timeout=5, check=False)
            changed = int(out.stdout.strip() or 0)
        except (OSError, subprocess.SubprocessError, ValueError):
            changed = 0
        return digest, changed or time.time()

    def behind(self, source, copy_sha):
        """When a copy of a file in the hub's checkout started missing changes: the time of the first commit after the
        newest version that matches the copy, or of the oldest commit read when none matches (a hand edit, a copy older
        than the window). None when the history can't be read. Measured from the latest change instead, a source that
        changes every day kept a three-day-old copy inside its grace for good (task 1846, 2026-11-28)."""
        hist = self.history(source)
        if not hist:
            return None
        for i, (digest, _) in enumerate(hist):
            if digest == copy_sha:
                return hist[i - 1][1] if i else None  # i == 0: the copy is the newest version
        return hist[-1][1]

    def history(self, source):
        """[(sha256, commit time)] of a hub checkout file's last HISTORY versions, newest first; cached per latest commit."""
        try:
            log = subprocess.run(['git', '-C', ROOT, 'log', f'-{HISTORY}', '--format=%H %ct', '--', source],
                                 capture_output=True, text=True, timeout=5, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        commits = [line.split() for line in log.stdout.splitlines() if line.strip()]
        if log.returncode != 0 or not commits:
            return None
        key = f'history:{source}'
        with self._lock:
            got = self._heads.get(key)
            if got and got[0] == commits[0][0]:
                return got[1]
        hist = []
        for sha, when in commits:
            try:
                blob = subprocess.run(['git', '-C', ROOT, 'show', f'{sha}:{source}'], capture_output=True, timeout=5, check=False)
            except (OSError, subprocess.SubprocessError):
                return None
            if blob.returncode != 0:  # the file was deleted or renamed in this commit: no older versions to match
                break
            hist.append((hashlib.sha256(blob.stdout).hexdigest(), int(when)))
        with self._lock:
            self._heads[key] = (commits[0][0], hist)
        return hist


def check(machine, fresh, sources, now):
    """Problems for one machine's `fresh` report: [{key, text, since, fix?}]. `since` is when it went stale."""
    s = spec()
    out = []
    got = {c['name']: c for c in (fresh or {}).get('checkouts') or []}
    for c in s.get('checkouts') or []:
        if not applies(c, machine) or c['name'] not in got:
            continue
        mine = got[c['name']]
        branch = c.get('branch', 'main')
        if mine.get('branch') != branch:
            if machine in (c.get('strict') or []):  # nobody works there: a side branch is a stuck copy
                out.append({'key': f"drift:{machine}:{c['name']}", 'since': mine.get('time'), 'name': c['name'],
                            'text': f"{c['name']} is stuck on branch {mine.get('branch')}, not {branch}"})
            continue  # elsewhere an agent's working branch: not a copy anyone runs
        head = sources.head(c['repo'], now)
        if not head or mine.get('sha') == head[0] or (mine.get('time') or 0) >= head[1]:
            continue  # the same, or ahead (a local commit not pushed yet)
        since = sources.missing_since(c['repo'], mine.get('sha'), head[0], now) or head[1]
        if now - since < 3600 * c.get('grace_h', DEFAULT_GRACE_H):
            continue
        hours = round((now - since) / 3600)
        dirty = ' (local edits block its update)' if mine.get('dirty') else ''
        out.append({'key': f"drift:{machine}:{c['name']}", 'since': since, 'fix': 'pull' if not mine.get('dirty') else None,
                    'name': c['name'], 'text': f"{c['name']} is outdated: missing {hours} h of changes{dirty}"})
    files = {f['name']: f for f in (fresh or {}).get('files') or []}
    for f in s.get('files') or []:
        if not applies(f, machine) or f['name'] not in files:
            continue
        src = sources.repo_file(f['repo'], f['source'], now) if f.get('repo') else sources.file(f['source'])
        mine = files[f['name']].get('sha256')
        if not src or mine == src[0]:
            continue
        # A hub file is dated from the first change the copy lacks; a GitHub one only from its latest change.
        since = (None if f.get('repo') else sources.behind(f['source'], mine)) or src[1]
        if now - since < 3600 * f.get('grace_h', DEFAULT_GRACE_H):
            continue
        hist = None if f.get('repo') else sources.history(f['source'])
        if hist and mine not in {digest for digest, _ in hist}:  # no version main ever had: not old, another one
            text = f"{f['name']} is not a version from main (edited there, or installed from a branch)"
        else:
            text = f"{f['name']} is an old copy (missing changes from {round((now - since) / 3600)} h ago)"
        out.append({'key': f"drift:{machine}:{f['name']}", 'since': since, 'name': f['name'], 'text': text})
    return out


def version_lag(machines):
    """{machine: [problem]} for tools far behind the newest copy on another reporting machine."""
    lags = spec().get('version_lag') or {}
    out = {}
    for tool, allowed in lags.items():
        have = {m['machine']: version_tuple((m.get('versions') or {}).get(tool)) for m in machines if m['online']}
        have = {k: v for k, v in have.items() if v}
        if len(have) < 2:
            continue
        top = max(have.values())
        for name, v in have.items():
            if v[:2] < top[:2] or top[2] - v[2] > allowed:
                # A major version behind is reported only: a tool's own updater stays on its major line
                # (OpenCode 1.x upgrades to 1.x), so asking it again every round would never help.
                out.setdefault(name, []).append({
                    'key': f'drift:{name}:{tool}', 'since': None, 'name': tool, 'fix': 'update' if v[0] == top[0] else None,
                    'text': f"{tool} {'.'.join(map(str, v))} is outdated (newest here {'.'.join(map(str, top))})"})
    return out


CARDS = 'SELECT machine, source, COUNT(*) n FROM endings WHERE created_at > ? GROUP BY machine, source'
# A job's session: known by its id, or (a run too short to be seen live) by the title it shares with a known one there.
CARDS_WITHOUT_JOBS = '''
SELECT machine, source, COUNT(*) n FROM endings WHERE created_at > ?
  AND session_id NOT IN (SELECT session FROM job_runs WHERE session IS NOT NULL)
  AND machine || '|' || coalesce(title, '') NOT IN (
    SELECT k.machine || '|' || k.title FROM job_runs j JOIN endings k ON k.session_id = j.session
    WHERE k.machine IS NOT NULL AND k.title IS NOT NULL)
GROUP BY machine, source'''


def deaf_hooks(con, now):
    """{machine: problem} for machines whose session cards all came from the backstop lately: their hooks are dead.
    Sessions a background job ran (`job_runs`) don't count: those run without hooks on purpose."""
    jobs = con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'job_runs'").fetchone()
    try:
        rows = con.execute(CARDS_WITHOUT_JOBS if jobs else CARDS, (now - HOOK_WINDOW,)).fetchall()
    except sqlite3.OperationalError:  # no endings table (a hub without the feed)
        return {}
    seen = {}
    for r in rows:
        seen.setdefault(r['machine'], {})[r['source']] = r['n']
    return {m: {'key': f'drift:{m}:hooks', 'since': None, 'name': 'session hooks',
                'text': f"its sessions post no cards: {c.get('backstop', 0)} came only from the nightly backstop (old tasks CLI or hooks?)"}
            for m, c in seen.items() if m and not c.get('hook') and c.get('backstop', 0) >= HOOK_MIN_MISSED}

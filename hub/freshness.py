"""Outdated copies (task 1886): every listed checkout and file on every machine, compared with its source.

Five times a bug traced back to one box running an old copy of a script, tool or config (the last: a CLI whose daily
GitHub refresh failed on an expired login, 2026-11-22). Each fix covered one copy; this watches all of them.

- The collector reports local facts only (collector/host.py `fresh`): each checkout's HEAD, commit time, branch and
  dirtiness, each file's sha256. It makes no network call for them, so a box whose login or network broke still
  reports what it has.
- The hub compares with the source on its own credentials: a GitHub repo's default-branch head (`gh api`, cached),
  or a file of the hub's own checkout. A copy older than the source past its grace is a machine problem: red on
  /machines and one Telegram line (hub/machines.py).
- A checkout is dated from when the first change it lacks landed on the source branch, not from the newest head:
  dated from the head, every merge restarted the grace and a copy stuck for hours stayed green on a busy day.
- The collector moves a clean checkout the hub calls stale (`git pull --ff-only`; a detached one, `branch: "HEAD"`,
  by `git fetch` + `git checkout --detach origin/main`), so he only hears when that failed.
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
import threading
import time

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


def version_tuple(text):
    m = re.search(r'(?<!\d)(\d+)\.(\d+)\.(\d+)', text or '')  # a number's start only: one try per digit run
    return tuple(int(x) for x in m.groups()) if m else None


NOTHING_MISSING = float('inf')  # Sources.landed: the copy has every change of the head, never late


class Sources:
    """The source side, on the hub's own credentials: repo heads (cached) and its checkout's files."""

    def __init__(self, gh=None, compare=None, activity=None):
        self._heads = {}   # repo -> (checked at, (sha, commit time) or None)
        self._lock = threading.Lock()
        self.gh = gh or self._gh
        self.compare = compare or self._compare
        self.activity = activity or self._activity
        self.failing = {}  # repo -> since when its head can't be read (the watcher's own blind spot)

    @staticmethod
    def _gh(repo):
        out = subprocess.run(['gh', 'api', f'repos/{repo}/commits/HEAD', '--jq', '.sha + " " + .commit.committer.date'],
                             capture_output=True, text=True, timeout=15, check=False)
        if out.returncode != 0:
            return None
        sha, _, date = out.stdout.strip().partition(' ')
        from datetime import datetime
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
            from datetime import datetime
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
    def _compare(repo, base, head):
        """[(sha, commit time, first parent sha)] of the commits head has and base lacks (every page), or None."""
        out = subprocess.run(['gh', 'api', '--paginate', f'repos/{repo}/compare/{base}...{head}?per_page=100', '--jq',
                              '.commits[] | .sha + " " + .commit.committer.date + " " + (.parents[0].sha // "")'],
                             capture_output=True, text=True, timeout=60, check=False)  # every page
        if out.returncode != 0:
            return None
        from datetime import datetime
        rows = []
        for line in out.stdout.splitlines():
            sha, date, *parent = line.split()
            rows.append((sha, datetime.fromisoformat(date.replace('Z', '+00:00')).timestamp(), parent[0] if parent else ''))
        return rows

    @staticmethod
    def _activity(repo):
        """[(sha after, sha before, push time)] of the repo's latest 100 pushes and merges to its default branch, or None."""
        branch = subprocess.run(['gh', 'api', f'repos/{repo}', '--jq', '.default_branch'],
                                capture_output=True, text=True, timeout=15, check=False).stdout.strip()
        if not branch:  # a branch's own pushes carry its commits before they land: only the default branch counts
            return None
        out = subprocess.run(['gh', 'api', f'repos/{repo}/activity?per_page=100&ref={branch}',
                              '--jq', '.[] | .after + " " + .before + " " + .timestamp'],
                             capture_output=True, text=True, timeout=15, check=False)
        if out.returncode != 0:
            return None
        from datetime import datetime
        return [(after, before, datetime.fromisoformat(when.replace('Z', '+00:00')).timestamp())
                for after, before, when in (line.split() for line in out.stdout.splitlines() if line.strip())]

    def landed(self, repo, copy_sha, head, now):
        """When the first change a checkout at copy_sha lacks landed on the repo's branch; NOTHING_MISSING when the
        copy has the head after all, None when unreadable (e.g. a local commit GitHub never saw). Walks the head's first parents back to the copy: a merge's branch commits keep
        their older dates, so the oldest commit listed would make every merge of an old branch an instant red. Read
        from the newest head, every merge restarted the grace (task 2219). The push time from GitHub's activity log wins:
        commits made hours ago and pushed straight to the branch just now landed now, not when they were made."""
        key = f'landed:{repo}:{copy_sha}:{head[0]}'
        with self._lock:
            at, got = self._heads.get(key, (0, None))
            if got or now - at < HEAD_EVERY:  # a found time never changes; a failure is retried like a head
                return got
        try:
            rows = self.compare(repo, copy_sha, head[0])
        except (OSError, subprocess.SubprocessError, ValueError):
            rows = None
        got = NOTHING_MISSING if rows == [] else None
        if rows:
            by_sha = {sha: (when, parent) for sha, when, parent in rows}
            try:
                pushes = self.activity(repo) or []
            except (OSError, subprocess.SubprocessError, ValueError):
                pushes = []
            # The first push it lacks starts from a commit the copy has; a log too short to show it can't date the copy.
            got = min((when for after, before, when in pushes if after in by_sha and before not in by_sha), default=None)
            sha = head[0]
            while got is None and sha in by_sha:  # no push on record: the oldest commit on the first-parent line
                when, sha = by_sha[sha]
                if sha not in by_sha:
                    got = when
        with self._lock:
            for old in [k for k in self._heads if k.startswith(f'landed:{repo}:{copy_sha}:')]:
                del self._heads[old]  # an older head's answer: never asked again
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
        since = (sources.landed(c['repo'], mine.get('sha'), head, now) if mine.get('sha') else None) or head[1]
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
        out.append({'key': f"drift:{machine}:{f['name']}", 'since': since, 'name': f['name'],
                    'text': f"{f['name']} is an old copy (missing changes from {round((now - since) / 3600)} h ago)"})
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


def deaf_hooks(con, now):
    """{machine: problem} for machines whose session cards all came from the backstop lately: their hooks are dead."""
    try:
        rows = con.execute('SELECT machine, source, COUNT(*) n FROM endings WHERE created_at > ? GROUP BY machine, source',
                           (now - HOOK_WINDOW,)).fetchall()
    except sqlite3.OperationalError:  # no endings table (a hub without the feed)
        return {}
    seen = {}
    for r in rows:
        seen.setdefault(r['machine'], {})[r['source']] = r['n']
    return {m: {'key': f'drift:{m}:hooks', 'since': None, 'name': 'session hooks',
                'text': f"its sessions post no cards: {c.get('backstop', 0)} came only from the nightly backstop (old tasks CLI or hooks?)"}
            for m, c in seen.items() if m and not c.get('hook') and c.get('backstop', 0) >= HOOK_MIN_MISSED}

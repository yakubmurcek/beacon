# pyright: strict
"""The project registry: every project the front desk can route a request to, generated from what exists.

One source of truth, never a hand-written list (orchestrator phase 0, docs/reference.md "Project registry"). Per project:
the repo (folder name and git remote), the machine its work runs on, aliases and words in English and Czech, its
open tasks and when it was last worked on. Built from:

  - repos: the folders under each machine's projects folder (settings `registry.hosts`), listed over ssh (git
    remote, kind markers: *.uproject, project.godot, *.xcodeproj ...). Folders that share a git remote (clones,
    worktree copies) fold into one project. A machine that does not answer is named in `sources`, not skipped silently.
  - sessions: ai-corpus (settings.corpus_db()), each session's folder mapped by the collector's project_of(), so a
    project counts where its sessions really ran; also the words of its first messages (before --until only).
  - Beacon: the tasks' projects and titles (TASKS_URL, default http://beacon).
  - settings: `project_names` (display names = aliases), `projects` (what it is), and `registry` (hosts, machine
    rules, host aliases, extra words, folders to skip).

Machine: a kind rule first (`registry.machine_rules`: unreal/godot -> the games PC, ios -> the Mac), else the machine
most of its sessions ran on, else `registry.default_machine`.

  python3 hub/registry.py [--until 2026-11-30] [--out NAME] [--prompt]
The output (default settings `registry.path`) holds personal project names: it lives outside the repo.
"""
import argparse
import collections
import datetime
import http.client
import json
import math
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import unicodedata
import urllib.parse
from typing import Any, cast

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import settings
import week

SOURCE = 'claude-sessions'
RECENT_DAYS = 60      # a project with sessions this recent (or open tasks) is active; the rest is dormant
ACTIVE_MSGS = 20      # typed messages a folder seen only in sessions needs to count as a project
COMMON = 0.08        # a word in more than this share of projects tells none apart
WORDS = 14            # words kept per project
MIN_SHARE = 0.6       # a machine carries a project when this share of its recent session messages ran there
NOT_PROJECTS = ('(no project)', '(projects root)', '(home)', 'scratch', 'agent config')

STOP_WORDS = '''
the and for with that this from you your are was were have has had not but all any can our out use what when where
which who why how will would could should into about there their them they then than also just like make made more
most some such only over very want need get got its it's let lets one two new now see yes yeah okay ok please thing
things stuff really maybe sure here dont don't doesn't didn't isn't im i'm ive i've youre you're thats that's
task tasks session sessions claude code run runs work done check fix add show page pages beacon via each every
jsem jsi je jsme jste jsou byl byla bylo byli bude budu budeme mam mame mas mate ma maji neni nemam nebo ale tak
taky take jak jako kde kdy kdyz proc co ktery ktera ktere tohle tento tato toto tenhle tahle ten ta to tu ty
ted pak uz jeste jen jenom asi mozna prosim dik diky chci chces chceme muzu muzes muzeme potrebuju potreba
udelej udelat podivej mrkni neco nejak vsechno vsechny jestli abys aby protoze takze jinak tady tam ono pro pri
pod nad mezi bez kvuli podle
'''
STOP = set(STOP_WORDS.split())


def fold_text(text: str) -> str:
    """Lowercase without diacritics: he often types Czech without them."""
    norm = unicodedata.normalize('NFKD', text.lower())
    return ''.join(c for c in norm if not unicodedata.combining(c))


def tokens(text: str) -> list[str]:
    text = re.sub(r'https?://\S+|`[^`]*`|[\w.-]+@[\w.-]+', ' ', text or '')
    return [w for w in re.findall(r'[a-z][a-z0-9]{2,}', fold_text(text)) if w not in STOP and not w.isdigit()]


def name_aliases(name: str, display: str | None) -> list[str]:
    """The names he may use: the folder, its words, the display name."""
    out: list[str] = []
    for raw in (name, display or '', name.replace('-', ' '), re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', name)):
        a = fold_text(raw).strip()
        if a and a not in out:
            out.append(a)
    return out


def host_name(raw: str, aliases: dict[str, str]) -> str:
    return aliases.get(raw, raw) if raw else '?'


# ------------------------------------------------------------ pure rules (tests/test_registry.py)

def fold_repos(repos: list[dict[str, Any]]) -> dict[str, str]:
    """{folder: project}: folders that share a git remote are one project, named after the remote's repo when a
    folder has that name, else the shortest folder name (clones are `name-topic`)."""
    by_remote: dict[str, list[str]] = collections.defaultdict(list)
    out: dict[str, str] = {}
    for r in repos:
        remote = remote_key(r.get('remote'))
        if remote:
            by_remote[remote].append(r['name'])
        out[r['name']] = r['name']
    for remote, names in by_remote.items():
        base = remote.rsplit('/', 1)[-1]
        canon = next((n for n in names if n.lower() == base.lower()), None) or min(names, key=lambda n: (len(n), n))
        for n in names:
            out[n] = canon
    return out


def is_project(name: str) -> bool:
    """Not a pseudo folder (home, temp), a hidden or numbered work copy, or a session id."""
    return bool(name) and name not in NOT_PROJECTS and not re.match(r'[._~-]|task-\d|\d+$|[0-9a-f]{8}-', name)


def copy_of(name: str, projects: dict[str, Any]) -> str | None:
    """A folder seen only in sessions named `<repo>-<topic>` (a work copy) is that repo, when the repo is known."""
    best = [p for p in projects if projects[p]['remote'] and name.startswith(p + '-')]
    return max(best, key=len) if best else None


def remote_key(url: Any) -> str:
    """github.com/owner/repo from any form of a remote URL, '' for none."""
    if not url:
        return ''
    u = re.sub(r'^(?:\w+://)?(?:[^@/]+@)?', '', str(url).strip()).replace(':', '/')  # ssh://git@host/… has both
    return re.sub(r'\.git$', '', u.rstrip('/')).lower()


def pick_machine(kinds: set[str], hosts: dict[str, int], on_default: bool, rules: list[dict[str, str]],
                 default: str) -> tuple[str, str]:
    """(machine, why): a kind rule wins (an Unreal project runs where Unreal is); a repo cloned on the default
    machine runs there; one that is not goes where most of its sessions ran."""
    for rule in rules:
        if rule['kind'] in kinds:
            return rule['machine'], f"{rule['kind']} project"
    if on_default:
        return default, f'cloned on {default}'
    total = sum(hosts.values())
    if total:
        top, n = max(hosts.items(), key=lambda kv: kv[1])
        if n / total >= MIN_SHARE:
            return top, f'{round(100 * n / total)} % of its session messages ran there'
    return default, 'default machine'


def top_words(docs: dict[str, list[str]], n: int = WORDS) -> dict[str, list[str]]:
    """The words that set each project apart: term frequency times inverse project frequency."""
    counts = {p: collections.Counter(w for d in ds for w in set(tokens(d))) for p, ds in docs.items()}
    df: collections.Counter[str] = collections.Counter(w for c in counts.values() for w in c)
    total = max(len(counts), 1)
    common = max(5, total * COMMON)
    out: dict[str, list[str]] = {}
    for p, c in counts.items():
        scored = sorted(((k * math.log(1 + total / df[w]), w) for w, k in c.items()
                         if (k >= 2 or len(c) < 20) and df[w] <= common),
                        reverse=True)
        out[p] = [w for _, w in scored[:n]]
    return out


def known_folder(e: dict[str, Any]) -> bool:
    """A folder on a machine now, or one that saw real work in sessions."""
    return bool(e['folders']) or sum(e['hosts'].values()) >= ACTIVE_MSGS


def build(repos: dict[str, list[dict[str, Any]]], usage: dict[str, dict[str, Any]], tasks: list[dict[str, Any]],
          cfg: dict[str, Any], known: dict[str, Any], now: str) -> dict[str, Any]:
    """The registry from its inputs; pure, so the tests can feed it. known: the settings' display `names` and
    `about` (what each project is)."""
    names = cast(dict[str, str], known.get('names') or {})
    about = cast(dict[str, Any], known.get('about') or {})
    skip = set(cast(list[str], cfg.get('skip') or []))
    rules = cast(list[dict[str, str]], cfg.get('machine_rules') or [])
    default = str(cfg.get('default_machine') or '')
    extra = cast(dict[str, dict[str, Any]], cfg.get('extra') or {})
    flat = [r for rs in repos.values() for r in rs]
    folder = fold_repos(flat)
    projects: dict[str, dict[str, Any]] = {}

    def entry(name: str) -> dict[str, Any]:
        return projects.setdefault(name, {'name': name, 'display': names.get(name), 'folders': {}, 'remote': '',
                                          'kinds': set(), 'hosts': collections.Counter(), 'last': '',
                                          'open_tasks': 0, 'docs': [], 'about': None})

    for host, rs in repos.items():
        for r in rs:
            if r['name'] in skip:
                continue
            e = entry(folder[r['name']])
            e['folders'].setdefault(host, []).append(r['name'])
            e['remote'] = e['remote'] or remote_key(r.get('remote'))
            e['kinds'] |= set(r.get('kinds') or [])
            if r.get('about'):
                e['about'] = e['about'] or r['about']
                e['docs'].append(r['about'])
    for proj, u in usage.items():
        name = folder.get(proj) or copy_of(proj, projects) or proj
        if not is_project(name) or name in skip or not (u.get('in_projects') or name in projects):
            continue  # a folder outside every projects folder (home, Downloads) is no project unless it is a repo
        e = entry(name)
        e['hosts'].update(u['hosts'])
        e['last'] = max(e['last'], u['last'])
        e['docs'].extend(u['firsts'])
    for t in tasks:
        p = str(t.get('project') or '')
        if not is_project(p) or p in skip:
            continue
        e = entry(folder.get(p, p))
        e['open_tasks'] += t.get('status') in ('todo', 'doing')
        e['docs'].append(str(t.get('title') or ''))
        e['last'] = max(e['last'], str(t.get('updated') or ''))
    words = top_words({p: e['docs'] for p, e in projects.items()})
    cutoff = (datetime.date.fromisoformat(now[:10]) - datetime.timedelta(days=RECENT_DAYS)).isoformat()
    out: list[dict[str, Any]] = []
    for p, e in sorted(projects.items()):
        x = extra.get(p) or {}
        machine, why = pick_machine(e['kinds'], dict(e['hosts']), default in e['folders'], rules, default)
        if x.get('machine'):
            machine, why = str(x['machine']), 'settings'
        info = cast(dict[str, Any], about.get(p) or {})
        out.append({
            'name': p, 'machine': machine, 'machine_why': why,
            'aliases': name_aliases(p, e['display']) + [fold_text(str(a)) for a in cast(list[Any], x.get('aliases') or [])],
            'what': info.get('what') or e['about'],
            'words': words.get(p, []) + [fold_text(str(w)) for w in cast(list[Any], x.get('words') or [])],
            'folders': e['folders'], 'remote': e['remote'], 'kinds': sorted(e['kinds']),
            'hosts': dict(e['hosts'].most_common()), 'open_tasks': e['open_tasks'], 'last': e['last'][:10] or None,
            'active': bool(e['open_tasks'] or (e['last'][:10] >= cutoff and known_folder(e))),
        })
    return {'generated': now, 'projects': out}


def prompt_text(reg: dict[str, Any]) -> str:
    """The active projects as one line each, for a model that routes a request."""
    lines: list[str] = []
    for p in reg['projects']:
        if not p['active']:
            continue
        what = f" - {p['what']}" if p.get('what') else ''
        lines.append(f"{p['name']} [{p['machine']}]{what}; names: {', '.join(p['aliases'])}; "
                     f"words: {', '.join(p['words'])}")
    return '\n'.join(lines)


# ------------------------------------------------------------ gathering (impure)

POSIX_LIST = r'''
for d in "$P"/*/ "$P"/*[Pp]rojects/*/; do d=${d%/}; [ -d "$d" ] || continue; n=${d#"$P"/}
  case "$n" in *[Pp]rojects) continue;; esac
  r=$(git -C "$d" remote get-url origin 2>/dev/null); k=""
  for f in "$d"/*.uproject; do [ -e "$f" ] && k="$k unreal" && break; done; [ -f "$d/project.godot" ] && k="$k godot"
  for f in "$d"/*.xcodeproj "$d"/*.xcworkspace "$d"/Package.swift "$d"/eas.json "$d"/project.yml; do
    [ -e "$f" ] && k="$k ios" && break; done
  [ -f "$d/default.project.json" ] && k="$k roblox"
  a=$(grep -m1 -v -e '^#' -e '^\s*$' -e '^<' -e '^!\[' -e '^\[!' "$d/README.md" 2>/dev/null | cut -c1-160)
  printf '%s\t%s\t%s\t%s\n' "${n##*/}" "$r" "$k" "$a"
done
'''
PS_LIST = r'''
$P = Join-Path $HOME '{root}'
$dirs = Get-ChildItem $P -Directory | ForEach-Object {
  if ($_.Name -match 'projects$') { Get-ChildItem $_.FullName -Directory } else { $_ } }
$dirs | ForEach-Object { $d = $_.FullName; $r = git -C $d remote get-url origin 2>$null; $k = @()
  if (Get-ChildItem $d -Filter *.uproject -ErrorAction SilentlyContinue) { $k += 'unreal' }
  if (Test-Path (Join-Path $d project.godot)) { $k += 'godot' }
  if ((Get-ChildItem $d -Filter *.xcodeproj -ErrorAction SilentlyContinue) -or (Test-Path (Join-Path $d eas.json)) -or
      (Test-Path (Join-Path $d project.yml))) { $k += 'ios' }
  if (Test-Path (Join-Path $d default.project.json)) { $k += 'roblox' }
  "{0}`t{1}`t{2}`t" -f $_.Name, $r, ($k -join ' ') }
'''


def list_repos(host: str, hc: dict[str, Any]) -> list[dict[str, Any]]:
    """The folders under one machine's projects folder; raises when the machine does not answer."""
    root = str(hc.get('projects') or '~/projects')
    if hc.get('shell') == 'powershell':
        cmd = ['ssh', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', str(hc['ssh']),
               PS_LIST.replace('{root}', root.removeprefix('~/').replace('/', '\\'))]
    else:
        script = f'P={root.replace("~", "$HOME", 1)}\n{POSIX_LIST}'
        cmd = (['ssh', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', str(hc['ssh']), 'sh', '-s'] if hc.get('ssh')
               else ['sh', '-s'])
        return _parse(subprocess.run(cmd, input=script, capture_output=True, text=True, timeout=120, check=True).stdout)
    return _parse(subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=True).stdout)


def _parse(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        parts = [*line.rstrip('\r').split('\t'), '', '', '', ''][:4]
        if parts[0]:
            out.append({'name': parts[0], 'remote': parts[1] or None, 'kinds': parts[2].split(),
                        'about': parts[3] or None})
    return out


def corpus_usage(db: str, since: str, until: str, aliases: dict[str, str]) -> dict[str, dict[str, Any]]:
    """{project: hosts (typed messages per machine), last day, first messages before `until`} from the corpus."""
    con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    out: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    try:
        rows = con.execute("SELECT thread_id, ts, substr(text, 1, 400), meta_json FROM items WHERE source = ? "
                           "AND kind = 'session' AND sender = 'user' AND ts >= ? AND ts < ? ORDER BY ts",
                           (SOURCE, since, until))
        for tid, ts, text, meta in rows:
            m = cast(dict[str, Any], json.loads(meta or '{}') or {})
            cwd = str(m.get('cwd') or '')
            u = out.setdefault(week.project_of(cwd), {'hosts': collections.Counter(), 'last': '', 'firsts': [],
                                                      'in_projects': False})
            u['in_projects'] = u['in_projects'] or bool(re.search(r'projects/', cwd.replace('\\', '/').lower()))
            u['hosts'][host_name(str(m.get('host') or ''), aliases)] += 1
            u['last'] = max(u['last'], ts[:10])
            if tid not in seen and week.is_typed(text) and not week.clean(text).startswith(('<', '[')):
                seen.add(tid)
                u['firsts'].append(week.clean(text))
    finally:
        con.close()
    return out


def hub_tasks(url: str) -> list[dict[str, Any]]:
    """Every task of the hub at `url` (http or https), read without a token; raises when it does not give them, so
    a hub that is restarting never writes a registry where no project has work."""
    u = urllib.parse.urlsplit(url)
    conn_type = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    conn = conn_type(u.netloc, timeout=30)
    try:
        conn.request('GET', f'{u.path}/api/tasks?status=all&limit=5000')
        got = conn.getresponse()
        if got.status != 200:
            raise OSError(f'the hub at {url} answered {got.status}, no tasks read')
        data = json.loads(got.read())
    finally:
        conn.close()
    if isinstance(data, dict):
        data = cast(dict[str, Any], data).get('tasks', [])
    return cast(list[dict[str, Any]], data)


def day(ts: Any) -> str:
    """YYYY-MM-DD of an epoch or ISO time, '' for none."""
    if isinstance(ts, (int, float)):
        return settings.local(ts).date().isoformat()
    return str(ts or '')[:10]


def gather(cfg: dict[str, Any], until: str | None) -> dict[str, Any]:
    now = until or settings.local().date().isoformat()
    since = (datetime.date.fromisoformat(now) - datetime.timedelta(days=180)).isoformat()
    sources: dict[str, str] = {}
    repos: dict[str, list[dict[str, Any]]] = {}
    for host, hc in cast(dict[str, dict[str, Any]], cfg.get('hosts') or {}).items():
        try:
            repos[host] = list_repos(host, hc)
            sources[f'repos:{host}'] = f'{len(repos[host])} folders'
        except (OSError, subprocess.SubprocessError) as e:
            sources[f'repos:{host}'] = f'not checked: {type(e).__name__} (machine did not answer)'
    aliases = cast(dict[str, str], cfg.get('host_aliases') or {})
    usage = corpus_usage(cast(str, settings.corpus_db()), since, until or now + 'T99', aliases)
    sources['sessions'] = f'{sum(sum(u["hosts"].values()) for u in usage.values())} messages since {since}'
    url = os.environ.get('TASKS_URL', 'http://beacon').rstrip('/')
    tasks = [t for t in hub_tasks(url) if until is None or day(t.get('created_at')) < until]
    sources['tasks'] = f'{len(tasks)} tasks from {url}'
    for t in tasks:
        t['updated'] = day(t.get('updated_at'))
    reg = build(repos, usage, tasks, cfg, {'names': settings.PROJECT_NAMES, 'about': settings.CONFIG.get('projects')},
                now)
    reg['sources'] = sources
    return reg


def out_path(cfg: dict[str, Any], name: str | None) -> str:
    """Where the registry is written: the settings' path, or `name` in the same folder ('' = it points elsewhere)."""
    live = os.path.realpath(os.path.expanduser(str(cfg.get('path') or '~/.local/share/beacon/registry.json')))
    if not name:
        return live
    folder = os.path.dirname(live)
    path = os.path.realpath(os.path.join(folder, name))
    return path if path.startswith(folder + os.sep) else ''


def main(argv: list[str] | None = None) -> int:
    cfg = cast(dict[str, Any], settings.CONFIG.get('registry') or {})
    ap = argparse.ArgumentParser(description=(__doc__ or '').split('\n')[0])
    ap.add_argument('--until', help='only data before this day (YYYY-MM-DD): a registry that has not seen a test set')
    ap.add_argument('--out', help='another file name in the same folder (default: the live registry)')
    ap.add_argument('--prompt', action='store_true', help='print the model-facing lines too')
    a = ap.parse_args(argv)
    out = out_path(cfg, a.out)
    if not out:
        ap.error('--out is a file name in the registry folder, not a path outside it')
    reg = gather(cfg, a.until)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)
    active = sum(p['active'] for p in reg['projects'])
    seen = '; '.join(f'{k} {v}' for k, v in reg['sources'].items())
    print(f"{out}: {len(reg['projects'])} projects, {active} active; {seen}")
    if a.prompt:
        print(prompt_text(reg))
    return 0


if __name__ == '__main__':
    sys.exit(main())

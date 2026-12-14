# pyright: strict
"""Is everything backed up? One row per kind of data, read live from the backup jobs' own files (Labs `backups`).

The jobs that make the copies leave stamps on the backup box (an epoch in a file when a run went well, a report
the Mac's nightly copy writes, the key check's journal). Settings `backups` name those files and commands; the hub
pipes PROBE to that box over the configured command (an ssh hop, or nothing for this machine) and gets them all
back in one JSON round trip. Nothing is copied: every view reads the stamps again (cached MAX_AGE).

A row is green when its job proved a good copy within STALE_H hours, amber when the proof is older, partial or
not written yet, red when a job reported a failure or something on the Mac has no copy at all.
"""
import json
import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any, cast

from settings import CONFIG

log = logging.getLogger('beacon.backups')

MAX_AGE = 300  # the stamps change once a night: no need to hop to the box on every view
TIMEOUT = 12
STALE_H = 36

Probe = dict[str, Any]
Row = dict[str, Any]

# Runs on the backup box (python3 on stdin): reads each named file and runs each named command, prints one JSON.
PROBE = r'''
import json, os, subprocess, sys
spec = json.loads(SPEC)
out = {"files": {}, "commands": {}}
for k, p in spec.get("files", {}).items():
    try:
        st = os.stat(p)
        with open(p, encoding="utf-8", errors="replace") as f:
            out["files"][k] = {"mtime": st.st_mtime, "text": f.read(1 << 20)}
    except OSError as e:
        out["files"][k] = {"error": e.strerror or str(e)}
for k, cmd in spec.get("commands", {}).items():
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        out["commands"][k] = {"rc": r.returncode, "out": r.stdout[-65536:]}
    except Exception as e:
        out["commands"][k] = {"rc": -1, "out": "", "error": str(e)}
print(json.dumps(out))
'''


def settings() -> dict[str, Any]:
    return cast(dict[str, Any], CONFIG.get('backups') or {})


def probe(cfg: dict[str, Any]) -> Probe:
    """The files and command outputs settings `backups` name, read on the backup box in one round trip."""
    spec: dict[str, Any] = {'files': cfg.get('files') or {}, 'commands': cfg.get('commands') or {}}
    src = 'SPEC = ' + repr(json.dumps(spec)) + '\n' + PROBE
    remote: list[str] = [str(x) for x in cast(list[Any], cfg.get('remote') or [])]
    r = subprocess.run([*remote, 'python3', '-'], input=src, capture_output=True, text=True, timeout=TIMEOUT, check=True)
    return cast(Probe, json.loads(r.stdout))


# ------------------------------------------------------------ plain words for sizes and ages

def size(n: float | None) -> str:
    if not n:
        return ''
    for unit, k in (('TB', 1e12), ('GB', 1e9), ('MB', 1e6)):
        if n >= k:
            v = n / k
            return f'{v:.0f} {unit}' if v >= 10 else f'{v:.1f} {unit}'
    return f'{max(1, round(n / 1e3))} KB'


def ago(at: float | None, now: float) -> str:
    if not at:
        return 'never'
    s = max(0.0, now - at)
    if s < 3600:
        return 'just now' if s < 120 else f'{int(s // 60)} min ago'
    if s < 48 * 3600:
        return f'{int(s // 3600)} h ago'
    return f'{int(s // 86400)} days ago'


# App data folders the Mac report names by path: what a person calls them.
APP_NAMES = {'voicememos': 'Voice Memos', 'notes': 'Notes', 'codex': 'Codex sessions', 'gemini': 'Gemini', 'grok': 'Grok',
             'opencode': 'OpenCode', 'qoder': 'Qoder', 'transcribe-auto': 'Transcripts', 'storage-scan': 'Storage scan'}


def plain(path: str) -> str:
    """'Library/Group Containers/group.com.apple.VoiceMemos.shared' → 'Voice Memos'; '.codex' → 'Codex sessions'."""
    leaf = path.rstrip('/').split('/')[-1].lstrip('.')
    if leaf.startswith('group.'):  # group.<reverse domain>.<App>[.shared]
        parts = [x for x in leaf.split('.')[1:] if x not in ('com', 'shared', 'apple', 'group')]
        leaf = parts[-1] if parts else leaf
    known = APP_NAMES.get(leaf.lower())
    if known:
        return known
    words = re.sub(r'([a-z])([A-Z])', r'\1 \2', leaf).replace('-', ' ').replace('_', ' ').strip()
    return words[:1].upper() + words[1:] if words else path


def folder_word(name: str) -> str:
    """A top-level home folder as a person says it: hidden folders are one group, loose files one line."""
    if name.startswith('('):
        return 'settings and keys'
    if name.startswith('.'):
        return "app settings and AI tools' data"
    return 'app data' if name == 'Library' else plain(name)


def folder_names(folders: list[dict[str, Any]], shown: int = 6) -> str:
    """The biggest folders in plain words, the rest counted."""
    big = sorted(folders, key=lambda f: -int(f.get('bytes') or 0))
    names = list(dict.fromkeys(folder_word(str(f.get('name') or '')) for f in big if f.get('bytes')))
    more = len(names) - shown
    return ', '.join(names[:shown]) + (f' and {more} more' if more > 0 else '')


APP_ICONS = {'Voice Memos': '🎙️', 'Notes': '📝', 'Messages': '💬', 'Mail': '✉️', 'Contacts': '👤', 'Reminders': '☑️',
             'Calendar': '📅', 'Shortcuts': '⚡', 'Safari': '🧭', 'Call history': '📞', 'Wispr Flow': '🎤'}
FOLDER_ICONS = {'Pictures': '🖼️', 'Downloads': '📥', 'Movies': '🎬', 'Documents': '📄', 'Music': '🎵',
                'Desktop': '🖥️',
                'Projects': '🧑‍💻', 'Library': '🧩', 'Applications': '📦'}
DOTS = "app settings and AI tools' data"


def folder_check(f: dict[str, Any]) -> tuple[str, str]:
    """One folder's proof, counted file by file right after the copy. Files new on the Mac and not on atlas are amber;
    files on both that differ are app or agent state written during the run, so they read as changing, not as a gap.
    Lines that sum loose files (names in brackets) carry no counts."""
    if f.get('files') is None:
        return 'copied, not counted', 'live'
    n, there = int(f.get('files') or 0), int(f.get('atlas_files') or 0)
    new, changing = int(f.get('missing') or 0), int(f.get('changed') or 0)
    if n and not there:
        return '✗ not on atlas', 'bad'
    if new:
        return f'{new:,} new, not on atlas yet', 'warn'
    if changing:
        return f'✓ on atlas · {changing:,} changing', 'live'
    return '✓ on atlas', 'good'


def folder_line(f: dict[str, Any], name: str, icon: str) -> dict[str, Any]:
    check, tone = folder_check(f)
    n = f.get('files')
    count = f'{int(n):,} file{"s" * (int(n) != 1)}' if n is not None else ''
    return {'icon': icon, 'name': name, 'size': size(f.get('bytes')), 'count': count, 'check': check, 'tone': tone,
            'bytes': f.get('bytes')}


def biggest(x: dict[str, Any]) -> int:
    """Sort key, biggest first; a folder counted but not sized (Projects, its own copy) goes first."""
    b = x.get('bytes')
    return -(int(b) if b is not None else 1 << 50)


def folder_lines(folders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every folder in the copy, biggest first, as a line with its own count and check; hidden folders as one summed
    line whose parts come along (drawn folded). Folders with no files are left out of both."""
    lines: list[dict[str, Any]] = []
    dots: list[dict[str, Any]] = []
    for f in sorted(folders, key=biggest):
        name = str(f.get('name') or '')
        if not f.get('bytes') and not f.get('files'):
            continue
        if name.startswith('.'):
            dots.append(f)
            continue
        icon = '🔑' if name.startswith('(') else FOLDER_ICONS.get(name, '📁')
        lines.append(folder_line(f, folder_word(name) if name.startswith('(') or name == 'Library' else name, icon))
    if dots:
        keys = ('bytes', 'files', 'atlas_files', 'missing', 'changed')
        total = {k: sum(int(d.get(k) or 0) for d in dots) for k in keys}
        line = folder_line(total, DOTS, '⚙️')
        line['parts'] = [folder_line(d, f'{plain(str(d["name"]))} ({d["name"]})', '•') for d in dots]
        lines.append(line)
    return sorted(lines, key=biggest)


def day(at: float) -> str:
    t = time.localtime(at)
    return f'{t.tm_mday} {time.strftime("%b", t)}'


# ------------------------------------------------------------ reading the probe

def part(p: Probe, group: str, key: str) -> dict[str, Any]:
    return cast(dict[str, Any], cast(dict[str, Any], p.get(group) or {}).get(key) or {})


def stamp(p: Probe, key: str) -> float | None:
    """An epoch the job wrote into its stamp file (the file's own time when it holds none)."""
    f = part(p, 'files', key)
    if 'text' not in f:
        return None
    m = re.search(r'\d{9,}(\.\d+)?', str(f['text']))
    return float(m.group()) if m else float(f.get('mtime') or 0) or None


def text(p: Probe, key: str) -> str | None:
    f = part(p, 'files', key)
    return str(f['text']) if 'text' in f else None


def output(p: Probe, key: str) -> str | None:
    c = part(p, 'commands', key)
    return str(c.get('out') or '') if c.get('rc') == 0 else None


def dataset_sizes(p: Probe) -> dict[str, int]:
    """`zfs list -Hp -o name,used` → {dataset: bytes}."""
    out: dict[str, int] = {}
    for line in (output(p, 'sizes') or '').splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            out[parts[0]] = int(parts[1])
    return out


def key_problems(journal: str) -> list[str]:
    """The key check's last run, from its journal: the '!' lines it printed (none = every key fine)."""
    runs = re.split(r'^.*Starting .*$', journal, flags=re.M)
    last = next((r for r in reversed(runs) if r.strip()), '')
    return [ln.split('!', 1)[1].strip() for ln in last.splitlines() if re.search(r'\]:\s+! |^\s*! ', ln)]


def key_words(problems: list[str]) -> str:
    missing = sum(len(x.split(':', 1)[1].split(',')) for x in problems if 'not in the vault' in x)
    dead = sum('is dead' in x for x in problems)
    parts = ([f'{dead} key{"s" * (dead != 1)} stopped working'] if dead else []) + \
            ([f'{missing} key{"s" * (missing != 1)} not in the vault yet'] if missing else [])
    return ', '.join(parts) or f'{len(problems)} key problem{"s" * (len(problems) != 1)}'


# ------------------------------------------------------------ the rows

def worst(*tones: str) -> str:
    return 'bad' if 'bad' in tones else 'warn' if 'warn' in tones else 'good'


HOME, CLOUD = 'home', 'cloud'
# Home folders the Mac copy leaves to a cloud drive (its report's `excluded`): one row each, its one copy in that cloud.
CLOUD_ONLY = {'~/Library/Mobile Documents': ('☁️', 'iCloud Drive', 'iCloud'),
              '~/Library/CloudStorage': ('🗂️', 'Cloud drives', 'Google Drive etc.')}


def copies(places: list[tuple[str, str]]) -> tuple[str, str]:
    """How many separate places hold a copy, and the tone that earns: copies under one roof (the backup box sits at
    home, like the Mac) count as one place. 2+ places with one in the cloud = good; one place or all at home = warn;
    none = bad."""
    sites = {HOME if kind == HOME else label for label, kind in places}
    cloud = sum(kind == CLOUD for _, kind in places)
    if not sites:
        return 'no copy anywhere', 'bad'
    if not cloud:
        return 'only at home', 'warn'
    if len(sites) == 1:
        return f'1 copy ({next(iter(sites))} only)', 'warn'
    return f'{len(sites)} places, {cloud} in the cloud', 'good'


def fresh(at: float | None, now: float) -> str:
    return 'good' if at and now - at < STALE_H * 3600 else 'warn'


class Ctx:
    """What every row reads: the probe, the settings, the clock, and the places in plain words."""

    def __init__(self, p: Probe, cfg: dict[str, Any], now: float) -> None:
        self.p, self.cfg, self.now = p, cfg, now
        names = cast(dict[str, str], cfg.get('places') or {})
        self.box_name = names.get('box') or 'the backup box'
        self.offsite_name = names.get('offsite') or 'off-site'
        self.box, self.offsite = (self.box_name, HOME), (self.offsite_name, CLOUD)
        self.github, self.icloud = ('GitHub', CLOUD), ('iCloud', CLOUD)
        self.sets = cast(dict[str, str], cfg.get('datasets') or {})
        self.sizes = dataset_sizes(p)

    def size_of(self, row: str) -> int | None:
        return self.sizes.get(self.sets.get(row, ''))


def mac_report(c: Ctx) -> tuple[dict[str, Any], str | None]:
    raw = text(c.p, 'mac_report')
    if not raw:
        return {}, None
    try:
        return cast(dict[str, Any], json.loads(raw)), raw
    except ValueError:
        return {'ok': False, 'error': 'the report is not readable'}, raw


def mac_row(c: Ctx, report: dict[str, Any], raw: str | None) -> Row:
    """1. The Mac's home folder, from the report its nightly copy writes."""
    mac_at = stamp(c.p, 'mac_ok')
    folders = cast(list[dict[str, Any]], report.get('folders') or [])
    if not raw:
        tone, why = 'warn', 'its folder report is not written yet'
    elif report.get('ok') is False:
        tone, why = 'bad', 'last copy failed: ' + str(report.get('error') or 'no reason given')[:80]
    else:
        mac_at = float(report.get('at') or 0) or mac_at
        tone, why = fresh(mac_at, c.now), ''
        unread = cast(list[Any], report.get('unreadable') or [])
        if unread:
            tone, why = 'warn', f'{len(unread)} file{"s" * (len(unread) != 1)} could not be read last night'
    names = folder_names(folders) or 'Desktop, Documents, Pictures, Projects and more'
    if report.get('scope'):
        names = f"{str(report['scope']).capitalize()}: {names}"
    lines = folder_lines(folders)
    apps = [folder_line(a, str(a.get('name') or plain(str(a.get('path') or ''))), APP_ICONS.get(str(a.get('name')), '📱'))
            for a in cast(list[dict[str, Any]], report.get('apps') or [])]
    checked = float(report.get('verified_at') or 0) or None
    if lines and checked:
        same = sum(x['tone'] in ('good', 'live') for x in lines)
        names = f'{same} of {len(lines)} folders on atlas file for file'
        if not why and same < len(lines):
            why = 'the rest have new files made after the copy: the next copy takes them'
        lost = [x['name'] for x in lines if x['tone'] == 'bad']
        if lost:
            tone, why = 'bad', 'not on atlas: ' + ', '.join(lost)
    code = cast(dict[str, Any], report.get('code') or {})
    stale = code_words(code)
    if stale and tone != 'bad':
        tone, why = 'warn', f'{why}; {stale}' if why else stale
    return {'icon': '💻', 'name': 'Mac folders', 'what': names, 'where': [c.box], 'folders': lines, 'apps': apps,
            'checked': checked,
            'bytes': sum(int(f.get('bytes') or 0) for f in folders) or c.size_of('mac'),
            'at': mac_at, 'tone': worst(tone, fresh(mac_at, c.now)), 'why': why,
            'how': 'the Mac copies them every night and says what it sent'}


def code_rows(c: Ctx) -> list[Row]:
    """2. Code: every GitHub repo, mirrored nightly with an off-site copy. 3. Machine setup, inside that mirror."""
    now = c.now
    ok, off, restore = stamp(c.p, 'code_ok'), stamp(c.p, 'code_offsite'), stamp(c.p, 'code_restore')
    repos = [x for x in (text(c.p, 'code_repos') or '').split() if '/' in x]
    why = '' if fresh(ok, now) == 'good' else f'mirror last good {ago(ok, now)}'
    if fresh(ok, now) == 'good' and fresh(off, now) != 'good':
        why = f'{c.offsite_name} copy last good {ago(off, now)}'
    lost = [r for r in cast(list[str], c.cfg.get('setup_repos') or []) if r not in repos]
    where = [c.github, c.box, c.offsite]
    return [{'icon': '🧑‍💻', 'name': 'Code', 'what': f'all {len(repos)} GitHub repos' if repos else 'every GitHub repo',
             'where': where, 'bytes': c.size_of('code'), 'at': min(ok or 0, off or 0) or None,
             'tone': worst(fresh(ok, now), fresh(off, now)), 'why': why,
             'how': 'nightly mirror job' + (f', restore tested {ago(restore, now)}' if restore else '')},
            {'icon': '🛠️', 'name': 'Machine setup', 'what': 'setup scripts, app list, Claude settings',
             'where': where, 'bytes': None, 'at': ok, 'tone': 'bad' if lost else fresh(ok, now),
             'why': ('not in the mirror: ' + ', '.join(r.split('/')[-1] for r in lost)) if lost else '',
             'how': 'same nightly mirror job'}]


def keys_row(c: Ctx) -> Row:
    """4. Keys and passwords: the encrypted vault in git, checked hourly; the Apple keychain no job can see."""
    journal = output(c.p, 'keys')
    probs = key_problems(journal) if journal is not None else []
    runs = re.findall(r'^(\d{9,})(?:\.\d+)?\s', journal or '', flags=re.M)
    key_at = float(runs[-1]) if runs else None
    return {'icon': '🔑', 'name': 'Keys and passwords', 'what': 'API keys and passwords',
            'where': [c.github, c.box, c.offsite, ('iCloud Keychain', CLOUD)], 'bytes': None, 'at': key_at, 'verb': 'checked',
            'tone': 'warn' if journal is None or probs else fresh(key_at, c.now),
            'why': 'key check not readable' if journal is None else key_words(probs) if probs else '',
            'how': 'vault is in git; hourly key check; iCloud Keychain is not checked by any job'}


def photos_row(c: Ctx) -> Row:
    """5. Photos: originals in iCloud, a copy in the photo library on the box."""
    ph = (output(c.p, 'photos') or '').strip().split('|')
    count = int(ph[0]) if ph[0].isdigit() else None
    newest = float(ph[1]) if len(ph) > 1 and re.fullmatch(r'\d+(\.\d+)?', ph[1]) else None
    tone = fresh(newest, c.now) if count is not None else 'warn'
    behind = f'{c.box_name} copy is from {day(newest)}: newer photos are only in iCloud' if tone != 'good' and newest else ''
    return {'icon': '📷', 'name': 'Photos', 'what': f'{count:,} photos and videos' if count else 'photos and videos',
            'where': [c.icloud, c.box], 'bytes': c.size_of('photos'), 'at': newest, 'tone': tone,
            'why': 'photo library not readable' if count is None else behind,
            'how': f'photo library on {c.box_name}; not proven that new photos keep reaching it'}


def code_words(code: dict[str, Any]) -> str:
    """The backup script the Mac ran: not main, or main behind GitHub, means a fix may not have reached it."""
    if not code:
        return ''
    branch, behind = str(code.get('branch') or '?'), int(code.get('behind_main') or 0)
    if branch != 'main':
        return f'the copy ran from branch {branch}, not main'
    return f'the copy ran code {behind} commit{"s" * (behind != 1)} behind GitHub' if behind else ''


def repo_lines(rp: dict[str, Any]) -> list[dict[str, Any]]:
    """Every repo the Mac check names, worst first: commits only on the Mac, not checked, files not committed, no GitHub,
    then plain folders with no git."""
    def line(name: object, count: str, check: str, tone: str) -> dict[str, Any]:
        return {'icon': '🧑\u200d💻', 'name': str(name), 'size': '', 'count': count, 'check': check, 'tone': tone}
    ahead = [line(u.get('repo'), f"{int(u.get('commits') or 0):,} commits", 'only on the Mac', 'warn')
             for u in cast(list[dict[str, Any]], rp.get('unpushed') or [])]
    dirty = [line(u.get('repo'), f"{int(u.get('files') or 0):,} file{'s' * (int(u.get('files') or 0) != 1)}",
                  'on atlas', 'live') for u in cast(list[dict[str, Any]], rp.get('uncommitted') or [])]
    unknown = [line(n, '', 'GitHub not reachable: not checked', 'warn') for n in cast(list[Any], rp.get('unknown') or [])]
    bundled = [line(u.get('repo'), ', '.join(map(str, u.get('branches') or [])), '✓ on atlas as a bundle', 'good')
               for u in cast(list[dict[str, Any]], rp.get('bundled') or [])]
    loose = [line(n, '', 'no GitHub · on atlas', 'live') for n in cast(list[Any], rp.get('no_remote') or [])]
    plain = [dict(line(n, '', 'on atlas', 'live'), icon='📁') for n in cast(list[Any], rp.get('plain_folders') or [])]
    def group(items: list[dict[str, Any]], what: tuple[str, str], icon: str) -> dict[str, Any]:
        n = len(items)
        return dict(line(f'{n} {what[0]}{"s" * (n != 1)} {what[1]}', '', '✓ on atlas', 'live'), icon=icon, parts=items)
    groups = [group(dirty, ('repo', 'with files not committed'), '📝'), group(plain, ('folder', 'without git'), '📁')]
    return ahead + unknown + bundled + loose + [g for g in groups if g['parts']]


def mac_extra_rows(c: Ctx, report: dict[str, Any]) -> list[Row]:
    """6. Mac work GitHub doesn't have, folders left to a cloud drive (one copy there), and anything no backup covers."""
    out: list[Row] = []
    rp = cast(dict[str, Any], report.get('repos') or {})
    lines = repo_lines(rp)
    if lines:
        total, only = rp.get('total') or '?', len(cast(list[Any], rp.get('unpushed') or []))
        unknown = len(cast(list[Any], rp.get('unknown') or []))
        bundled = len(cast(list[Any], rp.get('bundled') or []))
        what = (f'{only} repo{"s" * (only != 1)} with commits only on the Mac' if only
                else f'{unknown} not checked: GitHub not reachable' if unknown
                else f'every commit is saved, {bundled} only on atlas as a bundle' if bundled
                else 'every commit is on GitHub') + f' (of {total} repos)'
        where = [c.box] if only or unknown else [c.github, c.box]
        out.append({'icon': '📤', 'name': 'Mac work not on GitHub', 'what': what, 'where': where, 'bytes': None,
                    'at': report.get('at'), 'tone': 'warn' if only or unknown else 'good', 'folders': lines, 'checked': None,
                    'proof': 'Each repo, Mac against GitHub', 'why': '',
                    'how': f'the rest is uncommitted files or folders without git: copied to {c.box_name} only'})
    for e in cast(list[dict[str, Any]], report.get('excluded') or []):
        cloud = CLOUD_ONLY.get(str(e.get('path') or ''))
        if cloud and e.get('kind') == 'elsewhere':
            out.append({'icon': cloud[0], 'name': cloud[1], 'what': 'files kept in the cloud drive, not copied by the Mac',
                        'where': [(cloud[2], CLOUD)], 'bytes': None, 'at': None, 'tone': 'good', 'why': '',
                        'how': 'the Mac copy leaves it to the cloud'})
    out.extend({'icon': '📁', 'name': str(u.get('path') or '?'), 'what': 'big and new on the Mac', 'where': [],
                'bytes': u.get('bytes'), 'at': None, 'tone': 'bad', 'why': 'not covered by any backup',
                'how': 'found by the nightly scan of the home folder'}
               for u in cast(list[dict[str, Any]], report.get('uncovered') or []))
    return out


def rows(p: Probe, cfg: dict[str, Any], now: float) -> list[Row]:
    c = Ctx(p, cfg, now)
    report, raw = mac_report(c)
    out = [mac_row(c, report, raw), *code_rows(c), keys_row(c), photos_row(c), *mac_extra_rows(c, report)]
    for r in out:  # a fresh copy in one place, or only at home, is still not safe
        words, tone = copies(r['where'])
        r['copies'] = words
        if tone == 'warn' and not r['why']:  # the badge already says how many: the note says what is missing
            r['why'] = 'no copy outside the house yet' if words == 'only at home' else 'no second copy yet'
        r['tone'] = worst(r['tone'], tone)
    return out


def verdict(rs: list[Row]) -> dict[str, Any]:
    bad = sum(r['tone'] == 'bad' for r in rs)
    warn = sum(r['tone'] == 'warn' for r in rs)
    if not bad and not warn:
        return {'value': 'All backed up', 'tone': 'good', 'next': f'{len(rs)} kinds of data, every copy fresh'}
    if bad:
        return {'value': f'{bad} not covered', 'tone': 'bad',
                'next': f'{warn} more need{"s" * (warn == 1)} a look' if warn else 'the rest is backed up'}
    return {'value': f'{warn} to check', 'tone': 'warn', 'next': 'nothing is lost, but some copies are old or in one place'}


def item(r: Row, now: float) -> dict[str, Any]:
    """A row as the Labs list draws it: icon and name, what it is, chips for where · size · age, then why or how we know."""
    age = f"{r.get('verb') or 'copied'} {ago(r['at'], now)}" if r.get('at') else ''
    chips = [x for x in (size(r.get('bytes')), age) if x]
    places = [{'label': label, 'kind': kind} for label, kind in r['where']]
    return {'icon': r['icon'], 'title': r['name'], 'sub': r['what'], 'places': places, 'copies': r['copies'], 'chips': chips,
            'note': r['why'] or r['how'], 'tone': r['tone'],
            **({'folders': r['folders'], 'apps': r.get('apps') or [], 'proof': r.get('proof') or '',
                'checked': (f"counted file by file {ago(r['checked'], now)}" if r.get('checked')
                            else '' if r.get('proof') else 'not counted file by file yet')}
               if r.get('folders') else {})}


class Backups:
    def __init__(self, run: Callable[[dict[str, Any]], Probe] = probe) -> None:
        self.run = run
        self.cache: tuple[float, list[Row] | None, str] = (0.0, None, '')
        self.lock = threading.Lock()

    def read(self) -> tuple[list[Row] | None, str]:
        cfg = settings()
        if not (cfg.get('files') or cfg.get('commands')):
            return None, 'no backup jobs set up in settings'
        at, rs, err = self.cache
        if time.time() - at < MAX_AGE:
            return rs, err
        with self.lock:
            try:
                rs, err = rows(self.run(cfg), cfg, time.time()), ''
            except Exception as e:  # a box that doesn't answer is a red row, never a broken page
                log.warning('backup probe failed: %s', e)
                rs, err = None, 'the backup box did not answer'
            self.cache = (time.time(), rs, err)
        return rs, err

    def items(self) -> dict[str, Any]:
        rs, err = self.read()
        now = time.time()
        if rs is None:
            return {'kind': 'items', 'count': 1, 'items': [{'icon': '⛔', 'title': 'Backups not readable', 'sub': err,
                                                            'note': 'nothing here proves a copy right now', 'tone': 'bad'}]}
        return {'kind': 'items', 'count': len(rs), 'items': [item(r, now) for r in rs]}

    def summary(self) -> dict[str, Any]:
        rs, err = self.read()
        if rs is None:
            return {'kind': 'metric', 'value': 'Not readable', 'tone': 'bad', 'next': err}
        return {'kind': 'metric', **verdict(rs)}

    def view(self) -> dict[str, Any]:
        """GET /api/backups: the verdict and the rows, for the Backups tab on Machines."""
        return {'verdict': self.summary(), 'items': self.items()['items']}

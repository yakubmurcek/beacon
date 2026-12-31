"""Every machine, its health and its background jobs, and the alarms when one breaks.

The hub is the one core for this (2026-11-22, his ask: "everything running on its own must be
visible, or tell me on Telegram when it breaks"; the alarms reach his phone through Beacon's inbox since Telegram
retired, 2026-12-13). Two faces read it: the machines page at
http://beacon/machines and Lighthouse's wall TV. Neither scrapes machines itself.

Where the data comes from:
  - each collector's live push carries `host` (collector/host.py): stats, versions, jobs;
  - `tailscale status --json` on this box (the hub's) for every tailnet device, collector or not;
  - node_exporter on the Pis (no collector there), the scrape Lighthouse used to do itself.

GET /api/machines (the contract both faces build on):
  {"now": epoch, "machines": [{
      "machine": "devbox", "role": "home server: dev, previews, agents", "always_on": true,
      "state": "ok" | "warn" | "bad" | "asleep" | "offline",
      "online": bool, "seen_at": epoch | null,        # last collector push (null: no collector)
      "problems": ["khazix-bench-preview keeps failing", ...],
      "stats": {"cpus", "mem_total", "mem_avail", "load", "uptime_s", "cpu_pct", "temp_c",
                "disks": [{"mount", "label", "size", "free", "pct", "state", "external"?, "ro"?}]} | null,  # plain_disks()
      "versions": {"os", "python", "collector", "claude", "codex", "tailscale"} | {},
      "tailscale": {"online", "last_seen", "os", "ip", "relay" (a city: "Frankfurt"), "direct", "key_expiry"} | null,
      "jobs_at": epoch | null,
      "jobs": [{"id", "name", "kind": "timer"|"daemon"|"service"|"launchd"|"schtask"|"cron", "desc",
                "state" (what the machine said), "status": "ok"|"failed"|"overdue"|"gone"|"moved"|
                "running"|"never"|"unknown", "last_run", "next_run", "code", "alarm",
                "alarm_failed", "why", "bad_since", "moved_to" (moved only)}],
      "pages": ["power", ...]}],                       # hub pages this machine serves now (hub/routes.py)
   "pages": [{"app", "path", "machine", "via": "report"|"settings"|"env", "fresh", "unit"}],
   "flows": {"pipelines": [{"name", "title", "why", "state", "steps": [{"id", "label", "kind", "next", "breaks",
             "workflow", "purpose", "machine", "job", "state", "last_run", "next_run", "why"}]}], "error", "source"}}
  limits: [{"id", "icon", "title", "rule", "state": "open"|"closed"|"info"|"broken", "now", "source"}]: when each job may act
  and how much (merge hours, daily caps, quiet hours), read live from the job's own files (hub/limits.py).
  flows: every workflow end to end from the owner's registry file, each step joined with its job here (hub/flows.py).
  A job gone from one machine and running on another is "moved": shown for a week, never alarmed.
  Machines sort bad first. Jobs sort failed/overdue/gone first, then by name.
  The route sends public(view): jobs carry only the fields the page reads (PAGE_JOB_KEYS), versions in plain words.

Alarms (only where HUB_ALARMS=1, i.e. the live hub), as notices in the inbox (hub/notify.py):
  - one of HIS jobs (own: not a package's or an app's) failing for 20 min, whatever its own
    OnFailure alarm did (a lost or skipped unit-alarm, like the DNS-at-boot loss of 2026-11-21,
    still reaches him), overdue, hung (a timer's run going 6 h), or gone;
  - an always-on machine that stops reporting for 10 min (tailscale-only ones: offline 30 min);
  - a disk over 90% full on any machine that is online, unless that machine runs its own disk-watch job
    (it cleans first and tells him itself);
  - Claude working on a machine (its session logs grow) while no Claude usage was read there for an hour, held
    30 min: the usage reader parses Claude Code's undocumented log format, so an update that changes it is told;
  - each once per 24 h while it stays bad, a quiet 🟢 line after a good run (not a scan that caught it running);
  - the first run sends one summary of everything already broken instead of a line each.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from datetime import datetime

import freshness
import jobruns
import limits
import parts
from apps import NET_ERRORS
from flows import Flows
from jobruns import plain_why
from routes import PATHS, Routes
from settings import HUB, MACHINES
from uptime import Uptime

log = logging.getLogger('beacon.machines')

# What each box is for, and whether it should always answer (settings `machines`). A box not listed is shown, never alarmed.
HUB_MACHINE = HUB.get('machine')
ROLES = {name: (m.get('role'), bool(m.get('always_on'))) for name, m in MACHINES.items()}
NODE_EXPORTER = {name: m['node_exporter'] for name, m in MACHINES.items() if m.get('node_exporter')}

SILENT_SEC = 600          # an always-on collector quiet this long is down
TS_KEEP_SEC = 300         # tailscale did not answer: its last list stands this long, then the devices are unknown
TS_OFFLINE_SEC = 1800     # a tailscale-only always-on box offline this long is down
FAIL_GRACE_SEC = 1200     # a job failed this long is not a blip (unit-alarm's own grace is 20 min too)
OVERDUE_SEC = 900         # a scheduled run this late (as of the machine's own scan) did not happen
HUNG_SEC = 6 * 3600       # a timer's run going this long is hung
STALE_SCAN_SEC = 1800     # an online machine whose job scan has not changed this long: the scan is broken
GONE_KEEP_SEC = 7 * 86400  # a job that vanished is shown (and alarmed once) for a week
GONE_GRACE_SEC = 900      # a vanished job waits this long before an alarm: a move shows up on its new box first
MOVE_WINDOW_SEC = 86400   # a job counts as moved only if it first showed up elsewhere this close to vanishing here
RETURN_GAP_SEC = 6 * 3600  # a job back after this long away starts anew (moved back); a reboot is shorter
EVERY_SEC = 86400         # one alarm line per problem per day
DISK_WATCH_JOB = 'disk-watch'  # a machine running this job cleans its own disk and tells him itself
DISK_ROOMY = 0.12         # a told full disk is fixed with this share free, not at 10%: no 🔴🟢 flapping at the line
JOB_ORDER = {'failed': 0, 'overdue': 1, 'gone': 2, 'running': 3, 'ok': 4, 'never': 5, 'unknown': 6, 'moved': 7}
STATE_ORDER = {'bad': 0, 'warn': 1, 'ok': 2, 'asleep': 3, 'offline': 4}
BEHIND_SEC = 4 * 3600     # a box missing a commit this old (updates run hourly): its updater is stuck
WRITING_SEC = 600         # a Claude session whose log grew this recently is working
UNREAD_SEC = 3600         # ...while no Claude usage was read on its machine for this long
BLIND_GRACE_SEC = 1800    # and both held this long: the collector can't read Claude's logs (a format change)
CLAUDE = 'Claude Code'    # the agent name both the usage rows and the live sessions carry (collector/collect.py, live.py)
DISK_FULL_PCT = 90        # a disk this full, as the card shows it (rounded), is a problem
DISK_WARN_PCT = 80        # ...and this full is drawn in the warning colour
MAIN_MOUNTS = ('/', '/System/Volumes/Data')  # the system disk, on Linux and on a Mac
QUIET_SEC = 3 * 86400    # a box that need not be on, silent this long: its last job states say nothing about now
ONCE_KEEP_SEC = 7 * 86400  # a one-off run that failed counts as the machine's problem for a week, then it is only listed
# Tailscale names its relays by airport-style codes; the page says the city (unknown codes stay as they are)
RELAY_CITY = {'ams': 'Amsterdam', 'blr': 'Bangalore', 'dbi': 'Dubai', 'den': 'Denver', 'dfw': 'Dallas',
              'fra': 'Frankfurt', 'hel': 'Helsinki', 'hkg': 'Hong Kong', 'hnl': 'Honolulu', 'jnb': 'Johannesburg',
              'lax': 'Los Angeles', 'lhr': 'London', 'mad': 'Madrid', 'mia': 'Miami', 'nai': 'Nairobi',
              'nue': 'Nuremberg', 'nyc': 'New York', 'ord': 'Chicago', 'par': 'Paris', 'sao': 'São Paulo',
              'sea': 'Seattle', 'sfo': 'San Francisco', 'sin': 'Singapore', 'syd': 'Sydney', 'tok': 'Tokyo',
              'tor': 'Toronto', 'waw': 'Warsaw'}
# What the page reads of a job (web/machines.js); the rest of a scan (exit codes, restarts, alarm flags) stays here
PAGE_JOB_KEYS = ('name', 'kind', 'desc', 'status', 'own', 'last_run', 'next_run', 'why', 'bad_since', 'moved_to')
_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MISSING = {}             # collector hash -> (checked at, time of the oldest hub commit it lacks, or 0)


def missing_since(collector, now):
    """When the oldest commit a collector ('<hash> <day>') lacks landed in the hub's checkout, or None if it lacks
    none (or its hash is unknown here). Asked of git at most every 10 minutes per hash."""
    h = (collector or '').split(' ')[0]
    if not re.fullmatch(r'[0-9a-f]{7,40}', h):
        return None
    at, since = _MISSING.get(h, (0, 0))
    if now - at > 600:
        try:
            out = subprocess.run(['git', '-C', _HERE, 'log', '--format=%ct', f'{h}..HEAD'], capture_output=True,
                                 text=True, timeout=5)
            stamps = [int(x) for x in out.stdout.split()] if out.returncode == 0 else []
            since = min(stamps) if stamps else 0
        except (OSError, subprocess.SubprocessError, ValueError):
            since = 0
        _MISSING[h] = (now, since)
    return since or None


SCHEMA = """
CREATE TABLE IF NOT EXISTS hosts (machine TEXT PRIMARY KEY, seen_at REAL NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs_seen (
  machine TEXT NOT NULL, job_id TEXT NOT NULL, name TEXT, kind TEXT,
  first_seen REAL, last_seen REAL, bad_since REAL, own INTEGER, PRIMARY KEY (machine, job_id));
CREATE TABLE IF NOT EXISTS alarms (key TEXT PRIMARY KEY, text TEXT, first_bad REAL, sent_at REAL);
"""


def relay_city(code):
    """The city a Tailscale relay code names ('fra' -> 'Frankfurt'); an unknown code stays as it is."""
    return RELAY_CITY.get(code, code) if code else None


def epoch(iso):
    try:
        return datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError):
        return None


def is_gone(r, newest):
    """A job listed before and missing from the newest scan: disabled, deleted or broken. An app's updater replaced
    on update or a package timer renamed (own = 0) is not news."""
    return r['last_seen'] < newest - 60 and r['kind'] in ('timer', 'daemon', 'launchd', 'schtask') and r['own'] != 0


def gone_job(jid, r):
    return {'id': jid, 'name': r['name'], 'kind': r['kind'], 'desc': None, 'state': None,
            'status': 'gone', 'last_run': None, 'next_run': None, 'code': None,
            'alarm': False, 'alarm_failed': False, 'own': True, 'bad_since': r['last_seen'],
            'why': 'no longer running on this machine' if r['kind'] == 'daemon'
            else 'no longer scheduled on this machine'}


def moved_job(jid, r, to):
    """A job gone from this machine that another machine runs now: a move, not a breakage (no alarm)."""
    return dict(gone_job(jid, r), status='moved', moved_to=to, bad_since=None, why=f'moved to {to}')


def running_jobs(hosts, seen, now):
    """{job id: {machine: when it first showed up there}} for every job a machine's last scan lists. A box gone
    quiet keeps its jobs: its own offline alarm covers that, and a job moved there must not turn 'gone' again."""
    out = {}
    for name, host in hosts.items():
        if not host or now - (host['seen_at'] or 0) > GONE_KEEP_SEC:
            continue
        try:
            jobs = json.loads(host['data']).get('jobs') or []
        except (TypeError, ValueError):
            continue
        for j in jobs:
            if isinstance(j, dict) and j.get('id'):
                r = seen.get(name, {}).get(j['id'])
                out.setdefault(j['id'], {})[name] = (r['first_seen'] if r else None) or 0
    return out


def moved_to(jid, r, name, runs):
    """The machine a job gone from `name` moved to, or None. Only a copy that first showed up there around when this
    one vanished is a move: the same job running on several boxes all along (a collector timer) is not."""
    since = max(r['first_seen'] or 0, (r['last_seen'] or 0) - MOVE_WINDOW_SEC)
    there = sorted(m for m, first in (runs.get(jid) or {}).items() if m != name and first > since)
    return there[0] if there else None


def worth_listing(m, now):
    """Shown on the page: it reports, must always be on, or tailscale saw it in the last 60 days."""
    ts = m['tailscale']
    return m['seen_at'] or m['always_on'] or (ts and (ts['online'] or (ts['last_seen'] or 0) > now - 60 * 86400))


def add_drift(m, extra):
    m['drift'] += extra
    m['problems'] += [d['text'] for d in extra]
    if extra and m['state'] == 'ok':
        m['state'] = 'warn'


def overdue_why(j, jobs_at, always):
    """Why a job counts as overdue though its own state says otherwise, else None."""
    state, nxt = j.get('state'), j.get('next_run')
    if not jobs_at:
        return None
    late = OVERDUE_SEC if always else 2 * 3600  # a PC that just woke catches up its missed runs first
    if state in ('ok', 'never') and nxt and nxt < jobs_at - late:
        return j.get('why') or 'its scheduled run did not start'
    if state == 'running' and j.get('kind') == 'timer' and j.get('started') and jobs_at - j['started'] > HUNG_SEC:
        return f"one run has been going for {round((jobs_at - j['started']) / 3600)} h: hung?"  # it blocks every later run
    return None


def offline_alarm(m, now):
    """(text, since, ready) for an always-on machine that is not online."""
    name, ts = m['machine'], m['tailscale'] or {}
    since = m['seen_at'] or ts.get('last_seen') or now
    hours = (now - since) / 3600
    ago = f'{round(hours)} h' if hours >= 1.5 else f'{round(hours * 60)} min'
    what = 'stopped reporting' if m['seen_at'] else 'is offline'
    ready = now - since >= (SILENT_SEC if m['seen_at'] else TS_OFFLINE_SEC)
    return f'🔴 {name} {what} ({ago})\n👉 reply here: check {name}\n{m["role"] or ""}'.rstrip(), since, ready


def online_alarms(m, now):
    """{key: (text, since, ready)} for an online machine: a stopped job scan, a full disk, outdated copies, its own
    broken jobs."""
    name = m['machine']
    out = {}
    stale = [p for p in m['problems'] if p.startswith('its job list stopped')]
    if stale and m['always_on']:
        out[f'machine:{name}:scan'] = (f'🔴 {name}: {stale[0]}\n👉 reply here: fix the job scan on {name}', now, True)
    full = disk_problems(m.get('stats'))  # the same words the card shows ('main disk 94% full')
    watched = any(j['name'] == DISK_WATCH_JOB and j['status'] not in ('failed', 'gone', 'moved') for j in m['jobs'])
    if full and not watched:  # 2026-11-22: a PC at 96% was only shown
        out[f'machine:{name}:disk'] = (f"🔴 {name}: {', '.join(full)}\n👉 reply here: free space on {name}", now, True)
    for d in m.get('drift') or []:  # an outdated copy (hub/freshness.py): its grace is already spent
        out[d['key']] = (f"🔴 {name}: {d['text']}\n👉 reply here: update {d['name']} on {name}", d.get('since') or now, True)
    for j in m['jobs']:
        if j['status'] in ('failed', 'overdue', 'gone') and j.get('own', True):  # a package's job is shown, never alarmed
            out.update([job_alarm(name, j, now)])
    return out


def job_alarm(name, j, now):
    """(key, (text, since, ready)) for one of his jobs that failed, is overdue or is gone.
    No trust in the job's own OnFailure alarm: unit-alarm exits 0 when it skips a send, and a crash loop never
    fires it. A second, quiet line a day beats a silent miss."""
    grace = FAIL_GRACE_SEC if j['status'] == 'failed' else GONE_GRACE_SEC if j['status'] == 'gone' else 0
    ready = now - (j['bad_since'] or now) >= grace
    # A one-off run that failed (a training job, nothing scheduled after it) is told once, out loud.
    once = j['status'] == 'failed' and j.get('kind') == 'schtask' and not j.get('next_run')
    key = f'job:{name}:{j["id"]}' + (':gone' if j['status'] == 'gone' else ':once' if once else '')
    text = f'🔴 {name}: {problem_text(j)}\n👉 reply here: fix {j["name"]} on {name}' + (f'\n{j["why"]}' if j.get('why') else '')
    return key, (text, j['bad_since'] or now, ready)


def is_fixed(key, r, listed, online):
    """Whether a told problem (alarm row r) is fixed: True, False, or None when its job is gone from the list.
    A machine or an outdated copy is fixed once the machine is online without it; a job only by a good run after it
    broke, not by a scan that caught it running or a reboot that made systemd forget the failure. A machine that is
    asleep is neither broken nor fixed."""
    kind, machine = key.split(':')[:2]
    if kind in ('machine', 'drift'):
        return machine in online
    if machine not in online:
        return False
    j = listed.get((machine, key[len(f'job:{machine}:'):].removesuffix(':gone')))
    if not j or j['status'] == 'moved':  # a move is not a fix to announce: the told line just goes
        return None
    return j['status'] == 'ok' and (j.get('last_run') or 0) > (r['first_bad'] or 0)


def presence(host, pushed, ts, now):
    """(seen_at, online): a machine that reports is online while it does; one that never did, while tailscale sees it."""
    seen_at = max(pushed or 0, host['seen_at'] if host else 0) or None
    if host or pushed:
        return seen_at, bool(seen_at and now - seen_at <= SILENT_SEC)
    return seen_at, bool(ts and ts['online'])


def stale_scan(seen, now):
    """The problem line when its job scan stopped (hub time of the last scan, so no clock skew), else None."""
    scanned = max((r['last_seen'] for r in seen.values()), default=None)
    if scanned and now - scanned > STALE_SCAN_SEC:
        return f'its job list stopped updating {round((now - scanned) / 60)} min ago'
    return None


def disk_label(mount):
    """'Main disk', 'Disk C:', 'Disk data': a disk in plain words, never a path."""
    if mount in MAIN_MOUNTS:
        return 'Main disk'
    if re.fullmatch(r'[A-Za-z]:\\?', mount):
        return f'Disk {mount[:2].upper()}'
    return f"Disk {mount.rstrip('/').rsplit('/', 1)[-1] or mount}"


def plain_disks(disks):
    """Each disk once, with the one used-% both the card and the alarm read (rounded as shown, so a bar that reads
    90 % is always a problem). A ZFS snapshot (…/.zfs/snapshot/…) is not a disk, and the datasets of one pool (the
    collector names it) share its free space, so they are one disk: its free bytes once, the space each dataset holds
    added up. A collector too old to name pools: mounts with exactly the same free bytes are one disk, unless that is
    0 (every full disk has that) or one is a USB disk."""
    real = [d for d in disks or [] if isinstance(d, dict) and d.get('size') and isinstance(d.get('free'), (int, float))
            and '/.zfs/' not in str(d.get('mount'))]
    # the pool's own mount first: the one the most others sit under (/srv/data over /srv/data/models), then the shortest
    def under(d):
        return sum(str(o['mount']).startswith(str(d['mount']).rstrip('/') + '/') for o in real)
    def key(d):
        if d.get('pool'):
            return 'pool', d['pool']
        return ('free', d['free']) if d['free'] > 0 and not d.get('external') else ('mount', d['mount'])
    pools = {}
    for d in sorted(real, key=lambda d: (-under(d), len(str(d['mount'])), str(d['mount']))):
        pools.setdefault(key(d), []).append(d)
    groups = sorted(pools.values(), key=lambda p: (disk_label(str(p[0]['mount'])) != 'Main disk', bool(p[0].get('external')),
                                                   str(p[0]['mount'])))  # USB disks after the box's own
    out = []
    for pool in groups:
        free = pool[0]['free']
        size = free + sum(max(0, d['size'] - d['free']) for d in pool)
        pct = round(100 * (size - free) / size) if size else 0
        out.append({'mount': str(pool[0]['mount']), 'label': disk_label(str(pool[0]['mount'])),
                    'size': size, 'free': free, 'pct': pct,
                    'state': 'bad' if pct >= DISK_FULL_PCT else 'warn' if pct >= DISK_WARN_PCT else 'ok',
                    **{k: True for k in ('external', 'ro') if pool[0].get(k)}})
    return out


def watched(disks):
    """The disks a full alarm is about: the ones the machine writes on by itself. A plugged-in USB disk (exFAT, NTFS)
    is an archive or a shoot disk that is meant to fill up; it shows on the card and the Storage tab, never alarms."""
    return [d for d in disks or [] if not d.get('external')]


def has_room(stats, told=''):
    """Whether the disks a told alarm named ('🔴 box: disk C: 96% full') are clearly under the full line; every disk
    when it names none. No numbers: not known, so no. Another disk sitting at 89% does not keep C:'s alarm open."""
    disks = [d for d in watched((stats or {}).get('disks')) if d.get('size')]
    named = [d for d in disks if f"{d['label'][:1].lower()}{d['label'][1:]} " in told]
    return bool(disks) and all(d['free'] / d['size'] >= DISK_ROOMY for d in named or disks)


def disk_problems(stats):
    """'main disk 94% full': the disks plain_disks() marked full, in the words their meters use."""
    return [f"{d['label'][:1].lower()}{d['label'][1:]} {d['pct']}% full"
            for d in watched((stats or {}).get('disks')) if d.get('pct', 0) >= DISK_FULL_PCT]


def plain_versions(v):
    """The version table in words: the OS without its kernel or build number, the collector as the day it was updated."""
    out = dict(v or {})
    if out.get('os'):
        out['os'] = re.sub(r' \(\d+(\.\d+)+\)$', '', str(out['os']).split(' · ')[0])  # nor Windows' build number
    if out.get('collector'):
        day = re.search(r'\d{4}-\d{2}-\d{2}', str(out['collector']))
        out['collector'] = day.group(0) if day else None
    return {k: x for k, x in out.items() if x}


def page_job(j):
    """One job as the page reads it: PAGE_JOB_KEYS (times to the second), own as the alarms judge it (unsaid: his),
    and ai only when it calls a model."""
    out = {k: round(j[k]) if isinstance(j.get(k), float) else j.get(k) for k in PAGE_JOB_KEYS if j.get(k) is not None}
    out['own'] = bool(j.get('own', True))
    out.pop('why', None)
    if why := jobruns.cause(j.get('why')) or plain_why(j.get('why')):  # view() keeps the whole reason
        out['why'] = why
    if isinstance(j.get('ai'), dict) and j['ai'].get('tools'):
        out['ai'] = True
    return out


def public(view):
    """/api/machines: the view as the page reads it. Jobs keep only PAGE_JOB_KEYS (and whether one calls a model),
    versions are plain words, the outdated-copy records are already in the problems. A broken job is in `jobs` with its
    status and nowhere else (2026-12-22: it was a line in `problems` too, so the page listed it twice): `problems` is
    what is wrong with the machine itself, `failing` counts his broken jobs. Everything else reads view()."""
    machines = []
    for full in view['machines']:
        m = {k: x for k, x in full.items() if k not in ('drift', 'jobs_at', 'job_problems')}
        told = list(full.get('job_problems') or [])
        m['problems'] = [p for p in full['problems'] if p not in told]
        m['failing'] = len(told)
        m['versions'] = plain_versions(m.get('versions'))
        m['jobs'] = [page_job(j) for j in m.get('jobs') or []]
        machines.append(m)
    return dict(view, machines=machines)


def machine_state(m, mine, reported, now):
    """ok / warn / bad for a machine that is online; an always-on one that isn't is bad (and says why first);
    any other is asleep while tailscale sees it or it reported in the last three days."""
    if m['online']:
        return 'bad' if any(j['status'] == 'failed' for j in mine) else 'warn' if m['problems'] else 'ok'
    if m['always_on']:
        m['problems'].insert(0, 'offline' if not reported else 'stopped reporting')
        return 'bad'
    ts, seen_at = m['tailscale'], m['seen_at']
    return 'asleep' if (ts and ts['online']) or (seen_at and now - seen_at < 3 * 86400) else 'offline'


class Machines:
    def __init__(self, store, alarms=None, runs=None, used=None):
        self.store = store
        self.alarms = os.environ.get('HUB_ALARMS') == '1' if alarms is None else alarms
        self._ts = (0, {})
        self._ts_said = 0  # when tailscale last really answered
        self._node = {}
        self._last = (0, None)  # (when, what) view() last built
        self._lock = threading.Lock()
        self.sources = freshness.Sources()
        self.code = freshness.Running()  # what this process started from: a pull without a restart is told
        self.routes = Routes(store)
        self.flows = Flows()
        self.owners = lambda machines: {}  # (machine, job) -> its registry workflow (set by hub/featuremap.py)
        self.runs = runs  # every job's last runs (hub/jobruns.py JobRuns)
        self.used = used  # setup parts that said they were used (hub/parts.py Used)
        if runs:
            runs.prune()
        self._blind_since = {}  # machine -> first time Claude was seen working there with no usage read
        self._calls_read = set()  # machines with Claude calls read in the last UNREAD_SEC: the only fix for claude-logs
        self.uptime = Uptime()
        self.uptime.warm()
        # The alarm path watching itself, read by the home server's hub-watch through /api/live: a hub that
        # can't send (no token, as on 2026-11-06..08 when ~1,181 alarms were lost) must not be silent.
        self.health = {'alarms': self.alarms, 'tick_at': None, 'sent_at': None, 'send_failing_since': None}
        with store.connect() as con:
            con.executescript(SCHEMA)
            if 'own' not in [r[1] for r in con.execute('PRAGMA table_info(jobs_seen)')]:
                con.execute('ALTER TABLE jobs_seen ADD COLUMN own INTEGER')

    # ------------------------------------------------------------ ingest

    def save(self, machine, host):
        """A collector's `host` block: keep the newest, and remember every job it ever listed."""
        if not isinstance(host, dict):
            return
        sent = host.pop('job_runs', None)  # logs: into their own files, never into the hosts table
        if self.runs and sent:
            try:
                self.runs.save(machine, sent)
            except Exception as e:  # a bad run must not fail the push
                log.warning('job runs not stored: %s: %s', type(e).__name__, e)
        try:
            self._save(machine, host)
        except Exception as e:  # a bad host block must never fail the push (the collector would resend forever)
            safe = str(machine).replace('\r', ' ').replace('\n', ' ')
            log.warning('%s: host block not stored: %s: %s', safe, type(e).__name__, e)

    def _save(self, machine, host):
        now = time.time()
        jobs = [j for j in host.get('jobs') or [] if isinstance(j, dict) and j.get('id')]
        with self.store.connect() as con:
            old = con.execute('SELECT data FROM hosts WHERE machine = ?', (machine,)).fetchone()
            con.execute('INSERT OR REPLACE INTO hosts(machine, seen_at, data) VALUES (?, ?, ?)',
                        (machine, now, json.dumps(host)))
            if old and json.loads(old['data']).get('jobs_at') == host.get('jobs_at'):
                return  # the same 2-minute job scan again: nothing new to remember
            for j in jobs:
                # bad_since: when it started failing, kept while a later run is still going (a job
                # that fails every run must not read as fixed whenever a scan catches it running).
                st = j.get('state')
                con.execute(
                    'INSERT INTO jobs_seen(machine, job_id, name, kind, first_seen, last_seen, bad_since, own) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(machine, job_id) DO UPDATE SET '
                    'name=excluded.name, kind=excluded.kind, last_seen=excluded.last_seen, own=excluded.own, '
                    # back after a gap (moved away and back again): it starts again here, so a move reads as one
                    'first_seen=CASE WHEN jobs_seen.last_seen < excluded.last_seen - ? '
                    'THEN excluded.first_seen ELSE jobs_seen.first_seen END, '
                    "bad_since=CASE WHEN ? = 'failed' THEN COALESCE(jobs_seen.bad_since, excluded.last_seen) "
                    "WHEN ? = 'running' THEN jobs_seen.bad_since ELSE NULL END",
                    (machine, j['id'], j.get('name'), j.get('kind'), now, now, now if st == 'failed' else None,
                     int(j.get('own', True)), RETURN_GAP_SEC, st, st))

    # ------------------------------------------------------------ sources

    def tailscale(self):
        """{name: device} from this box's tailscale, cached a minute. Empty where there is no tailscale. One failed call is
        not an empty tailnet: the last list stands for TS_KEEP_SEC, so a slow answer turns no machine red."""
        at, devs = self._ts
        if time.time() - at < 60:
            return devs
        devs, last = {}, devs
        exe = shutil.which('tailscale')
        if exe:
            try:
                d = json.loads(subprocess.run([exe, 'status', '--json'], capture_output=True, text=True,
                                              timeout=10).stdout or '{}')
            except (OSError, ValueError, subprocess.SubprocessError):
                d = {}
            peers = list((d.get('Peer') or {}).values()) + ([d['Self']] if d.get('Self') else [])
            if peers:
                self._ts_said = time.time()
            elif time.time() - self._ts_said < TS_KEEP_SEC:
                devs = dict(last)
            for p in peers:
                name = (p.get('DNSName') or '').split('.')[0]
                if not name:
                    continue  # Funnel ingress nodes and the like
                devs[name] = {'online': bool(p.get('Online')) or p is d.get('Self'),
                              'last_seen': epoch(p.get('LastSeen')), 'os': p.get('OS') or None,
                              'ip': (p.get('TailscaleIPs') or [None])[0], 'relay': relay_city(p.get('Relay')),
                              'direct': bool(p.get('CurAddr')), 'key_expiry': epoch(p.get('KeyExpiry'))}
        self._ts = (time.time(), devs)
        return devs

    def node_exporter(self, name, url):
        """Pi stats from node_exporter, cached 60 s: the same numbers a collector sends."""
        at, val = self._node.get(name, (0, None))
        if time.time() - at < 60:
            return val
        val = None
        try:
            with urllib.request.urlopen(url, timeout=2.5) as r:
                val = parse_node(r.read().decode('utf-8', 'replace'))
        except NET_ERRORS:
            pass  # the Pi is off or its exporter down: no stats, the collector's numbers still show
        self._node[name] = (time.time(), val)
        return val

    # ------------------------------------------------------------ the view

    def recent(self, age=90):
        """view() for a page that only mentions a job's state: the last one built when it is under `age` seconds old
        (the alarm watch builds one a minute), so such a page never waits for a fresh look at every machine."""
        at, last = self._last
        return last if last and time.time() - at < age else self.view()

    def view(self, now=None):
        live = now is None
        now = now or time.time()
        hosts, seen, pushes, deaf = self._reports(now)
        ts = self.tailscale()
        names = set(hosts) | set(ts) | {n for n, (_, always) in ROLES.items() if always}
        runs = running_jobs(hosts, seen, now)
        out = [self.machine(n, (hosts.get(n), pushes.get(n)), seen.get(n, {}), ts.get(n), now, runs) for n in names]
        out = [m for m in out if worth_listing(m, now)]
        lag = self._lag(out, now)
        blind = self._blind_logs(now)
        for m in out:  # outdated copies the per-machine view can't see alone: tool versions, dead hooks
            if m['online']:
                add_drift(m, lag.get(m['machine'], []) + ([deaf[m['machine']]] if m['machine'] in deaf else [])
                          + ([blind[m['machine']]] if m['machine'] in blind else []))
        out.sort(key=lambda m: (STATE_ORDER[m['state']], not m['always_on'], m['machine']))
        pages = self.pages(now)
        for m in out:
            m['pages'] = [p['app'] for p in pages if p['machine'] == m['machine']]
        whole = {'now': now, 'machines': out, 'pages': pages}
        if live:
            self._last = (now, whole)
        return whole

    def api(self):
        """GET /api/machines: the view as the page reads it (public()), plus every workflow drawn from the
        owner's registry with each step's live state (hub/flows.py)."""
        out = public(self.view())
        owners = self.owners(out['machines'])
        for m in out['machines']:
            for j in m['jobs']:
                if owner := owners.get((m['machine'], j['name'])):
                    j['flow'] = owner['name']  # the name /api/job-runs answers by
                    if owner['jobs'] > 1:  # its failing jobs are one line and one count on the page
                        j['flow_title'] = owner['title']
        gate, seen = self.gate()
        return dict(out, flows=self.flows.view(out['machines']), setup=self.setup(out['machines']),
                    limits=limits.view(gate=gate, gate_seen=seen))

    def setup(self, machines):
        """What the owner's setup can give each machine and which of it is on (hub/parts.py)."""
        try:
            return parts.build(self.flows.registry.read(), machines, used=self.used.read() if self.used else None)
        except Exception as e:  # a hand edit in the registry must not take the page down
            log.warning('setup parts: %s: %s', type(e).__name__, e)
            return []

    def part_used(self, body):
        """POST /api/setup/used: a part of the setup says it was just used on a machine."""
        if not self.used:
            raise ValueError('nowhere to keep it here')
        return self.used.save(self.flows.registry.read(), body)

    def gate(self):
        """The merge gate's switches from the newest host block that carries them (collector/host.py gate), and when."""
        best, seen = None, None
        with self.store.connect() as con:
            for r in con.execute('SELECT seen_at, data FROM hosts'):
                try:
                    g = json.loads(r['data']).get('gate')
                except (ValueError, AttributeError):
                    continue
                if isinstance(g, dict) and (seen is None or r['seen_at'] > seen):
                    best, seen = g, r['seen_at']
        return best, seen

    def pages(self, now):
        """Where each hub page's app runs now (hub/routes.py), for the machines page and the cards."""
        try:
            routes = self.routes.all(now)
        except Exception as e:  # a bad report never breaks the view
            log.warning('routes: %s: %s', type(e).__name__, e)
            return []
        return [{'app': app, 'path': PATHS.get(app), 'machine': r['machine'], 'via': r['via'], 'fresh': r['fresh'],
                 'unit': r.get('unit')} for app, r in sorted(routes.items()) if r]

    def _reports(self, now):
        """What the collectors sent: host blocks, the jobs each scan listed lately, live pushes, dead session hooks."""
        with self.store.connect() as con:
            hosts = {r['machine']: r for r in con.execute('SELECT * FROM hosts')}
            seen = {}
            for r in con.execute('SELECT * FROM jobs_seen WHERE last_seen > ?', (now - GONE_KEEP_SEC,)):
                seen.setdefault(r['machine'], {})[r['job_id']] = r
            pushes = {r['machine']: r['seen_at'] for r in con.execute('SELECT machine, seen_at FROM live')}
            deaf = freshness.deaf_hooks(con, now)
        return hosts, seen, pushes, deaf

    def _blind_logs(self, now):
        """{machine: problem} where Claude keeps working (its session logs grow, seen from file times in the live
        push) but no Claude usage was read from those logs for an hour, held for half an hour. The usage reader
        parses Claude Code's own log files, an undocumented format: an update that changes it would otherwise
        only show as wrong numbers."""
        try:
            with self.store.connect() as con:
                live = con.execute('SELECT machine, sessions FROM live WHERE seen_at > ?',
                                   (now - WRITING_SEC,)).fetchall()
                read = {r['machine'] for r in con.execute(
                    "SELECT DISTINCT machine FROM events WHERE agent = ? AND kind = 'call' AND ts > ?",
                    (CLAUDE, now - UNREAD_SEC))}
        except Exception as e:  # a bad report never breaks the view
            log.warning('claude logs: %s: %s', type(e).__name__, e)
            return {}
        working = set()
        for r in live:
            try:
                sessions = json.loads(r['sessions'])
            except ValueError:
                continue
            if any(isinstance(x, dict) and x.get('agent') == CLAUDE and ':pid-' not in str(x.get('id', ''))
                   and isinstance(x.get('last'), (int, float)) and now - x['last'] <= WRITING_SEC for x in sessions):
                working.add(r['machine'])
        self._calls_read = read
        blind = working - read
        self._blind_since = {k: self._blind_since.get(k, now) for k in blind}
        return {k: {'key': f'drift:{k}:claude-logs', 'since': since, 'name': "Beacon's Claude log reader",
                    'text': 'Claude is working but Beacon read no model calls from its logs for 1 h '
                            "(Claude's log format changed, or every call fails on a limit)"}
                for k, since in self._blind_since.items() if now - since >= BLIND_GRACE_SEC}

    def _lag(self, machines, now):
        """{machine: [problem]}: tools behind another machine's copy, and the hub's own blind spot."""
        lag = freshness.version_lag(machines)
        blind = sorted(k for k, since in self.sources.failing.items() if now - since > 3600)
        if blind:  # the watcher's own blind spot: a source it can't read checks nothing
            lag.setdefault(HUB_MACHINE, []).append({
                'key': f'drift:{HUB_MACHINE}:sources', 'since': None, 'name': 'GitHub login',
                'text': f"can't read the source of {', '.join(blind)} to spot outdated copies"})
        old = self.code.problem(HUB_MACHINE, now) if HUB_MACHINE else None
        if old:
            lag.setdefault(HUB_MACHINE, []).append(old)
        phone = PHONE(now) if PHONE and HUB_MACHINE else None
        if phone:  # with no second channel, a dead one would be silent: the hub's card says it, and so does the TV
            lag.setdefault(HUB_MACHINE, []).append({'key': f'drift:{HUB_MACHINE}:phone', 'since': None,
                                                     'name': 'phone pings', 'text': phone})
        return lag

    def machine(self, name, report, seen, ts, now, runs=None):
        """One machine for the view. report: (its newest host block row, its last live push)."""
        host, pushed = report
        role, always = ROLES.get(name, (None, False))
        data = json.loads(host['data']) if host else {}
        seen_at, online = presence(host, pushed, ts, now)
        reporting = bool(online and host)  # its own collector's block is fresh: stats, versions and scans count
        stats = self._stats(name, data, reporting, ts)
        jobs = self._jobs(data, seen, always, name, runs or {})
        if host and not reporting and (always or now - (seen_at or 0) > QUIET_SEC):
            jobs = [silent_job(j, seen_at, now) for j in jobs]
        mine = [j for j in jobs if j.get('own', True)]  # a package's broken timer is listed, not his problem
        drift = self._drift(name, data, now) if reporting else []
        mine = [j for j in mine if not old_one_off(j, now)]
        job_problems = [problem_text(j) for j in mine if j['status'] in ('failed', 'overdue', 'gone')]
        problems = job_problems + disk_problems(stats) + [d['text'] for d in drift]
        stale = stale_scan(seen, now) if reporting else None
        if stale:
            problems.insert(0, stale)
        m = {'machine': name, 'role': role, 'always_on': always, 'state': None, 'online': online,
             'seen_at': seen_at, 'problems': problems, 'job_problems': job_problems, 'drift': drift,
             'stats': stats, 'versions': data.get('versions') or {},
             'tailscale': ts, 'jobs_at': data.get('jobs_at'), 'jobs': jobs,
             'serve': data.get('serve') if online else None, 'uptime': self.uptime.get(name)}
        m['state'] = machine_state(m, mine, bool(host or pushed), now)
        return m

    def _stats(self, name, data, reporting, ts):
        """Its collector's stats, or a Pi's from node_exporter when only tailscale sees it."""
        stats = data.get('stats') if reporting else None
        if stats is None and name in NODE_EXPORTER and ts and ts['online']:
            stats = self.node_exporter(name, NODE_EXPORTER[name])
        return dict(stats, disks=plain_disks(stats.get('disks'))) if isinstance(stats, dict) else stats

    def _jobs(self, data, seen, always, name=None, runs=None):
        """The jobs its last scan listed, plus the ones listed before and missing now: moved when it showed up on
        another machine as it vanished here (moved_to), else gone."""
        jobs = [self.job(j, seen.get(j['id']), data.get('jobs_at'), always) for j in data.get('jobs') or []
                if isinstance(j, dict) and j.get('id')]
        listed = {j['id'] for j in jobs}
        newest = max((r['last_seen'] for r in seen.values()), default=0)  # hub time of the last scan: no clock skew
        for jid, r in seen.items():
            if jid not in listed and is_gone(r, newest):
                to = moved_to(jid, r, name, runs or {})
                jobs.append(moved_job(jid, r, to) if to else gone_job(jid, r))
        jobs.sort(key=lambda j: (JOB_ORDER.get(j['status'], 9), j['name'] or ''))
        return jobs

    def _drift(self, name, data, now):
        """Outdated copies a reporting machine runs: its collector itself, then the freshness list."""
        drift = []
        lacks = missing_since((data.get('versions') or {}).get('collector'), now)
        if lacks and now - lacks > BEHIND_SEC:
            drift.append({'key': f'drift:{name}:collector', 'since': lacks, 'name': 'collector',
                          'text': f'its collector stopped updating {round((now - lacks) / 3600)} h ago'})
        try:
            drift += freshness.check(name, data.get('fresh'), self.sources, now)
        except Exception as e:  # a bad report never breaks the view
            log.warning('%s: freshness: %s: %s', name, type(e).__name__, e)
        return drift

    def job(self, j, seen, jobs_at, always):
        j = dict(j)
        if j.get('why'):  # the open pages show it: hidden here too, whatever version of the collector sent it
            j['why'] = jobruns.hide(str(j['why']))
        state = j.get('state')
        status = state if state in JOB_ORDER else 'unknown'
        why = overdue_why(j, jobs_at, always)
        if why:
            status = 'overdue'
            j['why'] = why
        j['status'] = status
        if status == 'failed':
            j['bad_since'] = seen['bad_since'] if seen else None
        else:
            j['bad_since'] = (j.get('started') or j.get('next_run')) if status == 'overdue' else None
        return j

    def freshness_for(self, name):
        """A collector's list (hub/freshness.py): what to report, and the clean checkouts to pull now."""
        inv = freshness.inventory(name)
        m = next((x for x in self.view()['machines'] if x['machine'] == name), None)
        inv['pull'] = [d['name'] for d in (m or {}).get('drift') or [] if d.get('fix') == 'pull']
        inv['update'] = [d['name'] for d in (m or {}).get('drift') or [] if d.get('fix') == 'update']
        return inv

    # ------------------------------------------------------------ alarms

    def problems(self, view):
        """{key: (text, bad_since, ready)} for everything wrong right now. ready = it should reach him now;
        a failure still inside its blip grace, or one its own OnFailure alarm already told, is not ready.
        Jobs of a machine that is asleep are left out: neither broken nor fixed while it sleeps."""
        now = view['now']
        out = {}
        for m in view['machines']:
            if m['always_on'] and not m['online']:
                out[f"machine:{m['machine']}"] = offline_alarm(m, now)
            elif m['online']:
                out.update(online_alarms(m, now))
        return out

    def tick(self, now=None, send=None):
        """One alarm pass: new problems go out (one summary on the very first pass), fixed ones get a quiet 🟢.
        Sends happen outside any DB transaction (the `notify` command can take a minute), one short write each."""
        if send is None:
            send = self._tracked(alarm)
        view = self.view(now)
        now = view['now']
        with self._lock:
            with self.store.connect() as con:
                known = {r['key']: dict(r) for r in con.execute('SELECT * FROM alarms')}
            wrong = self.problems(view)
            if '_baseline' not in known:
                return self._first_pass(wrong, send, now)
            self._send_new(wrong, known, send, now)
            self._send_fixed(view, {k: r for k, r in known.items() if k != '_baseline' and k not in wrong}, send)
        return wrong

    def _first_pass(self, wrong, send, now):
        """One summary of all that is already wrong, grace or not. A machine not quiet long enough yet may just
        not have reported since the hub started."""
        wrong = {k: v for k, v in wrong.items() if v[2] or k.startswith('job:')}
        lines = [t.split('\n')[0][2:] for _, (t, _, _) in sorted(wrong.items())]
        text = (f'🟠 {len(lines)} thing{"s" * (len(lines) != 1)} already broken on the machines\n'
                '👉 reply here: fix them\n' + '\n'.join('· ' + x for x in lines[:12])) if lines else None
        if text is None or send(text, '_baseline', quiet=True):
            rows = [('_baseline', text, now, now)] + [(k, t, since, now) for k, (t, since, _) in wrong.items()]
            self._write(rows)
        return wrong

    def _send_new(self, wrong, known, send, now):
        """Problems ready to tell and not told lately; a vanished job or a failed one-off is told once, not every day."""
        for k, (t, since, ready) in wrong.items():
            r = known.get(k)
            if not ready or (r and r['sent_at'] and (now - r['sent_at'] < EVERY_SEC or k.endswith((':gone', ':once')))):
                continue
            if send(t, k, quiet=k.startswith('job:') and not k.endswith(':once')):
                self._write([(k, t, r['first_bad'] if r else since, now)])

    def _send_fixed(self, view, gone, send):
        """A quiet 🟢 for each told problem that is no longer wrong and really fixed."""
        listed = {(m['machine'], j['id']): j for m in view['machines'] for j in m['jobs']}
        online = {m['machine'] for m in view['machines'] if m['online']}
        stats = {m['machine']: m['stats'] for m in view['machines']}
        for k, r in gone.items():
            if k.endswith(':disk') and not has_room(stats.get(k.split(':')[1]), r['text'] or ''):
                continue  # just under the line, or no numbers this pass: still told, not fixed
            if k.endswith(':claude-logs') and k.split(':')[1] not in self._calls_read:
                continue  # Claude only went quiet (a break, a hub restart): fixed once its calls are read again
            fixed = is_fixed(k, r, listed, online)
            if fixed is None:  # no longer listed and no longer shown as gone: let it go quietly
                self._delete(k)
                continue
            head = (r['text'] or '').split('\n')[0][2:]
            if fixed and send(f'🟢 fixed: {head}', k + ':ok', quiet=True):
                self._delete(k)

    def _tracked(self, send):
        def wrapped(text, key, quiet=False):
            ok = send(text, key, quiet=quiet)
            if ok:
                self.health.update(sent_at=time.time(), send_failing_since=None)
            elif not self.health['send_failing_since']:
                self.health['send_failing_since'] = time.time()
            return ok
        return wrapped

    def _write(self, rows):
        with self.store.connect() as con:
            con.executemany('INSERT OR REPLACE INTO alarms(key, text, first_bad, sent_at) VALUES (?, ?, ?, ?)', rows)

    def _delete(self, key):
        with self.store.connect() as con:
            con.execute('DELETE FROM alarms WHERE key = ?', (key,))

    def watch(self, every=60, delay=180):
        """The alarm loop in a daemon thread. The delay lets every collector report after a hub restart."""
        if not self.alarms:
            return None

        def loop():
            time.sleep(delay)
            while True:
                try:
                    self.tick()
                    self.health['tick_at'] = time.time()
                except Exception:  # one bad pass must not end the watch
                    log.exception('a watch pass failed')
                time.sleep(every)
        t = threading.Thread(target=loop, name='machines-watch', daemon=True)
        t.start()
        return t


def silent_job(j, seen_at, now):
    """A job of a box that stopped reporting: whatever ran fine then is not known to run now, and the next run it
    announced may never have happened. What was broken stays broken."""
    if j['status'] not in ('ok', 'running', 'never', 'overdue'):
        return j
    days = (now - (seen_at or now)) / 86400
    ago = f'{round(days)} days' if days >= 2 else f'{max(1, round(days * 24))} h'
    return dict(j, status='unknown', next_run=None, bad_since=None, why=f'not known: the machine has not reported for {ago}')


def old_one_off(j, now):
    """A one-off run (nothing scheduled after it) that failed over a week ago: history, not a problem of today."""
    return (j['status'] == 'failed' and j.get('kind') == 'schtask' and not j.get('next_run')
            and bool(j.get('last_run')) and now - j['last_run'] > ONCE_KEEP_SEC)


def problem_text(j):
    if j['status'] == 'failed':
        once = j.get('kind') == 'schtask' and not j.get('next_run')
        return f"{j['name']} {'failed on its one run' if once else 'keeps failing'}"
    if j['status'] == 'overdue':
        return f"{j['name']} did not run when it should have"
    return f"{j['name']} is no longer {'running' if j.get('kind') == 'daemon' else 'scheduled'}"


PHONE = None  # f(now) -> words or None: why phone pushes don't reach him (hub/notify.py Notify.health)
NOTIFY = None  # f(text, key, quiet) -> bool: the live hub's notices (hub/notify.py); else the box's `notify` command
ALARM_BINS = ('notify', 'telegram-alarm')  # the command, then its old name (a compat link while boxes move over)
ALARM_DIRS = ('/usr/local/bin', '~/.local/bin')  # where it lives when PATH (a systemd unit's) misses it


def alarm_bin():
    """The box's alarm command (it posts to the hub's inbox), or None."""
    for name in ALARM_BINS:
        exe = shutil.which(name) or next((p for p in (os.path.join(os.path.expanduser(d), name) for d in ALARM_DIRS)
                                          if os.access(p, os.X_OK)), None)
        if exe:
            return exe
    return None


def alarm(text, key, quiet=False):
    """True once the alarm is taken. A failed send (hub down, no command) is tried again next minute."""
    if NOTIFY:
        return NOTIFY(text, key, quiet)
    exe = alarm_bin()
    if not exe:
        log.warning('alarm: no notify command on this box')
        return False
    cmd = [exe, '--from', '🖥️ Machines'] + (['--quiet'] if quiet else []) + [text]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning('alarm: %s', e)
        return False
    if r.returncode:
        log.warning('alarm exit %s: %s', r.returncode, (r.stderr or r.stdout).strip()[:200])
    return r.returncode == 0


def parse_node(text):
    """The few numbers a collector would send, from node_exporter's text format."""
    def gauge(name, label=''):
        m = re.search(rf'^{name}\{{[^}}]*{label}[^}}]*\}}\s+(\S+)|^{name}\s+(\S+)', text, re.M)
        return float(m.group(1) or m.group(2)) if m else None
    idle = total = 0.0
    for m in re.finditer(r'^node_cpu_seconds_total\{([^}]*)\}\s+(\S+)', text, re.M):
        total += float(m.group(2))
        if 'mode="idle"' in m.group(1):
            idle += float(m.group(2))
    boot = gauge('node_boot_time_seconds')
    temp = gauge('node_thermal_zone_temp') or gauge('node_hwmon_temp_celsius')
    size, free = gauge('node_filesystem_size_bytes', 'mountpoint="/"'), gauge('node_filesystem_avail_bytes', 'mountpoint="/"')
    return {'cpus': len(set(re.findall(r'^node_cpu_seconds_total\{[^}]*cpu="(\d+)"', text, re.M))) or None,
            'mem_total': gauge('node_memory_MemTotal_bytes'), 'mem_avail': gauge('node_memory_MemAvailable_bytes'),
            'load': [gauge('node_load1'), gauge('node_load5'), gauge('node_load15')],
            'uptime_s': round(time.time() - boot) if boot else None,
            'cpu_pct': None,  # since boot only, which says nothing about now
            'temp_c': round(temp / 1000 if temp and temp > 200 else temp) if temp else None,
            'disks': [{'mount': '/', 'size': size, 'free': free}] if size and free is not None else []}

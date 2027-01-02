#!/usr/bin/env python3
"""Fill a fresh hub with made-up data, so its pages show something on a first run.

  TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py &   # an empty hub on http://127.0.0.1:4829
  TASKS_TOKEN=demo python3 scripts/demo.py           # tasks and decisions: open /tasks and /decisions
  ... scripts/demo.py --many --long                  # also 30 more of each, and the longest text agents write
  ... HUB=http://127.0.0.1:4830 USAGE_TOKEN=demo scripts/demo.py --usage
                                                     # also what the collectors send: two weeks of agent sessions
                                                     # (/usage, /buildlog), live sessions (/team), each box's stats
                                                     # and jobs (/machines, /ai), notices (/inbox), outside numbers
                                                     # (/rank, Team's results strip)
  ... --usage --stale                                # the same, but every collector went quiet QUIET_H hours ago
  ... --usage --beat                                 # only keep the boxes' live reports coming, every minute

Everything goes in through the public API, the way agents and collectors write; nothing here is real. The one
exception is --stale: the hub stamps when a report arrived itself, so age() moves those stamps back in its SQLite
file (USAGE_DB, only a throwaway one in the temp folder); restart the hub afterwards, its caches hold the old view.
The boxes are config.example.json's, whatever BEACON_CONFIG the hub runs on. --usage (and --stale, --beat) write
made-up machines and usage, so they run only against a HUB named explicitly and never the default port, where a real
hub listens (start the throwaway one with USAGE_PORT=4830; scripts/layout_check.py's throwaway_hub does all this).
"""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import urllib.request
import uuid


class Dice:
    """Made-up numbers that come out the same on every run (a seeded hash, not a random generator)."""

    def __init__(self, seed: str) -> None:
        self.seed, self.n = seed, 0

    def random(self) -> float:
        self.n += 1
        digest = hashlib.sha256(f'{self.seed}/{self.n}'.encode()).digest()
        return int.from_bytes(digest[:7], 'big') / 2 ** 56

    def uniform(self, lo: float, hi: float) -> float:
        return lo + (hi - lo) * self.random()

    def randint(self, lo: int, hi: int) -> int:
        return lo + int(self.random() * (hi - lo + 1))

    def choice(self, seq):
        return seq[int(self.random() * len(seq))]

    def sample(self, seq, k: int) -> list:
        pool = list(seq)
        return [pool.pop(int(self.random() * len(pool))) for _ in range(k)]


DEFAULT_HUB = 'http://127.0.0.1:4829'  # where a real hub listens: --usage never writes there
HUB = os.environ.get('HUB', DEFAULT_HUB).rstrip('/')
TOKEN = os.environ.get('TASKS_TOKEN', '')
USAGE_TOKEN = os.environ.get('USAGE_TOKEN', '')
EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')


def call(path, body, token=None):
    # NOSONAR(S7044) on the next line: fixed /api routes plus ids the demo hub just returned
    req = urllib.request.Request(HUB + path, data=json.dumps(body).encode(), method='POST',  # NOSONAR
                                 headers={'Content-Type': 'application/json',
                                          'Authorization': 'Bearer ' + (token or TOKEN)})
    with urllib.request.urlopen(req, timeout=30) as r:  # a full CI box took over 10 s for one push (2027-01-01)
        return json.load(r)


def body(goal, done, steps):
    return (f'## Goal\n{goal}\n\n## Done-test\n' + '\n'.join(f'- {d}' for d in done)
            + '\n\n## Steps\n' + '\n'.join(f'{i}. {s}' for i, s in enumerate(steps, 1)))


TASKS = [
    ('100 players try the new level this week', 'snow-game', 'doing', 1,
     body('More players stay past the first level.', ['Roblox analytics shows 100 first-time players on level 2.'],
          ['🤖 Ship the level behind a flag.', '🤖 Post three short clips.', '👤 Alex: pick the clip that goes first.'])),
    ('First TestFlight build reaches 5 testers', 'habit-app', 'todo', 2,
     body('Real people use the app before the store launch.', ['5 testers installed the build.'],
          ['🤖 Build and upload.', '👤 Alex: send the invite to 5 friends.'])),
    ('The second couple\'s site is live', 'weddings', 'todo', 2,
     body('A second paying couple.', ['Their site opens on their own domain.'], ['🤖 Copy the template.', '🤖 Deploy.'])),
    ('The booking page takes a first lesson', 'coaching', 'todo', 3,
     body('The first paid lesson booked without a message.', ['One booking arrives through the page.'],
          ['🤖 Add the calendar.'])),
    ('The Machines page loads in under a second', 'beacon', 'done', 3,
     body('The hub stays fast.', ['The page paints in under 1 s on a phone.'], ['🤖 Cache the slow read.'])),
]

QUESTIONS = [
    ('Which clip goes out first?', ['The snowball fight', 'The speed run', 'The new map'], 'snow-game', 0),
    ('Price it at $2.99 a month or $19.99 a year?', ['$19.99 a year', '$2.99 a month'], 'habit-app', 1),
    ('Send the offer to the second couple today?', ['Yes, send it', 'Not yet'], 'weddings', 2),
]


# What real agents write at the edges: an unbroken word wider than a phone, a title that runs on, a path.
LONG = [  # (title, up to the hub's 70 characters; question, no limit)
    ('SubscriptionCheckoutConfirmationFlowControllerV2 ships to 5 users',
     'Rename the checkout flow to SubscriptionCheckoutConfirmationFlowControllerV2 everywhere'),
    ('Landing page for the second couple loads under one second on phones',
     'The landing page for the second couple loads in under a second on a slow phone, with the gallery, the '
     'map, the RSVP form and the countdown all visible above the fold and nothing jumping while fonts load'),
    ('NotificationPreferencesSettingsPanelComponent works in all 3 apps',
     'Fix /Users/someone/Projects/very-long-project-name/src/components/settings/NotificationPreferences.tsx'),
]
PROJECTS = ['snow-game', 'habit-app', 'weddings', 'coaching', 'beacon', 'a-very-long-project-name-here']


def extra(many, long):
    """More tasks and decisions for the review's 'many' and 'long text' states."""
    tasks, questions = [], []
    if long:
        for i, (title, text) in enumerate(LONG):
            tasks.append((title, PROJECTS[i], 'todo', 1, body(text, [text], [f'🤖 {text}'])))
            questions.append((text + '?', [title, 'No'], PROJECTS[i], 0))
    if many:
        for i in range(30):
            project = PROJECTS[i % len(PROJECTS)]
            tasks.append((f'Made-up task {i + 1} for {project}', project, ('todo', 'doing', 'done')[i % 3], 1 + i % 3,
                          body('Fill the page.', ['Shows.'], ['🤖 Nothing.'])))
            questions.append((f'Made-up decision {i + 1}: ship it?', ['Yes', 'No', 'Later'], project, 0))
    return tasks, questions


# ---------------------------------------------------------------- --usage: what the collectors send

QUIET_H = 5      # --stale: the collectors' last reports are this many hours old
DAYS = 14        # days of agent sessions: the usage page's two weeks
BEAT_SEC = 60    # --beat: a live report this often (the hub calls a box offline after 150 s without one)
VERSION = 6      # the collector version these reports are shaped like (collector/collect.py)
GIB = 1024 ** 3

# What people ask agents for, per project: (the session's name, its first prompt, what it says it is doing).
WORK = {
    'snow-game': [('Ice bridge level', 'Add a second level with an ice bridge that cracks under three players',
                   'Testing the ice bridge with four players'),
                  ('Snowball wall bug', 'Players say the snowball sometimes flies through walls: fix it',
                   'Checking the wall hit boxes'),
                  ('Clips for the new level', 'Cut three 15-second clips of the new level for short videos',
                   'Rendering the second clip')],
    'habit-app': [('Streak screen', 'Build the streak screen with a calendar of the last 30 days',
                   'Drawing the calendar'),
                  ('Price for the store', 'Pick a price for the store listing: monthly or yearly?',
                   '⚠️ Needs your pick: $2.99 a month or $19.99 a year')],
    'weddings': [('Second couple site', 'Copy the wedding site template for the second couple and fill in their day',
                  'Filling in the schedule'),
                 ('RSVP on phones', 'The RSVP form is cut off on small phones: fix it', 'Trying the form at 360 px')],
    'coaching': [('Booking calendar', 'Add a calendar to the booking page so a first lesson can be booked',
                  'Connecting the calendar')],
    'beacon': [('Faster Machines page', 'Make the Machines page load in under a second on a phone',
                'Timing the slow read'),
               ('Task filters', 'Add project and state filters to the task list', 'Adding the filter chips')],
    'a-very-long-project-name-here': [(title, text, 'Renaming it everywhere') for title, text in LONG],
}
FOLLOW_UPS = ['Looks good, also check it on a phone', 'Make it simpler, one screen only', 'Ship it when the tests pass']
STEPS = ['Read the files it touches', 'Ran the tests: 2 failed', 'Fixed the failing check', 'Ran the tests again: all pass']

# (job id, kind, what it says, every N seconds or None, model its script asks for, prompt start)
CLOUD_JOBS = [('systemd:backup-db', 'timer', 'Copy the database to the backup disk', 86400, None, None),
              ('systemd:hub', 'daemon', 'The hub web server', None, None, None),
              ('systemd:inbox-digest', 'timer', 'Sum up new notices in plain words', 3 * 3600, 'claude-haiku-4-5',
               'Sum up the new notices')]
DEV_JOBS = [('systemd:collector', 'timer', 'Send agent usage to the hub', 60, None, None),
            ('systemd:nightly-review', 'timer', "Review yesterday's changes for bugs", 86400, 'claude-sonnet-4-5',
             "Review yesterday's merged changes"),
            ('systemd:preview-server', 'daemon', 'Preview sites for phones', None, None, None),
            ('systemd:photo-sync', 'timer', 'Copy new photos to the archive', 6 * 3600, None, None)]
MAC_JOBS = [('launchd:com.example.collector', 'launchd', 'every 60 s', 60, None, None),
            ('launchd:com.example.build-watch', 'launchd', 'every 10 min', 600, None, None)]
WIN_JOBS = [('schtask:\\Collector', 'schtask', 'Send agent usage to the hub', 300, None, None),
            ('schtask:\\Nightly backup', 'schtask', 'Back up the game projects', 86400, None, None)]
FAILS = 'systemd:photo-sync'  # --stale: the job whose last run failed before its box went quiet

# One profile per box a collector runs on, in config.example.json's order (the hub, the home server, the laptop,
# the Windows PC): its OS, typed sessions a day (min, max), the projects and agent it works on, its jobs, and the
# sessions open on it now: (project, which piece of WORK, state).
PROFILES = [
    {'os': 'Ubuntu 24.04', 'per_day': (0, 1), 'projects': ['beacon'], 'agent': 'Claude Code', 'jobs': CLOUD_JOBS,
     'live': [], 'cpus': 4, 'mem': 8, 'disk': 160},
    {'os': 'Ubuntu 24.04', 'per_day': (2, 4), 'projects': ['snow-game', 'habit-app', 'beacon', 'snow-game'],
     'agent': 'Claude Code', 'jobs': DEV_JOBS, 'cpus': 16, 'mem': 64, 'disk': 1000,
     'live': [('snow-game', 0, 'working'), ('habit-app', 1, 'waiting'), ('beacon', 1, 'idle')]},
    {'os': 'macOS 26.1', 'per_day': (1, 2), 'projects': ['weddings', 'coaching', 'habit-app'], 'agent': 'Claude Code',
     'jobs': MAC_JOBS, 'live': [('weddings', 0, 'working')], 'cpus': 10, 'mem': 32, 'disk': 1000},
    {'os': 'Windows 11', 'per_day': (0, 1), 'projects': ['snow-game'], 'agent': 'Codex', 'jobs': WIN_JOBS,
     'live': [], 'cpus': 24, 'mem': 64, 'disk': 2000},
]
VERSIONS = {'python': '3.12.3', 'collector': '0000000 2026-11-30', 'claude': '2.1.0 (Claude Code)',
            'codex': 'codex-cli 0.60.0', 'tailscale': '1.90.0'}  # the same everywhere: no box lags behind


def boxes():
    """{box: profile} for config.example.json's boxes that run a collector: on always or a device of his (an icon),
    not read through node_exporter. Never the deployment's own machines."""
    with open(EXAMPLE, encoding='utf-8') as f:
        machines = json.load(f)['machines']
    names = [n for n, m in machines.items() if (m.get('always_on') or m.get('icon')) and not m.get('node_exporter')]
    return dict(zip(names, PROFILES, strict=False))  # a box past the profiles has no collector here


def sid(*parts):
    """A session id that is the same on every run, so a second seed updates instead of adding."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'beacon-demo/' + '/'.join(map(str, parts))))


def model_of(agent, rng):
    return 'gpt-5.1-codex' if agent == 'Codex' else rng.choice(['claude-opus-4-5'] * 3 + ['claude-sonnet-4-5'])


def run(base, start, end, prompts, rng, calls=(6, 30)):
    """One session's events: its prompts and `calls` (min, max) model calls between start and end.
    base: what every event carries (agent, session as '<agent>:<id>', project, model)."""
    key = base['session']
    out = [dict(base, id=f'{key}:p{i}', kind='prompt', ts=round(start + i * (end - start) / len(prompts), 3), text=p)
           for i, p in enumerate(prompts)]
    n = rng.randint(*calls)
    for i in range(n):
        out.append(dict(base, id=f'{key}:c{i}', kind='call', ts=round(start + 5 + i * (end - start - 5) / n, 3),
                        input=rng.randint(3, 40), output=rng.randint(150, 2500), cache_read=rng.randint(15000, 140000),
                        cache_write_5m=rng.choice([0, 0, rng.randint(500, 9000)]), tools=rng.randint(0, 3)))
    return out


def typed(box, profile, ref, many, long):
    """Two weeks of sessions someone typed into: (events, names)."""
    rng = Dice(box)
    events, names = [], []
    projects = profile['projects'] + (['a-very-long-project-name-here'] if long and profile['live'] else [])
    for day in range(DAYS):
        lo, hi = profile['per_day']
        for i in range(rng.randint(lo, hi) * (3 if many else 1)):
            project = rng.choice(projects)
            title, prompt, _ = rng.choice(WORK[project])
            start = ref - day * 86400 - rng.uniform(1.5, 11) * 3600
            end = start + rng.uniform(10, 70) * 60
            session = sid(box, day, i)
            agent = profile['agent'] if rng.random() < 0.9 else 'Codex'
            who = {'agent': agent, 'session': f'{agent}:{session}', 'project': project, 'model': model_of(agent, rng)}
            prompts = [prompt, *rng.sample(FOLLOW_UPS, rng.randint(0, 2))]
            events += run(who, start, min(end, ref - 600), prompts, rng)
            names.append({'session': who['session'], 'title': title, 'source': 'custom'})
    return events, names


LAST = {'working': 20, 'waiting': 25 * 60, 'idle': 50 * 60}  # seconds since a live session's last move, by state


def live(box, profile, ref, long):
    """The sessions open on the box now: (snapshot, their events, names)."""
    rng = Dice(box + '/live')
    sessions, events, names = [], [], []
    open_now = profile['live'] + ([('a-very-long-project-name-here', 1, 'working')] if long and profile['live'] else [])
    for k, (project, which, state) in enumerate(open_now):
        title, prompt, doing = WORK[project][which]
        session, model = sid(box, 'live', k), model_of(profile['agent'], rng)
        last = ref - LAST[state]
        who = {'agent': profile['agent'], 'session': f"{profile['agent']}:{session}", 'project': project, 'model': model}
        events += run(who, last - 40 * 60, last, [prompt], rng)
        names.append({'session': f"{profile['agent']}:{session}", 'title': title, 'source': 'custom'})
        steps = [{'text': t, 'at': round(last - (len(STEPS) - i) * 240)} for i, t in enumerate(STEPS)]
        sessions.append({'agent': profile['agent'], 'id': session, 'title': title, 'project': project, 'branch': 'main',
                         'model': model, 'state': state, 'last': round(last), 'doing': doing, 'prompt': prompt,
                         'helpers': 1 if state == 'working' else 0, 'steps': steps})
    return {'scanned_at': round(ref), 'sessions': sessions}, events, names


def jobs(box, profile, ref, stale):
    """The box's job scan, as collector/host.py lists it, and the runs of the ones that call a model:
    (jobs, their sessions' events, llm_runs)."""
    rng = Dice(box + '/jobs')
    out, events, runs = [], [], []
    for jid, kind, desc, every, model, prompt in profile['jobs']:
        failed = stale and jid == FAILS
        last = ref - (rng.uniform(0.1, 0.9) * every if every else rng.uniform(2, 9) * 86400)
        ai = {'tools': ['Claude Code'], 'providers': [], 'models': [model], 'efforts': [], 'prompts': [],
              'launches': []} if model else None
        out.append({'id': jid, 'name': jid.split(':', 1)[1].lstrip('\\'), 'kind': kind, 'desc': desc,
                    'state': 'failed' if failed else 'ok', 'last_run': round(last),
                    'next_run': round(last + every) if every else None, 'code': 1 if failed else 0, 'restarts': 0,
                    'alarm': True, 'alarm_failed': False, 'own': True, 'started': None, 'last_start': round(last),
                    'why': 'rsync: the archive disk refused the connection' if failed else None, 'ai': ai})
        if not model:
            continue
        t, n = last, 0
        while t > ref - 7 * 86400:  # the AI jobs page's week
            session = sid(box, jid, n)
            # now and then a fallback: the job's chips then say each model's share
            used = 'claude-haiku-4-5' if n % 6 == 5 else model
            who = {'agent': 'Claude Code', 'session': f'Claude Code:{session}', 'project': 'beacon', 'model': used}
            events += run(who, t, t + rng.uniform(1, 6) * 60,
                          [f'[scheduled] {prompt} for {time.strftime("%Y-%m-%d", time.localtime(t))}'], rng, (2, 8))
            runs.append({'job': jid, 'agent': 'Claude Code', 'session': f'Claude Code:{session}', 'pid': 4000 + n,
                         'started': round(t), 'model': used, 'effort': None})
            t, n = t - every, n + 1
    return out, events, runs


def host(box, profile, ref, stale):
    """What collector/host.py reports about the box: stats, versions, the job scan (and which job ran which session)."""
    rng = Dice(box + '/host')
    scan, events, runs = jobs(box, profile, ref, stale)
    size = profile['disk'] * 10 ** 9
    block = {'stats': {'cpus': profile['cpus'], 'mem_total': profile['mem'] * GIB,
                       'mem_avail': round(profile['mem'] * GIB * rng.uniform(0.3, 0.7)),
                       'load': [round(rng.uniform(0.2, 2.5), 2) for _ in range(3)], 'uptime_s': rng.randint(2, 40) * 86400,
                       'cpu_pct': rng.randint(3, 45), 'temp_c': rng.randint(38, 62),
                       'disks': [{'mount': 'C:\\' if 'Windows' in profile['os'] else '/', 'size': size,
                                  'free': round(size * rng.uniform(0.25, 0.6))}]},
             'versions': dict(VERSIONS, os=profile['os']), 'jobs': scan, 'jobs_at': round(ref)}
    if runs:
        block['llm_runs'] = runs
    return block, events


def outside(ref, stale):
    """AI Rank's outside numbers for 30 days (collector/rank.py's shape): reach, players, money, what went live."""
    rng = Dice('outside')
    days, releases = {}, []
    for d in range(30):
        day = time.strftime('%Y-%m-%d', time.localtime(ref - d * 86400))
        days[day] = {'roblox_new': rng.randint(4, 25), 'roblox_dau': rng.randint(20, 60),
                     'roblox_visits': rng.randint(40, 140), 'roblox_payers': rng.randint(0, 3), 'robux': rng.randint(0, 250),
                     'tiktok_views': rng.randint(150, 3500), 'appstore_seen': rng.randint(20, 90),
                     'appstore_new': rng.randint(0, 3), 'appstore_paid': rng.choice([0, 0, 0, 1]),
                     'appstore_kc': rng.choice([0, 0, 0, 59]), 'bank_in': rng.choice([0] * 9 + [4500]),
                     'emails_sent': rng.randint(1, 9), 'calls': rng.choice([0, 0, 1]), 'deploys': rng.choice([0, 0, 1]),
                     'prs': rng.randint(0, 3), 'ads_kc': 0}
        if d in (2, 9, 20):
            releases.append({'key': f'roblox:{day}', 'day': day, 'kind': 'roblox', 'what': 'Snow Game'})
        if d in (5, 16):
            releases.append({'key': f'vercel:weddings-site:{day}', 'day': day, 'kind': 'web', 'what': 'weddings-site'})
    through = time.strftime('%Y-%m-%d', time.localtime(ref - 86400))
    sources = {name: {'ok': True, 'through': through} for name in ('roblox', 'reach', 'vercel', 'bank', 'mail', 'calls')}
    sources['appstore'] = ({'ok': False, 'why': 'the App Store key was refused (401): sign in again'} if stale
                           else {'ok': True, 'through': through})
    return {'days': days, 'releases': releases, 'sources': sources}


def box_of(job):
    """The box whose profile runs this job id (a box name is config.example.json's, never written here)."""
    return next(box for box, profile in boxes().items() if any(j[0] == job for j in profile['jobs']))


def notices(stale):
    """A few notices, as agents and boxes post them; the failing job's alarm only when it failed (--stale)."""
    with open(EXAMPLE, encoding='utf-8') as f:
        icons = {name: m.get('icon') or '🖥️' for name, m in json.load(f)['machines'].items()}
    failing, backup = box_of(FAILS), box_of('systemd:backup-db')
    job = FAILS.split(':', 1)[1]
    out = [{'level': 'urgent', 'title': f'🔴 {failing}: {job} keeps failing', 'body': 'rsync: the archive disk refused '
            f'the connection\n👉 reply here: fix {job} on {failing}', 'link': '/machines',
            'source': f'{icons[failing]} {failing}', 'key': f'job:{failing}:{FAILS}'}] if stale else []
    return [*out,
            {'level': 'normal', 'title': '✅ The ice bridge level is live', 'body': '100 players can try it this week.',
             'link': '/tasks', 'source': 'Snow Game'},
            {'level': 'normal', 'title': '📦 TestFlight build 12 is ready', 'body': 'Five testers can install it now.',
             'source': 'Habit app'},
            {'level': 'normal', 'title': '📈 Weekly numbers are in', 'body': '214 new players, 9,800 views.',
             'link': '/team', 'source': 'AI Rank'},
            {'level': 'inbox', 'title': f'🟢 {backup}: backup-db ran fine again', 'source': f'{icons[backup]} {backup}',
             'key': f'job:{backup}:systemd:backup-db:ok'}]


def report(box, profile, ref, opts, events=True):
    """One collector push: its events (unless only the live part), the live snapshot, the host block, session names.
    opts: the command line's flags ({'many', 'long', 'stale'})."""
    snap, live_events, names = live(box, profile, ref, opts['long'])
    block, job_events = host(box, profile, ref, opts['stale'])
    body = {'machine': box, 'version': VERSION, 'live': snap, 'host': block, 'events': []}
    if events:
        typed_events, typed_names = typed(box, profile, ref, opts['many'], opts['long'])
        body.update(events=typed_events + live_events + job_events, names=typed_names + names,
                    counts={'claude': len(typed_events) + len(live_events) + len(job_events)})
    return body


def seed_usage(ref, opts, tasks):
    """Every box's push, the outside numbers and a few notices; each live session works on its project's task
    (tasks: {project: task id})."""
    n = 0
    for box, profile in boxes().items():
        body = report(box, profile, ref, opts)
        n += call('/api/ingest', body, USAGE_TOKEN)['stored']
        for s in body['live']['sessions']:
            if s['project'] in tasks:
                call(f"/api/tasks/{tasks[s['project']]}/sessions", {'session_id': f"{s['agent']}:{s['id']}"})
    call('/api/rank/ingest', outside(ref, opts['stale']), USAGE_TOKEN)
    for notice in notices(opts['stale']):
        call('/api/notify', notice)
    return n


# The times the hub stamps itself when a report arrives; age() moves them all back together, so no job reads as gone
# and no box as newer than its last report.
STAMPED = ['UPDATE machines SET last_seen = last_seen - :s', 'UPDATE live SET seen_at = seen_at - :s',
           'UPDATE hosts SET seen_at = seen_at - :s',
           'UPDATE jobs_seen SET first_seen = first_seen - :s, last_seen = last_seen - :s, bad_since = bad_since - :s',
           'UPDATE job_runs SET first_seen = first_seen - :s, last_seen = last_seen - :s',
           'UPDATE notices SET created_at = created_at - :s',
           "UPDATE rank_meta SET v = CAST(v AS REAL) - :s WHERE k = 'at'"]


def age(db, seconds):
    """--stale: the collectors' reports (and the notices) arrived `seconds` earlier than they did. Only a throwaway
    hub's database in the temp folder; the hub must restart after it (its caches and AI Rank's state are in memory)."""
    tmp = os.path.realpath(tempfile.gettempdir()) + os.sep
    if not db or not os.path.realpath(db).startswith(tmp):
        sys.exit(f'--stale rewrites the hub database: USAGE_DB must be a throwaway one under {tmp}')
    with sqlite3.connect(db) as con:
        for sql in STAMPED:
            con.execute(sql, {'s': seconds})
        row = con.execute("SELECT v FROM rank_meta WHERE k = 'sources'").fetchone()
        sources = json.loads(row[0]) if row else {}
        for s in sources.values():
            for k in ('checked', 'good_at'):
                if isinstance(s.get(k), (int, float)):
                    s[k] -= seconds
        con.execute("UPDATE rank_meta SET v = ? WHERE k = 'sources'", (json.dumps(sources),))
    con.close()


BEAT_MISSES = 3  # --beat: beats in a row the hub did not take before the beat gives up (the hub is gone)


def utc(t: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))


def scout_run():
    """One made-up run of the networking scout (/events), finished yesterday."""
    dice, end = Dice('scout'), time.time() - 86400
    events = [{'title': f'{what} {i + 1}', 'url': f'https://example.com/event/{i + 1}',
               'city': ('Praha', 'Brno', 'Olomouc')[i % 3],
               'start': time.strftime('%Y-%m-%dT18:00:00', time.localtime(end + (i + 3) * 86400)),
               'price': ('free', '300 CZK')[i % 2],
               'why': 'Owners of small companies, with time to talk after the program', 'clients': dice.randint(3, 9),
               'job': dice.randint(2, 8), 'access': ('open', 'open', 'closed', 'waitlist')[i % 4],
               'access_note': 'Members only' if i % 4 == 2 else '', 'link': 'ok', 'found_by': (['a'], ['b'], ['a', 'b'])[i % 3],
               'remembered': i > 8, 'series': None}
              for i, what in enumerate(['Business breakfast', 'AI meetup', 'Founders evening', 'Product meetup'] * 3)]
    agents = [{'name': name, 'model': 'claude-sonnet-5', 'start': utc(end - start), 'end': utc(end - stop), 'tokens_out': 21000,
               'sites': ['example.com', 'example.org'],
               'steps': [{'t': utc(end - start + (start - stop) * n / 20), 'kind': dice.choice(('search', 'open', 'read')),
                          'what': 'example.com'} for n in range(20)]}
              for name, start, stop in (('a', 600, 260), ('b', 600, 220), ('lead', 220, 40))]
    return {'at': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(end)), 'events': events, 'found': {'a': 7, 'b': 8},
            'pinged': True, 'picks': [], 'sent': [f"{e['url']}|{e['start']}" for e in events[:3]], 'trace': {'agents': agents},
            'tries': [{'name': a['name'], 'try': 1, 'seconds': 300, 'cost': 1.2, 'result': 'ok'} for a in agents]}


def beat(opts):
    """--beat: every box's live snapshot and host block again every BEAT_SEC, as running collectors do, so a long
    screenshot run never sees them go offline halfway. Ends when its parent (the throwaway hub's owner) does, or
    after BEAT_MISSES beats the hub did not take."""
    parent, misses = os.getppid(), 0
    while os.getppid() == parent and misses < BEAT_MISSES:
        try:
            for box, profile in boxes().items():
                call('/api/ingest', report(box, profile, time.time(), dict(opts, stale=False), events=False),
                     USAGE_TOKEN)
            misses = 0
        except OSError:  # the hub restarting or gone
            misses += 1
        for _ in range(BEAT_SEC):
            if os.getppid() != parent:
                break
            time.sleep(1)


def main():
    opts = {flag: f'--{flag}' in sys.argv for flag in ('many', 'long', 'usage', 'stale')}
    opts['usage'] = opts['usage'] or '--beat' in sys.argv
    many, long = opts['many'], opts['long']
    if not TOKEN:
        sys.exit('Set TASKS_TOKEN to the token the hub was started with.')
    if opts['usage'] and not USAGE_TOKEN:
        sys.exit('Set USAGE_TOKEN to the collector token the hub was started with.')
    if opts['usage'] and (not os.environ.get('HUB') or HUB == DEFAULT_HUB):
        sys.exit(f'--usage writes made-up machines, jobs and usage: set HUB to a throwaway hub, not {DEFAULT_HUB}.')
    if '--beat' in sys.argv:
        return beat(opts)
    more_tasks, more_questions = extra(many, long)
    ids = []
    for title, project, status, priority, text in TASKS + more_tasks:
        t = call('/api/tasks', {'title': title, 'project': project, 'priority': priority, 'body': text})
        if status != 'todo':
            call(f"/api/tasks/{t['id']}", {'status': status})
        ids.append(t['id'])
    call(f'/api/tasks/{ids[0]}/comments', {'text': '👉 Level 2 is behind the flag; clips are drafted.', 'author': 'agent'})
    for question, options, project, task in QUESTIONS + more_questions:
        call('/api/questions', {'question': question, 'options': options, 'project': project, 'task_id': ids[task],
                                'blocking': task == 2, 'kind': 'decision'})
    print(f'{len(TASKS + more_tasks)} tasks and {len(QUESTIONS + more_questions)} decisions on {HUB}')
    if opts['usage']:
        quiet = QUIET_H * 3600 if opts['stale'] else 0
        first = {}
        for (_, project, *_), tid in zip(TASKS + more_tasks, ids, strict=True):
            first.setdefault(project, tid)
        n = seed_usage(time.time() - quiet, opts, first)
        call('/api/eventscout', scout_run())
        if opts['stale']:
            age(os.environ.get('USAGE_DB', ''), quiet)
        print(f'{n} usage events from {len(boxes())} boxes' + (f', last heard {QUIET_H} h ago' if quiet else ''))
    return None


if __name__ == '__main__':
    main()

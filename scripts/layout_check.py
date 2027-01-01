#!/usr/bin/env python3
# pyright: strict
"""Start a throwaway hub, full of made-up data and then empty, and draw and measure every page each time
(scripts/layout_check.mjs), and watch it load (scripts/loading_check.mjs); then an answer that
does not reach the hub (scripts/answer_check.mjs). Beside it, on a hub that knows him, what he does start to finish
(scripts/paths_check.mjs).

  python3 scripts/layout_check.py                  # what scripts/check runs
  python3 scripts/layout_check.py --shots DIR      # also keep a picture of every page

Runs on config.example.json and a temporary database, on a free port; nothing real is read or written: no model
calls, no real tailnet devices (a made-up tailnet with data), ssh or GitHub, no notes, lists or call archive of the box it runs on (offline()).
The browser is Google Chrome when the box has it ($CHROME overrides), else Playwright's own Chromium.
"""
import argparse
import concurrent.futures
import contextlib
import http.client
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


# Made-up leads for Outreach, written where its brain checkout would be (hub/outreach.py OUTREACH_BRAIN), so the page
# never draws the box's real lists. One sits in a state outside the page's known list: its chip must still be counted.
LEADS = [
    {'name': 'Bakery Example', 'project': 'business', 'town': 'Brno', 'status': 'sent', 'touched': '2026-11-19'},
    {'name': 'Gym Example', 'project': 'business', 'town': 'Praha', 'status': 'not contacted'},
    {'name': 'Cafe Example', 'project': 'business', 'town': 'Ostrava', 'status': 'replied'},
    {'name': 'Garage Example', 'project': 'business', 'town': 'Plzeň', 'status': 'waiting'},
    # a second list, so the page draws its list picker (its "All" was too faint to read and only live data showed it)
    {'name': 'Couple Example', 'project': 'weddings', 'town': 'Olomouc', 'status': 'not contacted'},
]


def seed_brain(brain: str, leads: bool) -> None:
    out = os.path.join(brain, 'knowledge', 'reference', 'outreach')
    os.makedirs(out)
    if leads:
        with open(os.path.join(out, 'leads.json'), 'w', encoding='utf-8') as f:
            json.dump({'leads': LEADS}, f)


# How the made-up week's sessions ended, by their last reply's first line (hub/week.py MARKS): most one way and one of a
# kind, as his weeks are, so the page draws the narrow ends of its bar too ("❓ 2" was cut there on a phone).
ENDS = [*['✅ The level is live'] * 14, *['⚠️ Not yet: the build still fails'] * 3, '❓ Needs you: pick a price',
        *['Read the files'] * 2]


def seed_week(db: str) -> None:
    """Writes a transcript archive (ai-corpus) of sessions he drove this week, each two typed messages and a reply."""
    now = time.time()
    rows: list[tuple[str, str, str, str]] = []
    for i, end in enumerate(ENDS):
        said = (('user', 'Build the ice bridge level'), ('user', 'Also check it on a phone'), ('assistant', end))
        for k, (who, text) in enumerate(said):
            at = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(now - (i + 1) * 300 + k * 60))
            rows.append((f'made-up-{i}', who, at, text))
    with contextlib.closing(sqlite3.connect(db)) as con, con:
        con.execute('CREATE TABLE items (id TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, thread_id TEXT, '
                    'sender TEXT, recipients TEXT, ts TEXT NOT NULL, text TEXT NOT NULL, meta_json TEXT, original_path TEXT)')
        meta = json.dumps({'host': 'laptop', 'cwd': '/home/x/projects/snow-game'})
        con.executemany("INSERT INTO items VALUES (?, 'claude-sessions', 'session', ?, ?, NULL, ?, ?, ?, NULL)",
                        [(f'{thread}-{n}', thread, who, at, text, meta)
                         for n, (thread, who, at, text) in enumerate(rows)])


def wait_up(port: int, proc: subprocess.Popen[bytes], seconds: float = 20) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            sys.exit('layout check: the hub did not start')
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
        try:
            conn.request('GET', '/tasks')
            conn.getresponse().read()
            return
        except OSError:
            time.sleep(0.2)
        finally:
            conn.close()
    sys.exit('layout check: the hub did not answer in time')


# Programs the hub runs that reach outside this box (a box over ssh, the tailnet, GitHub, the phone, the key store,
# the model): a throwaway hub finds stubs first on its PATH. Each logs its call to STUB_LOG and answers like a box
# that is away; tailscale answers with the made-up tailnet in TAILNET (seed_tailnet), else "no devices".
STUBS = ('ssh', 'tailscale', 'gh', 'notify', 'telegram-alarm', 'secrets', 'claude')
STUB_LOG = 'stub-calls.log'
TAILNET = 'tailnet.json'


def stubs(tmp: str) -> str:
    """Writes the stubs into tmp/bin; returns that folder."""
    folder = os.path.join(tmp, 'bin')
    os.makedirs(folder)
    log = os.path.join(tmp, STUB_LOG)
    for name in STUBS:
        tailnet = f'[ "$1" = status ] && cat "{os.path.join(tmp, TAILNET)}" 2>/dev/null || echo "{{}}"; exit 0'
        answer = tailnet if name == 'tailscale' else 'exit 255' if name == 'ssh' else 'exit 1'
        path = os.path.join(folder, name)
        with open(path, 'w') as f:
            f.write(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n{answer}\n')
        os.chmod(path, 0o700)
    return folder


# The made-up tailnet of a hub with data, so /machines draws its ring from this list and never from the tailnet of
# the box the check runs on (a box with no tailnet drew another map than one with fourteen boxes): the example
# settings' always-on machines and more, a long name, asleep, offline, relayed and expiring ones. An empty hub sees
# no tailnet: its map is the hub and its two always-on boxes on one line.
TAILNET_EXTRA = ['gamer', 'nas', 'tv', 'tablet', 'printer', 'build-runner-01', 'living-room-media-server']


def seed_tailnet(tmp: str) -> None:
    """Writes what the tailscale stub answers to `tailscale status --json` (stubs())."""
    with open(os.path.join(ROOT, 'config.example.json'), encoding='utf-8') as f:
        conf = json.load(f)
    hub = conf['hub']['machine']
    now = time.time()

    def iso(t: float) -> str:
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))

    def node(i: int, name: str) -> dict[str, object]:
        online = i % 4 != 3
        return {'DNSName': f'{name}.tail0000.ts.net.', 'Online': online, 'OS': ['linux', 'windows', 'macOS', 'iOS'][i % 4],
                'LastSeen': '0001-01-01T00:00:00Z' if online else iso(now - (i + 1) * 3 * 3600),
                'TailscaleIPs': [f'100.64.0.{i + 1}'], 'Relay': ['fra', 'hel', 'xyz'][i % 3],
                'CurAddr': f'192.0.2.{i + 1}:41641' if i % 2 else '', 'KeyExpiry': iso(now + (5 if i == 2 else 120) * 86400)}

    names = [n for n, m in conf['machines'].items() if n != hub and m.get('always_on')] + TAILNET_EXTRA
    with open(os.path.join(tmp, TAILNET), 'w', encoding='utf-8') as f:
        json.dump({'Self': node(0, hub), 'Peer': {f'peer{i}': node(i, n) for i, n in enumerate(names, 1)}}, f)


# A made-up client app for the full pass (/clients): its diagram, its watch and its run log, with a long file name, a
# failed run, a certificate about to end and a closed outage. An empty hub has no client app: the page says so.
CLIENT_FLOW = """
[[pipeline]]
name = "client-shop"
title = "Client shop"
why = "A made-up client app."
[[pipeline.step]]
id = "upload"
title = "Client sends a file"
label = "The client opens the site and picks a workbook"
kind = "client"
next = ["app"]
[[pipeline.step]]
id = "app"
title = "The app"
label = "The web app takes the file and hands it to the checks"
kind = "service"
part = "app"
breaks = "Nobody can send anything until it is back."
next = ["checks"]
[[pipeline.step]]
id = "checks"
title = "Every check that runs over the whole workbook"
label = "The checks go through every line"
kind = "job"
part = "runs"
next = ["report"]
[[pipeline.step]]
id = "rules"
title = "Their rules"
label = "The rules the client keeps in the app"
kind = "store"
part = "data"
next = ["checks", "backup"]
[[pipeline.step]]
id = "backup"
title = "Backup"
label = "A nightly copy of the rules"
kind = "job"
part = "backup"
next = []
[[pipeline.step]]
id = "report"
title = "Client gets a report"
label = "A page and a workbook with every mistake"
kind = "client"
next = []
"""


def seed_client(tmp: str) -> dict[str, object]:
    """Writes the client app's files into tmp; returns the settings that point the hub at them."""
    now = time.time()
    states = ['ok', 'ok', 'failed', 'ok', 'empty', 'ok', 'cut', 'ok', 'ok', 'ok', 'ok', 'ok']
    runs = [{'id': i, 'at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(now - (i * 9 + 1) * 86400)),
             'file': f'budget-{i}.xlsx' if i % 3 else 'A very long workbook name nobody shortened, version 12 final (2).xlsx',
             'items': 1200 + i, 'findings': i * 7 % 23, 'suspected': i, 'unverifiable': 1, 'ms': 900 + i * 400, 'state': state,
             'error': 'The workbook has no sheet with a budget' if state == 'failed' else None} for i, state in enumerate(states)]
    good = {'ok': True, 'confirmed': False, 'note': ''}
    status = {'at': now, 'since': now - 20 * 86400,
              'checks': {'app': {**good, 'value': ''}, 'disk': {**good, 'value': '62 %'}, 'backup': {**good, 'value': '9 h'},
                         'cert': {'ok': False, 'confirmed': True, 'value': '6 days',
                                  'note': 'certificate ends in 6 days and did not renew'}},
              'outages': [{'start': now - 5 * 86400, 'end': now - 5 * 86400 + 2400, 'part': 'app', 'note': 'no answer'}]}
    files = {'client-status.json': json.dumps(status), 'client-flow.toml': CLIENT_FLOW,
             'client-runs.json': json.dumps({'total': len(runs), 'rules': {'active': 9, 'total': 11}, 'runs': runs})}
    at = {name: os.path.join(tmp, name) for name in files}
    for name, text in files.items():
        with open(at[name], 'w', encoding='utf-8') as f:
            f.write(text)
    return {'workflows': {'registry': at['client-flow.toml']},
            'clients': {'shop': {'name': 'Example shop', 'what': 'Finds mistakes in workbooks', 'url': 'https://shop.example.com',
                                 'machine': 'server', 'pipeline': 'client-shop',
                                 'status': ['cat', at['client-status.json']],
                                 'runs': ['cat', at['client-runs.json']]}}}


def unprobed(part: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in part.items() if k != 'node_exporter'}


def settings(root: str, tmp: str) -> str:
    """A copy of `root`'s config.example.json with every `paths` entry (the brain, the corpus, the card rules ...)
    pointed at a missing file in tmp, so no example path that exists on this box is read, and without the machines'
    node_exporter addresses (a box on this network may answer to an example name); returns its path."""
    with open(os.path.join(root, 'config.example.json'), encoding='utf-8') as f:
        config = json.load(f, object_hook=unprobed)
    config['paths'] = {k: os.path.join(tmp, 'no-' + k.replace('_', '-')) for k in config.get('paths', {})
                       if not k.startswith('_')}
    path = os.path.join(tmp, 'config.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(config, f)
    return path


def offline(root: str, tmp: str) -> dict[str, str]:
    """The env that keeps a throwaway hub off what is real on this box: the settings' paths (the notes, the call
    archive, the card rules), Outreach's lists and its logo cache (else data/logos in the checkout), the sign-in state,
    every passed-through app, and every program that leaves the box (STUBS: the hub's Haiku loops would call the model
    on made-up sessions, `tailscale status` would list the tailnet's devices, the sign-in watch would ssh to a box)."""
    folder = stubs(tmp)
    claude = os.path.join(folder, 'claude')
    nowhere = f'http://127.0.0.1:{free_port()}'  # an app nobody runs: its page draws its silent state
    for d in ('brain', 'projects', 'logos', 'logins'):
        os.makedirs(os.path.join(tmp, d))
    return {'BEACON_CONFIG': settings(root, tmp), 'PATH': folder + os.pathsep + os.environ.get('PATH', ''),
            'TITLES_CLAUDE': claude, 'LABS_CLAUDE': claude, 'RULES_CLAUDE': claude,
            'BRAIN_DIR': os.path.join(tmp, 'no-brain'), 'CORPUS_DIR': os.path.join(tmp, 'no-corpus'),
            'GBRAIN_BIN': os.path.join(tmp, 'no-gbrain'), 'CORPUS_DB': os.path.join(tmp, 'no-corpus.db'),
            'OUTREACH_BRAIN': os.path.join(tmp, 'brain'), 'OUTREACH_PROJECTS': os.path.join(tmp, 'projects'),
            'OUTREACH_LOGOS': os.path.join(tmp, 'logos'), 'LOGINS_DIR': os.path.join(tmp, 'logins'),
            **{k: nowhere for k in ('POWER_URL', 'BUDGET_URL', 'LIGHTHOUSE_URL', 'BUILDLOG_URL')}}


def stop(proc: subprocess.Popen[bytes] | None) -> None:
    """Ends a process we started; one that ignores the polite signal for 10 s is killed."""
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


@contextlib.contextmanager
def throwaway_hub(root: str = ROOT, seed: list[str] | None = None, him: bool = False) -> Generator[tuple[str, dict[str, str]]]:
    """A hub serving `root`'s web/ on a free port with a temporary database; yields (url, env).

    seed: arguments for scripts/demo.py (made-up tasks and decisions; --usage adds what collectors send); None starts
    it empty. With --usage the hub restarts after the seed, so its caches and background views (AI jobs, Team, usage
    days) start from the data, and, unless --stale, demo.py --beat keeps the boxes' live reports coming meanwhile.
    root: another checkout (a planted bug's worktree) serves its own pages; the demo data always comes from here.
    him: the hub knows one device as his (scripts/hub_as_him.py), for a check that does what only he may.
    The env carries offline(): nothing real on this box is read, written or called.
    """
    port = free_port()
    hub = f'http://127.0.0.1:{port}'
    tmp = tempfile.mkdtemp(prefix='beacon-layout-')
    running: dict[str, subprocess.Popen[bytes] | None] = {'hub': None, 'beat': None}
    try:
        env = {**os.environ, 'USAGE_PORT': str(port), 'USAGE_DB': os.path.join(tmp, 'usage.db'),
               'TASKS_TOKEN': 'layout-check', 'USAGE_TOKEN': 'layout-check', 'HUB': hub, **offline(root, tmp)}
        for k in ('TASKS_OWNER', 'HUB_ALARMS', 'VAPID_PRIVATE_KEY'):
            env.pop(k, None)
        if him:
            env.update(TASKS_OWNER='him@example.com', LAYOUT_TMP=tmp)
        seed_brain(env['OUTREACH_BRAIN'], leads=seed is not None)  # made-up leads, never the box's own
        if seed is not None:
            seed_tailnet(tmp)  # a made-up tailnet, never the box's own
            seed_week(env['CORPUS_DB'])
            with open(env['BEACON_CONFIG'], encoding='utf-8') as f:
                config = json.load(f)
            with open(env['BEACON_CONFIG'], 'w', encoding='utf-8') as f:
                json.dump({**config, **seed_client(tmp)}, f)
        chrome = shutil.which('google-chrome')
        if 'CHROME' not in env and chrome:
            env['CHROME'] = chrome
        demo = [sys.executable, os.path.join(ROOT, 'scripts', 'demo.py')]

        def start() -> None:
            server = ('scripts', 'hub_as_him.py') if him else ('hub', 'server.py')
            running['hub'] = subprocess.Popen([sys.executable, os.path.join(root, *server)], env=env,
                                              cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wait_up(port, running['hub'])

        start()
        if seed is not None:
            subprocess.run([*demo, *seed], env=env, check=True, stdout=subprocess.DEVNULL)
        if seed and '--usage' in seed:
            stop(running['hub'])
            start()
            if '--stale' not in seed:
                running['beat'] = subprocess.Popen([*demo, *seed, '--beat'], env=env, stdout=subprocess.DEVNULL)
        yield hub, env
    finally:
        try:
            stop(running['beat'])
            stop(running['hub'])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# The data each pass draws the pages with: the longest text agents write and many items, then a hub nobody has used
# yet (empty states are where a page shows a bare header, "never ago" or a sentence with its number missing).
STATES: list[tuple[str, list[str] | None]] = [('full', ['--many', '--long', '--usage']), ('empty', None), ('his', [])]
# Team draws its cards only from what the collectors send, so it alone is drawn once more on a hub that has that.
TEAM: tuple[str, list[str] | None] = ('cards', ['--usage'])


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    parser.add_argument('--shots', help='also keep a picture of every page in this folder')
    parser.add_argument('--pages', help='only these pages, e.g. /team,/power')
    args = parser.parse_args()
    # handed over in the environment, so the browser's command line holds only fixed words
    pages = [p.strip() for p in (args.pages or '').split(',') if p.strip()]
    for p in pages:
        if not re.fullmatch(r'/[a-z-]+', p):
            parser.error(f'not a page: {p!r} (write /team,/power)')
    chosen = {'LAYOUT_SHOTS': os.path.abspath(args.shots) if args.shots else '', 'LAYOUT_PAGES': ','.join(pages)}

    def look(state: tuple[str, list[str] | None]) -> int:
        """Every check on one hub, one after another: they share its data, and the last one changes it."""
        name, seed = state
        checks, team = [['layout_check.mjs', '--state', name]], name == TEAM[0]
        if name == 'his':  # what he does, start to finish, on a hub that knows him; every page's look is checked beside it
            checks = [] if pages else [['paths_check.mjs']]
        elif seed is not None and not team:  # how the pages load, on the hub that has something to show
            checks.append(['loading_check.mjs'])
            if not pages or '/decisions' in pages:  # last: it answers a card of the made-up data
                checks.append(['answer_check.mjs'])
        if not checks:
            return 0
        bad = 0
        with throwaway_hub(seed=seed, him=name == 'his') as (hub, env):
            run_env = {**{k: v for k, v in env.items() if k not in chosen}, **{k: v for k, v in chosen.items() if v},
                       **({'LAYOUT_PAGES': '/team'} if team else {})}
            for script, *flags in checks:
                start = time.monotonic()
                r = subprocess.run(['node', os.path.join(ROOT, 'scripts', script), hub, *flags], env=run_env, cwd=ROOT,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
                print(f'{r.stdout}({script}, {name} data: {time.monotonic() - start:.0f} s)', flush=True)
                bad = bad or (1 if r.returncode else 0)  # a run killed by a signal has a negative code: red too
        return bad

    with concurrent.futures.ThreadPoolExecutor() as pool:  # side by side: each has a hub and a browser of its own
        return max(pool.map(look, [*STATES, *([TEAM] if not pages or '/team' in pages else [])]))


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
# pyright: strict
"""Start a throwaway hub, full of made-up data and then empty, and draw and measure every page each time
(scripts/layout_check.mjs).

  python3 scripts/layout_check.py                  # what scripts/check runs
  python3 scripts/layout_check.py --shots DIR      # also keep a picture of every page

Runs on config.example.json and a temporary database, on a free port; nothing real is read or written.
The browser is Google Chrome when the box has it ($CHROME overrides), else Playwright's own Chromium.
"""
import argparse
import contextlib
import http.client
import json
import os
import re
import shutil
import socket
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
]


def seed_brain(brain: str, leads: bool) -> None:
    out = os.path.join(brain, 'knowledge', 'reference', 'outreach')
    os.makedirs(out)
    if leads:
        with open(os.path.join(out, 'leads.json'), 'w', encoding='utf-8') as f:
            json.dump({'leads': LEADS}, f)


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


@contextlib.contextmanager
def throwaway_hub(root: str = ROOT, seed: list[str] | None = None) -> Generator[tuple[str, dict[str, str]]]:
    """A hub serving `root`'s web/ on a free port with a temporary database; yields (url, env).

    seed: arguments for scripts/demo.py (made-up tasks and decisions); None starts it empty.
    root: another checkout (a planted bug's worktree) serves its own pages; the demo data always comes from here.
    """
    port = free_port()
    hub = f'http://127.0.0.1:{port}'
    tmp = tempfile.mkdtemp(prefix='beacon-layout-')
    env = {**os.environ, 'BEACON_CONFIG': os.path.join(root, 'config.example.json'), 'USAGE_PORT': str(port),
           'USAGE_DB': os.path.join(tmp, 'usage.db'), 'TASKS_TOKEN': 'layout-check', 'HUB': hub,
           'OUTREACH_BRAIN': os.path.join(tmp, 'brain'), 'OUTREACH_PROJECTS': os.path.join(tmp, 'projects'),
           'POWER_URL': f'http://127.0.0.1:{free_port()}'}  # a meter nobody runs: Power draws its silent state
    # Knowledge's sources stay out of reach as on CI: the box's own notes and mail never reach a picture
    env.update(BRAIN_DIR=os.path.join(tmp, 'no-brain'), CORPUS_DIR=os.path.join(tmp, 'no-corpus'),
               GBRAIN_BIN=os.path.join(tmp, 'no-gbrain'))
    seed_brain(env['OUTREACH_BRAIN'], leads=seed is not None)
    for k in ('TASKS_OWNER', 'USAGE_TOKEN', 'HUB_ALARMS', 'VAPID_PRIVATE_KEY'):
        env.pop(k, None)
    chrome = shutil.which('google-chrome')
    if 'CHROME' not in env and chrome:
        env['CHROME'] = chrome
    proc = subprocess.Popen([sys.executable, os.path.join(root, 'hub', 'server.py')], env=env, cwd=tmp,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_up(port, proc)
        if seed is not None:
            subprocess.run([sys.executable, os.path.join(ROOT, 'scripts', 'demo.py'), *seed], env=env, check=True,
                           stdout=subprocess.DEVNULL)
        yield hub, env
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)


# The data each pass draws the pages with: the longest text agents write and many items, then a hub nobody has used
# yet (empty states are where a page shows a bare header, "never ago" or a sentence with its number missing).
STATES: list[tuple[str, list[str] | None]] = [('full', ['--many', '--long']), ('empty', None)]


def main() -> int:
    worst = 0
    parser = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    parser.add_argument('--shots', help='also keep a picture of every page in this folder')
    parser.add_argument('--pages', help='only these pages, e.g. /team,/power')
    args = parser.parse_args()
    # handed over in the environment, so the browser's command line holds only fixed words
    pages = [p.strip() for p in (args.pages or '').split(',') if p.strip()]
    for p in pages:
        if not re.fullmatch(r'/[a-z]+', p):
            parser.error(f'not a page: {p!r} (write /team,/power)')
    chosen = {'LAYOUT_SHOTS': os.path.abspath(args.shots) if args.shots else '', 'LAYOUT_PAGES': ','.join(pages)}
    for name, seed in STATES:
        with throwaway_hub(seed=seed) as (hub, env):
            run_env = {**{k: v for k, v in env.items() if k not in chosen}, **{k: v for k, v in chosen.items() if v}}
            code = subprocess.run(['node', os.path.join(ROOT, 'scripts', 'layout_check.mjs'), hub, '--state', name],
                                  env=run_env, cwd=ROOT, check=False).returncode
        worst = worst or (1 if code else 0)  # a run killed by a signal has a negative code: red too
    return worst


if __name__ == '__main__':
    sys.exit(main())

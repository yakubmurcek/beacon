"""Where one person's job search keeps its data, and the profile that says who they are and what they look for.

The code in this folder is generic; everything about the person lives in a data folder outside this repo:
  JOB_SEARCH_DATA            the folder (an explicit path wins; the systemd units set it)
  settings `job_search.data` else; empty means no job search (examples/job-search is a worked example to copy)
Inside it, `profile.toml` (who they are, the search words, the rating rules, the drafting rules; see
examples/job-search/profile.toml) and the files the jobs and the page share (see jobsearch/README.md).
"""

import gzip
import json
import os
import shutil
import subprocess
import sys
import tomllib
from datetime import UTC, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
import settings  # noqa: E402  (the hub's settings, read the same way the hub reads them)

STARTED = datetime.now(UTC)  # names this run's raw file: two jobs at once, or a killed one, never spoil another's
MIN_FREE = 15 * 1024**3  # bytes left on the disk: below this the raw archive stops rather than fill it


def folder():
    """The data folder, absolute; a relative settings path is read from the repo root."""
    explicit = os.environ.get('JOB_SEARCH_DATA') or (settings.CONFIG.get('job_search') or {}).get('data') or ''
    return os.path.join(ROOT, os.path.expanduser(explicit)) if explicit else ''


def path(*parts):
    return os.path.join(folder(), *parts)


def profile(base=None):
    """profile.toml as a dict ({} when the folder has none)."""
    try:
        with open(os.path.join(base or folder(), 'profile.toml'), 'rb') as f:
            return tomllib.load(f)
    except OSError:
        return {}
    except tomllib.TOMLDecodeError as e:  # a typo must not take the Outreach page down: no profile until fixed
        print(f'job search: profile.toml does not parse: {e}', file=sys.stderr)
        return {}


def inside_repo(p):
    """True when a path is inside this code repo, the example included: the jobs never write or commit there."""
    return os.path.realpath(p).startswith(ROOT + os.sep)


def market_folder():
    """Where raw job-market inputs are kept (JOB_MARKET_DATA, outside any git repo); '' = keep none."""
    return os.path.expanduser(os.environ.get('JOB_MARKET_DATA', ''))


def keep_raw(job, url, answer, asked=None):
    """Keep the text a board answered with, whole, one line in raw/boards/DATE-TIME-JOB-PID.jsonl.gz: boards drop an
    ad when it closes, and its text and pay can't be read again. Never stops the job that called it."""
    base = market_folder()
    if not base or inside_repo(base):
        return
    now = datetime.now(UTC)
    line = {'at': now.isoformat(timespec='seconds'), 'job': job, 'url': url, 'asked': asked, 'answer': answer}
    try:
        boards = os.path.join(base, 'raw', 'boards')
        os.makedirs(boards, exist_ok=True)
        if shutil.disk_usage(boards).free < MIN_FREE:
            print('job search: raw answer not kept: less than 15 GB free', file=sys.stderr)
            return
        name = f'{STARTED:%Y-%m-%d-%H%M%S}-{job}-{os.getpid()}.jsonl.gz'
        with gzip.open(os.path.join(boards, name), 'at', encoding='utf8') as f:
            f.write(json.dumps(line, ensure_ascii=False) + '\n')
    except OSError as e:
        print(f'job search: raw answer not kept: {e}', file=sys.stderr)


def commit(files, message, base=None):
    """Commit the jobs' own output files in the data folder and push them, so every box sees them.
    Returns '' when done or nothing to do, else why it stopped (the commit stays local)."""
    base = base or folder()
    if inside_repo(base):
        return f'{base} is inside the code repo: not committing there'

    def git(*a):
        return subprocess.run(['git', '-C', base, *a], capture_output=True, text=True, timeout=120, check=False)

    if git('rev-parse', '--is-inside-work-tree').returncode != 0:
        return ''  # a plain folder (the example, a test): the files are written, nothing to push
    git('add', '--', *files)
    if git('commit', '-qm', message, '--', *files).returncode != 0:
        return ''  # nothing changed
    if git('pull', '-q', '--rebase', '--autostash').returncode != 0:
        git('rebase', '--abort')  # never leave the checkout mid-rebase: the next run's pull would fail
        return 'git pull failed, the commit stays local'
    if git('push', '-q').returncode != 0:
        return 'git push failed, the commit stays local'
    return ''

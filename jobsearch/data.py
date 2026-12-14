"""Where one person's job search keeps its data, and the profile that says who they are and what they look for.

The code in this folder is generic; everything about the person lives in a data folder outside this repo:
  JOB_SEARCH_DATA            the folder (an explicit path wins; the systemd units set it)
  settings `job_search.data` else (config.example.json points at examples/job-search, a made-up search)
Inside it, `profile.toml` (who they are, the search words, the rating rules, the drafting rules; see
examples/job-search/profile.toml) and the files the jobs and the page share (see jobsearch/README.md).
"""

import os
import subprocess
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
import settings  # noqa: E402  (the hub's settings, read the same way the hub reads them)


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


def inside_repo(p):
    """True when a path is inside this code repo (the examples aside): the jobs never write there."""
    real = os.path.realpath(p)
    return real.startswith(ROOT + os.sep) and not real.startswith(os.path.join(ROOT, 'examples') + os.sep)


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
    if git('commit', '-qm', message).returncode != 0:
        return ''  # nothing changed
    if git('pull', '-q', '--rebase', '--autostash').returncode != 0:
        git('rebase', '--abort')  # never leave the checkout mid-rebase: the next run's pull would fail
        return 'git pull failed, the commit stays local'
    if git('push', '-q').returncode != 0:
        return 'git push failed, the commit stays local'
    return ''

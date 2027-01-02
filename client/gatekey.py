#!/usr/bin/env python3
# pyright: strict
"""The merge gate's own key on GitHub: what lets `main` tell the gate from every other agent.

The gate and the agents all act on GitHub as the owner, so no rule can tell them apart by account. The gate therefore
also holds the private key of a small GitHub App that may do one thing, write checks. A repo's ruleset requires the
check "merge gate" from that app alone (`repo-standard lock`), and only a holder of the key can report it: a person's
login, a cloud session or a workflow can't. GitHub then refuses every merge the gate has not opened, by any route.

The gate opens one head (`open_lock`) after its own checks and review, merges it, and shuts it again when GitHub did
not take the merge. Settings: `agent.gate_app` = {"id": the app's number, "key": the path of its private key}. The key
is a file on the gate's machine, never in the shared vault: a vault every machine reads would hand it to all of them.

  gatekey.py test OWNER/REPO    reports one passed check on main's newest commit: the key works there (do it before
                                `repo-standard lock`; it merges nothing and opens no pull request)
"""
import base64
import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, cast

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'hub'))
import settings  # (hub/settings.py: the deployment's names)

CHECK = settings.GATE_CHECK
API = 'api.github.com'
SLUG = re.compile(r'[A-Za-z0-9][\w.-]*/[\w.-]+')


class KeyProblem(RuntimeError):
    """The gate could not use its key; the words say why."""


def configured() -> bool:
    return bool(settings.gate_app())


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def app_jwt() -> str:
    """The app's own login, good for nine minutes, signed by openssl (no package needed on the gate's machine)."""
    app = settings.gate_app()
    if not app:
        raise KeyProblem('the settings name no agent.gate_app')
    number, path = app
    now = int(time.time())
    text = '.'.join(b64(json.dumps(part).encode()) for part in (
        {'alg': 'RS256', 'typ': 'JWT'}, {'iat': now - 60, 'exp': now + 540, 'iss': str(number)}))
    try:
        r = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', path], input=text.encode(), capture_output=True,
                           timeout=20, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        raise KeyProblem(f'openssl did not run ({str(e)[:80]})') from e
    if r.returncode or not r.stdout:
        raise KeyProblem("the gate's private key could not be read")
    return f'{text}.{b64(r.stdout)}'


def call(method: str, path: str, login: str, body: Any = None) -> Any:
    """One GitHub call as the app. Swapped in tests."""
    place = path.split('/access_tokens')[0]
    link = http.client.HTTPSConnection(API, timeout=30)
    try:
        who = {'Authorization': f'Bearer {login}'} if login else {}  # none: the app is only being made
        link.request(method, path, None if body is None else json.dumps(body), {
            **who, 'Accept': 'application/vnd.github+json', 'User-Agent': 'merge-gate',
            'X-GitHub-Api-Version': '2022-11-28'})
        r = link.getresponse()
        text = r.read()
        if r.status >= 300:
            raise KeyProblem(f"GitHub answered {r.status} to the gate's app on {place}")
        return json.loads(text or b'null')
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise KeyProblem(f"GitHub did not answer the gate's app ({str(e)[:80]})") from e
    finally:
        link.close()


def repo_login(repo: str) -> str:
    """An hour's login for this one repo that may write checks and nothing else."""
    if not SLUG.fullmatch(repo):
        raise KeyProblem(f'not an OWNER/REPO: {repo!r}')
    me = app_jwt()
    place = cast(dict[str, Any], call('GET', f'/repos/{repo}/installation', me))
    got = cast(dict[str, Any], call('POST', f"/app/installations/{place['id']}/access_tokens", me,
                                    {'repositories': [repo.split('/')[1]], 'permissions': {'checks': 'write'}}))
    return str(got['token'])


def report(repo: str, head: str, passed: bool, text: str) -> None:
    """The gate's check on this commit: passed (GitHub lets it merge), or waiting (it does not). Never "failed": a red
    check would read as a broken change everywhere else."""
    now = datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
    state: dict[str, Any] = {'status': 'completed', 'conclusion': 'success', 'completed_at': now} if passed else {
        'status': 'queued'}
    call('POST', f'/repos/{repo}/check-runs', repo_login(repo), {
        'name': CHECK, 'head_sha': head, **state, 'output': {'title': text, 'summary': text}})


def open_lock(repo: str, head: str) -> str:
    """'' once GitHub may merge exactly this commit, else why not."""
    try:
        report(repo, head, True, 'The merge gate checked and reviewed this commit.')
    except (KeyProblem, KeyError, TypeError) as e:
        return f"the merge gate's key did not work: {e}"
    return ''


def shut_lock(repo: str, head: str) -> str:
    """The merge did not happen: the commit waits for the gate again. '' or why it stayed open."""
    try:
        report(repo, head, False, 'Waiting for the merge gate.')
    except (KeyProblem, KeyError, TypeError) as e:
        return str(e)
    return ''


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != 'test':
        print('usage: gatekey.py test OWNER/REPO', file=sys.stderr)
        return 2
    repo = argv[1]
    try:
        login = repo_login(repo)
        head = str(cast(dict[str, Any], call('GET', f'/repos/{repo}/commits/main/check-suites', login)
                        )['check_suites'][0]['head_sha'])
        report(repo, head, True, 'The merge gate can report here.')
    except (KeyProblem, KeyError, IndexError, TypeError) as e:
        print(f'not working: {e}', file=sys.stderr)
        return 1
    print(f'The gate\'s key works on {repo}: "{CHECK}" reported on {head[:12]}.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

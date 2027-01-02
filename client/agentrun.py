# pyright: strict
"""agentrun: the one policy every Beacon agent starts under (task 2043).

Four launchers start Claude Code on his behalf: task-agent (a task handed to it, a move he tapped on a page, a
jailed run in one of his repos, the check after it), answer-dispatcher (his answer on Decisions resumes or starts
a run) and beacon-agent (the live chat in a herdr-core terminal). Until 2026-11-25 each wrote its own `claude`
flags, and they drifted: a brief that pointed at deleted skills, jailed runs that never saw his core rules,
answer runs with no spending cap. Here is the one table of what each trigger gets, and the one builder every
launcher takes its flags from (tests/test_agentrun.py proves each launcher does).

Merging is never an agent's own call: `merge_gate` passes a PR only when its checks are green and a fresh
reviewer, a separate model run that sees only the diff and the task's done-test, says it holds (his studio rule,
2026-11-25: merge only after an independent review, never your own unreviewed PR).

Every headless run also shows in his Herdr app (Mac and phone), in the space "Beacon agents" next to the live
chats: `show` opens a herdr-core terminal that follows the run's transcript (`agentrun.py watch`). The run itself
stays in its own systemd unit (jail, timeout, /machines and /ai keep seeing it); the tab only watches.

Standard library only. Imported by the launchers next to this file.
"""
import contextlib
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'hub'))
import settings  # (hub/settings.py: the deployment's names)

J = dict[str, Any]  # one task or one check as JSON gives it

USD = float(os.environ.get('TASK_AGENT_RUN_USD', '40'))  # one run's ceiling, API prices (his call 2026-11-25: 10 too low)
# Every agent Beacon starts runs at this effort unless a repo's conf pins its own (his call 2026-11-28: was the
# CLI's default, high).
EFFORT = os.environ.get('TASK_AGENT_EFFORT', 'medium')
# ... and on this model, never the CLI's default (his call 2026-11-29: the default became Fable overnight and 72
# unattended runs used it, "make sure nothing can run fable on its own"). A trigger or repo conf may pick a
# cheaper model; Fable never: it falls back to this one.
MODEL = os.environ.get('TASK_AGENT_MODEL', 'opus')

# What each trigger gets. mode: --permission-mode. settings: whose settings load ('user' = his full setup with the
# studio rules and skills; 'project' = only the repo's own; 'none' = nothing). rules: text appended to the system
# prompt. budget/turns: hard caps; --max-budget-usd only works with --print, so a live chat has none: it is held by
# beacon-agent's cap of live agents and its idle reap instead.
POLICY: dict[str, J] = {
    'task': {'mode': 'auto', 'settings': 'user', 'budget': USD},             # task-agent: a task handed to it
    'move': {'mode': 'auto', 'settings': 'user', 'budget': USD},             # task-agent-moves: a move he tapped
    'repo': {'mode': 'auto', 'settings': 'project', 'rules': 'core', 'budget': USD, 'chrome': False},  # jailed run
    'check': {'mode': 'auto', 'settings': 'project', 'budget': USD, 'chrome': False},  # the check after a jailed run
    # answer runs keep bypass for now: the auto classifier refuses an agent's push to main (2026-11-24), which
    # answer runs in his notes repos need; moving them to auto waits for a trial of one answer flow under it.
    'answer': {'mode': 'bypassPermissions', 'settings': 'user', 'budget': USD, 'turns': 80},
    'live': {'mode': 'bypassPermissions', 'settings': 'user'},
    'review': {'mode': 'default', 'settings': 'none', 'budget': 2.0, 'model': 'sonnet', 'tools': '', 'chrome': False},
}


def core_rules() -> str:
    """His global core rules (~/.claude/CLAUDE.md), HTML comments stripped: a run that skips his user settings
    would never see them otherwise. Empty when the file is missing."""
    try:
        with open(os.path.join(os.path.expanduser('~'), '.claude', 'CLAUDE.md'), encoding='utf-8') as f:
            return re.sub(r'<!--.*?-->', '', f.read(), flags=re.S).strip()
    except OSError:
        return ''


# Nothing goes out to people in his name from an agent run (the owner, 2026-11-28: "make sure the agents dont send mail or
# sth on my behalf"): the send/reply/forward/invite tools of his connected accounts and the mail CLIs are off for every
# run this module starts. Drafts stay allowed: a draft is shown to him, never sent.
NO_SENDING = (
    'mcp__claude_ai_Gmail__send_message', 'mcp__claude_ai_Gmail__reply', 'mcp__claude_ai_Gmail__forward',
    'mcp__claude_ai_Google_Calendar__create_event', 'mcp__claude_ai_Google_Calendar__update_event',
    'mcp__claude_ai_Google_Calendar__delete_event', 'mcp__claude_ai_Google_Calendar__respond_to_event',
    'Bash(mail:*)', 'Bash(mailx:*)', 'Bash(sendmail:*)', 'Bash(msmtp:*)', 'Bash(mutt:*)', 'Bash(swaks:*)',
    'Bash(gh issue comment:*)', 'Bash(gh issue create:*)',
)


def model_for(wanted: str | None) -> str:
    """The model a run gets: the one asked for, MODEL when none, and never Fable."""
    m = wanted or MODEL
    return 'opus' if 'fable' in m.lower() else m


def flags(trigger: str, printed: bool = True, effort: str | None = None, model: str | None = None) -> list[str]:
    """The `claude` flags the policy gives this trigger (permission mode, settings, model, effort, rules, caps).
    `printed`: the run is `claude -p` (a live chat is not, and takes no budget). `effort` / `model`: a repo conf's
    own pin, else the trigger's model, else EFFORT / MODEL."""
    p = POLICY[trigger]
    out: list[str] = ['--permission-mode', p['mode'], '--model', model_for(model or p.get('model')),
                      '--effort', effort or EFFORT, '--disallowedTools', ','.join(NO_SENDING)]
    if p['settings'] != 'user':
        out += ['--setting-sources', '' if p['settings'] == 'none' else p['settings'], '--strict-mcp-config']
    if p.get('chrome') is False:
        out += ['--no-chrome']
    if 'tools' in p:
        out += ['--tools', p['tools']]
    if p.get('rules') == 'core' and core_rules():
        out += ['--append-system-prompt', core_rules()]
    if printed and p.get('budget'):
        out += ['--max-budget-usd', f"{p['budget']:g}"]
    if printed and p.get('turns'):
        out += ['--max-turns', str(p['turns'])]
    return out


# ------------------------------------------------------------------ the merge gate

REVIEW_SCHEMA = json.dumps({'type': 'object', 'required': ['pass', 'findings'], 'properties': {
    'pass': {'type': 'boolean', 'description': 'true only when the change does what the task asks and nothing in it is a bug'},
    'findings': {'type': 'array', 'items': {'type': 'string'}, 'description': 'each real problem, one line'}}})
DIFF_MAX = 60000   # characters one reviewer reads; a bigger change is read in parts, side by side, and every part must pass
REVIEW_SEC = (150, 250)  # a reviewer answers within a minute (measured 2026-12-31) or hangs: a short try, then a longer
# one; both together fit the dispatcher's 600 s
PARTS_MAX = 8


class Unfinished(str):
    """Why a gate stopped without a verdict: GitHub or the reviewer did not answer, so it may be tried again. Only this
    file makes one, for a call that failed. Told by its type, never by its words: a reviewer's own finding may say "the
    review did not run" too, and that is a no."""


class AtLimit(Unfinished):
    """The reviewer met the plan's usage limit: nothing is wrong, it is asked again later."""


LIMIT_HIT = re.compile(r'\bhit your\b.{0,40}\blimit\b|\busage limit reached\b', re.I)


def ask(cmd: list[str], env: dict[str, str]) -> 'subprocess.CompletedProcess[str]':
    """One call to GitHub; one that hangs or can't start reads as a failed one, so the gate still ends with an answer."""
    try:
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 124, '', str(e))


def checks(pr: str, gh: str, env: dict[str, str]) -> tuple[str, str]:
    """(state, why): 'green' when every check passed or was skipped (a repo with no CI has nothing to be red),
    'pending' while one still runs, 'red' otherwise. `gh pr view --json statusCheckRollup`: the box's gh (2.46)
    has no `gh pr checks --json`."""
    r = ask([gh, 'pr', 'view', pr, '--json', 'statusCheckRollup'], env)
    try:
        got: Any = json.loads(r.stdout or 'null')
        rollup: Any = cast(J, got).get('statusCheckRollup') if isinstance(got, dict) else None
    except ValueError:
        rollup = None
    if r.returncode or not isinstance(rollup, list):
        return 'red', Unfinished(f"its checks couldn't be read ({(r.stderr or r.stdout).strip()[:120]})")
    running: list[str] = []
    bad: list[str] = []
    items: list[J] = [c for c in cast(list[Any], rollup) if isinstance(c, dict)]
    items = [c for c in items if settings.GATE_CHECK not in (c.get('name'), c.get('context'))]  # what this decides
    for c in items:
        name = str(c.get('name') or c.get('context') or '?')
        if c.get('__typename') == 'StatusContext':
            state = c.get('state')
            if state in ('PENDING', 'EXPECTED'):
                running.append(name)
            elif state != 'SUCCESS':
                bad.append(name)
        elif c.get('status') != 'COMPLETED':
            running.append(name)
        elif c.get('conclusion') not in ('SUCCESS', 'SKIPPED', 'NEUTRAL'):
            bad.append(name)
    if bad:
        return 'red', f"checks not green: {', '.join(bad)[:160]}"
    if running:
        return 'pending', f"checks still running: {', '.join(running)[:160]}"
    return 'green', 'checks green' if items else 'no checks on this repo'


RULES_MAX = 20000  # REVIEW.md text the reviewer gets; Anthropic caps the file and its includes at 150 KB


def review_rules(pr: str, gh: str, env: dict[str, str]) -> str:
    """The repo's REVIEW.md as it stands on the PR's base branch, never the PR's own copy, so a pull request cannot
    rewrite the rules it is judged by (Anthropic's Code Review reads it the same way:
    code.claude.com/docs/en/code-review-customize). '' when the repo has none or GitHub can't be read."""
    try:
        v = subprocess.run([gh, 'pr', 'view', pr, '--json', 'baseRefName,url'], env=env, capture_output=True,
                           text=True, timeout=20, check=False)
        info: J = json.loads(v.stdout or '{}')
        m = re.search(r'github\.com/([^/]+/[^/]+)/pull/', str(info.get('url') or ''))
        base = str(info.get('baseRefName') or '')
        if v.returncode or not m or not base:
            return ''
        ref = urllib.parse.quote(base, safe='')  # a branch may hold & # + %: never a second ref= or a cut one
        r = subprocess.run([gh, 'api', '-H', 'Accept: application/vnd.github.raw',
                            f'repos/{m.group(1)}/contents/REVIEW.md?ref={ref}'], env=env, capture_output=True,
                           text=True, timeout=20, check=False)
    except (ValueError, OSError, subprocess.SubprocessError):
        return ''
    return r.stdout.strip()[:RULES_MAX] if r.returncode == 0 else ''


def parts_of(diff: str) -> list[str]:
    """The whole diff in pieces of at most DIFF_MAX: files stay in one piece where they fit, a bigger file is cut
    between lines, each piece under its file's name. Nothing is left out."""
    pieces: list[str] = []
    for file in re.split(r'(?m)^(?=diff --git )', diff):
        name, piece = file.split('\n', 1)[0][:300], ''
        for line in file.splitlines(keepends=True):
            for cut in (line[i:i + DIFF_MAX // 2] for i in range(0, len(line), DIFF_MAX // 2)):
                if len(piece) + len(cut) > DIFF_MAX - 400:
                    pieces.append(piece)
                    piece = f'{name} (goes on)\n'
                piece += cut
        if piece:
            pieces.append(piece)
    out: list[str] = []
    for piece in pieces:
        if out and len(out[-1]) + len(piece) <= DIFF_MAX:
            out[-1] += piece
        else:
            out.append(piece)
    return out


def outline(diff: str) -> str:
    """A big change on one page: each file with its line counts and the functions, classes and tests its hunks name."""
    out: list[str] = []
    for file in re.split(r'(?m)^(?=diff --git )', diff):
        lines = file.splitlines()
        if not lines or not lines[0].startswith('diff --git '):
            continue
        added = sum(x.startswith('+') and not x.startswith('+++ ') for x in lines)
        removed = sum(x.startswith('-') and not x.startswith('--- ') for x in lines)
        names = dict.fromkeys(m.group(1) for x in lines
                              if (m := re.search(r'^[+-].*?\b((?:def|class|function|const|test|it)\b[^{=:]{1,90})', x)))
        out.append(f'{lines[0][11:311]}: +{added} -{removed}' + ''.join(f'\n    {n.strip()}' for n in list(names)[:60]))
    return '\n'.join(out)[:DIFF_MAX]


def review(pr: str, task: J, gh: str, claude: str, env: dict[str, str], policy: str = '') -> tuple[bool, list[str]]:
    """(passed, findings): a fresh reviewer that never saw the run, only the diff, the task's goal and (for a merge
    without him) the repo's merge policy. A diff over DIFF_MAX is read whole, by one reviewer a part; all must pass."""
    d = ask([gh, 'pr', 'diff', pr], env)
    if d.returncode or not d.stdout.strip():
        return False, [Unfinished(f"the diff couldn't be read ({(d.stderr or '').strip()[:120]})")]
    parts = parts_of(d.stdout)
    if len(parts) > PARTS_MAX:
        return False, [f'too big to be read whole ({len(d.stdout)} characters): it waits for a person, or gets split']
    rules = review_rules(pr, gh, env)
    name = f"Review: {task.get('title') or pr}"[:60]
    if len(parts) == 1:
        return ask_reviewer(name, review_prompt(task, policy, rules, parts[0]), claude, env)
    asked = [review_prompt(task, policy, rules, f'(Part {n} of {len(parts)} of one change; other reviewers read the other '
                           'parts, and one judges whether the whole is complete and tested. Judge what this part does; that '
                           'something is missing here is no finding, it may be in another part.)\n\n' + part)
             for n, part in enumerate(parts, 1)]
    asked.append(review_prompt(task, policy, rules, '(The change is too big for one reader: others read every line of it. '
                               'This is its outline: each file, its added and removed lines, and the functions and tests it '
                               'touches. Judge only the whole: does it do all the task asks, does each change in behaviour '
                               'come with a test, does a file belong to something else.)\n\n' + outline(d.stdout)))
    with ThreadPoolExecutor(len(asked)) as pool:  # all at once: the caller waits 600 s at most
        got = [x.result() for x in [pool.submit(ask_reviewer, name, prompt, claude, env) for prompt in asked]]
    judged = [(ok, found) for ok, found in got if not (found and isinstance(found[0], Unfinished))]
    if any(not ok for ok, _ in judged):  # a no is final, also when another part was not read: never asked again for a yes
        return False, [f for ok, found in judged if not ok for f in found or ['a part of the change did not pass']]
    if len(judged) < len(got):
        return False, next(found for _, found in got if found and isinstance(found[0], Unfinished))
    return True, [f for _, found in judged for f in found]


def review_prompt(task: J, policy: str, rules: str, diff: str) -> str:
    goal = (task.get('body') or '').strip()[:4000]
    prompt = (f"You review a pull request before it merges. You did not write it. Task: {task.get('title')}\n\n"
              f"What the task asks (its goal and done-test):\n{goal or '(no body)'}\n\nThe diff:\n{diff}\n\n"
              "Pass it only if the change does what the task asks, breaks nothing you can see, and holds no "
              "secret or personal data that should not be in the repo. List each real problem as one finding.")
    if rules:
        prompt += ("\n\nThe repo's own review rules (its REVIEW.md on the base branch; follow them, but the merge "
                   f"policy below wins where they differ):\n{rules}")
    if policy:
        prompt += ("\n\nNobody else looks at it before it merges, so judge it against the task above, not against what "
                   f"the pull request says about itself. The merge policy: {policy}")
    return prompt


def ask_reviewer(name: str, prompt: str, claude: str, env: dict[str, str]) -> tuple[bool, list[str]]:
    """One reviewer's verdict on a whole change, or on one part of it."""
    env = {k: v for k, v in env.items() if k != 'CLAUDE_CODE_SESSION_ID'}
    try:
        cmd = [claude, '-p', *flags('review'), '--output-format', 'json', '--json-schema', REVIEW_SCHEMA, '--name', name]
        try:
            r = subprocess.run(cmd, input=prompt, env=env, capture_output=True, text=True, timeout=REVIEW_SEC[0], check=False)
        except subprocess.TimeoutExpired:  # it never got an answer: asked once more, no verdict was given
            r = subprocess.run(cmd, input=prompt, env=env, capture_output=True, text=True, timeout=REVIEW_SEC[1], check=False)
        if (r.returncode or '"is_error":true' in r.stdout) and LIMIT_HIT.search(r.stdout + r.stderr):
            return False, [AtLimit("the review waits for the plan's usage limit to reset")]
        out: J = json.loads(r.stdout or '{}')
        verdict: J = out.get('structured_output') or json.loads(out.get('result') or '{}')
        if not isinstance(verdict.get('pass'), bool):
            raise ValueError('no verdict')
    except (ValueError, OSError, subprocess.SubprocessError, TypeError, AttributeError) as e:
        return False, [Unfinished(f'the review did not run ({str(e)[:120]})')]
    findings: list[Any] = verdict.get('findings') or []
    return bool(verdict.get('pass')), [str(f) for f in findings]


def merge_gate(pr: str, task: J, gh: str, claude: str, env: dict[str, str],
               policy: str = '') -> tuple[bool | None, str]:
    """(ok, why) for merging this PR: checks green, then a fresh review passes. The verdict goes on the PR.
    ok is None while checks still run or the plan's limit holds the reviewer: ask again later, nothing is wrong yet.
    An `Unfinished` why means nobody judged the PR; it gets no comment there."""
    state, why = checks(pr, gh, env)
    if state != 'green':
        return (None if state == 'pending' else False), why
    passed, findings = review(pr, task, gh, claude, env, policy)
    if findings and isinstance(findings[0], Unfinished):
        return (None if isinstance(findings[0], AtLimit) else False), findings[0]
    body = ('Independent review: passed.' if passed else 'Independent review: not passed.') + \
        ''.join(f'\n- {f}' for f in findings)
    ask([gh, 'pr', 'comment', pr, '--body', body], env)  # a comment that fails never costs the verdict
    if not passed:
        return False, 'the independent review found: ' + ('; '.join(findings)[:300] or 'no reason given')
    return True, why + ', independent review passed'


# ------------------------------------------------------------------ the Herdr tab of a headless run

HC = os.environ.get('BEACON_AGENTS_HC') or shutil.which('hc') or '/usr/local/bin/hc'
SPACE = 'beacon-agents'  # the Herdr space of every Beacon agent (client/beacon-agent's live chats too)
WATCH_MAX = 6 * 3600  # a tab never outlives this
LINGER = 10 * 60  # an ended run's tab stays this long, so its last lines can be read
# A new Herdr space takes its name from its first terminal's folder: a viewer that opens it names it right.
VIEW_DIR = os.path.join(os.environ.get('BEACON_AGENTS_DIR', '/var/lib/beacon-agents'), 'Beacon agents')


def view_name(sid: str) -> str:
    """The viewer's terminal, one per run: never `beacon-<sid8>`, the live chat's own name that answers are typed
    into, and never the name of an earlier run's tab that still lingers (two answers resume one session)."""
    return f'view-{sid[:8]}-{int(time.time() * 1000) % 10**8:08d}'


def marker(name: str) -> str:
    return os.path.join(os.path.dirname(VIEW_DIR), '.views', name)


def show(sid: str, title: str, trigger: str, task: int | str | None, home: str) -> str:
    """A Herdr tab following this run from now on (a resumed session's history is not replayed); returns its name
    for `ended`. Never in the way: hc missing, down or slow only means no tab ('')."""
    if os.environ.get('BEACON_AGENT_VIEW', '1') != '1' or not os.path.exists(HC):
        return ''
    name = view_name(sid)
    try:
        os.makedirs(VIEW_DIR, exist_ok=True)
        os.makedirs(os.path.dirname(marker(name)), exist_ok=True)
    except OSError:
        return ''
    cmd = [HC, 'run', '--bg', '--json', '--rm', '--name', name, '--cwd', VIEW_DIR, '--no-parent', '--outlive-parent',
           '--label', f'herdr.space={SPACE}', '--label', f'herdr.tab={SPACE}-{name}',
           '--label', f'beacon.trigger={trigger}', '--label', f'beacon.task={task or ""}',
           '--', sys.executable, os.path.realpath(__file__), 'watch', sid, home, str(os.getpid()),
           f"{title} · {trigger}" + (f' · task {task}' if task else ''), f'{time.time() - 5:.0f}', marker(name)]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return ''
    return name if r.returncode == 0 else ''


def ended(name: str) -> None:
    """The run behind this tab is over: the tab says so (and goes after LINGER), even if its launcher goes on."""
    if name:
        with contextlib.suppress(OSError), open(marker(name), 'w'):
            pass  # an empty mark


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lines_of(entry: J) -> list[str]:
    """What a person reads of one transcript line: the agent's words and the tools it reaches for."""
    msg: J = entry.get('message') or {}
    content: Any = msg.get('content')
    if entry.get('type') != 'assistant' or not isinstance(content, list):
        return []
    out: list[str] = []
    for c in cast(list[J], content):
        if c.get('type') == 'text' and str(c.get('text') or '').strip():
            out.append('💬 ' + str(c['text']).strip()[:600])
        elif c.get('type') == 'tool_use':
            inp: J = c.get('input') or {}
            what = inp.get('command') or inp.get('file_path') or inp.get('pattern') or inp.get('description') or ''
            out.append(f"🔧 {c.get('name')}: {' '.join(str(what).split())[:160]}")
    return out


def at(entry: J) -> float:
    """A transcript line's time (epoch s); 0 when it has none."""
    try:
        return datetime.datetime.fromisoformat(str(entry.get('timestamp')).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return 0.0


SAFE_SID = re.compile(r'[A-Za-z0-9_-]{1,100}')  # a session id: one plain name part, never a path


def watch(sid: str, home: str, pid: int, title: str, since: float = 0.0, done: str = '') -> int:
    """Inside the Herdr tab: the run's transcript as it grows (lines from `since` on: a resumed or forked session's
    history stays out), until the run is marked ended or the launcher waiting on it is gone."""
    print(f'\033]0;{title[:60]}\007🤖 {title}', flush=True)  # the terminal title
    began, path, pos = time.time(), None, 0
    while time.time() - began < WATCH_MAX:
        if path is None and SAFE_SID.fullmatch(sid):
            # NOSONAR(pythonsecurity:S8707) on the next line: sid is checked to be one plain name part, home is the launcher's
            hits = glob.glob(os.path.join(home, 'projects', '*', sid + '.jsonl'))  # NOSONAR
            path = hits[0] if hits else None
        if path:
            try:
                with open(path, 'rb') as f:
                    f.seek(pos)
                    for raw in f:
                        if not raw.endswith(b'\n'):
                            break  # a line still being written: the next look takes it whole
                        pos += len(raw)
                        try:
                            got: Any = json.loads(raw)
                        except ValueError:
                            continue
                        entry = cast(J, got) if isinstance(got, dict) else {}
                        if not entry or (since and at(entry) and at(entry) < since):
                            continue
                        for line in lines_of(entry):
                            print(line, flush=True)
            except OSError:
                path = None
        if (done and os.path.exists(done)) or not alive(pid):
            print('■ The run ended. Its result is on the task in Beacon.', flush=True)
            with contextlib.suppress(OSError):
                if done:
                    # NOSONAR(pythonsecurity:S8707) on the next line: the marker file this file's own launcher made
                    os.remove(done)  # NOSONAR
            time.sleep(LINGER)
            return 0
        time.sleep(2)
    return 0


if __name__ == '__main__' and len(sys.argv) == 8 and sys.argv[1] == 'watch':
    sys.exit(watch(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], float(sys.argv[6]), sys.argv[7]))

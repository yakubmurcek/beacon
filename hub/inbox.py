# pyright: strict
"""What the inbox shows: the stored notices (hub/notify.py) read as troubles and news, never as a list of log lines.

Nothing here writes. Every notice ever sent stays in its table; these rules only decide how it reads:

  one trouble, one entry   Notices about the same thing (the box's own alarm, the hub's alarm, the job's alarm) share a
                           thread (`threads`): newest words, since when, how often. Its end closes it: a 🟢, the hub's
                           alarm list no longer naming it, its task closed, or nothing heard for SILENT.
  needs   his hands: a login, a dead box, a disk, a repair an agent gave up on, a pull request to merge, a question.
          Stays until it ends or he taps Done. Asks of one kind (every merge, every question) are one entry.
  broken  something an agent or the machine itself repairs. Shown, never counted as unread.
  news    worth knowing. Counts as unread for NEWS_FRESH, shown for NEWS_SHOWN or until its sender has newer news.
  earlier fixed, done, gone quiet, old news, quiet records.

`plain` turns a machine's alarm line into a sentence; the phone's pushes use it too, so both say the same.
"""
import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from loose import PR
from settings import MACHINES

Row = dict[str, Any]
Thread = dict[str, Any]
Jobs = dict[str, tuple[str, str]]  # unit -> (title, where it is explained)

DAY = 86400
WINDOW = 14 * DAY        # how far back the inbox reads
SILENT = 3 * DAY          # an open trouble repeats daily; one not heard of for this long is over
ASK_DAYS = 7 * DAY       # a one-off ask (merge this, answer that) waits longer: nobody repeats it
NEWS_FRESH = DAY         # news counts as unread this long ...
NEWS_SHOWN = 3 * DAY     # ... and stays under News this long
SETTLED = 3600           # the hub's alarm list is trusted about a trouble once its last notice is this old
EARLIER_MAX = 80
ANSWER_LATE = 900        # an answer nobody took for this long is what the "no run has started" alarm is about

EMOJI = re.compile(r'^(?:[\U0001F1E6-\U0001F1FF]{2}|[←-⯿\U0001F000-\U0001FAFF])'
                   r'[️‍\U0001F000-\U0001FAFF♀♂]*\s*')
FIXED = re.compile(r'(?:^🟢)|(?:: main passes its checks again)')
BAD = ('🔴', '⚠', '🟠')

# Failures an agent fixes, not his hands (hub/notify.py keeps them from ever being urgent).
AGENT_FIXES = ('drift:',    # an outdated checkout, an old tool copy, a collector that stopped (hub/freshness.py)
               'job:',      # a scheduled job that keeps failing or did not run (hub/machines.py)
               'failed-',   # a systemd unit's OnFailure alarm on a box ("failed-<unit>.service")
               'disk-',     # a disk filling up (the box's disk-watch)
               'workflow-drift-')  # a job the workflow registry does not name
AGENT_FIX_ENDS = (':disk',)  # the hub's own full-disk alarm, machine:<box>:disk, for a box with no disk-watch
HANDS_KEYS = (':sources',)  # drift:<hub>:sources is the hub's GitHub login gone: his hands (hub/machines.py _lag)
# red CI on main and a collection run that failed, sent as 🔴 without a machine key (the last two: a sender in Czech)
AGENT_FIX_WORDS = ('fails its checks', 'main is red', 'had errors', ' spadl', 'nepodařilo přečíst')
HANDS_WORDS = re.compile(r'\bsign(?:s|ed)? (?:in|out)\b|\blogin needs\b|no second copy|\bneeds? you\b'
                         r'|pool is not healthy|\bleave it awake\b|\bopen the \w+ and\b', re.I)
FOR_AGENT = '👉 reply here'  # the retired chat bridge's hint; nobody to reply to on this page
MERGE = re.compile(r'\bMerge it, or tell me|\btap Merge\b')
QUESTION = re.compile(r'\bone question:')
GREEN = re.compile(r'\b(\d+) green PRs open')
LOGINS = '🔑 Claude logins'  # who the hub's own sign-in notices are from (hub/logins.py)
STUCK_PRS = 'stuck-prs-'  # the merge gate's key for them, then owner/repo (client/task-agent say_stuck)
STUCK = re.compile(r'^The agent stopped short', re.M)
TASK = re.compile(r'\(#(\d+)\)$')
CLOSED = ('done', 'dropped', 'canceled', 'cancelled')
PULL = re.compile(r'https://github\.com/([\w.-]+/[\w.-]+)/pull/\d+')
URL = re.compile(r'https?://[^\s<>)\]]+')
# the only commands the page offers to copy: a sign-in, here or on one of his own machines, with nothing chained to it
COMMAND = re.compile(r'(?:run )?`?(?P<cmd>(?:ssh (?P<box>[\w.-]+) )?(?:sudo )?(?:claude auth login|[a-z][\w-]* login))`?')
PR_NAMED = re.compile(r'\bPR #?(\d+)')
JOB_SAYS = re.compile(r'(keeps failing|did not run when it should have|is no longer (?:running|scheduled)'
                      r'|failed on its one run|failed)\b')


@dataclass
class Known:
    """What the hub knows besides the notices."""
    alarms: set[str] | None = None  # the machine alarms open now; None: not known, so nothing closes by it
    tasks: dict[int, tuple[str, str]] = field(default_factory=dict[int, tuple[str, str]])  # id -> (status, title)
    asked: set[int] | None = None   # tasks with an open card on Decisions; None: not known
    merging: set[int] | None = None  # tasks with an open pull request; None: not known
    prs: set[str] = field(default_factory=set[str])  # the addresses of the open pull requests
    still: dict[str, tuple[int, bool]] = field(default_factory=dict[str, tuple[int, bool]])  # those -> (days old, red)
    noted: dict[int, set[str]] = field(default_factory=dict[int, set[str]])  # task -> the pull requests its notes name
    prs_at: float = 0.0  # when GitHub was last read: an ask younger than that read is not judged by it
    jobs: Jobs = field(default_factory=dict[str, tuple[str, str]])
    signed_in: Mapping[str, tuple[float, float]] = field(default_factory=dict[str, tuple[float, float]])  # hub/logins.py
    answer_waits: float | None = None  # when he gave the oldest answer nobody took yet, 0: none waits; None: not known

    def __post_init__(self) -> None:
        self.wrong = {trouble({'key': k, 'source': '', 'title': ''}) for k in self.alarms or ()}  # the alarms, by trouble


def job_names(registry: Row) -> Jobs:
    """What each job is called and where the Workflows page explains it, from the owner's workflow registry."""
    out: Jobs = {}
    flows: list[Row] = registry.get('workflow') or []
    for wf in flows:
        check: Row = wf['check'] if isinstance(wf.get('check'), dict) else {}
        for unit in (wf.get('name'), check.get('unit'), check.get('label')):
            if unit:
                out.setdefault(short_unit(str(unit)), (str(wf.get('title') or humanize(str(unit))),
                                                       f"/map#{quote(str(wf.get('area') or 'other'))}/{quote(str(wf['name']))}"))
    return out


def look(con: sqlite3.Connection, prs: Sequence[PR] | None, registry: Row, prs_at: float = 0.0,
         signed_in: Mapping[str, tuple[float, float]] | None = None) -> Known:
    """Everything else the hub knows that says how a notice reads now. `prs`: the open pull requests (hub/loose.py),
    None when the last read failed; `prs_at`: when they were read; `signed_in`: hub/logins.py."""
    alarms = {str(r[0]) for r in con.execute('SELECT key FROM alarms')}
    return Known(alarms=alarms if '_baseline' in alarms else None,  # no first pass yet: an empty list proves nothing
                 tasks={int(r[0]): (str(r[1]), str(r[2])) for r in con.execute('SELECT id, status, title FROM tasks')},
                 asked={int(r[0]) for r in con.execute(
                     "SELECT task_id FROM questions WHERE status = 'open' AND task_id IS NOT NULL")},
                 merging=None if prs is None else {int(t) for p in prs for t in p['tasks']},
                 prs={p['url'] for p in prs or ()}, prs_at=prs_at, noted=noted(con),
                 still={p['url'].lower(): (p['age_days'], p['red']) for p in prs or ()}, signed_in=signed_in or {},
                 answer_waits=float(con.execute("SELECT min(answered_at) FROM questions WHERE status = 'answered' "
                                                'AND applied_at IS NULL').fetchone()[0] or 0),
                 jobs=job_names(registry))


def noted(con: sqlite3.Connection) -> dict[int, set[str]]:
    """The pull requests each task names, in full: a notice says only 'PR #12', and every repo has one of those."""
    out: dict[int, set[str]] = {}
    for tid, text in con.execute("SELECT task_id, text FROM task_comments WHERE text LIKE '%/pull/%' "
                                 "UNION ALL SELECT id, body FROM tasks WHERE body LIKE '%/pull/%'"):
        out.setdefault(int(tid), set()).update(m[0] for m in PULL.finditer(str(text)))
    return out


def command(step: str) -> str:
    """The command a step asks him to run, when it is one the page may offer to copy."""
    m = COMMAND.fullmatch(step)
    return m['cmd'] if m and (not m['box'] or m['box'] in MACHINES) else ''


def split(title: str) -> tuple[str, str]:
    """(its leading emoji, the words)."""
    m = EMOJI.match(title)
    return (m.group(0).strip(), title[m.end():]) if m else ('', title)


def agent_fixes(key: str, title: str) -> bool:
    """A failure an agent can fix by itself: never worth waking him for."""
    if key.endswith(HANDS_KEYS):
        return False
    return key.startswith(AGENT_FIXES) or key.endswith(AGENT_FIX_ENDS) or any(w in title.lower() for w in AGENT_FIX_WORDS)


def headline(title: str, body: str) -> tuple[str, str]:
    """A first line that only announces ("Needs a look:") says nothing: the next line joins it."""
    if title.rstrip().endswith(':') and len(split(title)[1].split()) <= 6 and body.strip():
        first, _, rest = body.strip().partition('\n')
        return f'{title.rstrip()} {first.lstrip("•·- ").strip()}'[:160], rest
    return title, body


# ------------------------------------------------------------ which trouble a notice is about

def box_of(x: Row) -> str:
    return split(str(x['source']))[1].strip()


def short_unit(unit: str) -> str:
    """'com.example.sync' (launchd) and 'sync.service' (systemd) are both 'sync'."""
    unit = re.sub(r'\.(?:service|timer)$', '', unit)
    return unit.rsplit('.', 1)[-1] if unit.count('.') >= 2 else unit


# an alarm sent without a key, known by its words: (words, the trouble's key)
BY_WORDS = tuple((re.compile(rx, re.I), key) for rx, key in (
    (r'^(\S+) not answering\b|^(\S+) answers again\b', 'machine:'),
    (r'^Claude login needs a refresh on (\S+)$', 'claude-login:'),
    (r'^(\S+): (?:a change on main fails its checks|main passes its checks again|main is red)', 'ci:')))


# the numbers that change while the news stays the same: '9 keys …', '86% full', 'for 4 runs' (never pi-1 against pi-2)
COUNTS = re.compile(r'(?:^\d+)|(?:\b\d+(?= ?(?:%|min\b|h\b|hours\b|days\b|runs\b)))')


def trouble(x: Row) -> str:
    """The one name of what a notice is about, whoever sent it."""
    key = re.sub(r'(?::ok|:gone|:once|-back|-down)+$', '', str(x['key']))
    if m := re.match(r'job:([^:]+):[^:]+:(.+)', key):
        return f'job:{m[1]}:{short_unit(m[2])}'
    if m := re.match(r'failed-(.+)', key):
        return f'job:{box_of(x)}:{short_unit(m[1])}'
    if m := re.match(r'main-red-(?:.*/)?(.+)', key):
        return f'ci:{m[1].lower()}'
    if key:
        return key
    words = split(str(x['title']))[1]
    for rx, name in BY_WORDS:
        if m := rx.match(words):
            return name + next(g for g in m.groups() if g).lower()
    return f'words:{box_of(x)}:' + COUNTS.sub('#', words.lower())


JOB = re.compile(r'job:[^:]+:.')  # a job's trouble name: job:<box>:<unit>


def same_job(name: str, jobs: dict[str, list[str]]) -> str:
    """A job's own alarm ('sync', 'sync-<box>') belongs to the thread of that job, when one box runs it. 'sync-stale' does
    not: it can ask for his hands while the job's failure is an agent's."""
    hits = jobs.get(name, [])
    if len(hits) == 1:
        return hits[0]
    return next((h for hs in jobs.values() for h in hs if name == f'{h.split(":", 2)[2]}-{h.split(":")[1]}'), name)


def named(rows: Iterable[Row]) -> list[tuple[str, Row]]:
    """Every notice with its trouble's name, a job's own alarms joined to the machine's alarm about that job."""
    first = [(trouble(x), x) for x in rows]
    jobs: dict[str, list[str]] = {}
    for name in dict.fromkeys(n for n, _ in first if JOB.match(n)):
        jobs.setdefault(name.split(':', 2)[2], []).append(name)
    return [(same_job(n, jobs), x) for n, x in first]


def is_fixed(x: Row) -> bool:
    return bool(FIXED.search(str(x['title']))) or str(x['key']).endswith((':ok', '-back'))


def is_trouble(x: Row) -> bool:
    """Something wrong (it has an end), not news."""
    title, key = str(x['title']), str(x['key'])
    if str(x['body']).startswith(FOR_AGENT):  # housekeeping an agent was meant to be told to do
        return True
    return title.startswith(BAD) or agent_fixes(key, title) or key.startswith(('machine:', 'claude-login:', 'repair:'))


# ------------------------------------------------------------ plain words

def humanize(unit: str) -> str:
    words = re.sub(r'[-_@]+', ' ', short_unit(unit)).strip()
    words = re.sub(r'\b(?:ui|ai|tv|pr)\b', lambda m: m[0].upper(), words)
    return words[:1].upper() + words[1:]


def count(n: int, what: str) -> str:
    return f'{n} {what}{"s" * (n != 1)}'


def hours(text: str) -> str:
    """'432 h' -> '18 days': nobody reads 432 hours."""
    def say(m: re.Match[str]) -> str:
        n = int(m[1])
        return f'{round(n / 24)} days' if n >= 48 else count(n, 'hour')
    return re.sub(r'\b(\d+) h\b', say, text)


DRIFT = tuple((re.compile(rx), out) for rx, out in (
    (r'its collector stopped updating', '{box} stopped sending its numbers'),
    (r'its job list stopped updating', '{box} stopped listing its jobs'),
    (r'its sessions post no cards', 'Sessions on {box} send no cards'),
    (r'(.+?) \S+ is outdated \(newest', '{name} on {box} is an old version'),
    (r'(.+?)(?: \(\w+\))? is an old copy', '{name} on {box} is an old copy'),
    (r'(.+?) is outdated: missing', '{name} on {box} misses the latest changes')))
# what a program printed after the news: an exit code, a log's path, an error dump
TAILS = re.compile(r'(?:: rsync exit \d+\.?.*|\.? Log: \S+.*|[:,.]? journalctl .*|: [^:]*(?:: )?.*(?:Error:|HTTP \d|\w+ --\w).*'
                   r'|: !? ?~/.*)$')


def job_sentence(words: str, key: str, jobs: Jobs) -> str:
    """'Nightly backup keeps failing on <box>' from a job's alarm, or ''."""
    m = re.match(r'(?:job:([^:]+):[^:]+:|failed-)(.+)', re.sub(r':ok$', '', key))
    says = JOB_SAYS.search(words)
    if not m or not says:
        return ''
    unit = re.sub(r':(?:gone|once)$', '', m[2]).rsplit('\\', 1)[-1]
    box = m[1] or next(iter(re.findall(r' on (\S+) keeps', words)), '')
    title = jobs.get(short_unit(unit), (humanize(unit), ''))[0]
    verb = says[1]
    if re.search(r'[^s]s$', title.lower()):  # 'Mac backup snapshots keep failing'
        verb = verb.replace('keeps', 'keep').replace('is no', 'are no')
    return f'{title} {verb}' + (f' on {box}' if box else '')


def drift_sentence(words: str, key: str) -> str:
    """An outdated copy's or a silent box's alarm as a sentence, or ''."""
    if m := re.match(r'(\S+) (?:stopped reporting|is offline) \((.+)\)', words):
        return f'{m[1]} has been silent for {hours(m[2])}'
    m = re.match(r'(\S+): (.+)', words)
    if not m or not key.startswith(('drift:', 'machine:')):
        return ''
    for rx, out in DRIFT:
        if hit := rx.match(m[2]):
            name = hit[1] if rx.groups else ''
            return out.format(name=name, box=m[1])
    return ''


def sentence(title: str, key: str = '', jobs: Jobs | None = None) -> str:
    """An alarm line as a plain sentence, without its emoji; a person's or an agent's own words stay as they are."""
    words = re.sub(r'^fixed: ', '', split(title)[1])
    if said := job_sentence(words, key, jobs or {}) or drift_sentence(words, key):
        return said
    if m := re.match(r'(\S+): main is red', words):
        return f'{m[1]}: the latest version fails its checks'
    if m := re.match(r'(\S+): (\d+) green PRs open', words):
        return f'{count(int(m[2]), "pull request")} in {m[1]} wait{"s" * (m[2] == "1")} for your Merge'
    if not (title.startswith(BAD) or agent_fixes(key, title)):
        return words
    cut = TAILS.sub('', re.sub(r' \(\+\d+ more\)$', '', words)).rstrip(' .:,')
    return cut if len(cut.split()) >= 3 else words


def plain(x: Row, jobs: Jobs | None = None) -> str:
    """The notice's first line for the phone: its emoji and a plain sentence."""
    return f'{split(str(x["title"]))[0]} {sentence(str(x["title"]), str(x["key"]), jobs)}'.strip()


LABELS = {'Why': 'why', 'Tried': 'tried', 'What it is for': 'what'}


def parts(body: str) -> dict[str, str]:
    """A body read as what to do, why, what was tried, and the rest. The old chat bridge's "reply here" lines go:
    there is no one to reply to."""
    out = {'step': '', 'why': '', 'tried': '', 'what': '', 'detail': ''}
    rest: list[str] = []
    for line in body.split('\n'):
        t = line.strip()
        if t.startswith(FOR_AGENT) or MERGE.search(t):
            continue
        m = re.match(r'(Why|Tried|What it is for): (.+)', t)
        if t.startswith('👉') and not out['step']:
            step = re.sub(r'^👉\s*(?:Next(?: step)?: )?', '', t)
            out['step'] = step if command(step) else step[:1].upper() + step[1:]
        elif m:
            out[LABELS[m[1]]] = m[2]
        else:
            rest.append(line.rstrip())
    out['detail'] = '\n'.join(rest).strip()
    return out


def push_body(body: str) -> str:
    """A body for the phone, without the lines that ask for a reply nobody reads."""
    return '\n'.join(x for x in body.split('\n') if not x.strip().startswith(FOR_AGENT)).strip()


# ------------------------------------------------------------ one action

PLACES = tuple((re.compile(rx), label, icon) for rx, label, icon in (
    (r'#/login/', 'Sign in', 'key'), (r'(?:^|//[^/]+)/outreach', 'Open the lead', 'lead'),
    (r'(?:^|//[^/]+)/decisions', 'Answer', 'answer'), (r'#/task/|^/tasks', 'Open the task', 'task'),
    (r'github\.com/[^/]+/[^/]+/pulls$', 'See the pull requests', 'pull'),
    (r'github\.com/.+/pull/', 'Open the pull request', 'pull'), (r'^/map', 'See the job', 'job'),
    (r'(?:^|//[^/]+)/machines', 'See the machine', 'machine'), (r'', 'Open', 'open')))


def go(href: str) -> dict[str, str]:
    label, icon = next((label, icon) for rx, label, icon in PLACES if rx.search(href))
    return {'label': label, 'href': href, 'icon': icon}


def pulls(body: str) -> str:
    """The pull request a body names, or its repo's list when it names several."""
    hits = list(PULL.finditer(body))
    if len({m[1] for m in hits}) != 1:
        return ''
    return hits[0][0] if len(hits) == 1 else f'https://github.com/{hits[0][1]}/pulls'


def action(name: str, x: Row, step: str, jobs: Jobs) -> dict[str, str] | None:
    """The one thing to tap, or None: its link, the command its step names, the pull request, its task, the job."""
    body = str(x['body'])
    task = TASK.search(str(x['title']))
    if name.startswith('repair:'):  # its words can come from a log through a model: only the hub's own link counts
        return go(str(x['link'])) if x['link'] else None
    if copy := command(step):
        return {'label': 'Copy the command', 'copy': copy, 'icon': 'copy'}
    url = URL.search(step)
    href = str(x['link']) or (url[0] if url else '') or pulls(body)
    if not href and task:
        href = '/decisions' if QUESTION.search(body) else f'/tasks#/task/{task[1]}'
    elif not href and JOB.match(name):
        _, box, unit = name.split(':', 2)
        href = jobs.get(unit, ('', ''))[1] or f'/machines#/m/{quote(box)}'
    elif not href and (m := re.match(r'(?:machine:|drift:(?=[^:]+:))([^:]+)', name)):
        href = f'/machines#/m/{quote(m[1])}'
    elif not href and (url := URL.search(body)):
        href = url[0]
    return go(href) if href else None


# ------------------------------------------------------------ threads

def needs_him(x: Row) -> bool:
    """Only his hands or his word end it."""
    title, body, key = str(x['title']), str(x['body']), str(x['key'])
    if key.startswith(('job:', 'failed-')) or key == 'repair:paused':
        return False
    if title.startswith(('🙋', '⏸️')) or (key.startswith('machine:') and not key.endswith((':disk', ':scan'))):
        return True
    if MERGE.search(body) or QUESTION.search(body) or STUCK.search(body) or HANDS_WORDS.search(f'{title}\n{body}'):
        return True
    return x['level'] == 'urgent' and not agent_fixes(key, title)


def task_over(tid: int, x: Row, known: Known) -> bool:
    """A task's ask is over: the task is closed, its question has no open card, its pull request is no longer open. What
    the hub can't tell (GitHub not read since the ask, a pull request it names still open) leaves the ask open."""
    body = str(x['body'])
    if known.tasks.get(tid, ('', ''))[0] in CLOSED:
        return True
    if QUESTION.search(body):
        return known.asked is not None and tid not in known.asked
    if not MERGE.search(body) or known.merging is None or known.prs_at <= x['created_at']:
        return False
    numbers = PR_NAMED.findall(body)
    its = {m[0] for m in PULL.finditer(body)} or {u for u in known.noted.get(tid, ())
                                                   if not numbers or u.rsplit('/', 1)[1] in numbers}
    return tid not in known.merging and bool(its) and not its & known.prs  # which pull request it is must be known


def green_left(x: Row, known: Known) -> int | None:
    """How many of the pull requests an "N green PRs open" notice counted wait now: the green ones, or, with none green,
    those still open (a failed check does not end his ask). 0: every one is merged or closed. None: another notice, or
    GitHub was not read since it."""
    said = GREEN.search(str(x['title']))
    key = str(x['key'])
    if not said or not key.startswith(STUCK_PRS) or known.merging is None or known.prs_at <= x['created_at']:
        return None
    repo = f'https://github.com/{key.removeprefix(STUCK_PRS).lower()}/pull/'
    days = (known.prs_at - x['created_at']) // DAY  # one opened since the notice was not in its count
    reds = [red for url, (age, red) in known.still.items() if url.startswith(repo) and age >= days]
    return min(int(said[1]), reds.count(False) or len(reds))


def cause_gone(name: str, rows: list[Row], x: Row, known: Known, now: float) -> str:
    """Why a trouble whose cause the hub reads itself is over, whoever forgot to say so ('' while it is on)."""
    if name.startswith('claude-login:'):
        # The hub reads only the login's end date, so that ends only the hub's own notice. A box that says the login is
        # refused (it can be, weeks before its end) is answered by a sign-in alone.
        boxes = {box.lower(): at for box, at in known.signed_in.items()}
        seen, signed = boxes.get(name.split(':', 1)[1].lower(), (0.0, 0.0))
        own = all(r['source'] == LOGINS for r in rows if not is_fixed(r))
        return 'fixed' if max(signed, seen if own else 0) > rows[-1]['created_at'] else ''
    if name == 'dispatch-stuck' and known.answer_waits is not None:
        return '' if known.answer_waits and now - known.answer_waits > ANSWER_LATE else 'fixed'
    return 'closed' if green_left(x, known) == 0 else ''


def ending(name: str, rows: list[Row], x: Row, known: Known, now: float) -> str:
    """Why a trouble or an ask is over ('' while it is open). 'fixed' needs a 🟢 or a cause the hub sees
    gone; silence only says it was not reported again. The hub's live alarm list wins over both."""
    if name in known.wrong:
        return ''
    age = now - rows[-1]['created_at']
    if is_fixed(rows[-1]):
        return 'fixed'
    if (m := TASK.search(str(x['title']))) and task_over(int(m[1]), x, known):
        return 'closed'
    if gone := cause_gone(name, rows, x, known, now):
        return gone
    watched = any(str(r['source']).endswith('Machines') or str(r['key']).startswith('failed-') for r in rows)
    if watched and known.alarms is not None and age > SETTLED:
        return 'quiet'
    if name.startswith('repair:') and name != 'repair:paused':  # told once, and it waits for him
        return ''
    return 'quiet' if age > (SILENT if is_trouble(x) else ASK_DAYS) else ''


def episode(rows: list[Row]) -> list[Row]:
    """The rows since the trouble last ended (a 🟢, or silence longer than SILENT); a 🟢 at the end belongs to it."""
    start = 0
    for i in range(1, len(rows)):
        silent = rows[i]['created_at'] - rows[i - 1]['created_at'] > SILENT
        if silent or (is_fixed(rows[i - 1]) and not is_fixed(rows[i])):
            start = i
    return rows[start:]


def wording(x: Row, known: Known) -> str:
    """The entry's title: what happened, in a sentence."""
    m = TASK.search(str(x['title']))
    if not m:
        title = str(x['title'])
        if left := green_left(x, known):  # how many wait now, not on the day it was sent
            title = GREEN.sub(f'{left} green PRs open', title)
        return sentence(title, str(x['key']), known.jobs)
    said, body = TASK.sub('', split(str(x['title']))[1]).strip(), str(x['body'])
    if len(known.tasks.get(int(m[1]), ('', ''))[1]) > len(said):  # the sender cut it mid-word
        said = said.rsplit(' ', 1)[0].rstrip(' ,:;') + '…'
    head = 'Question about' if QUESTION.search(body) else 'Agent stuck on' if STUCK.search(body) \
        else 'Ready to merge' if MERGE.search(body) else ''
    return f'{head}: {said}' if head else said


def kind_of(x: Row) -> str:
    """'merge' or 'question' for the asks that come in piles, else ''."""
    if QUESTION.search(str(x['body'])):
        return 'question'
    return 'merge' if MERGE.search(str(x['body'])) or 'green PRs open' in str(x['title']) else ''


def group_of(x: Row, rows: list[Row], over: str, now: float) -> tuple[str, str]:
    """(the group, why it is over)."""
    if over:
        return 'earlier', over
    if needs_him(x):
        return ('earlier', 'done') if all(r['read_at'] for r in rows) else ('needs', '')
    if is_trouble(x):
        return 'broken', ''
    fresh = x['level'] != 'inbox' and now - rows[-1]['created_at'] < NEWS_SHOWN
    return ('news' if fresh else 'earlier'), ''


def thread(name: str, rows: list[Row], known: Known, now: float) -> Thread:
    rows = episode(rows)
    told = [x for x in rows if not is_fixed(x)] or rows
    # what asks for his hands stays on top while the trouble is open, whoever repeats it in milder words; else the
    # machine's own "X keeps failing" gives way to the job's own alarm: it says more
    his = [r for r in told if needs_him(r)]
    own = [r for r in told if not str(r['key']).startswith(('job:', 'failed-'))]
    x = (his or own or told)[-1]
    last = rows[-1]
    ends = is_trouble(x) or needs_him(x) or is_fixed(last)
    group, over = group_of(x, rows, ending(name, rows, x, known, now) if ends else '', now)
    unread = [r['id'] for r in rows if not r['read_at']]
    title = wording(x, known)
    if over == 'fixed':  # 'keeps failing' under a Fixed mark reads as a contradiction
        title = re.sub(r'\bkeep(s?) failing\b', lambda m: f'work{m[1]} again', title)
    said = parts(str(x['body']))
    named_box = re.match(r'(?:job|drift):([^:]+):|machine:([^:]+)', name)
    box = str(named_box[1] or named_box[2]) if named_box else box_of(x)
    fresh = group == 'news' and bool(unread) and now - last['created_at'] < NEWS_FRESH
    return {'id': last['id'], 'group': group, 'over': over, 'kind': kind_of(x) if group == 'needs' else '',
            'icon': icon_of(name, x), 'title': title,
            **said, 'from': box, 'urgent': group == 'needs' and any(r['level'] == 'urgent' for r in told),
            'since': rows[0]['created_at'], 'at': last['created_at'], 'times': sum(1 + r['repeats'] for r in told),
            'pinged': any(r['state'] == 'pushed' for r in rows), 'waits': any(r['state'] == 'held' for r in rows),
            'unread': group == 'needs' or fresh, 'ids': unread, 'all': [r['id'] for r in rows],
            'action': None if over in ('fixed', 'closed') else action(name, x, said['step'], known.jobs)}


KIND_ICONS = (('machine:', '🖥️'), ('claude-login:', '🔑'), ('drift:', '📦'), ('job:', '⚙️'), ('disk-', '💾'), ('ci:', '🧪'))


def icon_of(name: str, x: Row) -> str:
    """The notice's own emoji; a bare alarm mark gives way to what the trouble is about."""
    own, sender = split(str(x['title']))[0], split(str(x['source']))[0]
    if own and not own.startswith((*BAD, '🟢')):
        return own
    if name.endswith(':disk'):
        return '💾'
    if sender not in ('', '🖥️') and not str(x['key']).startswith(('job:', 'failed-')):
        return sender
    return next((icon for start, icon in KIND_ICONS if name.startswith(start)), sender or own or '🔔')


def pile(kind: str, ts: list[Thread]) -> Thread:
    """Every ask of one kind as one entry: five questions are one trip to Decisions, not five notices."""
    if kind == 'question':
        title, act = f'{count(len(ts), "agent")} have a question for you', go('/decisions')
    else:
        title, act = 'Finished work waits for your Merge', None
    first = max(ts, key=lambda t: float(t['at']))
    return {**first, 'icon': '🙋' if kind == 'question' else '🔀', 'title': title, 'step': '', 'why': '', 'tried': '', 'what': '',
            'detail': '', 'from': '', 'since': min(float(t['since']) for t in ts), 'times': 1, 'action': act,
            'ids': [i for t in ts for i in t['ids']], 'all': [i for t in ts for i in t['all']],
            'items': [{'title': re.sub(r'^(?:Ready to merge|Question about): ', '', str(t['title'])),
                       'href': t['action']['href'] if t['action'] else ''} for t in ts]}


def piled(ts: list[Thread]) -> list[Thread]:
    out = [t for t in ts if not t['kind']]
    for kind in ('question', 'merge'):
        same = [t for t in ts if t['kind'] == kind]
        out += [pile(kind, same)] if len(same) > 1 else same
    return out


def superseded(ts: list[Thread], now: float) -> None:
    """A sender's older news (yesterday's brief) gives way to its newer one."""
    newest: dict[str, float] = {}
    for t in ts:
        if t['group'] == 'news':
            newest[t['from']] = max(newest.get(t['from'], 0.0), float(t['at']))
    for t in ts:
        if t['group'] == 'news' and t['at'] < newest[t['from']] and now - float(t['at']) > NEWS_FRESH:
            t['group'] = 'earlier'


def threads(rows: list[Row], known: Known, now: float) -> list[Thread]:
    """Every trouble and piece of news as one entry: what needs him first, urgent on top, newest first within a group.
    `rows`: the notices of the last WINDOW and older ones still open, oldest first."""
    by: dict[str, list[Row]] = {}
    for name, x in named(rows):
        by.setdefault(name, []).append(x)
    order = ('needs', 'broken', 'news', 'earlier')
    found = [thread(name, xs, known, now) for name, xs in by.items()]
    superseded(found, now)
    out = sorted(piled(found), key=lambda t: (order.index(t['group']), not t['urgent'], -t['at']))
    now_on = [t for t in out if t['group'] != 'earlier']
    past = [t for t in out if t['group'] == 'earlier' and now - t['at'] < WINDOW]
    return now_on + past[:EARLIER_MAX]


def told_today(rows: list[Row], new: Row) -> bool:
    """`new` is a trouble the phone already heard of, or is about to, in `rows` (the last day's notices). A 🟢 in between
    ends that: what breaks again is news again. So is a trouble that turns urgent."""
    pairs = named([*rows, new])
    mine, loud = pairs[-1][0], new['level'] == 'urgent'
    start = max((i for i, (n, x) in enumerate(pairs[:-1]) if n == mine and is_fixed(x)), default=-1) + 1
    since = pairs[start:-1]
    if loud and any(x['level'] == 'urgent' and x['state'] == 'pushed' and x['topic'] == new['topic'] for _, x in since):
        return True
    if not is_trouble(new) or is_fixed(new):
        return False
    return any(n == mine and x['state'] in ('pushed', 'held') and (x['level'] == 'urgent' or not loud) for n, x in since)


MONEY = re.compile(r'[$€£]\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s?(?:[$€£]|(?:USD|EUR|CZK|Kč)\b)')


def spent(x: Row) -> float:
    """The biggest amount of money an alarm names, 0 when it names none."""
    return max((float((m[1] or m[2]).replace(',', '')) for m in MONEY.finditer(f"{x['title']}\n{x['body']}")), default=0.0)


def worse(rows: list[Row], new: Row) -> bool:
    """`new` names at least twice the money any earlier notice of its trouble named since the last 🟢: he acted, or did
    not, on a smaller loss. Other words for the same amount are no news."""
    pairs = named([*rows, new])
    since: list[Row] = []
    for name, x in pairs[:-1]:
        if name == pairs[-1][0]:
            since = [] if is_fixed(x) else [*since, x]
    return bool(since) and spent(new) >= 2 * max(map(spent, since)) > 0


def turned(rows: list[Row], new: Row) -> bool:
    """`new` would repeat `rows[0]`, but the trouble turned in between: a 🟢 closed that row, or broke that quiet."""
    pairs = named([*rows, new])
    mine = {pairs[0][0], pairs[-1][0]}
    return rows[0]['state'] == 'resolved' or any(n in mine and is_fixed(x) != is_fixed(new) for n, x in pairs[1:-1])


def cooling(told: list[Row], held: list[Row]) -> set[int]:
    """The held notices of a trouble in `told` (what the phone heard of in the last few hours): a trouble that comes and
    goes waits before it rings again, unless it is worse now than what he heard."""
    names = [n for n, _ in named([*told, *held])]
    heard: dict[str, set[str]] = {}
    for name, x in zip(names, told, strict=False):
        heard.setdefault(name, set()).add(str(x['level']))
    return {int(x['id']) for name, x in zip(names[len(told):], held, strict=True)
            if name in heard and (is_trouble(x) or needs_him(x)) and (x['level'] != 'urgent' or 'urgent' in heard[name])}

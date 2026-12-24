# pyright: strict
"""Every background job's last runs and what they wrote, and one plain sentence on what broke.

The machines already keep this: systemd's journal, launchd's log files, Windows' last result. Each collector
(collector/runs.py) reads it there, hides secrets and mail addresses before anything leaves the box, and sends the runs
the hub has not had yet with its normal push (`host.job_runs`). They are kept as files in the hub's data folder,
`job-runs/<machine and job>.json`: the newest KEEP runs of a job, each with the capped end of its log. No database.

  GET /api/job-runs?job=<registry name>
      {"job", "runs": [{"id", "at", "seconds" | null, "ok": true | false | null (still running), "why", "machine",
       "unit", "log": bool}] newest first, at most KEEP, "failing_since", "plain", "note"}
  GET /api/job-runs/log?job=<registry name>&id=<run id>
      {"lines": [...], "cut": bool, "at", "ok", "read"}   read: when these lines came. An always-on service's log
      comes only when its state changes, so a page shows this time beside it.

Both answer only the owner's login or the token: a log is private text (hub/server.py). `plain` is made by code from
known causes (CAUSES), never by a model; a cause nobody knows yet is said as the job's own last words, not guessed.
`failing_since` is null and `plain` is null when the job is fine."""
from __future__ import annotations  # the Mac's own Python is 3.9

import hashlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator
from typing import Any, cast

log = logging.getLogger('beacon.jobruns')

Obj = dict[str, Any]
KEEP = 20                 # runs kept per job
MAX_LINES = 200           # the end of one run's log
MAX_BYTES = 12 * 1024     # ...and never more than this
LINE_MAX = 500
READ_MAX = 4000           # of one line, read for secrets: nothing past LINE_MAX is ever kept
OLD_SEC = 90 * 86400      # a job nobody has reported on this long: its file goes at the next hub start

# ---------------------------------------------------------------- hiding secrets

HIDDEN = '[hidden]'
_KNOWN = re.compile(
    r'(?<!\d)\d{8,12}:[A-Za-z0-9_-]{30,}|\b(?:sk-[A-Za-z0-9_-]{16,}[A-Za-z0-9_/+=-]*'
    r'|(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}'
    r'|xox[abeprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|glpat-[A-Za-z0-9_-]{16,}'
    r'|(?:sk|pk|rk|whsec)_(?:live_|test_)?[A-Za-z0-9]{16,}|apify_api_[A-Za-z0-9]{16,}|sbp_[A-Za-z0-9]{20,}'
    r'|eyJ[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_-]+){1,2})')
_KEY_BLOCK = re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?'
                        r'(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)', re.S)
_KEY_END = re.compile(r'.*-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----')
_KEY_BODY = re.compile(r'[ \t]*(?:[A-Za-z0-9+/]*={0,2}|(?:Proc-Type|DEK-Info|Version|Comment): .*)[ \t\r]*')
_HOOK = re.compile(r'(\bhttps?://(?:hooks?\.[^\s/]{1,80}|[^\s/]{1,100}/(?:[^\s/]{1,60}/){0,4}webhooks?)/)[^\s"\']+', re.I)
_URL_LOGIN = re.compile(r'(\b[a-z][a-z0-9+.-]{0,20}://)[^/\s"\'<>]+@', re.I)
# a value in quotes, whole: the quotes may be escaped (JSON in a string), and the closing one may be cut off
_QUOTED = (r"""b?(?:\\{1,4}"[^"\n]*|\\{1,4}'[^'\n]*|"(?:[^"\\]|\\[\s\S]){0,4000}"|'(?:[^'\\]|\\[\s\S]){0,4000}'"""
           r"""|"[^\n]*|'[^\n]*)""")
_VALUE = _QUOTED + r"""|[^\s"']+"""
# a header's value has several parts (Basic x, a=1; b=2): in a quoted pair it ends with its quote, else with the line
_HEADER = re.compile(r"""((?:authorization|cookies?)[ \t]*[=:][ \t]*)[^\n]+""", re.I)
_HEADER_QUOTED = re.compile(r"""((?:authorization|cookies?)\\{0,4}["'][ \t]*[=:][ \t]*)"""
                            r"""(?:\[hidden\]|""" + _QUOTED + r"|[^\n]+)", re.I)
_AUTH = re.compile(r'\b((?:[Bb]earer|BEARER)\s+(?=[A-Za-z0-9._~+/=-]{8})'
                   r'|(?:[Bb]asic|BASIC|[Tt]oken)\s+(?=[A-Za-z0-9._~+/=-]{8})(?=[A-Za-z._~+/=-]*(?:\d|[a-z][A-Z]|=)))'
                   r'[A-Za-z0-9._~+/=-]+')
_FLAG = re.compile(r'((?<![\w-])--?[a-z_-]{0,40}(?:pass|password|passwd|pwd|secret|token|key|auth|pat|cookie)[ \t]+)'
                   r'(?!-)(?:' + _VALUE + ')', re.I)
_LOGIN = re.compile(r"""((?<![\w-])(?:-[a-zA-Z]{0,6}[uU][ \t]*|--(?:proxy-)?user[ \t=]+|sshpass[ \t]+-p[ \t]*(?=\S)))"""
                    r"""(?:"[^":\n]*:[^"\n]*"?|'[^':\n]*:[^'\n]*'?|[^\s"':]*:[^\s"']+)""")
# name=value, "name": "value": whatever is called a secret loses its value
_NAMED = re.compile(
    r"""((?:(?:pass(?:word|wd|phrase)?|pwd|secret|token|key|credential|signature|webhook(?:_?url)?|sig"""
    r"""|(?<![a-z])(?:pat|jwt|dsn|otp))s?(?:_[a-z0-9_]{1,20})?\\{0,4}["']?\s{0,8}[=:]"""
    r"""|(?:auth|session(?:[_-]?id)?|(?<![a-z])sid)["']?\s{0,8}=)\s{0,8})(?:""" + _VALUE + ')', re.I)
_MAIL = re.compile(r'[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9.-]{3,255})')
_UNITS = {'service', 'timer', 'socket', 'path', 'mount'}
_LONG = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z0-9_+=-]{32,}')
_BASE64 = re.compile(r'(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{32,}={0,2}')


def _headless(text: str) -> str:
    """A private key whose first lines are not here (a log's tail): from its END line back over its lines."""
    if '-----END ' not in text:
        return text
    out: list[str] = []
    for line in text.split('\n'):
        m = _KEY_END.match(line)
        rest = line
        if m:
            while out and (out[-1] == HIDDEN or _KEY_BODY.fullmatch(out[-1])):
                out.pop()
            rest = HIDDEN + line[m.end():]
        out.append(rest)
    return '\n'.join(out)


def _base64(m: re.Match[str]) -> str:
    """A long run with slashes in it: a key when one part mixes cases and digits, else a path."""
    parts = [x for x in re.split('[/+]', m.group()) if len(x) >= 10]
    return HIDDEN if any(all(re.search(c, x) for c in ('[a-z]', '[A-Z]', r'\d')) for x in parts) else m.group()


def _long(m: re.Match[str]) -> str:
    """A long run of mixed characters is a key until proven otherwise; a long-name-in-words is not."""
    s = m.group()
    if not re.search(r'\d', s) or not re.search(r'[A-Za-z]', s):
        return s
    if re.fullmatch(r'[0-9a-fA-F-]+|[A-Za-z0-9]+', s) or (re.search(r'[a-z]', s) and re.search(r'[A-Z]', s)):
        return HIDDEN
    return s


def _mail(m: re.Match[str]) -> str:
    """A mail address goes; a systemd unit (x@y.service) and a login on a short machine name (me@box) stay."""
    host = m.group(1).rstrip('.-')
    end = host.rpartition('.')[2] if '.' in host else ''
    return '[mail address]' + m.group(1)[len(host):] if len(end) > 1 and end.isalpha() and end not in _UNITS else m.group()


def hide(text: str) -> str:
    """Text without keys, tokens, passwords and mail addresses. Runs on the machine the log is from, before it is
    sent, and once more on the hub. When in doubt it hides."""
    text = _headless(_KEY_BLOCK.sub(HIDDEN, text))
    text = '\n'.join(x[:READ_MAX] for x in text.split('\n'))
    text = _URL_LOGIN.sub(lambda m: m.group(1) + HIDDEN + '@', text)
    text = _KNOWN.sub(HIDDEN, text)
    for rx in (_HOOK, _HEADER, _HEADER_QUOTED, _AUTH, _LOGIN, _FLAG, _NAMED):
        text = rx.sub(lambda m: m.group(1) + HIDDEN, text)
    text = _MAIL.sub(_mail, text)
    text = _BASE64.sub(_base64, text)
    return _LONG.sub(_long, text)


# ---------------------------------------------------------------- what broke, in words

ERRORISH = re.compile(r'denied|fatal|error|fail|abort|cannot|could not|timed? ?out|traceback|refused|exception', re.I)
# lines that say nothing about a failure: Chrome's own chatter, a JSON brace, systemd's bookkeeping, a stack frame
_NOISE = re.compile(r'^\s*$|^\[\d+:\d+:[\d/.]+:(?:INFO|WARNING|VERBOSE\d*):|^\s*[{}\[\]()^~,;]+\s*$|^\s*"type"\s*:|^\s*at .+:\d+'
                    r'|: (?:Main process exited|Failed with result|Triggering OnFailure|Consumed|Deactivated)'
                    r'|^(?:Starting|Started|Finished|Stopped|Stopping|Failed to start|Scheduled restart) |^notify: skipped'
                    r'|^Node\.js v\d')


def reason(lines: list[str]) -> str | None:
    """The line that says why a run failed: the last one that reads like an error, else its last real line."""
    real = [x.strip() for x in lines if not _NOISE.search(x)]
    hit = next((x for x in reversed(real) if ERRORISH.search(x)), real[-1] if real else None)
    if hit:
        said = re.match(r'"(?:message|error|detail|reason)"\s*:\s*"(.+?)",?$', hit)  # one line out of a printed JSON
        hit = said.group(1) if said else hit
    return hit[:300] if hit else None


# (what the log says, the sentence). The first one that fits the failure line wins, so the exact ones come first.
_CAUSES: list[tuple[str, str]] = [
    (r'no such pool|no pools available|not a mounted dataset|dataset does not exist|is not mounted|pool missing'
     r'|not a mountpoint|transport endpoint is not connected|input/output error',
     'The disk it writes to is not connected.'),
    (r'no space left on device|disk (?:is )?full|disk quota exceeded', 'The disk is full.'),
    (r'without `?workflow`? scope|insufficient(?: authentication)? (?:scope|permission)|missing (?:required )?scope'
     r'|resource not accessible', 'Its login is not allowed to do this: the login needs one more permission.'),
    (r'not (?:signed|logged) in|signed out|log(?:ged)?[ -]?in (?:has )?expired|session (?:has )?expired|token (?:has )?expired'
     r'|expired token|invalid_grant|please (?:log|sign) in|(?:http|status|error|answered|code)\D{0,3}401\b'
     r'|\bunauthori[sz]ed\b|invalid (?:api key|token|credentials)|authentication failed',
     'Its login expired or was refused: sign in again.'),
    (r'permission denied \(publickey|host key verification failed', 'The other machine refused its SSH key.'),
    (r'permanently discontinued|\b410 gone\b', 'The outside service it uses was shut down for good.'),
    (r'\b(?:http|status|error|answered|code)\D{0,3}429\b|too many requests|rate.?limit',
     'The outside service said it was asked too often.'),
    (r'usage limit|quota exceeded|insufficient (?:credit|funds|quota)|payment required|out of credit',
     'It ran out of credit or quota at an outside service.'),
    (r'could not resolve|name or service not known|temporary failure in name resolution|network is unreachable'
     r'|no route to host|getaddrinfo|\benotfound\b|network is down|nodename nor servname', 'It had no network connection.'),
    (r'connection refused|could not connect to server|econnrefused|failed to connect|connection reset|econnreset',
     'The service it talks to did not answer.'),
    (r'start operation timed out|result .?timeout|\btimed? ?out\b|\btimeout\b|deadline exceeded',
     'It took too long and was stopped.'),
    (r'command not found|status=203/exec|is not recognized as|no module named|modulenotfounderror|cannot find module'
     r'|executable file not found', 'A program it needs is missing on this machine.'),
    (r'oom-kill|out of memory|cannot allocate memory|memoryerror|heap out of memory',
     'The machine ran out of memory.'),
    (r'permission denied|operation not permitted|eacces\b|access is denied', 'It was not allowed to read or write a file.'),
    (r'(?:http|status|error|answered|code)\D{0,3}50[0-4]\b|bad gateway|service unavailable|internal server error',
     'The outside service had an error of its own.'),
    (r'\bcould not push (?:tag|branch)\b', 'Its push to the git server did not go through.'),
    (r'(?:is )?not (?:available|ready) yet', 'What it asks for is not published yet.'),
    (r'\bnot loaded\b', 'It is installed but not switched on.'),
    (r'timer is stopped', 'Its timer is stopped, so it will not run again.'),
]
CAUSES = [(re.compile(p, re.I), words) for p, words in _CAUSES]
WHY_MAX = 140             # a failed job's reason on a card: one plain sentence, not a log
# a session id or a Windows GUID (any case, braces or not): four groups and at least the start of the fifth, as a table
# column often cuts it short; a date or a short hex token ('20261201-0930') is neither
UUID = re.compile(r'\{?\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{1,12}\b\}?', re.I)
TABLE_ROW = re.compile(r'\S {2,}\S')  # columns padded with spaces: a row of a status table, not a sentence
FAILED = ('red', 'failed', 'fail', 'error', 'broken')  # a JSON report's word for a step that failed
SAYS_WHY = ('error', 'message', 'reason', 'detail', 'msg', 'stderr')  # a JSON report's key for what went wrong


def plain_why(why: object) -> str | None:
    """A failed job's reason in plain words, for its card (the alarms and moves keep the whole text): a JSON report
    becomes its failed steps (else what it says went wrong, else its words), a table row with a session id keeps only
    what follows the id, other ids are dropped, a Windows result code reads as a number, and it is one short line."""
    text = str(why or '').strip()
    if not text:
        return None
    if text[:1] in '{[':
        try:
            data: object = json.loads(text)
        except ValueError:
            data = None
        if data is not None:
            words = [(k, v) for k, v in walk_words(data) if not re.fullmatch(r'[0-9a-f]{7,64}', str(v))]  # no hashes
            bad = [f'{k} {v}' for k, v in words if str(v).lower() in FAILED]
            said = [str(v) for k, v in words if str(k).lower() in SAYS_WHY and isinstance(v, str) and v.strip()]
            text = ', '.join(bad or said or [f'{k} {v}' for k, v in words if isinstance(v, str) and v.strip()])
    ids = list(UUID.finditer(text))
    if ids and TABLE_ROW.search(text[:ids[-1].start()]) and text[ids[-1].end():].strip():
        text = text[ids[-1].end():]
    text = UUID.sub('', text)
    text = re.sub(r'\blast result 0x([0-9a-f]+)\b', lambda m: f'ended with error {int(m.group(1), 16)}', text, flags=re.I)
    text = re.sub(r'\s+', ' ', text).strip().rstrip(' ,;:')
    if len(text) > WHY_MAX:
        text = text[:WHY_MAX].rsplit(' ', 1)[0].rstrip(' ,;:') + '…'
    return text or None


def walk_words(data: object, key: str | None = None) -> Iterator[tuple[str, object]]:
    """(key, value) for every plain value in a JSON report, nested ones by their own key."""
    if isinstance(data, dict):
        for k, v in cast(Obj, data).items():
            yield from walk_words(v, k)
    elif isinstance(data, list):
        for v in cast(list[Any], data):
            yield from walk_words(v, key)
    elif key is not None:
        yield key, data


# reasons Beacon worded itself (hub/machines.py, collector/host.py): already a sentence, not something the job printed
_BY_BEACON = re.compile(r'^(?:its \S+ container|its scheduled run|enabled but not running'
                        r'|no longer |one run has been|stopped before it)')
NO_REASON = re.compile(r'^(?:last exit code|last result|ended with (?:error|exit code))\b|^exit code', re.I)


def cause(text: object) -> str | None:
    """The sentence for a known cause, or None."""
    s = str(text or '')
    return next((words for rx, words in CAUSES if rx.search(s)), None)


def plain(why: object, lines: list[str] | None = None) -> str:
    """One readable sentence on why a run failed. The failure line decides; only when it names no known cause do the
    last lines of the log get a say, nearest the end first."""
    known = cause(why)
    if not known:
        known = next((c for x in reversed((lines or [])[-12:]) if not _NOISE.search(x) and ERRORISH.search(x)
                      and (c := cause(x))), None)
    if not known and any('start operation timed out' in x or "result 'timeout'" in x for x in (lines or [])[-12:]):
        known = cause('start operation timed out')
    if known:
        return known
    said = plain_why(why) or ''
    if not said or NO_REASON.search(said):
        return 'It ended with an error and wrote no reason.'
    if _BY_BEACON.search(said):
        return f'{said[0].upper()}{said[1:]}.'
    return f'It stopped with: {said}'


# ---------------------------------------------------------------- the store

def cap(lines: list[str]) -> tuple[list[str], bool]:
    """The end of a log inside both limits, and whether anything was left out."""
    out: list[str] = []
    size = 0
    for x in reversed(lines):
        short = x[:LINE_MAX]
        size += len(short.encode('utf-8', 'replace')) + 1
        if len(out) >= MAX_LINES or size > MAX_BYTES:
            break
        out.append(short)
    return out[::-1], len(out) < len(lines) or any(len(x) > LINE_MAX for x in lines)


def _objs(v: object) -> list[Obj]:
    return [cast(Obj, x) for x in cast(list[Any], v) if isinstance(x, dict)] if isinstance(v, list) else []


def _num(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def clean(run: Obj) -> Obj | None:
    """One run as stored, whatever a collector sent: known fields, right types, capped, hidden once more."""
    at, rid = _num(run.get('at')), str(run.get('id') or '')
    if at is None or not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', rid):
        return None
    raw = run.get('lines')
    text = hide('\n'.join(str(x) for x in cast(list[Any], raw))) if isinstance(raw, list) else ''
    lines, cut = cap(text.split('\n') if text else [])
    secs = _num(run.get('seconds'))
    why = run.get('why')
    return {'id': rid, 'at': round(at), 'seconds': None if secs is None else round(max(0.0, secs), 1),
            'ok': run['ok'] if isinstance(run.get('ok'), bool) else None,
            'why': hide(str(why))[:300] if why else None, 'lines': lines, 'cut': bool(run.get('cut')) or cut}


class JobRuns:
    def __init__(self, folder: str):
        self.folder = folder
        self._lock = threading.Lock()

    @staticmethod
    def key(machine: str, job: str) -> str:
        return hashlib.sha256(f'{machine}\0{job}'.encode()).hexdigest()[:16]

    def _path(self, key: str) -> str:
        return os.path.join(self.folder, key + '.json')

    def _read(self, key: str) -> list[Obj]:
        try:
            with open(self._path(key), encoding='utf-8') as f:
                doc: object = json.load(f)
        except (OSError, ValueError):
            return []
        return _objs(cast(Obj, doc).get('runs')) if isinstance(doc, dict) else []

    def save(self, machine: str, sent: object) -> None:
        """What one collector sent: {job name: [runs]}. The same run sent again replaces its old copy."""
        if not isinstance(sent, dict):
            return
        for name, runs in cast(dict[str, Any], sent).items():
            fresh = [r | {'read': round(time.time())} for x in _objs(runs) if (r := clean(x))]
            if not fresh:
                continue
            key = self.key(machine, str(name))
            with self._lock:
                have = {str(r['id']): r for r in self._read(key)} | {str(r['id']): r for r in fresh}
                keep = sorted(have.values(), key=lambda r: r['at'], reverse=True)[:KEEP]
                try:
                    os.makedirs(self.folder, mode=0o700, exist_ok=True)
                    tmp = self._path(key) + '.tmp'
                    with open(tmp, 'w', encoding='utf-8') as f:
                        json.dump({'machine': machine, 'job': str(name), 'runs': keep}, f, ensure_ascii=False)
                    os.replace(tmp, self._path(key))
                except OSError as e:
                    log.warning('%s: %s', key, e)

    def prune(self, now: float | None = None) -> None:
        """Files of jobs nobody has reported on for OLD_SEC (renamed, removed): this is a cache of the machines' logs."""
        now = now or time.time()
        try:
            names = [x for x in os.listdir(self.folder) if x.endswith('.json')]
        except OSError:
            return
        for x in names:
            path = os.path.join(self.folder, x)
            try:
                if now - os.path.getmtime(path) > OLD_SEC:
                    os.remove(path)
            except OSError:
                pass

    def view(self, job: str, units: list[Obj]) -> Obj:
        """A registry job's runs from every unit it is made of. units: [{'machine', 'name', 'kind', 'status', 'why',
        'bad_since'}] as the machines report them now (hub/featuremap.py job_units)."""
        runs: list[Obj] = []
        since: list[float] = []
        broken: Obj | None = None
        for u in units:
            key = self.key(str(u.get('machine')), str(u.get('name')))
            mine = self._read(key)
            runs += [{k: r.get(k) for k in ('at', 'seconds', 'ok', 'why')} |
                     {'id': f"{key}-{r['id']}", 'machine': u.get('machine'), 'unit': u.get('name'), 'log': bool(r.get('lines'))}
                     for r in mine]
            if u.get('status') not in ('failed', 'overdue', 'gone'):
                continue
            streak = self._streak(mine)
            starts = [t for t in (streak, _num(u.get('bad_since'))) if t]
            since += [min(starts)] if starts else []
            last = next((r for r in mine if r.get('ok') is not None), None)
            if broken is None:
                own = last if last and last.get('ok') is False and u.get('status') == 'failed' else None
                broken = {'why': (own or {}).get('why') or u.get('why'), 'lines': (own or {}).get('lines')}
        runs.sort(key=lambda r: r['at'], reverse=True)
        return {'job': job, 'runs': runs[:KEEP], 'failing_since': round(min(since)) if since else None,
                'plain': plain(broken['why'], broken['lines']) if broken else None, 'note': self._note(runs, units)}

    @staticmethod
    def _streak(runs: list[Obj]) -> float | None:
        """When the failing streak that is still going began, as far back as the kept runs reach."""
        start = None
        for r in runs:
            if r.get('ok') is False:
                start = r['at']
            elif r.get('ok'):
                break
        return start

    @staticmethod
    def _note(runs: list[Obj], units: list[Obj]) -> str | None:
        """What is missing here and why, so an empty list is never read as 'it never ran'."""
        if not units:
            return 'No machine reports this one, so its runs are not recorded.'
        kinds = {str(u.get('kind')) for u in units}
        if not runs:
            return ('Cron keeps no record of its runs.' if kinds == {'cron'}
                    else 'No run recorded yet: the next one shows here.')
        if kinds == {'schtask'}:
            return 'Windows keeps the result of each run, not what it wrote.'
        if kinds == {'launchd'}:
            return 'macOS keeps no run history: runs are listed from the day Beacon began to watch, with no length.'
        return None

    def log(self, units: list[Obj], run_id: str) -> Obj | None:
        """One run's log, only when the run belongs to one of the job's own units."""
        key, _, rid = run_id.partition('-')
        if key not in {self.key(str(u.get('machine')), str(u.get('name'))) for u in units}:
            return None
        r = next((x for x in self._read(key) if x.get('id') == rid), None)
        return {'lines': r.get('lines') or [], 'cut': bool(r.get('cut')), 'at': r.get('at'), 'ok': r.get('ok'),
                'read': r.get('read')} if r else None

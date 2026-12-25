# pyright: strict
"""The merge gate's side of the owner's one yes (task 2764, docs/design/2026-12-owner-yes.md; hub/owneryes.py keeps it).

A finished change the fixed rules (`.agent/automerge.json`) or the fresh reviewer call risky never merges by itself. It
goes on one list on Decisions once its checks are green and a reviewer read it: what it changes in plain words, a pick
with its reason, and the proof. His signed yes then lets the gate finish that exact change alone: one at a time, brought
up to date, checked again, merged, put live, and put back when live breaks. A change whose content moved after his yes
comes back to the list. What an agent can solve (a conflict, a failed check, a real finding) goes back to its task first.

`Tools` is what the gate (client/task-agent) lends: GitHub, the hub, notes, the reviewer. Nothing here merges.
"""
from __future__ import annotations

import base64
import http.client
import json
import re
import subprocess
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

import owneryes  # hub/, on the path of every launcher

J = dict[str, Any]
Get = Callable[[str], tuple[int, bytes]]
KEYS_FILE = '.agent/owner-keys.json'
JUDGE_A_PASS = 5  # reviews for the list per repo and pass: a pass stays minutes long, the next one goes on
HAND_BACKS_A_DAY = 5  # changes per repo sent back to their agent in 24 h: each is a full agent run on the plan
UNREAD_MAX = 3  # reviews of the same content that could not run; then he sees it, and it holds up no other review
HAND_BACKS_EACH = 2  # the same change goes back this often; then he sees it with what is still wrong
DONE_SHOWN = 2 * 86400  # merged by his yes: stays on the list this long, with when it went live
TELL_GAP = 6 * 3600  # the list's own notice, at most this often
PAUSE = 1800  # no look at a change for this long (night, red main, the day's cap): its two hours start again
GOING_MAX = 2 * 3600  # an approved change that is not through its checks by then lets the next one go first
KEY_FIELDS = ('id', 'key', 'rp', 'origin')
KEY_ALTERED = 'Merge nothing: the change that adds your key holds something else too. Set this device up again.'
LATER = 'it goes live with the next pass'  # nothing was deployed: the running version did not answer
SHA = re.compile(r'[0-9a-f]{40}')


@dataclass
class Tools:
    hub: Callable[..., Any]  # cli.call(path, body)
    gh_json: Callable[[list[str], dict[str, str]], Any]
    task_of: Callable[[str], J | None]
    note: Callable[[Any, str], None]
    busy: Callable[[J], bool]  # a session is on this task right now, or a question on it waits
    judge: Callable[[str, J], J | None]  # the review; None = the plan's limit, asked again; {'unread': why} = it did not run
    synced: Callable[[str, J], bool]  # the PR's head is that head plus only GitHub's own updates from the base
    send: Callable[[list[str]], None]
    now: Callable[[], float]
    env: dict[str, str] = field(default_factory=dict[str, str])


# ------------------------------------------------------------------ his keys

def trusted_keys(t: Tools, repo: str) -> list[J]:
    """His passkeys, read only from Beacon's default branch on GitHub: a key is trusted because he merged it there,
    never because the hub or a checkout says so. Only a real "no such file" means he has none: any other failure is
    raised, for "no keys" would bring the unsigned way back. GitHub also says 404 for a repo it won't show us."""
    try:
        got: Any = t.gh_json(['api', '-H', 'Accept: application/vnd.github.raw', f'repos/{repo}/contents/{KEYS_FILE}'], t.env)
    except RuntimeError as e:
        if 'HTTP 404' not in str(e):
            raise
        t.gh_json(['api', f'repos/{repo}'], t.env)  # raises when the repo itself can't be seen
        return []
    keys: Any = cast(J, got).get('keys') if isinstance(got, dict) else None
    if not isinstance(keys, list):
        raise ValueError(f'{KEYS_FILE} has no list of keys')
    good = [cast(J, k) for k in cast(list[Any], keys) if isinstance(k, dict)
            and all(isinstance(cast(J, k).get(x), str) for x in KEY_FIELDS)]
    if keys and not good:
        raise ValueError(f'{KEYS_FILE} holds no readable key')
    return good


def offer_key(t: Tools, repo: str, keys: list[J], view: J, log: J) -> None:
    """A passkey he just made on Decisions becomes a pull request that adds it to the trusted ones. His own Merge click
    on that PR is what makes it his: its title carries the code his screen shows."""
    offer = cast('J | None', view.get('offer'))
    pr = note = ''
    if offer and all(k['id'] != offer.get('id') for k in keys):
        known = cast(J, log.setdefault('_key_offer', {}))
        if known.get('id') != offer['id']:
            made = _key_pr(t, repo, keys, offer, owneryes.key_code(str(offer['key'])))
            known.clear()
            known.update(id=offer['id'], pr=made)
        pr = str(known['pr'])
        try:
            fine = _only_adds(t, repo, pr, keys, offer)
        except Exception:  # GitHub is down: a link nobody could look into is not shown, and the next pass looks again
            t.hub('/api/yes/list', {'keys': keys, 'offer_pr': ''})
            raise
        if not fine:
            pr, note = '', KEY_ALTERED
    t.hub('/api/yes/list', {'keys': keys, 'offer_pr': pr, 'offer_note': note})


def _only_adds(t: Tools, repo: str, url: str, keys: list[J], offer: J) -> bool:
    """That pull request, as it is now, adds this very key and nothing else. Its title and branch prove nothing: an
    agent can open one that looks the same, or push another key to it. Looked at in every pass until he merges it."""
    number = url.rsplit('/', 1)[-1]
    pr = cast(J, t.gh_json(['api', f'repos/{repo}/pulls/{number}'], t.env))
    files = cast(list[J], t.gh_json(['api', f'repos/{repo}/pulls/{number}/files?per_page=100'], t.env))
    if [(f.get('filename'), f.get('status') == 'removed') for f in files] != [(KEYS_FILE, False)]:
        return False
    try:
        got: Any = t.gh_json(['api', '-H', 'Accept: application/vnd.github.raw',
                              f"repos/{repo}/contents/{KEYS_FILE}?ref={pr['head']['sha']}"], t.env)
    except ValueError:  # not JSON: merged, it would leave him with no readable key
        return False
    inside: Any = cast(J, got).get('keys') if isinstance(got, dict) else None
    if not isinstance(inside, list) or not all(isinstance(k, dict) for k in cast(list[Any], inside)):
        return False
    def plain(some: list[J]) -> list[list[str]]:
        return sorted([str(k.get(x)) for x in KEY_FIELDS] for k in some)
    return plain(cast(list[J], inside)) == plain([*keys, offer])


def _key_pr(t: Tools, repo: str, keys: list[J], offer: J, code: str) -> str:
    there = t.gh_json(['api', f"repos/{repo}/pulls?state=open&head={repo.split('/')[0]}:owner-key-{code.lower()}"], t.env)
    if isinstance(there, list) and there:  # made before, only its answer was lost
        return str(cast(list[J], there)[0]['html_url'])
    base = str(t.gh_json(['api', f'repos/{repo}'], t.env)['default_branch'])
    head = str(t.gh_json(['api', f'repos/{repo}/commits/{base}'], t.env)['sha'])
    branch, title = f'owner-key-{code.lower()}', f'feat(gate): trust the owner key {code}'
    try:
        t.gh_json(['api', '-X', 'POST', f'repos/{repo}/git/refs', '-f', f'ref=refs/heads/{branch}', '-f', f'sha={head}'], t.env)
    except RuntimeError as e:
        if 'already exists' not in str(e):
            raise
    try:
        old = ['-f', 'sha=' + str(t.gh_json(['api', f'repos/{repo}/contents/{KEYS_FILE}?ref={branch}'], t.env)['sha'])]
    except RuntimeError:  # the first key makes the file
        old = []
    new = {'keys': [*keys, {k: offer[k] for k in (*KEY_FIELDS, 'device')}]}
    content = base64.b64encode((json.dumps(new, indent=2) + '\n').encode()).decode()
    t.gh_json(['api', '-X', 'PUT', f'repos/{repo}/contents/{KEYS_FILE}', '-f', f'branch={branch}', *old,
               '-f', f'message={title}', '-f', f'content={content}'], t.env)
    body = (f'Merge this only if your screen on Decisions shows the same code: **{code}**.\n\nFrom then on a yes signed by '
            'this passkey (Face ID, Touch ID or PIN) lets the merge gate finish the exact changes you ticked.\n\n'
            'Rollback: revert this commit; the key stops counting at the next pass.')
    made = t.gh_json(['api', '-X', 'POST', f'repos/{repo}/pulls', '-f', f'title={title}', '-f', f'head={branch}',
                      '-f', f'base={base}', '-f', f'body={body}'], t.env)
    return str(made['html_url'])


# ------------------------------------------------------------------ why it is his, in his words

AREAS = (  # the first that fits what the fixed rules or the reviewer said; the raw reason stays on the item
    ('Money', r'billing|payment|stripe|paypal|checkout|invoice|pric(e|ing)|paywall|purchase|payout|refund|money|_USD|budget'),
    ('Stored data', r"\.sql|drizzle|migrations?/|store\.py"
                    r"|\b(ALTER|CREATE|DROP|DELETE|UPDATE|TRUNCATE)\b|os\.(remove|unlink|rmdir)"
                    r'|rmtree|\.unlink|KEEP|RETENTION|stored data|database|deletes'),
    ('Sign-in and keys', r'auth|secret|login|whois|TOKEN|_KEY|Bearer|compare_digest|sign-in|vault|webpush|settings\.py'),
    ('Merge rules and checks', r'\.agent/|\.github/|\.githooks|\.claude/|CLAUDE\.md|AGENTS\.md|REVIEW\.md'
                               r'|^it touches (scripts|client)/|gate'
                               r'|baseline|ruff|tsconfig|exception:|weakens|canaries|check'),
    ('New building blocks', r'package|requirements|lock'),
    ('Big change', r'too big|too long|no readable diff|more than can be read'),
    ('Core of the app', r'^it touches '))


def area(why: str) -> str:
    """One or two words for why a change waits for him."""
    return next((name for name, rx in AREAS if re.search(rx, why, re.I)), 'Risky')


# ------------------------------------------------------------------ one repo's pass

MEMORY = ('verdicts', 'raised', 'refused', 'handed', 'going', 'told', 'unread')  # what a repo's log keeps per open PR


def raised(log: J, pr: J) -> str:
    """The reviewer called this change risky before, or he said no to it: it stays his until it closes, whatever is pushed
    to it and whatever a later review says, also while his keys can't be read."""
    got = cast(J, cast(J, log.get('raised') or {}).get(pr['url']) or {})
    return str(got.get('why') or '') or ('he said no to it before' if pr['url'] in cast(J, log.get('refused') or {}) else '')


def raise_risk(log: J, pr: J, files: list[J], why: str, verdict: J | None, task: J | None) -> None:
    """Keeps that the reviewer called this content risky, also in a pass without his keys: it is asked only once."""
    changes = owneryes.fingerprint(files)
    log.setdefault('raised', {})[pr['url']] = {'changes': changes, 'why': why}
    if verdict and task:
        keep_verdict(log, pr, changes, verdict, task)


def keep_verdict(log: J, pr: J, changes: str, verdict: J, task: J) -> J:
    kept = {**verdict, 'changes': changes, 'head': pr['headRefOid'], 'task': task['id'], 'task_title': task.get('title')}
    log.setdefault('verdicts', {})[pr['url']] = kept
    return kept


def failed_checks(pr: J) -> list[str]:
    return [str(c.get('name') or c.get('context') or 'a check') for c in cast(list[J], pr.get('statusCheckRollup') or [])
            if (c.get('conclusion') or c.get('state')) in ('FAILURE', 'ERROR', 'TIMED_OUT', 'STARTUP_FAILURE')]


class Round:
    """One repo's list during one pass of the gate. `log` is this repo's own memory, kept by the gate."""

    def __init__(self, t: Tools, slug: str, keys: list[J], view: J, log: J):
        self.t, self.slug, self.keys, self.log = t, slug, keys, log
        self.yeses, self.nos = cast(list[J], view.get('yeses') or []), cast(list[J], view.get('nos') or [])
        for name in MEMORY:
            log.setdefault(name, {})
        self.before: dict[str, J] = {i['url']: i for i in cast(list[J], log.get('items') or [])}
        self.items: dict[str, J] = {}
        self.gone: set[str] = set()  # looked at this pass and not for the list
        self.judged = 0
        self.flying = ''  # the one approved change being brought up to date and checked now
        self._take_nos()

    # ---- what the gate asks

    @staticmethod
    def _names(record: J, url: str) -> bool:
        return bool(owneryes.item_for(record, url)) and url not in cast(list[str], record.get('back') or [])

    def said(self, url: str) -> bool:
        """He said yes to this PR at some point: such PRs go first."""
        return any(self._names(y, url) for y in self.yeses)

    def not_his(self, pr: J) -> None:
        self.gone.add(pr['url'])

    def moved(self, pr: J) -> None:
        """Pushed to and not handed over again: what he read is no longer what it is."""
        was = self.before.get(pr['url'])
        if was:  # one already back with its agent keeps its own reason
            note = 'It was changed again and its agent has not finished it. It then needs a new yes.'
            self.items[pr['url']] = {**was, 'state': 'fixing', 'note': was['note'] if was['state'] == 'fixing' else note}

    def still(self, pr: J) -> bool:
        """Asked right before the merge: he may have taken his yes back while this pass was busy."""
        view = cast(J, self.t.hub('/api/yes'))
        self.yeses, self.nos = cast(list[J], view.get('yeses') or []), cast(list[J], view.get('nos') or [])
        changes = self.items[pr['url']]['changes']
        return bool(self.yes_line(pr)) and not any(n.get('url') == pr['url'] and n.get('changes') == changes for n in self.nos)

    def shares_task(self, pr: J, task: J, others: set[str]) -> bool:
        """Another change of the same task still waits here, or was handed over and is not judged yet (`others`): that
        task is not done yet. One he said no to does not hold it open."""
        rest = {u: i for u, i in {**self.before, **self.items}.items() if u != pr['url'] and u not in self.gone}
        return (any(i.get('task') == task.get('id') for i in rest.values())
                or any(u != pr['url'] and u not in self.log['refused'] for u in others))

    def consider(self, pr: J, files: list[J], why: str, green: bool) -> tuple[bool, str]:
        """(may the gate finish it now, why it waits). Puts the change on the list, or sends it back to its agent."""
        url, changes = pr['url'], owneryes.fingerprint(files)
        if self.log['refused'].get(url) == changes:
            self.not_his(pr)
            return False, 'he said no to it'
        yes = self._yes(pr, changes)
        if pr.get('mergeable') == 'CONFLICTING':
            return False, self._stuck(pr, changes, files, why, 'it conflicts with main: merge main into the branch and solve it')
        red = failed_checks(pr)
        if red and not self.said(url) and self._hand_back(pr, changes, f"a check failed: {', '.join(red)[:200]}"):
            self.not_his(pr)
            return False, 'back with its agent: a check failed'
        verdict = self._verdict(pr, changes, green)
        if not verdict:
            was = self.before.get(url)
            if was and was['changes'] == changes and self.t.synced(str(was['head']), pr):
                self.items[url] = was  # only its checks run again
            elif was and self.said(url):  # said out loud: this is not what he said yes to any more
                self.items[url] = {**was, 'state': 'fixing',
                                   'note': 'It changed after your yes. It is checked again, then needs a new one.'}
            else:
                self.not_his(pr)
            return False, 'its checks have not all passed, or its review has not run yet'
        if not verdict['pass']:
            findings = '; '.join(cast(list[str], verdict.get('findings') or []))[:600]
            if not yes and not verdict.get('unread') and self._hand_back(pr, changes, f'the review found: {findings}'):
                self.not_his(pr)
                return False, 'back with its agent: the review found something'
            # the same words with his yes as before it: they are what he signed
            verdict = {**verdict, 'pick': 'look', 'pick_why': f'The review still finds: {findings[:200]}'}
        self._list(pr, files, why, verdict, yes)
        if not yes:
            return False, 'it waits for his yes on Decisions'
        if self.flying:
            return False, f'his yes is in; it goes after #{self.flying.rsplit("/", 1)[-1]}'
        return True, ''

    def landing(self, pr: J, stopped_by: str, for_agent: bool = True) -> str:
        """An approved change did not merge this pass. '' = GitHub updates or checks it (the next one waits), else what
        stopped it: its agent gets it back and the next one goes on. Returns why it waits."""
        item = self.items[pr['url']]
        since = cast(J, self.log['going']).setdefault(pr['url'], {'changes': item['changes'], 'at': self.t.now()})
        if since['changes'] != item['changes'] or self.t.now() - since.get('seen', since['at']) > PAUSE:
            since.update(changes=item['changes'], at=self.t.now())
        since['seen'] = self.t.now()
        if (not stopped_by or not for_agent) and self.t.now() - since['at'] > GOING_MAX:
            for_agent, stopped_by = True, 'it did not get through its update and checks in two hours'
        if not stopped_by:
            self.flying, item['state'] = pr['url'], 'going'
            return 'his yes is in; it is being brought up to date and checked'
        item.update(state='fixing', note=f'It could not go live yet: {stopped_by}.')
        if for_agent:
            self._hand_back(pr, item['changes'], stopped_by)
        return stopped_by

    def merged(self, pr: J, live: str) -> None:
        """`live`: '' = nothing here puts this repo live, 'live', or what went wrong."""
        item = self.items.pop(pr['url'])
        self.not_his(pr)
        done = cast(list[J], self.log.setdefault('done', []))
        done.append({k: item[k] for k in ('url', 'title', 'says')} | {'at': self.t.now(), 'live': live})

    def yes_line(self, pr: J) -> str:
        """The record on the PR: which passkey said yes, and when."""
        y = self._yes(pr, self.items[pr['url']]['changes'])
        key = next((k for k in self.keys if y and k['id'] == y['proof']['id']), None)
        if not y or not key:
            return ''
        at = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(int(y['yes']['at'])))
        return f"The owner's yes: signed {at} with passkey {owneryes.key_code(key['key'])}, for exactly this content."

    # ---- parts

    def _yes(self, pr: J, changes: str) -> J | None:
        """His newest yes that holds for this PR as it is now: signed by him, the same content, the same words he read,
        and nothing pushed since but GitHub's own updates from the base."""
        shown = self.before.get(pr['url']) or {}
        for y in reversed(self.yeses):
            item = owneryes.item_for(y, pr['url'])
            if (item and self._names(y, pr['url']) and item.get('changes') == changes == shown.get('changes')
                    and all(item.get(k) == shown.get(k) for k in owneryes.SEEN_FIELDS)
                    and not owneryes.problem(y, self.keys, self.t.now()) and self.t.synced(str(item['head']), pr)):
                return y
        return None

    def _take_nos(self) -> None:
        """Every no counts, also one to a change that was pushed to before the gate looked: its agent hears it once."""
        refused = cast(J, self.log['refused'])
        for no in self.nos:
            url, changes = str(no.get('url')), no.get('changes')
            if url not in self.before or refused.get(url) == changes:
                continue
            refused[url] = changes
            task, words = self.t.task_of(url), str(no.get('note') or '')
            if task:
                self.t.note(task['id'], f'❌ He said no to {url} on Decisions' + (f': "{words}"' if words else '.'))
                if words:
                    self._requeue(task)

    def _verdict(self, pr: J, changes: str, green: bool) -> J | None:
        """The review of this very content: read once, however often the branch is brought up to date after. A push by
        anyone is read again, even with the same lines: where they stand in the file may have moved."""
        known = cast(J, self.log['verdicts'].get(pr['url']) or {})
        if known.get('changes') == changes and self.t.synced(str(known['head']), pr):
            return known
        task = self.t.task_of(pr['url']) if green and self.judged < JUDGE_A_PASS else None
        if not task:
            return None
        self.judged += 1
        got = self.t.judge(pr['url'], task)
        if got is None:
            return None
        if got.get('unread'):
            was = cast(J, self.log['unread'].get(pr['url']) or {})
            tries = 1 + (int(was['tries']) if was.get('changes') == changes else 0)
            self.log['unread'][pr['url']] = {'changes': changes, 'tries': tries}
            if tries < UNREAD_MAX:
                return None
            got = {**got, 'pass': False, 'findings': [f"nobody could review it: {got['unread']}"]}
        return keep_verdict(self.log, pr, changes, got, task)

    def _list(self, pr: J, files: list[J], why: str, verdict: J, yes: J | None) -> None:
        url, changes = pr['url'], verdict['changes']
        was = self.before.get(url) or {}
        same = was.get('changes') == changes
        note = str(was.get('note') or '') if same and not yes else ''
        # The yeses the gate has seen and did not take: the page counts only a newer one.
        seen = max([int(y['yes']['at']) for y in self.yeses if self._names(y, url)], default=0) if not yes else 0
        if seen:
            note = 'Your earlier yes no longer counts: the change moved after your yes, or it is over a week old.'
        title = re.sub(r'^\w+(\([^)]*\))?!?: ', '', str(pr.get('title') or ''))
        self.items[url] = {
            'url': url, 'changes': changes, 'head': pr['headRefOid'],
            'title': was['title'] if same else title[:1].upper() + title[1:],
            'says': str(verdict.get('says') or verdict.get('task_title') or title),
            'pick': verdict.get('pick') or 'look', 'pick_why': str(verdict.get('pick_why') or ''), 'risk': why, 'area': area(why),
            'checks': sum((c.get('conclusion') or c.get('state')) == 'SUCCESS'
                          for c in cast(list[J], pr.get('statusCheckRollup') or [])),
            'files': len(files), 'review': 'Reviewed' if verdict['pass'] else 'Review has doubts', 'seen': seen,
            'lines': sum(int(f.get('additions') or 0) + int(f.get('deletions') or 0) for f in files),
            'task': verdict.get('task'), 'since': was.get('since') or self.t.now(),
            'state': 'yes' if yes else 'ask', 'note': note}

    def _stuck(self, pr: J, changes: str, files: list[J], why: str, what: str) -> str:
        """It can't merge as it is, so its agent fixes that. He sees it only when he had said yes, or the agent failed."""
        known = cast(J, self.log['verdicts'].get(pr['url']) or {})
        with_agent = self._hand_back(pr, changes, what)
        if known.get('changes') != changes or (with_agent and not self.said(pr['url'])):
            self.not_his(pr)
            return f'back with its agent: {what}'
        self._list(pr, files, why, known, None)
        note = ('An agent solves a conflict with a newer change. It then comes back for a new yes.' if with_agent
                else 'It conflicts with a newer change and waits for an agent.')
        self.items[pr['url']].update(state='fixing', note=note)
        return what

    def _hand_back(self, pr: J, changes: str, what: str) -> bool:
        """Back to the task's agent with what is wrong. True = it is with the agent (now, or since an earlier pass)."""
        handed = cast('dict[str, list[J]]', self.log['handed'])
        mine = handed.setdefault(pr['url'], [])
        if mine and mine[-1]['changes'] == changes and mine[-1]['what'] == what:
            return self.t.now() - mine[-1]['at'] < 86400
        today = sum(1 for xs in handed.values() for x in xs if x['at'] > self.t.now() - 86400)
        if len(mine) >= HAND_BACKS_EACH or today >= HAND_BACKS_A_DAY:
            return False
        task = self.t.task_of(pr['url'])
        if not task or self.t.busy(task):
            return False
        self.t.note(task['id'], f"🔁 {pr['url']} is not ready for his yes: {what}. Continue on that PR's branch, run the "
                                'checks and hand it over again. Change nothing else in it.')
        self._requeue(task)
        mine.append({'at': self.t.now(), 'changes': changes, 'what': what})
        return True

    def _requeue(self, task: J) -> None:
        tags = cast(list[str], task.get('tags') or [])
        self.t.hub(f"/api/tasks/{task['id']}", {'status': 'todo', 'tags': [*(x for x in tags if x != 'claude'), 'claude']})

    # ---- the end of the pass

    def close(self, open_urls: set[str]) -> None:
        """Tells the hub. A PR this pass could not look at (GitHub hiccuped, the day's cap) keeps its place, for a list
        without it would throw his yes away."""
        for url, item in self.before.items():
            if url in open_urls and url not in self.items and url not in self.gone:
                self.items[url] = item
        for name in MEMORY:
            kept = cast(J, self.log[name])
            for url in [u for u in kept if u not in open_urls]:
                del kept[url]
        done = [d for d in cast(list[J], self.log.get('done') or []) if d['at'] > self.t.now() - DONE_SHOWN]
        self.log['items'], self.log['done'] = list(self.items.values()), done
        self.t.hub('/api/yes/list', {'repo': self.slug, 'items': self.log['items'], 'done': done})

    def tell(self, where: str, told: J) -> None:
        """One quiet notice when something new waits, never one per change."""
        asks, knows = [i for i in self.items.values() if i['state'] == 'ask'], cast(J, self.log['told'])
        new = [i for i in asks if knows.get(i['url']) != i['changes']]
        if new and self.t.now() - float(told.get('at') or 0) > TELL_GAP:
            told['at'] = self.t.now()
            knows.update({i['url']: i['changes'] for i in asks})
            many = len(asks) != 1
            self.t.send(['--key', 'owner-yes', f"🗳️ {len(asks)} finished change{'s' if many else ''} in "
                         f"{self.slug.rsplit('/', 1)[-1]} wait{'' if many else 's'} for one yes from you: {where}/decisions"])


# ------------------------------------------------------------------ live, and back when it breaks

def _get(url: str) -> tuple[int, bytes]:
    with urllib.request.build_opener().open(url, timeout=10) as r:
        return int(r.status), r.read(200_000)


def live_commit(conf: J, get: Get = _get) -> str:
    """The commit the running app says it is, '' when it does not answer."""
    try:
        got: Any = json.loads(get(str(conf['check']))[1])
        return str(cast(J, got).get('commit') or '')
    except (OSError, http.client.HTTPException, ValueError, AttributeError):  # also an answer cut off by its restart
        return ''


def _shut_page(conf: J, get: Get) -> str:
    """The first of the pages that does not open, as a sentence; '' when all do."""
    for page in cast(list[str], conf.get('pages') or []):
        try:
            opened = get(page)[0] == 200
        except (OSError, http.client.HTTPException):
            opened = False
        if not opened:
            return f'{page} did not open'
    return ''


def _put(conf: J, commit: str, run: Callable[..., Any], get: Get, sleep: Callable[[float], None]) -> str:
    """One deploy and a look at it: '' = this commit runs and its pages open, else what went wrong."""
    try:
        r = run([str(x).replace('{sha}', commit) for x in conf['run']], capture_output=True, text=True, timeout=300, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return f'the deploy did not run ({str(e)[:120]})'
    if r.returncode:
        return f'the deploy failed ({(r.stderr or r.stdout).strip()[-160:]})'
    for _ in range(int(conf.get('wait') or 60) // 3):
        if live_commit(conf, get) == commit:
            break
        sleep(3)
    else:
        return 'the new version did not start'
    return _shut_page(conf, get)


def go_live(conf: J, sha: str, run: Callable[..., Any] = subprocess.run, get: Get = _get,
            sleep: Callable[[float], None] = time.sleep) -> str:
    """Puts `sha` live as the settings say (`agent.deploy.<repo>`: `run` with {sha}, `check` answering {"commit"},
    `pages` that must open), looks at it, and puts the version before back when that fails. 'live', or what happened."""
    before = live_commit(conf, get)
    for _ in range(int(conf.get('wait') or 60) // 3):  # it may be restarting this very moment
        if before:
            break
        sleep(3)
        before = live_commit(conf, get)
    if not SHA.fullmatch(sha) or not SHA.fullmatch(before):
        return LATER  # without the running version there is no way back, so nothing was touched
    if before == sha:  # it runs already: a deploy cut short, or someone else's; which one ran before is not known
        shut = _shut_page(conf, get)
        return f'{shut}; it was live already, so nothing was put back' if shut else 'live'
    wrong = _put(conf, sha, run, get, sleep)
    if not wrong:
        return 'live'
    back = _put(conf, before, run, get, sleep)
    return f'{wrong}; ' + (f'and putting the version before back failed too: {back}' if back
                           else 'the version before is live again')

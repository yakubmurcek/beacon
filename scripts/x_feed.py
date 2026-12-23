#!/usr/bin/env python3
# pyright: strict
"""The TV wall's X feed: on-niche posts from the accounts he picked (task 2193).

Runs on the home server as the x-feed timer (every 3 hours; the timer sets how often).

  1. Fetch: the accounts in settings `xfeed.handles`, a few per X search query
     ("(from:a OR from:b …) -filter:replies"), newest first, through the Apify actor kaitoeasyapi tweet scraper
     (logged out, from Apify's servers: his X account and home connection never scrape). It charges per post
     ($0.14 per 1,000 on the free plan, no start fee; checked 2026-12-01) and returns at least 20 posts a query, so
     a run costs about 20 x queries posts. Every run passes maxTotalChargeUsd, and the month's spend is kept in
     the state: over `xfeed.monthly_usd_cap` it stops fetching until the next month.
     Apify's own spending limit (the free plan's $5 a month, shared with his other Apify jobs) ends a run with
     status "waiting for Apify credit", not a failure: the alarm is for things an agent can fix.
  2. Judge: posts not judged before go to Haiku, CHUNK a call (`claude -p`, his subscription). Kept: AI and model
     releases, big labs and niche ones (voice, TTS, small local models), cool things built with LLMs, building
     in public, SaaS and app business (revenue, launches, pricing, first users), sales, client outreach, the
     vibe-coding business. Dropped: sports, politics, news, memes and anything else, even from these accounts.
     A failed call leaves its posts for the next run (newest MAX_PENDING); FAIL_RUNS failing runs in a row
     fail the unit, so its alarm fires.
  3. Keep the newest MAX_POSTS kept posts from the last MAX_AGE_H hours and POST them to /api/xfeed
     (hub/xfeed.py), which the wall (beacon-tv) reads.

  x_feed.py                       fetch, judge, POST
  x_feed.py --dry                 the same, but print instead of POSTing (still fetches and judges)
"""
import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from typing import Any, cast

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
from settings import CONFIG  # the hub's settings: the handles live in the deployment's config

J = dict[str, Any]

HUB = os.environ.get('HUB_URL', 'http://beacon')
STATE = os.environ.get('X_FEED_STATE', '/var/lib/x-feed/state.json')
CLAUDE = os.environ.get('X_FEED_CLAUDE') or os.path.expanduser('~/.local/bin/claude')
ACTOR = 'kaitoeasyapi~twitter-x-data-tweet-scraper-pay-per-result-cheapest'
RUN = f'https://api.apify.com/v2/acts/{ACTOR}/run-sync-get-dataset-items'
RUNS = 'https://api.apify.com/v2/actor-runs/'
USD_PER_POST = 0.00014   # free plan price per post (Apify store, checked 2026-12-01)
PER_QUERY = 20           # the actor's minimum and what a query returns
QUERY_CHARS = 450        # X search queries stay under ~500 characters
MAX_POSTS = 40           # what the wall rotates through
MAX_AGE_H = 48           # older posts leave the wall
MAX_JUDGED = 3000        # judged ids remembered, newest kept
CHUNK = 40               # posts per Haiku call
MAX_PENDING = 120        # unjudged posts kept for the next run, newest first
MAX_TEXT = 1000          # characters of a post kept (the wall shows five lines)
FAIL_RUNS = 4            # judge failing this many runs in a row fails the unit (its alarm)
# Apify's error types for an account that cannot pay for the run (docs.apify.com API errors)
NO_CREDIT = {'not-enough-usage-to-run-paid-actor', 'platform-feature-disabled'}

PROMPT = """You pick posts for a builder's TV wall. He runs a one-person software studio: AI agents, apps,
SaaS, client work. Keep a post only when it is about one of these:
- "ai": new AI model or tool releases from big labs AND niche ones (voice/TTS/speech models, small or local
  models, open weights, leaderboards), or something cool someone built or found out with LLMs or agents.
- "business": building in public, launching apps or SaaS, revenue and pricing numbers, getting first users,
  sales, client outreach, marketing that worked, the business of vibe coding and app making.
Business posts count as much as AI posts. Drop everything else, even from these accounts: sports, politics,
news, memes, jokes without substance, personal life, giveaways, replies that make no sense alone.

Posts (JSON):
{posts}

Answer with JSON only: {{"keep": [{{"id": "<post id>", "topic": "ai" | "business"}}]}}"""


def obj(x: Any) -> J:
    return cast(J, x) if isinstance(x, dict) else {}


def objs(x: Any) -> list[J]:
    return [obj(i) for i in cast(list[Any], x)] if isinstance(x, list) else []


def settings() -> J:
    return obj(CONFIG.get('xfeed'))


def secret(name: str) -> str:
    v = os.environ.get(name)
    if v:
        return v
    return subprocess.run(['secrets', 'get', name], capture_output=True, text=True, check=True).stdout.strip()


def load_state() -> J:
    try:
        with open(STATE, encoding='utf-8') as f:
            return obj(json.load(f))
    except FileNotFoundError:
        return {}


def save_state(state: J) -> None:
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


# ---------------------------------------------------------------- fetch

def queries(handles: list[str]) -> list[str]:
    """The accounts packed into as few X searches as fit QUERY_CHARS."""
    out: list[str] = []
    batch: list[str] = []
    tail = ' -filter:replies'
    for h in (h.strip().lstrip('@') for h in handles):
        if not re.fullmatch(r'[A-Za-z0-9_]{1,15}', h):
            continue
        trial = '(' + ' OR '.join(f'from:{x}' for x in [*batch, h]) + ')' + tail
        if batch and len(trial) > QUERY_CHARS:
            out.append('(' + ' OR '.join(f'from:{x}' for x in batch) + ')' + tail)
            batch = []
        batch.append(h)
    if batch:
        out.append('(' + ' OR '.join(f'from:{x}' for x in batch) + ')' + tail)
    # Every search returns (and costs) PER_QUERY posts however few accounts it has: spread them evenly.
    names = [h for q in out for h in re.findall(r'from:(\w+)', q)]
    n = len(out)
    even = ['(' + ' OR '.join(f'from:{x}' for x in names[i::n]) + ')' + tail for i in range(n)]
    return even if all(len(q) <= QUERY_CHARS for q in even) else out


class NoCredit(Exception):
    """Apify refused the run for money: the free plan's monthly credit is spent."""


class HttpError(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(f'answered {status}: {text}')
        self.status, self.text = status, text


class RunFailed(RuntimeError):
    """The scraper's run failed: what it said about it, else what Apify answered."""


def request(url: str, body: bytes | None, headers: dict[str, str], timeout: int) -> bytes:
    """One POST (a GET without a body) to one of the fixed https addresses here (Apify, the hub)."""
    u = urllib.parse.urlsplit(url)
    cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    conn = cls(u.hostname or '', u.port, timeout=timeout)
    try:
        conn.request('GET' if body is None else 'POST', u.path + ('?' + u.query if u.query else ''), body=body,
                     headers={'Content-Type': 'application/json', **headers})
        res = conn.getresponse()
        data = res.read()
        if not 200 <= res.status < 300:
            raise HttpError(res.status, data.decode('utf-8', 'replace')[:500])
        return data
    finally:
        conn.close()


def run_words(answer: str, token: str) -> str:
    """What the failed run said (Apify's answer only names the run), or '' when it can't be read."""
    m = re.search(r'run ID: (\w+)', answer)
    if not m:
        return ''
    try:
        got = json.loads(request(RUNS + m.group(1), None, {'Authorization': 'Bearer ' + token}, 30))
        return ' '.join(str(obj(obj(got).get('data')).get('statusMessage') or '').split())[:200]
    except (OSError, ValueError, HttpError, http.client.HTTPException):
        return ''


def run_actor(qs: list[str], token: str, max_usd: float) -> list[J]:
    body = json.dumps({'searchTerms': qs, 'queryType': 'Latest', 'maxItems': PER_QUERY}).encode()
    url = RUN + '?' + urllib.parse.urlencode({'timeout': 240, 'maxTotalChargeUsd': f'{max_usd:.3f}'})
    try:
        return objs(json.loads(request(url, body, {'Authorization': 'Bearer ' + token}, 300)))
    except HttpError as e:
        try:
            kind = str(obj(obj(json.loads(e.text)).get('error')).get('type') or '')
        except ValueError:
            kind = ''
        if e.status == 402 or kind in NO_CREDIT:
            raise NoCredit(f'Apify {e}') from e
        raise RunFailed(run_words(e.text, token) or f'Apify {e}') from e
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise RunFailed(f'Apify did not answer: {e}') from e


def when(s: Any) -> float | None:
    try:
        return datetime.datetime.strptime(str(s), '%a %b %d %H:%M:%S %z %Y').timestamp()
    except ValueError:
        return None


THUMBS = ('https://pbs.twimg.com/media/', 'https://pbs.twimg.com/ext_tw_video_thumb/',
          'https://pbs.twimg.com/amplify_video_thumb/', 'https://pbs.twimg.com/tweet_video_thumb/')


def photo(t: J) -> tuple[str | None, bool]:
    """The post's first picture and whether it is a video's still (the wall puts a play button on it)."""
    for m in objs(obj(t.get('extendedEntities')).get('media')) + objs(t.get('media')):
        u = m.get('media_url_https') or m.get('url')
        kind = m.get('type', 'photo')
        if isinstance(u, str) and u.startswith(THUMBS) and kind in ('photo', 'video', 'animated_gif'):
            return u, kind != 'photo'
    return None, False


def likes(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def count(v: Any) -> int | None:
    """A reply, repost or view count, or None when the row does not say (the wall then shows no number)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return max(int(v), 0)
    except (TypeError, ValueError):
        return None


def post_of(t: J, allowed: set[str]) -> J | None:
    """One actor row as the wall's post, or None (mock rows, retweets, accounts he did not pick, no date)."""
    if t.get('type') != 'tweet' or t.get('isRetweet'):
        return None
    a = obj(t.get('author'))
    handle = str(a.get('userName') or '')
    at = when(t.get('createdAt'))
    text = str(t.get('text') or '').strip()[:MAX_TEXT]
    if handle.lower() not in allowed or at is None or not text or not t.get('id'):
        return None
    avatar = a.get('profilePicture')
    pic, video = photo(t)
    return {'id': str(t['id']), 'url': str(t.get('url') or f'https://x.com/{handle}/status/{t["id"]}'),
            'text': text, 'name': str(a.get('name') or handle), 'handle': handle,
            'avatar': avatar.replace('_normal.', '_bigger.') if isinstance(avatar, str) else None,
            'photo': pic, 'video': video, 'verified': bool(a.get('isBlueVerified') or a.get('isVerified')),
            'at': at, 'likes': likes(t.get('likeCount')), 'replies': count(t.get('replyCount')),
            'reposts': count(t.get('retweetCount')), 'views': count(t.get('viewCount'))}


# ---------------------------------------------------------------- judge

def ask_haiku(prompt: str) -> J | None:
    """One Haiku answer as a JSON object, or None. Runs on his subscription like the hub's titles."""
    try:
        r = subprocess.run([CLAUDE, '-p', '--model', 'haiku', '--setting-sources', '', '--tools', '',
                            '--strict-mcp-config', '--no-chrome', '--output-format', 'json'],
                           capture_output=True, text=True, timeout=180, cwd=os.path.expanduser('~'),
                           input=prompt,  # stdin: a big batch would pass the 128 KiB argument limit
                           env={**os.environ, 'HOME': os.path.expanduser('~'), 'TASKS_HOOKS': '0'}, check=False)
        out = str(obj(json.loads(r.stdout)).get('result') or '')
        m = re.search(r'\{.*\}', out, re.S)
        return obj(json.loads(m.group(0))) if m else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def judge(posts: list[J], ask: Any = ask_haiku) -> dict[str, str | None] | None:
    """{post id: "ai" | "business" | None (dropped)} for every post, or None when the call failed."""
    if not posts:
        return {}
    listed = [{'id': p['id'], 'who': f"{p['name']} (@{p['handle']})", 'text': p['text'][:600]} for p in posts]
    answer = ask(PROMPT.format(posts=json.dumps(listed, ensure_ascii=False)))
    if answer is None or not isinstance(answer.get('keep'), list):
        return None
    keep = {str(k.get('id')): k.get('topic') for k in objs(answer['keep'])}
    return {p['id']: (keep[p['id']] if keep.get(p['id']) in ('ai', 'business') else None) for p in posts}


# ---------------------------------------------------------------- run

def merge(old: list[J], new: list[J], now: float) -> list[J]:
    """Kept posts, newest first, one per id, at most MAX_POSTS from the last MAX_AGE_H hours."""
    seen: dict[str, J] = {}
    for p in new + old:
        if p['id'] not in seen and now - float(p['at']) <= MAX_AGE_H * 3600:
            seen[p['id']] = p
    return sorted(seen.values(), key=lambda p: -float(p['at']))[:MAX_POSTS]


def step(state: J, rows: list[J], allowed: set[str], now: float, ask: Any = ask_haiku) -> J:
    """Judge the new rows CHUNK at a time and fold them into the state's posts. Returns the state.

    A chunk the judge fails stays pending (newest MAX_PENDING) for the next run; the others go through, so one
    bad post or a Haiku outage never blocks the rest for long. state['judge_fails'] counts runs in a row
    where a chunk failed."""
    judged: dict[str, str | None] = state.setdefault('judged', {})
    pending = {p['id']: p for p in objs(state.get('pending'))}
    for t in rows:
        p = post_of(t, allowed)
        if p and p['id'] not in judged:
            pending[p['id']] = p
    fresh = sorted((p for p in pending.values() if now - float(p['at']) <= MAX_AGE_H * 3600),
                   key=lambda p: -float(p['at']))[:MAX_PENDING]
    kept: list[J] = []
    left: list[J] = []
    for i in range(0, len(fresh), CHUNK):
        chunk = fresh[i:i + CHUNK]
        verdict = judge(chunk, ask)
        if verdict is None:
            left += chunk
            continue
        judged.update(verdict)
        kept += [{**p, 'topic': verdict[p['id']]} for p in chunk if verdict.get(p['id'])]
    if len(judged) > MAX_JUDGED:
        state['judged'] = dict(list(judged.items())[-MAX_JUDGED:])
    state['posts'] = merge(objs(state.get('posts')), kept, now)
    state['pending'] = left
    state['judge_fails'] = int(state.get('judge_fails') or 0) + 1 if left else 0
    state['error'] = f'could not sort {len(left)} new posts (Haiku); trying again next run' if left else None
    return state


def main(argv: list[str]) -> None:
    cfg = settings()
    handles = [str(h) for h in cast(list[Any], cfg.get('handles') or [])]
    allowed = {h.strip().lstrip('@').lower() for h in handles}
    cap = float(cfg.get('monthly_usd_cap') or 2.5)
    dry = '--dry' in argv
    state = load_state()
    now = time.time()
    month = time.strftime('%Y-%m')
    if state.get('month') != month:
        state['month'], state['spent_usd'] = month, 0.0
    status, failed = 'ok', ''
    rows: list[J] = []
    if not handles:
        status = 'no accounts set'
    else:
        qs = queries(handles)
        run_usd = len(qs) * PER_QUERY * USD_PER_POST * 1.5  # room for a page that runs over
        if float(state.get('spent_usd') or 0) + run_usd > cap:
            status = f'monthly cap of ${cap:.2f} reached; fetching again next month'
        else:
            try:
                token = secret('APIFY_TOKEN')
            except (OSError, subprocess.CalledProcessError):
                token = ''
            if not token:
                status = 'no Apify key yet (secrets set APIFY_TOKEN)'
            if token:
                # counted before the call: a run that times out may still have been charged up to run_usd
                spent = float(state.get('spent_usd') or 0)
                state['spent_usd'] = spent + run_usd
                save_state(state)
                try:
                    rows = run_actor(qs, token, run_usd)
                    state['spent_usd'] = spent + len(rows) * USD_PER_POST
                    state['fetched_at'] = now
                except NoCredit as e:
                    state['spent_usd'] = spent
                    status = 'waiting for Apify credit (the free plan renews monthly)'
                    print(e, file=sys.stderr)
                except RunFailed as e:  # the wall keeps its posts and says why no new ones come; the job still fails
                    status = failed = f'no new posts: {e}'
    state = step(state, rows, allowed, now)
    posts = objs(state.get('posts'))
    body: J = {'at': now, 'status': status, 'posts': posts, 'error': state.get('error'),
               'fetched_at': state.get('fetched_at'), 'spent_usd': round(float(state.get('spent_usd') or 0), 3),
               'cap_usd': cap}
    save_state(state)
    if dry:
        print(json.dumps(body, indent=1, ensure_ascii=False))
        return
    request(HUB + '/api/xfeed', json.dumps(body).encode(), {'Authorization': 'Bearer ' + secret('TASKS_TOKEN')}, 30)
    if failed:
        sys.exit(failed)
    if int(state.get('judge_fails') or 0) >= FAIL_RUNS:
        sys.exit(f"Haiku could not sort new posts {state['judge_fails']} runs in a row: {state.get('error')}")
    print(f"{len(rows)} fetched, {len(posts)} on the wall, ${body['spent_usd']:.2f} this month, status: {status}")


if __name__ == '__main__':
    main(sys.argv[1:])

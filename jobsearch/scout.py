#!/usr/bin/env python3
"""job-scout: every night, find job openings the person hasn't seen yet, let Claude rate the fit, send the good ones.

Three parts:
  1. Trigger: a timer at night (LinkedIn is asked slowly, see LINKEDIN_GAP, so the run takes hours).
  2. Work: fetch the boards named in the data folder's profile.toml (light, public JSON/HTML; LinkedIn slowly),
     then Claude (Sonnet, read-only, one run per BATCH openings, at most MAX_BATCHES a night) rates every new
     opening against the person's profile and rating rules. Two tracks: "dev" roles (rated first) and "nondev"
     local roles (a second kind of work the profile names).
  3. Check (plain code, no AI): only ids we fetched, link still answers, posted recently, not seen before, not a
     company already applied to (applications.md). Then one message through `notify` (Beacon's inbox, the
     phone), only if something is new. Silence = nothing new; a run that failed or never ran shows on /machines.

  scout.py                 normal run
  scout.py --seed          fetch everything and mark it seen, no Claude, no message (first install)
  scout.py --dry           do everything but send nothing and write no state (prints the message)
  scout.py --leave N       with --seed: leave the N newest StartupJobs openings unseen (to test a real run)
  JOB_SCOUT_LINKEDIN=0     skip LinkedIn (a daytime test must not spend the night's LinkedIn allowance)
State on the box: $SCOUT_DIR (default /var/lib/job-scout): seen.json, last-run.json, ratings.jsonl, source-fails.json.
Picks are also appended to scout/found.md in the data folder (jobsearch/data.py), which the Outreach page reads.
"""

import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data
import langfuse_log

DIR = os.environ.get('SCOUT_DIR', '/var/lib/job-scout')
ARGS = sys.argv[1:]
DRY, SEED = '--dry' in ARGS, '--seed' in ARGS
LEAVE = int(ARGS[ARGS.index('--leave') + 1]) if '--leave' in ARGS else 0
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
NOW = datetime.now(UTC)
SOFT = []  # problems that skip one item or query, not a whole source; counted like errors
BATCH = 30  # openings per Claude run (big files get read only in part)
MAX_BATCHES = 3  # Claude runs per night; what doesn't fit waits for the next night
BUDGET = 14400  # 4 h: seconds for the whole run; the service is killed at 5 h, and a kill loses the night's ratings
RATE_RESERVE = 45 * 60  # LinkedIn ad reading stops when less than this is left, so the Claude runs still fit
START = time.monotonic()
DEDUP_DAYS = 60  # same company + title within this window = the same opening (re-opened later = new)
MAX_AGE_DAYS = 21  # an opening older than this is not "new", even if we never saw it
NEVER = r'(?!)'  # a pattern that matches nothing: a filter the profile leaves out lets everything through

# ── the person's search, from profile.toml [search] (see examples/job-search/profile.toml) ───────────────
PROFILE = data.profile()
SEARCH = PROFILE.get('search') or {}
STARTUPJOBS_QUERIES = SEARCH.get('startupjobs') or []
ASHBY, GREENHOUSE = SEARCH.get('ashby') or [], SEARCH.get('greenhouse') or []
LEVER, BAMBOO = SEARCH.get('lever') or [], SEARCH.get('bamboo') or []
JOBSCZ_QUERIES = SEARCH.get('jobscz') or []
LOCAL = SEARCH.get('jobscz_local') or {}  # the "nondev" track: one town on jobs.cz, its own words and filter
WEBTRH_PAGES = SEARCH.get('webtrh') or []
LINKEDIN = [tuple(x) for x in SEARCH.get('linkedin') or []]  # (keywords, location, f_WT or "", track?)
TITLE_OK = re.compile(SEARCH.get('title_ok') or '.', re.I)  # big-company boards: titles that could be theirs
TITLE_NO = re.compile(SEARCH.get('title_no') or NEVER, re.I)
PLACE_OK = re.compile(SEARCH.get('place_ok') or '.', re.I)  # ... and places they could work from
NONDEV_NO = re.compile(SEARCH.get('nondev_no') or NEVER, re.I)  # local-track titles that are never theirs
NONDEV_SENIOR = re.compile(SEARCH.get('nondev_senior') or NEVER, re.I)  # needs years in the field ...
NONDEV_ENTRY = re.compile(SEARCH.get('nondev_entry') or NEVER, re.I)  # ... unless the title also says entry level
# LinkedIn blocks (429) when asked fast: the block on 2026-11-21 came from ~15 test calls in an hour, and calls a
# minute or 20 s apart got 429 too (2026-12-12/13). It limits calls per hour, not per night, so the run starts at
# night and every LinkedIn call (search page or ad) is LINKEDIN_GAP apart (~11 an hour); a 429 waits 3 gaps, once.
# Paid fallback if it still fails: Apify curious_coder/linkedin-jobs-scraper (~$0.001 per job, a paid Apify plan).
LINKEDIN_ON = os.environ.get('JOB_SCOUT_LINKEDIN', '1') != '0'
LINKEDIN_GAP = int(os.environ.get('LINKEDIN_GAP', '330'))  # ~11 an hour, a margin under the block
LINKEDIN_PAGES = 3  # a search whose page comes back full (10+ cards) gets its next page, up to this many
LI_BLOCKED = []  # set once LinkedIn still says 429 after the slow retry: no more LinkedIn calls tonight
# The search cards carry only title, company and place, so each new LinkedIn opening's full ad is read from the
# public guest page (no login): every new one, LINKEDIN_GAP apart, after all searches; the first 429 stops it.
# Requirements and pay sit at the end of an ad (past 1,600 characters in a tested one), so an ad keeps up to 3,000.
LINKEDIN_ADS = int(os.environ.get('LINKEDIN_ADS', '30'))
LINKEDIN_AD_CHARS = 3000
# The phone message, in the person's language (profile [notify] lang).
WORDS = {
    'cs': {
        'one': '1 nová pozice',
        'few': '{n} nové pozice',
        'many': '{n} nových pozic',
        'more': '+{n} dalších v scout/found.md',
        'broken': 'Zdroj nefunguje 3 noci po sobě: ',
    },
    'en': {
        'one': '1 new role',
        'few': '{n} new roles',
        'many': '{n} new roles',
        'more': '+{n} more in scout/found.md',
        'broken': 'A source failed 3 nights in a row: ',
    },
}
SAY = WORDS.get((PROFILE.get('notify') or {}).get('lang', 'en'), WORDS['en'])


def get(url, body=None, headers=None, tries=3, timeout=30):
    """GET (or POST json) with retry; the first run after a reboot can hit DNS before the network is up."""
    hdr = {'User-Agent': UA, 'Accept': 'application/json, text/html;q=0.9'}
    hdr.update(headers or {})
    raw = None
    if body is not None:
        raw = json.dumps(body).encode()
        hdr['Content-Type'] = 'application/json'
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=raw, headers=hdr), timeout=timeout) as r:  # noqa: S310  (https boards)
                answer = r.read().decode('utf-8', 'replace')
            data.keep_raw('scout', url, answer, body)
            return answer
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404, 405, 410) or i == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == tries - 1:
                raise
        time.sleep(5 * (i + 1))
    return ''


def wait_for_network():
    for _ in range(24):  # up to 2 minutes
        try:
            socket.getaddrinfo('back.startupjobs.cz', 443)
            return
        except OSError:
            time.sleep(5)
    sys.exit('job-scout: no DNS after 2 minutes')


def text(s, n=1500):
    s = html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))
    return re.sub(r'\s+', ' ', s).strip()[:n]


def cs(d):
    """StartupJobs text fields are {"cs": ..., "en": ...}; some offers have only one language."""
    return (d.get('cs') or d.get('en') or next(iter(d.values()), '')) if isinstance(d, dict) else (d or '')


def days_old(iso):
    try:
        t = datetime.fromisoformat(iso.replace('Z', '+00:00'))
        return (NOW - (t if t.tzinfo else t.replace(tzinfo=UTC))).days  # LinkedIn gives a bare date
    except (ValueError, AttributeError, TypeError):
        return None


def big_board_ok(title, place):
    return TITLE_OK.search(title) and not TITLE_NO.search(title) and PLACE_OK.search(place or '')


# ── fetchers: each returns dicts {key, source, company, title, place, url, posted, details} ─────────
def startupjobs(seen):
    ids = {}
    for q in STARTUPJOBS_QUERIES:
        for prefs in (None, ['remote']):
            payload = {'query': q} | ({'locationPreferences': prefs} if prefs else {})
            for page in (1, 2, 3):  # 20 per page, sorted by relevance, not date
                res = json.loads(get(f'https://back.startupjobs.cz/api/search-offers?page={page}', payload))
                members = res if isinstance(res, list) else res.get('member', [])  # plain JSON = list, JSON-LD = Collection
                for m in members:
                    ids[m['id']] = m
                time.sleep(0.5)
                if len(members) < 20:
                    break
    out = []
    for oid, m in sorted(ids.items(), reverse=True):
        key = f'sj:{oid}'
        if key in seen and not SEED:
            continue
        try:  # one odd offer must not stop the whole run
            item = startupjobs_item(oid, m)
        except Exception as e:
            SOFT.append(f'startupjobs offer {oid}: {e}')
            continue
        if item:
            out.append(item)
    return out


def startupjobs_item(oid, m):
    place = (
        ', '.join(cs(loc.get('name')) for loc in m.get('locations') or []) + ' | ' + ','.join(m.get('locationPreferences') or [])
    )
    item = {
        'key': f'sj:{oid}',
        'source': 'StartupJobs',
        'company': (m.get('company') or {}).get('name') or '?',
        'title': cs(m.get('name')),
        'place': place,
        'url': f"https://www.startupjobs.cz/nabidka/{oid}/{cs(m.get('slug'))}",
        'posted': None,
        'details': f"contracts {m.get('contracts')}, seniority {m.get('seniorities')}, salary {m.get('salary')}",
    }
    if not SEED:  # detail call only for openings we will actually rate
        d = json.loads(get(f'https://back.startupjobs.cz/api/offers/{oid}'))
        if d.get('state') != 'published':
            return None
        item['posted'] = d.get('publishedAt')
        item['details'] += ' | ' + text(cs(d.get('description')), 1200)
        time.sleep(0.3)
    return item


def ashby(slug):
    out = []
    for j in json.loads(get(f'https://api.ashbyhq.com/posting-api/job-board/{slug}')).get('jobs', []):
        place = ' '.join(
            [j.get('location') or '']
            + [s.get('location', '') for s in j.get('secondaryLocations') or []]
            + [j.get('workplaceType') or '']
        )
        if not j.get('isListed', True) or not big_board_ok(j['title'], place):
            continue
        out.append(
            {
                'key': f"ashby:{j['id']}",
                'source': f'{slug} careers',
                'company': slug.split('.')[0].title(),
                'title': j['title'],
                'place': place,
                'url': j['jobUrl'],
                'posted': j.get('publishedAt'),
                'details': f"{j.get('employmentType')} | " + text(j.get('descriptionHtml'), 2000),
            }
        )
    return out


def greenhouse(slug):
    out = []
    for j in json.loads(get(f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true')).get('jobs', []):
        place = (j.get('location') or {}).get('name', '')
        if not big_board_ok(j['title'], place):
            continue
        out.append(
            {
                'key': f"gh:{j['id']}",
                'source': f'{slug} careers',
                'company': slug.title(),
                'title': j['title'],
                'place': place,
                'url': j['absolute_url'],
                'posted': j.get('first_published') or j.get('updated_at'),
                'details': text(html.unescape(j.get('content') or ''), 2000),
            }
        )
    return out


def lever(slug):
    out = []
    for j in json.loads(get(f'https://api.lever.co/v0/postings/{slug}?mode=json')):
        place = ' '.join([(j.get('categories') or {}).get('location') or '', j.get('workplaceType') or ''])
        if not big_board_ok(j['text'], place):
            continue
        posted = datetime.fromtimestamp(j['createdAt'] / 1000, UTC).isoformat() if j.get('createdAt') else None
        out.append(
            {
                'key': f"lever:{j['id']}",
                'source': f'{slug} careers',
                'company': slug.title(),
                'title': j['text'],
                'place': place,
                'url': j['hostedUrl'],
                'posted': posted,
                'details': text(j.get('descriptionPlain'), 2000),
            }
        )
    return out


def bamboo(slug):
    out = []
    for j in json.loads(get(f'https://{slug}.bamboohr.com/careers/list')).get('result', []):
        loc = j.get('location') or {}
        place = ' '.join(filter(None, [loc.get('city'), loc.get('state'), 'remote' if j.get('isRemote') else '']))
        out.append(
            {
                'key': f"bamboo:{slug}:{j['id']}",
                'source': f'{slug} careers',
                'company': slug.title(),
                'title': j['jobOpeningName'],
                'place': place or 'see the ad',
                'url': f"https://{slug}.bamboohr.com/careers/{j['id']}",
                'posted': None,
                'details': f"{j.get('employmentStatusLabel')}, {j.get('departmentLabel')}",
            }
        )
    return out


def jobscz(queries=None, base='https://www.jobs.cz/prace/', skip=None, track='dev', extra=None):
    """jobs.cz search pages (HTML, first page of each query, ~30 cards). `base` and `extra` narrow the place."""
    out, skip = [], skip or TITLE_NO.search
    for q in JOBSCZ_QUERIES if queries is None else queries:
        page = get(base + '?' + urllib.parse.urlencode({'q[]': q} | (extra or {})))
        for card in page.split('class="SearchResultCard"')[1:]:
            item = jobscz_card(card, skip, track)
            if item:
                out.append(item)
        time.sleep(2)
    if not out:
        raise RuntimeError('0 cards parsed (markup changed?)')
    return out


def jobscz_card(card, skip, track):
    jid = re.search(r'data-jobad-id="(\d+)"', card)
    title = re.search(r'data-test-ad-title="([^"]+)"', card)
    if not jid or not title or skip(html.unescape(title.group(1))):
        return None
    comp = re.search(r'<span translate="no">(.*?)</span>', card, re.S)
    place = re.search(r'data-test="serp-locality"[^>]*>(.*?)</li>', card, re.S)
    tags = ' · '.join(
        t
        for t in (text(x) for x in re.findall(r'class="Tag[^"]*"\s*>(.*?)</span>', card, re.S))
        if re.search(r'[a-zá-ž]{3}', t, re.I)
    )
    status = re.search(r'SearchResultCard__status[^>]*>(.*?)</div>', card, re.S)
    return {
        'key': f'jobscz:{jid.group(1)}',
        'source': 'jobs.cz',
        'company': text(comp.group(1)) if comp else '?',
        'title': html.unescape(title.group(1)),
        'place': (text(place.group(1)) if place else '') + ' | ' + tags,
        'url': f'https://www.jobs.cz/rpd/{jid.group(1)}/',
        'posted': None,
        'track': track,
        'details': f"jobs.cz card only. Status: {text(status.group(1)) if status else ''}. Tags: {tags}",
    }


def jobscz_local():
    """The non-dev track: jobs.cz in one town only (radius 0 keeps out the towns around it), its own filter."""
    return jobscz(
        LOCAL.get('queries') or [],
        LOCAL.get('base', 'https://www.jobs.cz/prace/'),
        nondev_skip,
        'nondev',
        {'locality[radius]': str(LOCAL.get('radius', '0'))},
    )


def nondev_skip(title):
    return bool(NONDEV_NO.search(title) or (NONDEV_SENIOR.search(title) and not NONDEV_ENTRY.search(title)))


def webtrh():
    """Webtrh: project demands (freelance, IČO) and job posts, first page of each."""
    out = []
    for url in WEBTRH_PAGES:
        page = get(url)
        for box in page.split('class="inquiry-box')[1:]:
            item = webtrh_box(box)
            if item:
                out.append(item)
        time.sleep(2)
    if WEBTRH_PAGES and not out:
        raise RuntimeError('0 cards parsed (markup changed?)')
    return out


def webtrh_box(box):
    link = re.search(r'href="(https://webtrh\.cz/(?:poptavka|prace)/([a-z0-9-]+)/)"', box)
    title = re.search(r'class="title">\s*<span>(.*?)</span>', box, re.S)
    if not link or not title:
        return None
    meta = re.search(r'class="meta">(.*?)</div>\s*</a>', box, re.S)
    created = re.search(r'class="created">(.*?)</div>', box, re.S)
    age = text(created.group(1)) if created else ''
    n = re.search(r'před (\d+) (dn|den)', age)
    if n and int(n.group(1)) > MAX_AGE_DAYS:
        return None
    return {
        'key': f'webtrh:{link.group(2)}',
        'source': 'Webtrh',
        'company': 'Webtrh ' + ('poptávka' if '/poptavka/' in link.group(1) else 'práce'),
        'title': text(title.group(1)),
        'place': 'CZ, see text',
        'url': link.group(1),
        'posted': None,
        'details': f"{text(meta.group(1)) if meta else ''}. Added: {age}. Webtrh is a Czech freelance marketplace: "
        'a poptávka is a one-off project for an IČO supplier.',
    }


def linkedin_page(kw, loc, wt, start):
    """One search page, with one slow retry on a block; None when it failed (logged in SOFT)."""
    q = {'keywords': kw, 'location': loc, 'f_TPR': 'r86400', 'start': str(start)} | ({'f_WT': wt} if wt else {})
    url = 'https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?' + urllib.parse.urlencode(q)
    for attempt in (1, 2):
        try:
            return get(url, tries=1, headers={'Accept-Language': 'cs-CZ,cs;q=0.9,en;q=0.8'})
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                SOFT.append(f'linkedin {kw}/{loc}: {e}')
                if e.code == 429:
                    LI_BLOCKED.append(kw)
                return None
            time.sleep(3 * LINKEDIN_GAP)  # blocked: back off once, then give up on this search for today
        except Exception as e:
            SOFT.append(f'linkedin {kw}/{loc}: {e}')
            return None
    return None


def linkedin_cards(page):
    """(job id, card html) for every card on a search page."""
    return [(c.split('"', 1)[0], c) for c in page.split('data-entity-urn="urn:li:jobPosting:')[1:]]


def linkedin_card(jid, card, loc, wt, track, skip):
    title = (
        text(re.search(r'base-search-card__title">(.*?)</h3>', card, re.S).group(1)) if 'base-search-card__title' in card else ''
    )
    comp = re.search(r'base-search-card__subtitle">(.*?)</h4>', card, re.S)
    place = re.search(r'job-search-card__location">(.*?)</span>', card, re.S)
    posted = re.search(r'datetime="([^"]+)"', card)
    if not title or skip(title):
        return None
    return {
        'key': f'li:{jid}',
        'source': 'LinkedIn',
        'company': text(comp.group(1)) if comp else '?',
        'title': title,
        'place': (text(place.group(1)) if place else loc) + (' | remote filter' if wt == '2' else ''),
        'url': f'https://www.linkedin.com/jobs/view/{jid}',
        'posted': posted.group(1) if posted else None,
        'track': track,
        'details': '(LinkedIn card only: title, company, place)',
    }


def linkedin():
    """Slow watcher: last 24 h only, LINKEDIN_GAP between calls (home IP); a full page gets its next page."""
    out, calls = [], 0
    if not LINKEDIN_ON:
        return out
    for kw, loc, wt, *rest in LINKEDIN:
        if LI_BLOCKED:
            SOFT.append(f'linkedin {kw}/{loc}: skipped, blocked earlier tonight')
            continue
        track = rest[0] if rest else 'dev'
        skip = nondev_skip if track == 'nondev' else TITLE_NO.search
        start = 0
        for _ in range(LINKEDIN_PAGES):
            if calls:
                time.sleep(LINKEDIN_GAP)
            calls += 1
            page = linkedin_page(kw, loc, wt, start)
            cards = linkedin_cards(page) if page else []
            out += [x for x in (linkedin_card(jid, c, loc, wt, track, skip) for jid, c in cards) if x]
            if len(cards) < 10:
                break  # a short page is the last one
            start += len(cards)
    return out


def linkedin_ad_text(page, n=LINKEDIN_AD_CHARS):
    """The ad body from a LinkedIn guest job page ("" when the page has none)."""
    m = re.search(r'show-more-less-html__markup[^>]*>(.*?)</div>', page, re.S)
    return text(m.group(1), n) if m else ''


def linkedin_ads(items):
    """Put the full ad into each LinkedIn opening's details, within the caps above."""
    todo = [i for i in items if i['source'] == 'LinkedIn']
    if todo and LI_BLOCKED:
        print(f'linkedin-ad: blocked during the searches, {len(todo)} rated from the card only')
        return
    empty = 0
    for n, i in enumerate(todo):
        if n >= LINKEDIN_ADS:
            print(f'linkedin-ad: cap {LINKEDIN_ADS} reached, {len(todo) - n} rated from the card only')  # a cap, not a failure
            return
        if BUDGET - (time.monotonic() - START) < RATE_RESERVE + LINKEDIN_GAP + 30:  # the sleep and the get below
            print(f'linkedin-ad: out of time, {len(todo) - n} rated from the card only')
            return
        time.sleep(LINKEDIN_GAP)  # the searches just called LinkedIn too
        got = linkedin_ad(i)
        if got is None:
            return  # blocked: the rest keep the card only; tomorrow's searches must not inherit a block
        empty += got == ''
    if todo and empty == len(todo[:LINKEDIN_ADS]):
        SOFT.append(f'linkedin-ad: no ad text on any of {empty} pages (page layout changed?)')


def linkedin_ad(i):
    """Read one ad into i['details']: the ad text, '' for a page with none, 'skip' for an error, None when blocked."""
    try:
        ad = linkedin_ad_text(
            get(
                'https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/' + i['key'][3:],
                tries=1,
                headers={'Accept-Language': 'cs-CZ,cs;q=0.9,en;q=0.8'},
            )
        )
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):  # the ad closed since the search: normal, not a broken source
            print(f"linkedin-ad {i['url']}: {e}")
            return 'skip'
        SOFT.append(f"linkedin-ad {i['url']}: {e}")
        return None if e.code == 429 else 'skip'
    except Exception as e:
        SOFT.append(f"linkedin-ad {i['url']}: {e}")
        return 'skip'
    if ad:
        i['details'] = 'LinkedIn | AD: ' + ad
    else:  # one odd page is not a broken source; every ad empty is (LinkedIn changed its page)
        print(f"linkedin-ad {i['url']}: no ad text on the page")
    return ad


# ── the check: plain code ────────────────────────────────────────────────────────────────────────────
def norm(s):
    return re.sub(r'[\W_]+', '', (s or '').lower())


def dedup_key(i):
    """Same role on two boards. Only with a real company name (Webtrh has none, some cards show '?')."""
    if i['source'] == 'Webtrh' or norm(i['company']) in ('', '?'):
        return None
    return (
        'dedup:' + norm(re.sub(r'\b(s\.r\.o\.|a\.s\.|inc\.?|ltd\.?|gmbh)', '', i['company'], flags=re.I)) + '|' + norm(i['title'])
    )


def fresh(seen, key):
    d = seen.get(key) if key else None
    return bool(d) and (NOW.date() - datetime.fromisoformat(d).date()).days <= DEDUP_DAYS


def mark(seen, i):
    seen[i['key']] = NOW.date().isoformat()
    if dedup_key(i):
        seen[dedup_key(i)] = NOW.date().isoformat()


def save_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=0, ensure_ascii=False)
    os.replace(tmp, path)  # a kill mid-write never leaves a broken file


def applied_companies():
    """Companies in applications.md (| date | company | ...), so the scout never offers one twice."""
    try:
        with open(data.path('applications.md'), encoding='utf-8') as f:
            rows = f.read().splitlines()
    except OSError:
        return set()
    names = set()
    for r in rows:
        cells = [c.strip() for c in r.split('|')]
        if len(cells) > 3 and re.match(r'\d{4}-\d\d-\d\d', cells[1]):
            names.add(norm(cells[2].split('(')[0]))
    return {n for n in names if len(n) >= 4}  # a short name would match too many companies


def alive(url):
    if 'linkedin.com' in url:
        return True  # LinkedIn blocks HEAD from scripts; the 24 h filter is the freshness check there
    try:
        get(url, tries=2, timeout=20)
        return True
    except Exception:
        return False


def prompt_for(path):
    """The rating prompt: the person (profile [person] about) and their rules (rating_rules), then the format."""
    person = PROFILE.get('person') or {}
    rules = person.get('rating_rules', '').strip()
    scale = 'Rate EVERY opening 1-5 for them: 5 = apply today, 4 = good, worth a look, 3 = maybe, 2 = weak, 1 = no.\n'
    scale = '' if '5 =' in rules else scale  # the person's rules may bring their own scale
    return f"""You screen job openings for one person. Read {path} (a JSON list of openings).

Who they are and what they want:
{person.get('about', '').strip()}

{rules}
{scale}For each opening with score 4 or 5 write `why`: ONE short line in {person.get('why_language', 'English')} (max 110
characters), plain spoken words, the concrete reason (remote? pay? what the work is), no hype. Also `pay` = the pay if
the text says it, else "".
Read the WHOLE file (page through it with offset if it is long) and return a rating for every id.
Print ONLY a JSON array, nothing else: [{{"id": 0, "score": 4, "why": "...", "pay": "..."}}, ...]"""


def rate(items, timeout=1800):
    """One Claude run rates one batch. It only reads; it returns ratings by id, never links."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'openings.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(
                [
                    {
                        'id': i,
                        'track': it.get('track', 'dev'),
                        **{k: it[k] for k in ('company', 'title', 'place', 'posted', 'details')},
                    }
                    for i, it in enumerate(items)
                ],
                f,
                ensure_ascii=False,
                indent=1,
            )
        prompt = prompt_for(path)
        claude = shutil.which('claude') or os.path.expanduser('~/.local/bin/claude')  # ssh/systemd PATH lacks ~/.local/bin
        start = datetime.now(UTC)
        r = subprocess.run(
            [
                claude,
                '-p',
                '--name',
                'Job scout rating',
                '--model',
                'sonnet',
                '--permission-mode',
                'default',
                '--output-format',
                'json',
                '--allowedTools',
                'Read',
                '--',
                prompt,
            ],
            cwd=tmp,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    try:  # --output-format json: the answer plus tokens and cost, for the Langfuse log
        out = json.loads(r.stdout)
        answer = str(out.get('result') or '')
    except ValueError:
        out, answer = {}, r.stdout
    LAST_CALL.clear()
    LAST_CALL.update(
        prompt=prompt,
        answer=answer,
        model='claude-sonnet (claude -p)',
        start=start.isoformat(),
        end=datetime.now(UTC).isoformat(),
        cost=out.get('total_cost_usd'),
        session=out.get('session_id', ''),
        usage=usage_of(out.get('usage') or {}),
    )
    m = re.search(r'\[\s*\{.*\}\s*\]', answer, re.S)
    if r.returncode != 0 or not m:
        raise RuntimeError(f'Claude run failed (exit {r.returncode}): {r.stderr[-500:] or answer[-500:]}')
    return json.loads(m.group(0))


LAST_CALL = {}  # the last rating call: prompt, answer, tokens, cost (for the Langfuse log)


def usage_of(u):
    """Claude's usage block in Langfuse's terms (cache reads and writes count as input)."""
    inp = sum(int(u.get(k) or 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
    out = int(u.get('output_tokens') or 0)
    return {'input': inp, 'output': out, 'total': inp + out, 'unit': 'TOKENS'} if inp or out else None


def keep_ratings(openings, ratings):
    """Every rating, the hidden 1-3s too, kept raw on this box (the Langfuse free plan shows 30 days only)."""
    by_id = {r.get('id'): r for r in ratings if isinstance(r, dict)}
    with open(os.path.join(DIR, 'ratings.jsonl'), 'a', encoding='utf-8') as f:
        for i, o in enumerate(openings):
            r = by_id.get(i, {})
            f.write(
                json.dumps(
                    {
                        'at': NOW.isoformat(timespec='seconds'),
                        'key': o.get('key'),
                        'source': o.get('source'),
                        'track': o.get('track', 'dev'),
                        'company': o.get('company'),
                        'title': o.get('title'),
                        'place': o.get('place'),
                        'url': o.get('url'),
                        'score': r.get('score'),
                        'why': r.get('why', ''),
                        'pay': r.get('pay', ''),
                    },
                    ensure_ascii=False,
                )
                + '\n'
            )


# ── the run ──────────────────────────────────────────────────────────────────────────────────────────
def sources(seen):
    """(name, fetch) for every source, the local non-dev track last: dev roles are rated first."""
    out = [('startupjobs', lambda: startupjobs(seen))]
    out += [(s, lambda s=s: ashby(s)) for s in ASHBY] + [(s, lambda s=s: greenhouse(s)) for s in GREENHOUSE]
    out += [(s, lambda s=s: lever(s)) for s in LEVER] + [(s, lambda s=s: bamboo(s)) for s in BAMBOO]
    out += [('jobs.cz', jobscz)] if JOBSCZ_QUERIES else []
    out += [('webtrh', webtrh), ('linkedin', linkedin)]
    if LOCAL.get('queries'):
        out.append(('jobs.cz-local', jobscz_local))
    return out


def fetch_all(seen):
    items, errors = [], []
    for name, fn in sources(seen):
        try:
            items += fn()
        except Exception as e:
            errors.append(f'{name}: {e}')
    if 'startupjobs' in ' '.join(errors):
        sys.exit(f'job-scout: main source failed: {errors}')  # without StartupJobs the run is worthless
    return items, errors


def seed(seen, seen_path, items, errors):
    sj = sorted((i for i in items if i['key'].startswith('sj:')), key=lambda i: -int(i['key'][3:]))
    left = {i['key'] for i in sj[:LEAVE]}
    for i in items:
        if i['key'] not in left:
            mark(seen, i)
    if not DRY:
        save_json(seen_path, seen)
    print(f'seeded {len(seen)} keys from {len(items)} openings, left {len(left)} unseen; errors: {errors}')


def new_openings(items, seen):
    """The openings worth rating tonight: unseen, not a repost, not too old, not a firm already applied to."""
    applied = applied_companies()
    new, dup = [], set()
    for i in items:
        d = dedup_key(i)
        age = days_old(i['posted']) if i['posted'] else None
        if (
            i['key'] in seen
            or i['key'] in dup
            or fresh(seen, d)
            or (d and d in dup)
            or any(norm(i['company']).startswith(a) for a in applied)
        ):
            continue
        if age is not None and age > MAX_AGE_DAYS:
            seen[i['key']] = NOW.date().isoformat()  # old opening we just never saw: remember, don't rate
            continue
        dup.update(k for k in (i['key'], d) if k)  # the same ad comes back from several queries
        new.append(i)
    return new


def read_ads(new):
    """Card-only sources: read the ad itself so Claude sees stack, remote and pay."""
    for i in new:
        if i['source'] in ('jobs.cz', 'Webtrh'):
            try:
                body = text(get(i['url'], tries=2), 200000)
                at = body.find(i['title'][:40])
                i['details'] += ' | AD: ' + body[max(0, at) : max(0, at) + 1500]
                time.sleep(1)
            except Exception as e:
                SOFT.append(f"{i['source']} ad {i['url']}: {e}")
    linkedin_ads(new)


def log_batch(batch, ratings, no):
    try:
        keep_ratings(batch, ratings)
    except OSError as e:
        SOFT.append(f'ratings.jsonl: {e}')
    try:
        why = langfuse_log.log_batch(batch, ratings, dict(LAST_CALL), no)
        if why:
            SOFT.append(f'Langfuse: {why}')
    except Exception as e:
        SOFT.append(f'Langfuse: {e}')


def rate_all(new):
    """Rate in batches; returns (picks, rated ids)."""
    picks, rated = [], set()
    for start in range(0, len(new), BATCH):
        left = BUDGET - (time.monotonic() - START)
        if start and left < 300:
            SOFT.append(f'rating batch {start // BATCH + 1}: out of time, {len(new) - start} openings wait for tomorrow')
            break
        try:
            ratings = rate(new[start : start + BATCH], timeout=max(300, min(1800, int(left))))
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:  # ValueError: broken JSON
            if start == 0:
                sys.exit(f'job-scout: {e}')
            SOFT.append(f'rating batch {start // BATCH + 1}: {e}')  # keep what the earlier batches rated
            break
        if not DRY:
            log_batch(new[start : start + BATCH], ratings, start // BATCH + 1)
        for r in ratings:
            try:  # the check: only ids we gave it, a real score
                rid, score = start + int(r['id']), max(1, min(5, int(float(r.get('score', 0)))))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if not start <= rid < min(start + BATCH, len(new)):
                continue
            rated.add(rid)
            if DRY:
                print(f"  {score}/5 {new[rid]['source']}: {new[rid]['company'][:30]} | {new[rid]['title'][:60]}", file=sys.stderr)
            if score >= 4 and alive(new[rid]['url']):
                picks.append(new[rid] | {'score': score, 'why': str(r.get('why') or '')[:140], 'pay': str(r.get('pay') or '')})
    picks.sort(key=lambda p: -p['score'])
    return picks, rated


def message(picks):
    """The phone message: line 1 is all a lock screen shows, so it names the count and the best one."""
    if not picks:
        return ''
    dash = str.maketrans({'\u2013': '-', '\u2014': '-'})  # en and em dashes read as AI text
    lines = [
        (
            f"{'⭐' * p['score']} {p['company']}: {p['title']}"
            + (f" · {p['pay']}" if p['pay'] else '')
            + f"\n{p['why']}\n{p['url']}"
        ).translate(dash)
        for p in picks[:10]
    ]
    n = len(picks)
    head = SAY['one'] if n == 1 else (SAY['few'] if n < 5 else SAY['many']).format(n=n)
    top = f"{picks[0]['company']}, {picks[0]['title']}"[:60].translate(dash)
    msg = (f'💼 {head}: {top}\n\n' + '\n\n'.join(lines))[:3800]
    if n > 10:
        msg += '\n\n' + SAY['more'].format(n=n - 10)
    return msg


def write_found(picks):
    """Append tonight's picks to scout/found.md in the data folder (the Outreach page reads it)."""
    found = data.path('scout', 'found.md')
    if data.inside_repo(found):
        raise SystemExit(f'job-scout: {found} is inside the code repo; set JOB_SEARCH_DATA to the data folder')
    os.makedirs(os.path.dirname(found), exist_ok=True)
    with open(found, 'a', encoding='utf-8') as f:
        f.write(
            f'\n## {NOW.date()}\n\n'
            + '\n'.join(
                f"- {p['score']}/5 {p['company']}: {p['title']} ({p['place'][:60]}) {p['pay']} - {p['why']} {p['url']}"
                for p in picks
            )
            + '\n'
        )


def main():
    if not data.folder() or not os.path.isfile(data.path('profile.toml')):
        sys.exit('job-scout: no profile.toml in the data folder (JOB_SEARCH_DATA or settings job_search.data)')
    os.makedirs(DIR, exist_ok=True)
    seen_path = os.path.join(DIR, 'seen.json')
    seen = {}
    if os.path.exists(seen_path):
        with open(seen_path, encoding='utf-8') as f:
            seen = json.load(f)
    if not seen and not SEED:
        sys.exit('job-scout: no seen.json yet; run `scout.py --seed` once first (else every opening is "new")')
    wait_for_network()
    items, errors = fetch_all(seen)
    if SEED:
        seed(seen, seen_path, items, errors)
        return
    new = new_openings(items, seen)
    waiting = max(0, len(new) - BATCH * MAX_BATCHES)
    new = new[: BATCH * MAX_BATCHES]
    read_ads(new)
    picks, rated = rate_all(new)
    msg = message(picks)
    errors += SOFT
    summary = {
        'at': NOW.isoformat(timespec='seconds'),
        'fetched': len(items),
        'new': len(new),
        'rated': len(rated),
        'waiting': waiting,
        'picks': len(picks),
        'errors': errors,
    }
    print(json.dumps(summary, ensure_ascii=False))
    if DRY:
        print(msg or '(nothing to send)')
        return
    # Order matters: log + mark seen first, then send, so a crash later never sends the same picks twice.
    if picks:
        write_found(picks)
    for idx in rated:  # only what Claude really rated; the rest is tried again next night
        mark(seen, new[idx])
    save_json(seen_path, seen)
    save_json(os.path.join(DIR, 'last-run.json'), summary)
    alarm_on_broken_sources(errors)
    if msg:
        subprocess.run(['notify', '--from', '💼 Job scout', msg], check=True, timeout=120)
        why = data.commit(['scout/found.md'], f'job-scout: {len(picks)} new roles {NOW.date()}')
        if why:
            print(f'job-scout: {why}', file=sys.stderr)


def alarm_on_broken_sources(errors):
    """A source failing 3 runs in a row gets one message; silence would look like 'nothing new'."""
    path = os.path.join(DIR, 'source-fails.json')
    fails = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            fails = json.load(f)
    now_bad = {e.split(':')[0].split(' ')[0] for e in errors}  # "linkedin react/Czechia: 429" -> "linkedin"
    fails = {s: fails.get(s, 0) + 1 for s in now_bad}
    save_json(path, fails)
    hit = sorted(s for s, n in fails.items() if n == 3)
    if hit and not DRY:
        subprocess.run(['notify', '--from', '💼 Job scout', SAY['broken'] + ', '.join(hit)], timeout=120, check=False)


if __name__ == '__main__':
    main()

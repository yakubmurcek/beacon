#!/usr/bin/env python3
"""ad-check: every morning, open every job ad we track and record whether it is still open, so no mail goes
out for a role that is gone. Also records the date each ad was posted, where the page or board shows it.

Reads the ads from the data folder (jobsearch/data.py): the roles scans (roles-*.md), the nightly scout
(scout/found.md), the firm lists named in profile.toml [[cards.firm_lists]] (their openings) and the AI ratings
(ai-levels.json). Writes ads-live.json there:
  {url: {state: open|closed|check, why, posted, checked, closed_since}}
  open = the ad answers; closed = 404/410, the board says it is closed, or the text says so;
  check = could not tell (blocked, error, redirected elsewhere).
Plain HTTP, no AI, about one request per ad with a pause. Runs as a morning timer; exits non-zero when most ads
could not be read.

  adcheck.py          check, write ads-live.json, commit and push it (when the data folder is a git checkout)
  adcheck.py --dry    check and print, write nothing
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data

DRY = '--dry' in sys.argv[1:]
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
TODAY = datetime.now(UTC).date().isoformat()
PAUSE = 1.5  # seconds between requests: a light watcher, not a crawler
CLOSED_TEXT = re.compile(
    r'no longer accepting applications|this job is no longer available|job (?:has been|is) closed|'
    r'position (?:has been )?filled|již není aktivní|nabídka (?:již )?(?:není|byla ukončena)|'
    r'pozice (?:byla )?obsazena|inzerát (?:byl )?(?:ukončen|stažen)',
    re.I,
)
POSTED = [
    r'"datePosted"\s*:\s*"(\d{4}-\d{2}-\d{2})',
    r'"publishedAt"\s*:\s*"(\d{4}-\d{2}-\d{2})',
    r'"published(?:_at|Date)?"\s*:\s*"(\d{4}-\d{2}-\d{2})',
    r'"validFrom"\s*:\s*"(\d{4}-\d{2}-\d{2})',
]
CZ_DATE = re.compile(r'zveřejněno\s+(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})', re.I)


def read(rel):
    try:
        with open(data.path(rel), encoding='utf8') as f:
            return f.read()
    except OSError:
        return ''


def ads():
    """Every ad url we track, with a posted date our own notes already know (a Czech firm list's titles may say
    'zveřejněno D.M.YYYY')."""
    out = {}

    def add(url, hint=''):
        url = url.strip().rstrip('.,)>')
        if url.startswith('http'):
            out.setdefault(url, hint)
            out[url] = out[url] or hint

    for name in sorted(os.listdir(data.folder())):
        if re.match(r'roles-.*\.md$', name):
            for line in read(name).splitlines():
                if line.lstrip('-* ').lower().startswith('apply'):
                    for u in re.findall(r'https?://\S+', line):
                        add(u)
    for u in re.findall(r'https?://\S+', read('scout/found.md')):
        add(u)
    for lst in (data.profile().get('cards') or {}).get('firm_lists') or []:
        try:
            for f in json.loads(read(lst['path']) or '{}').get('firms', []):
                for o in f.get('openings') or []:
                    m = CZ_DATE.search(o.get('title', ''))
                    add(o.get('url', ''), f'{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}' if m else '')
        except ValueError:
            pass
    try:
        for u in json.loads(read('ai-levels.json') or '{}').get('levels', {}):
            add(u)
    except ValueError:
        pass
    return out


def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'cs,en;q=0.8'})  # noqa: S310
    with urllib.request.urlopen(req, timeout=25) as r:  # noqa: S310  (the ads' own https pages)
        status, final, page = r.status, r.geturl(), r.read(2_000_000).decode('utf8', 'replace')
    data.keep_raw('ad-check', url, page)
    return status, final, page


def same_page(a, b):
    """Did a redirect keep us on the same ad? Same path, the ad's id or slug still in the address, or the board's
    other front end (jobs.cz -> beta.jobs.cz / firm.jobs.cz). A jump to the home page or another page = can't tell."""
    pa, pb = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)

    def host(p):
        return p.netloc.lower().removeprefix('www.')

    if host(pa) == host(pb) and pa.path.rstrip('/') == pb.path.rstrip('/'):
        return True
    slug = pa.path.rstrip('/').rsplit('/', 1)[-1]
    if any(t in b for t in [slug] * (len(slug) >= 6) + re.findall(r'\d{6,}', a)):
        return True

    def base(p):
        return '.'.join(host(p).split('.')[-2:])

    return host(pa) != host(pb) and base(pa) == base(pb) and pb.path.strip('/') != ''


def check(url):
    """(state, why, posted) for one ad."""
    m = re.search(r'startupjobs\.cz/nabidka/(\d+)', url)
    try:
        if m:
            d = json.loads(get(f'https://back.startupjobs.cz/api/offers/{m[1]}')[2])
            posted = (d.get('publishedAt') or '')[:10]
            return (
                ('open', '', posted)
                if d.get('state') == 'published'
                else ('closed', f"StartupJobs says {d.get('state')}", posted)
            )
        _status, final, page = get(url)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return 'closed', f'the ad page is gone ({e.code})', ''
        return 'check', f'the site answered {e.code}', ''
    except Exception as e:  # network, timeout, bad JSON: try again tomorrow
        return 'check', f'could not read it ({type(e).__name__})', ''
    posted = next((x[1] for x in (re.search(p, page) for p in POSTED) if x), '')
    if CLOSED_TEXT.search(page):
        return 'closed', 'the page says the ad is closed', posted
    if not same_page(url, final) and '#' not in url:
        return 'check', f'now leads to {final[:120]}', posted
    return 'open', '', posted


def main():
    if not data.folder() or not os.path.isdir(data.folder()):
        sys.exit('ad-check: no data folder (JOB_SEARCH_DATA or settings job_search.data)')
    try:
        old = json.loads(read('ads-live.json') or '{}').get('ads', {})
    except ValueError:
        old = {}
    known = ads()
    result = {}
    for i, (url, hint) in enumerate(known.items()):
        state, why, posted = check(url)
        was = old.get(url, {})
        result[url] = {
            'state': state,
            'why': why,
            'posted': posted or hint or was.get('posted', ''),
            'checked': TODAY,
            'closed_since': (was.get('closed_since') or TODAY) if state == 'closed' else '',
        }
        print(f'{state:6} {result[url]["posted"] or "-":10} {url[:100]}  {why}', flush=True)
        if i < len(known) - 1:
            time.sleep(PAUSE)
    unread = sum(1 for x in result.values() if x['state'] == 'check' and x['why'].startswith('could not'))
    summary = {s: sum(1 for x in result.values() if x['state'] == s) for s in ('open', 'closed', 'check')}
    print(f'ad-check: {len(result)} ads, {summary}', flush=True)
    if not DRY and result:
        out = data.path('ads-live.json')
        if data.inside_repo(out):
            print(f'ad-check: {out} is inside the code repo; set JOB_SEARCH_DATA to the data folder', file=sys.stderr)
            return 1
        with open(out, 'w', encoding='utf8') as f:
            json.dump(
                {
                    'about': 'Written daily by jobsearch/adcheck.py: is each tracked job ad still open, and when was it posted.',
                    'checked': TODAY,
                    'ads': result,
                },
                f,
                ensure_ascii=False,
                indent=1,
            )
            f.write('\n')
        why = data.commit(['ads-live.json'], f"ad-check: {summary['open']} open, {summary['closed']} closed {TODAY}")
        if why:
            print(f'ad-check: {why}', file=sys.stderr)  # the file is written; the next run pushes it
    if result and unread > len(result) / 2:
        print(f'ad-check: {unread} of {len(result)} ads could not be read', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

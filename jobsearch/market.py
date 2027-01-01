#!/usr/bin/env python3
"""job-market: every night, keep the state's open data on the Czech job market, raw, so pay and demand can be
compared over time. The files are replaced or dropped at the source; a day not kept is a day lost.

Sources (the ministry's open data, free, no key, a handful of requests a night):
  every open vacancy in the country, with employer, occupation code, town and pay        a full file, one a day
  what changed in them that day (added, edited, withdrawn)    one file a day, since 2024-10-31
  pay by occupation and region (the state's survey, once a year)                         kept again when it changes
Writes under $JOB_MARKET_DATA/raw (never this repo: the files hold employers' contact people):
  mpsv/full/volna-mista-DATE.json.gz, mpsv/daily/volna-mista-prirustek-DATE.json.gz, mpsv/other/rscp-DATE.json
and $JOB_MARKET_DATA/last-run.json. The full file is named by the day it was published, about 01:00, so it holds the
state at the end of the day before; for a change file trust each record's datumZmeny, the source has named them both
ways. A missed change file is caught up later, a missed full file is not (the source keeps only the last one).
A download lands under its name only once it is whole and holds vacancies.
The boards' own pages are kept beside them (boards/, data.keep_raw) as the scout and the ad check read them.
Then pay.py makes the small summary the page draws (market/summary.json in the job-search data folder).
No AI. Exits non-zero when a source failed, the disk is nearly full, or a day is missing that should be here by now:
the night's full file (the source keeps only the last one), or every change file for longer than the source ever skips.
A single day the source never listed is its own gap: said in the log and last-run.json ("gap"), no alarm.

  market.py           fetch what is missing
  market.py --dry     say what would be fetched
"""

import email.utils
import gzip
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from datetime import UTC, date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data
import pay

BASE = 'https://data.mpsv.cz/od/soubory'
FULL = f'{BASE}/volna-mista/volna-mista.json.gz'
CHANGES = f'{BASE}/volna-mista-prirustek/'
PAY = f'{BASE}/regionalni-statistika-ceny-prace/regionalni-statistika-ceny-prace.json'
CHANGES_NAME = re.compile(r'volna-mista-prirustek-(\d{4}-\d{2}-\d{2})\.json\.gz')
UA = 'job-market-archive/1.0'
MIN_ROWS = 10_000  # the country has tens of thousands of open vacancies; fewer means a broken file
PAUSE = 0.5
PUBLISHED = 4  # by this hour the night's files are out: the source writes them at about 01:00 (02:00 in summer)
GAP = 2  # change files the source leaves out in a row: 41 single or double gaps from March to December 2026, none longer
WAITS = (10, 60, 300)  # seconds before each retry: the full file is replaced nightly, so a missed one is gone


def now():
    return datetime.now().astimezone()


def request(url, method='GET'):
    asked = urllib.request.Request(url, headers={'User-Agent': UA}, method=method)  # noqa: S310  (the ministry's https)
    return urllib.request.urlopen(asked, timeout=120)  # noqa: S310


def patiently(step, *args):
    """step(*args), tried again after each of WAITS: the network may not be up yet after a reboot."""
    for wait in WAITS:
        try:
            return step(*args)
        except Exception as e:
            print(f'job-market: {e}; trying again in {wait} s', file=sys.stderr, flush=True)
            time.sleep(wait)
    return step(*args)


def listed():
    """The names of all change files the source offers."""
    with request(CHANGES) as r:
        names = sorted({m.group() for m in CHANGES_NAME.finditer(r.read().decode('utf8', 'replace'))})
    if not names:
        raise RuntimeError(f'{CHANGES}: no files listed (did the page change?)')
    return names


def changed_on(url):
    """The day the source last changed the file (its Last-Modified), as YYYY-MM-DD."""
    with request(url, 'HEAD') as r:
        stamp = r.headers.get('Last-Modified')
    if not stamp:
        raise RuntimeError(f'no Last-Modified on {url}')
    return email.utils.parsedate_to_datetime(stamp).astimezone().date().isoformat()


def rows(path):
    """How many records a kept file holds; raises when it is cut off or not JSON."""
    with gzip.open(path) if path.endswith('.gz') else open(path, 'rb') as f:
        d = json.load(f)
    return len(d['polozky'] if isinstance(d, dict) else d)


def fetch(url, path, at_least=0):
    """Download to a .part file, check it, then give it its name: a broken download never looks like a kept day."""
    part = path + '.part' + ('.gz' if path.endswith('.gz') else '')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with request(url) as r, open(part, 'wb') as f:
            shutil.copyfileobj(r, f)
        n = rows(part)
        if n < at_least:
            raise RuntimeError(f'only {n} records in {url}')
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return n


def wanted(raw):
    """[(url, path, least records)] for everything the source has and we don't, the sources that failed, and the day of
    the newest change file it offers ('' when its list could not be read)."""
    out, errors, newest = [], [], ''

    def dated(url, folder, name, least):
        try:
            path = os.path.join(raw, folder, name.format(patiently(changed_on, url)))
            if not os.path.exists(path):
                out.append((url, path, least))
        except Exception as e:
            errors.append(f'{url}: {e}')

    dated(FULL, 'mpsv/full', 'volna-mista-{}.json.gz', MIN_ROWS)
    dated(PAY, 'mpsv/other', 'rscp-{}.json', 1)
    try:
        names = patiently(listed)
        newest = CHANGES_NAME.fullmatch(names[-1]).group(1)
        for name in names:
            path = os.path.join(raw, 'mpsv/daily', name)
            if not os.path.exists(path):
                out.append((CHANGES + name, path, 0))  # a holiday's file may be empty
    except Exception as e:
        errors.append(f'{CHANGES}: {e}')
    return out, errors, newest


def missing(raw, newest):
    """(days of change files the source has not listed up to yesterday, [what should be on disk by now and is not])."""
    at = now()
    if at.hour < PUBLISHED:
        return 0, []
    full, errors = f'volna-mista-{at.date()}.json.gz', []
    if not os.path.exists(os.path.join(raw, 'mpsv/full', full)):
        errors.append(f'{full} is not here: every vacancy open at the end of yesterday, and the source keeps only its last file')
    gap = max(0, (at.date() - timedelta(days=1) - date.fromisoformat(newest)).days) if newest else 0
    if gap > GAP:
        errors.append(f'no change file for {gap} days, the last is {newest}: the source never skips that many')
    return gap, errors


def main():
    base = data.market_folder()
    if not base:
        sys.exit('job-market: no folder (JOB_MARKET_DATA)')
    if data.inside_repo(base):
        sys.exit(f'job-market: {base} is inside the code repo; the raw files stay out of it')
    dry = '--dry' in sys.argv[1:]
    raw = os.path.join(base, 'raw')
    todo, errors, newest = wanted(raw)
    kept, gap = {}, 0
    for url, path, least in todo:
        name = os.path.basename(path)
        if dry:
            print(f'would fetch {name}')
            continue
        os.makedirs(base, exist_ok=True)
        if shutil.disk_usage(base).free < data.MIN_FREE:
            errors.append('less than 15 GB free on the disk: stopped before filling it')
            break
        try:
            kept[name] = patiently(fetch, url, path, least)
            print(f'kept {name}: {kept[name]} records', flush=True)
        except Exception as e:
            errors.append(f'{name}: {e}')
        time.sleep(PAUSE)
    if not dry:
        gap, lost = missing(raw, newest)
        errors += lost
        if gap:
            print(f'job-market: the source has listed no change file for the last {gap} days (the newest is {newest})')
    mine = data.folder()
    if not dry and mine and not data.inside_repo(mine):  # what the page draws, from all that is kept by now
        try:
            errors += filter(None, [pay.write(mine)])
        except Exception as e:
            errors.append(f'the pay summary: {e}')
    if not dry:
        with open(os.path.join(base, 'last-run.json'), 'w', encoding='utf8') as f:
            at = datetime.now(UTC).isoformat(timespec='seconds')
            json.dump({'at': at, 'kept': kept, 'gap': gap, 'errors': errors}, f, indent=1)
    print(f'job-market: {len(kept)} files kept, {len(errors)} problems')
    for e in errors:
        print(f'job-market: {e}', file=sys.stderr)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())

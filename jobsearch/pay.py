#!/usr/bin/env python3
"""What the work pays: one small summary of the raw job-market archive (market.py), and the view Beacon draws from it.

Two kinds of pay, never mixed:
  surveyed    what people in the job really earn: the state's pay survey (ISPV, its regional part RSCP), private sector,
              gross a month with bonuses. Per role, region and year: how many people it stands for, and the pay that
              10, 25, 50, 75 and 90 of 100 of them stay under.
  advertised  what employers write into the vacancies they file at the labour office: the lowest pay they offer.
And how many such vacancies were filed each month, from the daily change files.

  pay.py      read $JOB_MARKET_DATA/raw, write market/summary.json in the job-search data folder, commit it there
  (market.py does the same at the end of its night.)

The summary holds counts and pay only: no employer, no contact, no ad text. Roles are CZ-ISCO codes, regions the state's
own numbers; `[market]` in profile.toml may name other roles, the home region and the asked pay:
  [market]
  region = "132"                           # the region the page opens on
  ask = { 2512 = 100000 }                  # gross a month, per role
  roles = { 2512 = "Software developer" }  # instead of ROLES
"""

import gzip
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import median
from xml.etree.ElementTree import TreeBuilder
from xml.parsers import expat

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repo root: jobsearch/
from jobsearch import data

OUT = os.path.join('market', 'summary.json')
ROLES = {
    '2512': 'Software developer',
    '2514': 'Application programmer',
    '2513': 'Web developer',
    '2511': 'Systems analyst',
    '2522': 'System admin',
    '3512': 'IT support',
    '2413': 'Financial analyst',
    '2411': 'Accounting, controlling',
    '3343': 'Office administration',
}
ALL = '0'  # the whole country
# the state's number of a region: its name here, its biggest city, how the survey's files call it
REGIONS = {
    '19': ('Prague', 'Prague', 'Pra'),
    '27': ('Central Bohemia', 'around Prague', 'Str'),
    '35': ('South Bohemia', 'České Budějovice', 'Jic'),
    '43': ('Plzeň Region', 'Plzeň', 'Plz'),
    '51': ('Karlovy Vary Region', 'Karlovy Vary', 'Kar'),
    '60': ('Ústí Region', 'Ústí nad Labem', 'Ust'),
    '78': ('Liberec Region', 'Liberec', 'Lib'),
    '86': ('Hradec Králové Region', 'Hradec Králové', 'Kra'),
    '94': ('Pardubice Region', 'Pardubice', 'Par'),
    '108': ('Vysočina', 'Jihlava', 'Vys'),
    '116': ('South Moravia', 'Brno', 'Jim'),
    '124': ('Olomouc Region', 'Olomouc', 'Olo'),
    '132': ('Moravia-Silesia', 'Ostrava', 'Mos'),
    '141': ('Zlín Region', 'Zlín', 'Zli'),
}
SURVEY = re.compile(r'([A-Za-z]{2,3})_(\d\d)4_mzs\.xlsx', re.IGNORECASE)  # the full year's table, private sector
FULL = re.compile(r'volna-mista-(\d{4}-\d{2}-\d{2})\.json\.gz')
CHANGES = re.compile(r'volna-mista-prirustek-(\d{4}-\d{2}-\d{2})\.json\.gz')
FILED_FROM = '2026-03'  # before it the change files held about 70 records a day, later over 1,000: no trend across that
MONTHLY = (15_000, 500_000)  # a stated monthly pay outside this is a typing mistake or not a month's pay
FULL_TIME = 35  # hours a week: a part-time job's pay is not compared with a full month's
SHEET = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
LINK = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'


# ------------------------------------------------------------ reading the raw files


def records(path):
    """The vacancies of one kept file, one at a time: read whole, the country's file fills the memory."""
    decoder = json.JSONDecoder()
    with gzip.open(path, 'rt', encoding='utf8') as f:
        text = f.read(1 << 16)
        text = text[text.index('[', max(text.find('"polozky"'), 0)) + 1 :]  # the list, wrapped or on its own
        while True:
            text = text.lstrip(' \r\n\t,')
            if text.startswith(']'):
                return
            try:
                record, end = decoder.raw_decode(text)
            except ValueError:
                more = f.read(1 << 18)
                if not more:
                    raise
                text += more
                continue
            yield record
            text = text[end:]


def _ref(value):
    """{'id': 'CzIsco/25120'} -> '25120'; '' when there is none."""
    return ((value or {}).get('id') or '').rpartition('/')[2]


def role_of(ad):
    return _ref(ad.get('profeseCzIsco'))[:4]


def place_of(ad):
    """(region, town) of a vacancy as its file says them; either may be ''."""
    where = ad.get('mistoVykonuPrace') or {}
    spots = [x.get('adresa') or {} for x in where.get('pracoviste') or []]
    region = next((r for r in (_ref(x.get('kraj')) for x in spots) if r), '')
    town = _ref(where.get('obec')) or next((t for t in (_ref(x.get('obec')) for x in spots) if t), '')
    return region, town


def _no_entities(name, *_):
    raise ValueError(f'an XML entity ({name}) in a downloaded table: a real one has none, and a few can fill the memory')


def xml_tree(raw):
    """The element tree of a downloaded file's XML, names as {namespace}tag; a file that declares entities is refused."""

    def full(name):
        return '{' + name if '}' in name else name

    tree = TreeBuilder()
    parser = expat.ParserCreate(namespace_separator='}')
    parser.buffer_text = True
    parser.StartElementHandler = lambda tag, attrs: tree.start(full(tag), {full(k): v for k, v in attrs.items()})
    parser.EndElementHandler = lambda tag: tree.end(full(tag))
    parser.CharacterDataHandler = tree.data
    parser.EntityDeclHandler = _no_entities
    parser.Parse(raw, True)
    return tree.close()


def sheet_rows(path, name):
    """The rows of one sheet of an .xlsx, each {column letters: text}."""
    with zipfile.ZipFile(path) as z:

        def xml(part):
            return xml_tree(z.read(part))

        shared = [''.join(t.text or '' for t in x.iter(f'{SHEET}t')) for x in xml('xl/sharedStrings.xml')]
        link = next(x.get(LINK) for x in xml('xl/workbook.xml').iter(f'{SHEET}sheet') if x.get('name') == name)
        part = next(x.get('Target') for x in xml('xl/_rels/workbook.xml.rels') if x.get('Id') == link)
        for row in xml(f'xl/{part}').iter(f'{SHEET}row'):
            cells = {}
            for c in row.iter(f'{SHEET}c'):
                v = c.find(f'{SHEET}v')
                if v is not None and v.text:
                    cells[re.sub(r'\d', '', c.get('r') or '')] = shared[int(v.text)] if c.get('t') == 's' else v.text
            yield cells


POINTS = ('1. decil', '1. kvartil', 'medián', '3. kvartil', '9. decil')  # the survey's own column names, low to high
RSCP_POINTS = ('diferenciaceD1M', 'diferenciaceQ1M', 'medianMzda', 'diferenciaceQ3M', 'diferenciaceD9M')  # the same five


def survey_table(path, roles):
    """{role: [people, d1, q1, half, q3, d9]} of one year's table. Its columns moved in 2025, so they go by name."""
    at, out = {}, {}
    for cells in sheet_rows(path, 'MZS-M8'):
        for column, text in cells.items():
            at.setdefault(text.strip(), column)
        code = re.match(r'(\d{4}) ', cells.get('A', ''))
        if code and code.group(1) in roles:
            out[code.group(1)] = [round(float(cells['B']) * 1000), *(round(float(cells[at[p]])) for p in POINTS)]
    return out


def _names(raw, folder, pattern):
    """The matches of a raw folder's file names, in name order; none when the folder is not there yet."""
    try:
        return [m for m in map(pattern.fullmatch, sorted(os.listdir(os.path.join(raw, folder)))) if m]
    except FileNotFoundError:
        return []


# ------------------------------------------------------------ the three parts of the summary


def survey(raw, roles):
    """{role: {region: {year: [people, d1, q1, half, q3, d9]}}} from the yearly tables (.xlsx since 2017; the older .xls
    are not read) and from the regional file the nightly archive keeps each time it changes: the newest one's pay wins."""
    out = {r: defaultdict(dict) for r in roles}
    regions = {v[2].lower(): k for k, v in REGIONS.items()} | {'cr': ALL}
    for m in _names(raw, 'ispv', SURVEY):
        region = regions.get(m.group(1).lower())
        if region:
            for role, row in survey_table(os.path.join(raw, 'ispv', m.group()), roles).items():
                out[role][region][f'20{m.group(2)}'] = row
    for m in _names(raw, 'mpsv/other', re.compile(r'rscp-.*\.json')):
        with open(os.path.join(raw, 'mpsv/other', m.group()), encoding='utf8') as f:
            rows = json.load(f)['polozky']
        for x in rows:
            role, region = (x.get('czIsco') or '')[7:], (x.get('kraj') or '')[5:]
            points = [x.get(k) for k in RSCP_POINTS]
            if x.get('sfera') == 'MZDOVA' and role in out and region in REGIONS and all(points):
                people = round((x.get('pocetZamestnancuMzda') or 0) * 1000)
                row, had = [people, *map(round, points)], out[role][region].get(x['obdobi'])
                if not had or had[1:] != row[1:]:  # the same pay: the table's headcount is exact, this file's in hundreds
                    out[role][region][x['obdobi']] = row
    return {role: dict(rows) for role, rows in out.items()}


def region_in(towns, region, town):
    """The ad's own region; for an ad that names only its town, the region the country's other ads give that town."""
    return region or (towns[town].most_common(1)[0][0] if town in towns else '')


def advertised(path, roles, towns):
    """The vacancies open on one day: {total, rows: {role: [[region, people wanted, pay from, open to non-EU workers]...]}}.
    Region '' = the ad names none. Pay 0 = none stated for a full month of full-time work. Fills `towns` ({town: regions})."""
    total, found = 0, []
    for ad in records(path):
        total += 1
        region, town = place_of(ad)
        if region and town:
            towns[town][region] += 1
        role = role_of(ad)
        if role in roles:
            low = ad.get('mesicniMzdaOd') or 0
            month = _ref(ad.get('typMzdy')) == 'mesic' and (ad.get('pocetHodinTydne') or FULL_TIME) >= FULL_TIME
            stated = round(low) if month and MONTHLY[0] <= low <= MONTHLY[1] else 0
            permit = any(ad.get(k) for k in ('cizinecMimoEu', 'modraKarta', 'zamestnaneckaKarta'))
            found.append((role, region, town, ad.get('pocetMist') or 1, stated, int(permit)))
    rows = {r: [] for r in roles}
    for role, region, town, *rest in found:
        rows[role].append([region_in(towns, region, town), *rest])
    return {'total': total, 'rows': {r: sorted(x) for r, x in rows.items()}}


def filed(raw, roles, towns):
    """How many vacancies were filed each month, by the day the ad says it was filed: {months, last, kept, days, rows:
    {role: {region: [n a month]}}}. A vacancy counts once, however often it changed."""
    files = [m for m in _names(raw, 'mpsv/daily', CHANGES) if m.group(1) >= FILED_FROM]
    if not files:
        return {'months': [], 'last': '', 'kept': 0, 'days': 0, 'rows': {}}
    months = sorted({m.group(1)[:7] for m in files})
    seen = {}
    for m in files:
        for ad in records(os.path.join(raw, 'mpsv/daily', m.group())):
            role, month = role_of(ad), (ad.get('datumVlozeni') or '')[:7]
            if role in roles and month in months:
                seen[ad['id']] = (role, region_in(towns, *place_of(ad)), month)
    rows = {r: defaultdict(lambda: [0] * len(months)) for r in roles}
    for role, region, month in seen.values():
        for key in {ALL, region or ALL}:
            rows[role][key][months.index(month)] += 1
    last = files[-1].group(1)
    days = (date.fromisoformat(last) - date.fromisoformat(f'{months[0]}-01')).days + 1
    return {'months': months, 'last': last, 'kept': len(files), 'days': days, 'rows': {r: dict(x) for r, x in rows.items()}}


def build(raw, roles=None):
    """The whole summary. Raises when the archive holds no full vacancy file or no pay survey: the page never shows a
    zero for something that was not read."""
    roles = roles or ROLES
    full = _names(raw, 'mpsv/full', FULL)
    paid = survey(raw, roles)
    years = [y for regions in paid.values() for by_year in regions.values() for y in by_year]
    if not full or not years:
        raise RuntimeError(f'{raw}: no {"pay survey" if full else "full vacancy file"} to read')
    # the file comes out at about 01:00 and holds the state at the end of the day before
    towns = defaultdict(Counter)
    day = date.fromisoformat(full[-1].group(1)) - timedelta(days=1)
    return {
        'made': datetime.now(UTC).isoformat(timespec='seconds'),
        'roles': list(roles.items()),  # pairs: the page keeps this order
        'regions': {ALL: ['Whole country', '']} | {k: list(v[:2]) for k, v in REGIONS.items()},
        'survey': {'year': max(years), 'rows': paid},
        'ads': {'day': day.isoformat(), **advertised(os.path.join(raw, 'mpsv/full', full[-1].group()), roles, towns)},
        'filed': filed(raw, roles, towns),
    }


def write(base=None):
    """Build the summary into the data folder and commit it there. Returns '' when done, else why it stopped."""
    base, market = base or data.folder(), data.market_folder()
    if not base or not market:
        return 'no pay summary: JOB_SEARCH_DATA or JOB_MARKET_DATA is not set'
    if data.inside_repo(base):
        return f'no pay summary: {base} is inside the code repo'
    roles = {str(k): str(v) for k, v in _market(base).get('roles', {}).items()}
    summary = build(os.path.join(market, 'raw'), roles)
    path = os.path.join(base, OUT)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.part', 'w', encoding='utf8') as f:
        json.dump(summary, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    os.replace(path + '.part', path)
    return data.commit([OUT], f'market: pay and vacancies, {summary["ads"]["day"]}', base)


# ------------------------------------------------------------ the view


def _market(base):
    """`[market]` of the person's profile."""
    return data.profile(base).get('market') or {}


NOT_A_MONTH = re.compile(
    r'chyb|hodin|hour|/\s*(h|md|day)\b|man-?day|rozpočet|budget|jednorázov|mil\.|\bnad\b'
    r'|\bročn|\brok\b|\broku\b|/\s*(rok|year)\b|\byear|\bannual|\bp\.\s?a\.|(?<!\+)(?<!\+\s)(?:bonus|příspěv|odměn)',
    re.IGNORECASE,
)
AMOUNT = r'\d{1,3}[ .,\u00a0]\d{3}|\d{2,6}'
STATED = re.compile(
    rf'(\b(?:až|do)\s+)?(?<!\d)(?<!\d[ .,\u00a0])({AMOUNT})'
    rf'(?:\s*(?:tis\.?|Kč|CZK)?\s*(?:[-\u2013]|až|do)\s*({AMOUNT}))?\s*(tis|Kč|CZK)',
    re.IGNORECASE,
)

# a clause of the scout's note that is the ad's pay and nothing else: "under your 80 000 Kč floor" is a remark
ONLY_PAY = re.compile(
    rf'(?:(?:the )?ad (?:says|states)|inzerát uvádí|pay|salary|plat|mzda|od|from|states?)?'
    rf'[\s:]*(?:{STATED.pattern})\.?(?:\s*(?:Kč|CZK))?'
    r'(?:\s*(?:/|a|per)?\s*(?:month|měs\w*\.?|gross|hrubého|hrubá|hpp))*(?:\s*\+.*)?', re.IGNORECASE)


def monthly(text):
    """(from, to) a month that a short pay note states, or None: '80-100 tis. Kč' -> (80000, 100000). A day or hourly
    rate, a project's budget and a note that doubts itself are no monthly pay; "až 65 000 Kč" names only the most."""
    m = None if NOT_A_MONTH.search(text) else STATED.search(text)
    if not m or m.group(1):
        return None
    unit = 1000 if m.group(4).lower() == 'tis' else 1
    low, high = (int(re.sub(r'\D', '', x)) * unit for x in (m.group(2), m.group(3) or m.group(2)))
    return (low, high) if MONTHLY[0] <= low <= high <= MONTHLY[1] else None


# which job a title names, in the scout's two languages; the survey's own job groups decide what belongs together
TITLES = {
    '2512': r'software (engineer|developer)|full-?\s?stack|back-?end|softwarov\w+ (inženýr|vývojář)',
    '2513': r'front-?end|web (developer|designer)|webov\w+ vývojář|vývojář\w* web',
    '2514': r'\bprogramátor|\bprogrammer',
    '2511': r'systems? analyst|systémov\w+ analytik|\bit analyti?k?',
    '2522': r'sysadmin|systems? administrator|správce (systém|sít|it\b)',
    '3512': r'help-?\s?desk|\bit support|technická podpora|aplikační podpora',
    '2413': r'finanční\w* analyti|financial analyst',
    '2411': r'controlling|\bcontroller\b',
    '3343': r'asistent\S* (vedení|ředitel)|executive assistant',
}
OTHER_LEVEL = re.compile(r'manager|manaž|vedoucí|\bhead\b|\blead\b|intern\b|stáž|trainee|brigád', re.IGNORECASE)


def role_named(title):
    """The one job a title names, '' when it names none, two, or a boss's or a trainee's post: those pay another way."""
    got = [r for r, words in TITLES.items() if re.search(words, title, re.IGNORECASE)]
    return got[0] if len(got) == 1 and not OTHER_LEVEL.search(title) else ''


def region_named(where):
    """The one region whose biggest city a place names, else the whole country."""
    towns = {k: v[1] for k, v in REGIONS.items()} | {'19': 'Prague|Praha'}
    got = [k for k, town in towns.items() if re.search(rf'\b({town})\b', where, re.IGNORECASE)]
    return got[0] if len(got) == 1 else ALL


def finds(picks, live):
    """The nightly scout's picks that state a monthly pay, newest first, how many picks there are in all and the newest
    one's day. Each names the job and region the page may hold it against. Freelance projects (Webtrh) pay by the
    project, so they are in none of it."""
    jobs = {x['url'] or x['title']: x for x in picks if not x['company'].lower().startswith('webtrh')}
    rows = []
    for url, x in jobs.items():
        said = re.split(r'[;,]', x['why'])[0]
        pay = monthly(x['pay']) or (monthly(said) if ONLY_PAY.fullmatch(said.strip()) else None)
        if pay:
            row = {k: x[k] for k in ('company', 'title', 'url', 'date')}
            row |= {'role': role_named(x['title']), 'region': region_named(x['where'])}
            rows.append(row | {'from': pay[0], 'to': pay[1], 'state': (live.get(url) or {}).get('state', '')})
    last = max((x['date'] for x in jobs.values()), default='')
    return {'rows': sorted(rows, key=lambda x: x['date'], reverse=True), 'of': len(jobs), 'last': last}


def load(base):
    """The summary in this data folder; None when there is none, or none that reads."""
    try:
        with open(os.path.join(base, OUT), encoding='utf8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        print(f'job search: {OUT} not read: {e}', file=sys.stderr)
        return None


def view(base, picks, live):
    """What the page draws: the summary with the person's home region, asked pay and the scout's picks."""
    mine = _market(base)
    return {
        'summary': load(base),
        'home': str(mine.get('region') or ALL),
        'ask': {str(k): v for k, v in (mine.get('ask') or {}).items()},
        'finds': finds(picks, live),
    }


def labs(base):
    """The same numbers as one row a role for Labs, each figure named as surveyed or advertised."""
    summary = load(base) if base else None
    items = []
    if summary:
        home, year, ads = str(_market(base).get('region') or ALL), summary['survey']['year'], summary['ads']
        for role, name in summary['roles']:
            rows, said = summary['survey']['rows'][role], [x[2] for x in ads['rows'][role] if x[2]]
            words = [
                f'state pay survey (ISPV) {year}, {summary["regions"][k][0]}: half earn over {rows[k][year][3]:,} Kč a month, '
                f'about {rows[k][year][0]:,} people'
                for k in dict.fromkeys((home, ALL))
                if year in rows.get(k, {})
            ]
            stated = f'; of the {len(said)} that state a full-time monthly pay, half offer at least '
            offer = f'{stated}{round(median(said)):,} Kč' if len(said) >= 10 else ''
            words.append(f'{len(ads["rows"][role])} vacancies at the labour office on {ads["day"]}{offer}')
            items.append({'title': name, 'sub': ' · '.join(words), 'tone': ''})
    return {'kind': 'items', 'count': len(items), 'items': items}


if __name__ == '__main__':
    sys.exit(write())

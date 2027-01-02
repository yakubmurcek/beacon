"""A made-up city for the market map: invented firms on example.com hosts, never a real one. The tests use it, and so does
a look at the page before (or without) real data:

  python3 -m tests.market_fixture BRAIN_FOLDER [base.json]     # nine thousand firms; an own base map goes beside them
"""

import json
import os
import random
import shutil
import sys

SEGMENTS = [
    ('first', 'Go first', 'can pay, and the site lets them down'),
    ('look', 'Look first', 'can pay, nobody has looked at the site yet'),
    ('premium', 'Premium, good site', 'can pay, the site is fine'),
    ('small', 'Weak site, small money', 'the site is weak, the budget too'),
    ('skip', 'Leave', 'nothing to sell here now'),
    ('unknown', 'Not judged', 'only its place and site are known'),
]
# id, label, group, money, need, low, high, note, margin
NICHES = [
    ('dental', 'Dentists', 'Health', 88, 71, 15000, 60000, 'single implant + crown', 'high'),
    ('law', 'Law firms', 'Advice', 84, 66, 20000, 90000, 'one case', 'high'),
    ('beauty', 'Beauty salons', 'Beauty', 48, 63, 900, 2500, 'one visit', 'mid'),
    ('hair', 'Hairdressers', 'Beauty', 36, 58, 500, 1800, 'one visit', 'mid'),
    ('restaurant', 'Restaurants', 'Food', 41, 52, 300, 900, 'one table', 'low'),
    ('cafe', 'Cafes', 'Food', 27, 44, 90, 250, 'one visit', 'low'),
    ('fastfood', 'Fast food', 'Food', 22, 30, 150, 300, 'one order', 'low'),
    ('garage', 'Car repair', 'Cars', 58, 78, 3000, 15000, 'one repair', 'mid'),
    ('plumber', 'Plumbers', 'Crafts', 52, 74, 1500, 12000, 'one job', 'mid'),
    ('roof', 'Roofers', 'Crafts', 72, 80, 90000, 400000, 'one roof', 'mid'),
    ('estate', 'Estate agencies', 'Property', 79, 41, 80000, 300000, 'one sale', 'high'),
    ('architect', 'Architects', 'Property', 74, 35, 60000, 500000, 'one house', 'high'),
    ('hotel', 'Hotels', 'Travel', 81, 46, 2500, 9000, 'one stay', 'mid'),
    ('hostel', 'Hostels', 'Travel', 39, 39, 500, 1500, 'one night', 'low'),
    ('gym', 'Gyms', 'Sport', 50, 45, 900, 1800, 'one month', 'mid'),
    ('vet', 'Vets', 'Health', 62, 69, 1200, 15000, 'one treatment', 'mid'),
    ('physio', 'Physiotherapy', 'Health', 55, 61, 900, 6000, 'one course', 'mid'),
    ('clinic', 'Private clinics', 'Health', 91, 54, 10000, 80000, 'one procedure', 'high'),
    ('account', 'Accountants', 'Advice', 60, 72, 2000, 8000, 'one month', 'high'),
    ('language', 'Language schools', 'Education', 47, 48, 4000, 12000, 'one course', 'mid'),
    ('driving', 'Driving schools', 'Education', 53, 76, 16000, 24000, 'one course', 'mid'),
    ('kindergarten', 'Private kindergartens', 'Education', 66, 57, 12000, 25000, 'one month', 'mid'),
    ('florist', 'Florists', 'Shops', 33, 49, 400, 1500, 'one bouquet', 'low'),
    ('fashion', 'Clothes shops', 'Shops', 38, 33, 700, 3000, 'one order', 'low'),
    ('jewel', 'Jewellers', 'Shops', 76, 47, 5000, 60000, 'one ring', 'high'),
    ('photo', 'Photographers', 'Events', 45, 29, 8000, 35000, 'one wedding', 'mid'),
    ('corner', 'Corner shops', 'Shops', 12, 25, 50, 200, 'one visit', 'low'),
    ('it', 'Software companies', 'Tech', 83, 22, 100000, 900000, 'one project', 'high'),
]
WHY_MONEY = [
    'pays for Google Ads',
    '10-19 staff',
    'since 2008',
    'two branches',
    'one customer brings a lot',
    '480 reviews',
]
WHY_NEED = [
    'not made for phones',
    'no online booking',
    'the price list is a scanned PDF',
    'loads for 9 seconds',
    'last changed in 2016',
    'no page for the main service',
]
PITCH = [
    'Their own site on a phone: the phone number cannot be tapped',
    'A booking form in place of "call us between 8 and 10"',
    'The price list as a page people can read',
]
FIRST, SECOND = (
    (
        'Amber',
        'Blue',
        'Cedar',
        'Delta',
        'Elm',
        'Fox',
        'Golden',
        'Harbor',
        'Iris',
        'Juniper',
        'Kite',
        'Linden',
        'Maple',
        'North',
        'Oak',
    ),
    ('Corner', 'House', 'Studio', 'Point', 'Garden', 'Works', 'Square', 'Lane'),
)
LACKS = ['no booking', 'no prices', 'no call button', 'no reviews on it']
TOOLS = ['Lovable', 'Framer AI', 'Bolt', 'v0', 'Wix AI', 'Durable']


def firm(i, dice, districts):
    n = dice.choices(NICHES, weights=[1 + (100 - x[3]) / 12 for x in NICHES])[0]
    d = dice.randrange(len(districts))
    name, lat, lon = districts[d]
    f = {
        'id': f'f{i}',
        'name': f'{dice.choice(FIRST)} {dice.choice(SECOND)} {i}',
        'niche': n[0],
        'lat': round(dice.gauss(lat, 0.009), 5),
        'lon': round(dice.gauss(lon, 0.014), 5),
        'place': 'seat' if i % 9 == 0 else 'door',
        'street': f'Example Street {i % 90 + 1}',
        'district': name,
        'host': f'f{i}.example.com',
        'url': f'https://f{i}.example.com',
        'state': dice.choices(['works', 'dead', 'none', 'platform', 'free', 'unknown', 'lost'], [70, 4, 12, 6, 3, 3, 2])[0],
        'segment': 'unknown',
    }
    if f['state'] == 'none':
        f.update(host='', url='')
    if f['state'] == 'lost':
        f['lost'] = {'kind': ('betting', 'parked', 'other')[i % 3], 'to': 'other.example.com', 'seen': '2026-01-05'}
    if f['state'] == 'works' and dice.random() < 0.07:
        f.update(ai=dice.choices(['proven', 'likely', 'maybe'], [2, 3, 5])[0], ai_why=dice.choice(TOOLS))
    if dice.random() < 0.3:
        money, need = (max(3, min(98, round(dice.gauss(v, 16)))) for v in (n[3], n[4]))
        seg = (
            'first'
            if money > 62 and need > 62
            else 'premium'
            if money > 62 and need < 40
            else 'look'
            if money > 62
            else 'small'
            if need > 55
            else 'skip'
        )
        f.update(
            score=100 - need,
            money=money,
            need=need,
            priority=round(money * 0.55 + need * 0.45),
            segment=seg,
            sure=dice.choice(['high', 'mid', 'low']),
            why_money=dice.sample(WHY_MONEY, 3),
            why_need=dice.sample(WHY_NEED, 3),
            watch=['Part of a chain: the owner may sit elsewhere'] if i % 5 == 0 else [],
            pitch=dice.choice(PITCH),
            phone='+420 000 000 000',
            ico=f'{i:08d}',
            since=1995 + i % 28,
            staff='10-19',
            reviews=20 + i % 700,
            rating=4.6,
            builder='WordPress',
            studio='',
            year=2010 + i % 15,
            checked='2030-01-01',
            looks={'score': dice.randrange(5, 95, 5), 'why': 'Crowded page with small type'},
            speed={'shown': round(dice.uniform(0.8, 7), 1), 'main': round(dice.uniform(2, 12), 1), 'kb': 900},
            eye='The first screen is one large photo with no way to book.' if i % 3 == 0 else '',
        )
        f['sells'] = {'score': dice.choice([None, 20, 35, 55, 80]), 'missing': dice.sample(LACKS, i % 4)}
        if i % 11 == 0:
            f.update(wants='no', wants_why='takes no new customers until spring')
        elif i % 7 == 0:
            f.update(wants='yes', wants_why='"We have free places from May"')
        if i % 9 == 0:
            share = (0.5, 0.95, None)[i // 9 % 3]
            f['demand'] = {'busy': 'full' if share == 0.95 else 'some room', 'share': share, 'dead_link': share is None,
                           'says': f'{share:.0%} of 80 places taken in 6 classes' if share else '', 'seen': '2030-01-01'}
        if i % 13 == 0:
            f['stale'] = {
                'kind': ('xmas', 'closure', 'covid')[i % 3],
                'says': 'holiday hours of 2019: "1.1.2020: 10-24"',
                'url': f'https://f{i}.example.com/contact',
                'seen_at': '2029-12-26T19:05:03.517Z',
                'google': 'open until 18:00 today',
            }
    return f


def market(count=60, city='Exampleton', center=(50.08, 14.43), seed=7):
    """The whole file as the engine writes it. The same arguments give the same city."""
    dice = random.Random(seed)
    districts = [
        (
            f'{city} {i + 1}',
            center[0] + dice.uniform(-0.05, 0.05) * (i > 2),
            center[1] + dice.uniform(-0.09, 0.09) * (i > 2),
        )
        for i in range(10)
    ]
    firms = [firm(i, dice, districts) for i in range(count)]

    def of(test):
        return sum(1 for f in firms if test(f))

    niches = []
    for nid, label, group, money, need, low, high, note, margin in NICHES:
        mine = [f for f in firms if f['niche'] == nid]
        site = [f for f in mine if f['state'] not in ('none', 'unknown')]
        judged, down = [f for f in mine if f.get('score') is not None], sum(f['state'] == 'dead' for f in mine)
        weak, good = sum(f['score'] < 45 for f in judged), sum(f['score'] >= 70 for f in judged)
        niches.append(
            {
                'id': nid,
                'label': label,
                'group': group,
                'registered': len(mine) * 4,
                'registered_source': 'made up',
                'listed': len(mine),
                'with_site': len(site),
                'read': len(site),
                'dead': down,
                'none': sum(f['state'] == 'none' for f in mine),
                'weak': weak,
                'ok': max(0, len(site) - down - weak - good),
                'good': good,
                'ai': sum('ai' in f for f in mine),
                'first': sum(f['segment'] == 'first' for f in mine),
                'value_low': low,
                'value_high': high,
                'value_note': note,
                'value_url': 'https://example.com/prices',
                'margin': margin,
                'web': 3,
                'web_why': 'people compare prices online before they call',
                'limit': 'no patient stories in ads' if group == 'Health' else '',
                'money': money,
                'need': need,
                'appeal': round(money * need / 100),
                'verdict': 'Sell here: they can pay and their sites are weak.'
                if money > 55 and need > 55
                else 'Not first: little to gain for the work.',
            }
        )
    steps = [
        ('active', 'Active firms and traders', count * 48, 'everybody with a trade licence', True),
        ('mapped', 'Firms with a door', count, 'on the open map', False),
        ('site', 'Have a website', of(lambda f: f['state'] in ('works', 'dead', 'free')), 'their own address', False),
        ('judged', 'Judged one by one', of(lambda f: 'priority' in f), 'money and need scored', False),
        ('first', 'Go first', of(lambda f: f['segment'] == 'first'), 'can pay, weak site', False),
    ]
    return {
        'city': city,
        'made': '2030-01-01',
        'center': list(center),
        'funnel': [
            {
                'id': i,
                'label': label,
                'n': n,
                'note': note,
                'source': 'Made-up register',
                'url': 'https://example.com/register',
                'estimate': est,
            }
            for i, label, n, note, est in steps
        ],
        'ai': {
            **{k: of(lambda f, k=k: f.get('ai') == k) for k in ('proven', 'likely', 'maybe')},
            'read': of(lambda f: f['state'] == 'works'),
            'tools': [{'name': t, 'n': of(lambda f, t=t: f.get('ai_why') == t)} for t in TOOLS],
            'note': 'a floor: marks can be removed',
        },
        'segments': [
            {'id': i, 'label': label, 'n': of(lambda f, i=i: f['segment'] == i), 'what': what}
            for i, label, what in SEGMENTS
        ],
        'niches': niches,
        'firms': firms,
        'sources': [
            {
                'label': 'Made-up register',
                'url': 'https://example.com/register',
                'date': '2030-01-01',
                'what': 'how many firms there are',
            }
        ],
        'limits': ['Every firm here is invented.', 'A site read today may change tomorrow.'],
    }


PROBLEMS = [
    {
        'problem': 'Booked guests who never come',
        'cost': 'Example: two empty hours a day',
        'fix': '1) a text the day before; 2) a small deposit.',
        'measure': 'No-shows a week, before and after.',
        'ask': ['How many did not come last week?'],
        'proof': 'strong',
        'sources': ['https://example.com/no-shows', 'javascript:x'],
    },
    {'problem': 'Not enough skilled people', 'fix': '1) a jobs page.', 'measure': 'Applications a month.', 'ask': []},
]


def _country(code, name, score, scores, **more):
    return {'code': code, 'name': name, 'score': score, 'language': 'Example', 'scores': scores, **more}


def _source(text, year, **more):
    return {'text': text, 'year': year, 'url': 'https://example.com/facts', **more}


# Where to sell next (hub/places.py): two invented countries, one with every answer, one where much was not found.
PLACES = {
    'made': '2030-01-01', 'warn': {'email': 'The law at home may count too.', 'price': 'Asking prices.'},
    'limits': ['Every place here is invented.'],
    'countries': [
        _country('HL', 'Hillland', 40, {'answers': 30, 'speaks': 20},
                 contact={'email': 'no', 'phone': 'no', 'post': 'yes', 'how': 'Letters only.', 'basis': 'secondary source'},
                 facts={'answers': {'text': 'No evidence found'}, 'demand': _source('Website share not found', 2028)}),
        _country('NL', 'Northland', 80, {'answers': 40, 'speaks': 90},
                 contact={'email': 'yes', 'email_sole_trader': 'no', 'phone': 'yes', 'post': 'yes', 'visit': 'unclear',
                          'how': 'Offer a way out.', 'law': 'Act 1', 'basis': 'law read', 'url': 'https://example.com/law',
                          'read': '2030-01-01'},
                 facts={'answers': _source('No reports', 2027, evidence='indirect'),
                        'speaks': _source('90% talk in English', 2027),
                        'money': {'year': 2029, 'url': 'https://example.com/prices', 'sources': [{}, {}]},
                        'demand': _source('', 2028, value=70, small_firms=90000),
                        'competition': _source('12 per 1,000', 2028, value=12)})],
    'cities': [
        {'slug': 'northport', 'name': 'Northport', 'country': 'NL', 'score': 80, 'gate': 'open', 'why': 'Rich', 'catch': 'Far',
         'price_eur': 2105, 'firms': 50000, 'firms_year': 2028, 'rank_range': [1, 3], 'time_difference_h': -1,
         'travel': {'hours': 7.2, 'how': 'plane', 'fare_one_way_eur': 25}, 'trade_counts': {'builder': 900, 'dental': 90},
         'trade_counts_basis': 'estimate'},
        {'slug': 'southport', 'name': 'Southport', 'country': 'NL', 'score': 70, 'gate': 'open',
         'why': 'Near, EUR 1,500 a site', 'catch': 'Small', 'price_eur': 1500, 'firms': 9000,
         'travel': {'hours': 3.5, 'how': 'car'}},
        {'slug': 'hilltown', 'name': 'Hilltown', 'country': 'HL', 'score': 45, 'gate': 'no cold mail', 'why': 'Close',
         'catch': 'No mail', 'travel': {'hours': 1, 'how': 'car'}, 'missing': ['price']},
        {'slug': 'farville', 'name': 'Farville', 'country': 'HL', 'score': 20, 'gate': 'no cold mail', 'cut': 'Dropped: no mail',
         'catch': 'No mail', 'travel': {'hours': None, 'how': 'overseas'}}],
    'next': [{'slug': 'southport', 'why': 'The cheapest to test'}],
    'head_to_head': [{'slug': 'southport', 'wins_if': 'they answer', 'killed_by': 'price',
                      'test': {'what': 'call builders', 'how_many': 40, 'go': '3 say yes', 'stop': 'none does'}}],
}


# What more than a website to sell (hub/sitetools.py), for invented trades; some of it is broken on purpose.
TOOLS_TO_SELL = {
    'made': '2030-01-01', 'verdict': [{'icon': 'calculator', 'says': 'Start with roofers.'}, {'icon': 'cube'}],
    'kinds': {
        'calculator': {'label': 'Price calculator', 'what': 'A rough price at once.', 'price': 'From 100',
                       'price_url': 'https://example.com/price', 'proof': 'weak', 'proof_says': 'only stories.',
                       'proof_url': 'javascript:x', 'trap': 'Say it is rough.'},
        'configurator': {'label': 'Configurator', 'what': 'Build it and see it.', 'proof': 'none'},
        'viewer3d': {'what': 'a kind without a name'},
    },
    'trades': {
        'jewel': {'tool': 'configurator', 'second': 'viewer3d', 'fit': 'strong', 'rank': 2, 'needs': ['rings'],
                  'why': 'Nobody can picture the ring.'},
        'roof': {'tool': 'calculator', 'second': 'configurator', 'fit': 'strong', 'rank': 1, 'why': 'Quotes eat the evenings.',
                 'ask': 'How many quotes a month?', 'show': 'Their own three prices.',
                 'examples': [{'firm': 'Made-up Roofs', 'url': 'https://example.com/calc', 'does': 'Area in, price out.'},
                              {'firm': 'No link', 'url': 'javascript:x'}]},
        'cafe': {'tool': 'calculator', 'fit': 'weak', 'rank': 3, 'why': 'not worth it'},
        'dental': {'tool': 'viewer3d', 'fit': 'strong', 'rank': 4, 'why': 'its kind is unknown'},
    },
    'products': [{'group': 'Cakes', 'kind': 'configurator', 'why': 'Tiers and flavour.', 'taken': 'none found'},
                 {'group': 'No kind'}],
    'avoid': [{'what': 'Fences', 'why': 'free ones exist.'}], 'ours': {'says': 'a 3D page.', 'url': 'https://example.com/ours'},
    'limits': ['A hidden tool is missed.'],
}


def sites(doc):
    """What was seen on each site: some have a calculator, some link to one elsewhere, some hide prices."""
    tool = {'kind': 'calculator', 'says': 'Count your price', 'url': 'https://example.com/calc'}
    return {f['host']: {'pages': 4, 'has': [tool] if i % 5 == 0 else [{**tool, 'away': True}] if i % 4 == 0 else [],
                        'asks': 'Write to us for a price' if i % 3 == 0 else '', 'does': ['rings'] if i % 2 else []}
            for i, f in enumerate(doc['firms']) if f['host']}


def write(brain, doc, base=None, slug='exampleton'):
    """Puts the market where the hub looks for it in a brain checkout; returns that folder."""
    folder = os.path.join(brain, 'knowledge', 'reference', 'outreach', 'market')
    os.makedirs(os.path.join(folder, 'shots'), exist_ok=True)
    with open(os.path.join(folder, f'{slug}.json'), 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False)
    with open(os.path.join(folder, '_problems.json'), 'w', encoding='utf-8') as f:
        json.dump({n['id']: PROBLEMS for n in doc['niches']}, f)
    with open(os.path.join(folder, '_places.json'), 'w', encoding='utf-8') as f:
        json.dump(PLACES, f)
    with open(os.path.join(folder, '_tools.json'), 'w', encoding='utf-8') as f:
        json.dump(TOOLS_TO_SELL, f)
    with open(os.path.join(folder, f'{slug}.tools.json'), 'w', encoding='utf-8') as f:
        json.dump(sites(doc), f)
    if isinstance(base, dict):
        with open(os.path.join(folder, f'{slug}.base.json'), 'w', encoding='utf-8') as f:
            json.dump(base, f)
    elif base:
        shutil.copyfile(base, os.path.join(folder, f'{slug}.base.json'))
    return folder


if __name__ == '__main__':
    print(write(sys.argv[1], market(9000), sys.argv[2] if len(sys.argv) > 2 else None))

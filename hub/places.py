# pyright: strict
"""Where to sell websites next: countries and cities side by side, on the Places tab of http://beacon/market.

The research is made outside this repo and lies in the owner's brain checkout beside the cities' files
(knowledge/reference/outreach/market/_places.json, read by hub/marketmap.py). This module turns it into what the page
draws: a verdict in words, why, what is against it, and one row per question, each with its own source, its year and, when
the answer is not certain, a word that says so. A score only sorts: it never reaches the page.

The file: {made, countries: [{code, name, score, language, facts: {<question>: {text, value, url, year, ...}},
contact: {email, email_sole_trader, phone, post, visit, how, law, fine, basis, url, read}}], cities: [{slug, name, country,
score, gate, why, catch, cut, price_eur, firms, travel, ...}], next: [{slug, why}], head_to_head: [{slug, wins_if,
killed_by, test}], warn: {email, answers, price: a short doubt that holds everywhere and changes a decision}}. A fact's `note`
is a doubt about that one answer. Every part but the names is optional.
"""
import re
from typing import Any, cast

Obj = dict[str, Any]
WEB = re.compile(r'https?://[^\s/]', re.IGNORECASE)  # http(s) only, so a link never runs script
SHAKY = re.compile(r'secondary|not settled|disagree|older|blocked|summary', re.IGNORECASE)  # a law nobody here read in full
CHANNELS = ('email', 'email_sole_trader', 'phone', 'post', 'visit')
DOUBTS = ('email', 'answers', 'price')
MONEY = re.compile(r'\bEUR (?=\d)')
SAYS = ('yes', 'no')        # anything else is unclear
STRONG, FAIR = 75, 65       # a place nobody rules out: how good in words
LIKELY = 60                 # this share of the best answer or more: they probably answer, or speak, English
# what the file says about willingness to answer -> how sure that is; '' needs no warning
EVIDENCE = {'home': '', 'native': 'Assumed: nobody has counted replies', 'reported': 'One report, not a count',
            'indirect': 'A guess from other signs'}
GATES = {'no cold mail': ('No cold mail', 'warn'), 'post or visit only': ('Letters or a visit only', 'bad'),
         'unclear': ('Rules unclear', 'warn')}


def obj(v: object) -> Obj:
    return cast(Obj, v) if isinstance(v, dict) else {}


def rows(v: object) -> list[Obj]:
    return [obj(x) for x in cast(list[Any], v)] if isinstance(v, list) else []


def words(v: object) -> list[str]:
    return [str(x) for x in cast(list[Any], v) if x] if isinstance(v, list) else []


def link(v: object) -> str:
    return v if isinstance(v, str) and WEB.match(v) else ''


def number(v: object) -> float | int | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def score(x: Obj) -> float:
    return number(x.get('score')) or 0


def verdict(city: Obj, go: bool) -> Obj:
    """What to do about a place, in words; `tone` is its colour. The pick beats the rules, the rules beat the points."""
    if go:
        word, tone = 'Go next', 'go'
    elif city.get('cut'):
        word, tone = 'Leave it', 'bad'
    elif city.get('gate') in GATES:
        word, tone = GATES[str(city['gate'])]
    elif score(city) >= STRONG:
        word, tone = 'Very good', 'good'
    elif score(city) >= FAIR:
        word, tone = 'Good', 'good'
    else:
        word, tone = 'Possible', 'ok'
    return {'word': word, 'tone': tone}


def contact(c: Obj) -> Obj:
    """The law on reaching a firm that never asked, channel by channel: yes, no or unclear."""
    basis = str(c.get('basis') or '')
    return {**{k: c[k] if c.get(k) in SAYS else 'unclear' for k in CHANNELS},
            **{k: str(c.get(k) or '') for k in ('how', 'law', 'fine', 'read')}, 'basis': basis, 'url': link(c.get('url')),
            'unsure': '' if basis and not SHAKY.search(basis) else 'Not certain: check before you send'}


def fact(key: str, text: object, source: Obj, *, value: object = None, unsure: str = '', more: str = '') -> Obj:
    """One answer; '' as its text means nobody found it. `more` is a second line under it."""
    said = '' if re.match(r'(website share )?not found|no evidence', str(text or ''), re.IGNORECASE) else str(text or '')
    return {'id': key, 'text': said, 'value': number(value), 'url': link(source.get('url')), 'year': source.get('year'),
            'unsure': str(source.get('note') or unsure) if said else '', 'more': more}


def asked(f: Obj, place: Obj) -> list[Obj]:
    """The questions in the order he asks them. `place` holds what differs by city: price, firms and their source, pays."""
    answers, rivals = obj(f.get('answers')), obj(f.get('competition'))
    firms, price, pays = (number(place.get(k)) for k in ('firms', 'price', 'pays'))
    sites = number(obj(f.get('demand')).get('value'))
    replied, lists = number(answers.get('measured_reply_pct')), len(rows(obj(f.get('money')).get('sources')))
    sells = f'About €{round(price / 50) * 50:,}' if price else ''
    return [
        fact('answers', answers.get('text'), answers, unsure=EVIDENCE.get(str(answers.get('evidence')), 'Nobody knows'),
             more=f'One agency counted {replied:.1f} replies to 100 cold mails' if replied else ''),
        fact('speaks', obj(f.get('speaks')).get('text'), obj(f.get('speaks'))),
        fact('price', sells, obj(f.get('money')), value=price,
             unsure='Asking prices, not what clients paid', more=f'From {lists} price lists' if lists > 1 else ''),
        fact('firms', f'{firms:,.0f}' if firms else '', obj(place.get('firms_source')), value=firms),
        fact('sites', f'{sites:.0f}% already have one' if sites else '', obj(f.get('demand')), value=sites,
             unsure='Bigger firms only: the smallest are not counted'),
        fact('pays', f'{pays:.0f}% of bills on time' if pays else '', obj(f.get('payment')), value=pays),
        fact('rivals', rivals.get('text'), rivals, value=rivals.get('value')),
        fact('register', obj(f.get('data')).get('text'), obj(f.get('data'))),
        fact('invoicing', obj(f.get('invoicing')).get('text'), obj(f.get('invoicing'))),
    ]


def span(facts: list[Obj]) -> list[int]:
    """The oldest and the newest year among the sources: [] when none says."""
    years = [y for x in facts if x['text'] and isinstance(y := x['year'], int)]
    return [min(years), max(years)] if years else []


def trades(city: Obj) -> Obj:
    """How many firms of each trade, the biggest first; most of them are an estimate, and say so."""
    counts = [(str(k).capitalize(), n) for k, v in obj(city.get('trade_counts')).items() if (n := number(v))]
    return {'list': sorted(counts, key=lambda x: -x[1])[:8], 'estimate': 'estimate' in str(city.get('trade_counts_basis') or '')}


def shared(land: Obj) -> Obj:
    """What is the same all over a country: the law and the language, and what the filters ask about them."""
    scores = obj(land.get('scores'))
    return {'country': str(land['code']), 'country_name': str(land['name']), 'contact': contact(obj(land.get('contact'))),
            'language': str(land.get('language') or ''),
            'likely': (number(scores.get('answers')) or 0) >= LIKELY, 'english': (number(scores.get('speaks')) or 0) >= LIKELY}


def city_row(c: Obj, land: Obj, picks: dict[str, Obj], tests: dict[str, Obj]) -> Obj:
    slug, travel, test = str(c['slug']), obj(c.get('travel')), tests.get(str(c['slug']), {})
    here = {'price': number(c.get('price_eur')), 'firms': number(c.get('firms'))}
    facts = asked(obj(land.get('facts')), {**here, 'pays': c.get('bills_paid_on_time_pct'),
                                          'firms_source': {'url': c.get('firms_url'), 'year': c.get('firms_year')}})
    return {**shared(land), **here, 'id': slug, 'kind': 'city', 'name': str(c['name']), 'verdict': verdict(c, slug in picks),
            'next': list(picks).index(slug) + 1 if slug in picks else None, 'pick': str(picks.get(slug, {}).get('why') or ''),
            'why': str(c.get('why') or ''), 'against': str(c.get('catch') or ''), 'cut': str(c.get('cut') or ''),
            'firms_what': str(c.get('firms_what') or ''), 'people': number(c.get('people')), 'hours': number(travel.get('hours')),
            'how': str(travel.get('how') or ''), 'fare': number(travel.get('fare_one_way_eur')),
            'clock': number(c.get('time_difference_h')), 'range': c.get('rank_range'), 'missing': words(c.get('missing')),
            'trades': trades(c), 'facts': facts, 'years': span(facts),
            'test': {**{k: str(test.get(k) or '') for k in ('wins_if', 'killed_by')}, **obj(test.get('test'))} if test else None}


def country_row(land: Obj, cities: list[Obj]) -> Obj:
    """A country, told by the city to go to first: its verdict, reasons and the way there; law and language are the same."""
    f, demand = obj(land.get('facts')), obj(obj(land.get('facts')).get('demand'))
    small, counted = number(demand.get('small_firms')), demand.get('small_firms_url')
    pick = min((c for c in cities if c['next']), key=lambda c: c['next'], default=cities[0])
    facts = asked(f, {'price': pick['price'], 'firms': small, 'pays': obj(f.get('payment')).get('value'), 'firms_source': {
        'url': counted or demand.get('url'), 'year': demand.get('small_firms_year') if counted else demand.get('year')}})
    return {**pick,
            'id': str(land['code']).lower(), 'kind': 'country', 'name': str(land['name']), 'best': pick['name'], 'firms': small,
            'firms_what': 'small firms in the country', 'people': None, 'range': None, 'test': None, 'trades': {'list': []},
            'facts': facts, 'years': span(facts), 'cities': [c['id'] for c in cities]}


def euros(v: Any) -> Any:
    """The same with every amount written the way the page writes its own: €900, not EUR 900."""
    if isinstance(v, dict):
        return {k: euros(x) for k, x in cast(Obj, v).items()}
    if isinstance(v, list):
        return [euros(x) for x in cast(list[Any], v)]
    return MONEY.sub('€', v) if isinstance(v, str) else v


def clean(doc: object) -> Obj:
    """The file as the page may trust it, best first; ValueError when it holds no places."""
    d = obj(doc)
    lands = {str(x['code']): x for x in rows(d.get('countries')) if x.get('code') and x.get('name')}
    found = [c for c in rows(d.get('cities')) if c.get('slug') and c.get('name') and c.get('country') in lands]
    if not found:
        raise ValueError('no places in it')
    found.sort(key=score, reverse=True)
    slugs = {c['slug'] for c in found}
    picks = {str(x['slug']): x for x in rows(d.get('next')) if x.get('slug') in slugs}
    tests = {str(x['slug']): x for x in rows(d.get('head_to_head')) if x.get('slug')}
    cities = [city_row(c, lands[c['country']], picks, tests) for c in found]
    whole = [country_row(land, own) for land in sorted(lands.values(), key=score, reverse=True)
             if (own := [c for c in cities if c['country'] == land['code']])]
    for kind in (cities, whole):
        for i, x in enumerate(kind):
            x['place'] = i + 1
    return euros({'made': str(d.get('made') or ''), 'countries': whole, 'cities': cities,
                  'warn': {k: str(obj(d.get('warn')).get(k) or '') for k in DOUBTS}})


def brief(d: Obj) -> list[Obj]:
    """For Labs: where to go next, then the best of the other cities, in words."""
    cities = cast(list[Obj], d['cities'])
    first = sorted((c for c in cities if c['next']), key=lambda c: c['next'])
    return [{'place': c['name'], 'country': c['country_name'], 'verdict': c['verdict']['word'], 'why': c['pick'] or c['why'],
             'against': c['against'], 'site_price_eur': c['price'], 'firms': c['firms'],
             'may_mail': c['contact']['email'], 'may_call': c['contact']['phone']}
            for c in [*first, *(c for c in cities if not c['next'])][:10]]

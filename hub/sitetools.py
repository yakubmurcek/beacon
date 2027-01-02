# pyright: strict
"""What more than a website a firm could buy: a price calculator, a configurator, live 3D, a tour, for the Market page.

The research and the count are made outside this repo and lie in the owner's brain checkout beside the cities' files
(knowledge/reference/outreach/market/, read by hub/marketmap.py):
  _tools.json          {made, verdict: [{icon, says}], kinds: {<kind>: {label, what, price, price_url, rent, rent_url, proof,
                       proof_says, proof_url, trap}}, trades: {<niche id>: {tool, second, needs: [job], fit, rank, why, show, ask,
                       examples: [{firm, url, does}]}}, products: [{set, group, kind, why, taken, order, see, url}],
                       avoid: [{what, why}], ours: {says, url}, limits: [line]}
  <city>.tools.json    {<host>: {pages, has: [{kind, says, url, away}], asks, does: [job]}}: what was seen on the
                       saved pages of each site. `away` = the tool is on another site (a car maker's); `asks` = their
                       words that a price comes by writing in. `does` = the jobs they say they do (homes, kitchens, rings …):
                       a trade with `needs` is offered a tool only when the firm does one of them, for a trade's label also
                       covers shops and heavy industry. No `has` means none was seen on `pages` pages, never that there is none.
"""
from typing import Any, cast

from places import link, obj, rows, words

Obj = dict[str, Any]
FITS = ('strong', 'medium')             # below this a tool is not worth offering to the trade
SELLABLE = ('first', 'look', 'premium')  # can pay; a good website is no obstacle, a tool goes on top of it
OPEN = ('works', 'free')                # a site somebody can put a tool on
TEXTS = ('label', 'what', 'price', 'rent', 'proof', 'proof_says', 'trap')
LINKS = ('price_url', 'rent_url', 'proof_url')


def line(v: object) -> str:
    return ' '.join(str(v or '').split())


def clean(doc: object) -> Obj:
    """The research as the page may trust it: known kinds only, web links only, trades best first."""
    d = obj(doc)
    kinds = {k: {**{t: line(x.get(t)) for t in TEXTS}, **{u: link(x.get(u)) for u in LINKS}}
             for k, v in obj(d.get('kinds')).items() if (x := obj(v)).get('label')}
    trades: dict[str, Obj] = {
              k: {'tool': x['tool'], 'second': x.get('second') if x.get('second') in kinds else None, 'fit': x.get('fit'),
                  'needs': words(x.get('needs')), 'rank': x.get('rank') or 999,
                  **{t: line(x.get(t)) for t in ('why', 'show', 'ask')},
                  'examples': [{'firm': line(e.get('firm')), 'does': line(e.get('does')), 'url': u}
                               for e in rows(x.get('examples')) if (u := link(e.get('url')))]}
              for k, v in obj(d.get('trades')).items() if (x := obj(v)).get('tool') in kinds and x.get('fit') in FITS}
    ours = obj(d.get('ours'))
    told = ('set', 'group', 'kind', 'why', 'taken', 'order', 'see')
    verdict = [{t: line(x.get(t)) for t in ('icon', 'says')} for x in rows(d.get('verdict')) if x.get('says')]
    return {'made': d.get('made'), 'verdict': verdict, 'kinds': kinds,
            'trades': dict(sorted(trades.items(), key=lambda t: t[1]['rank'])),
            'products': [{**{t: line(x.get(t)) for t in told}, 'url': link(x.get('url'))}
                         for x in rows(d.get('products')) if x.get('group') and x.get('kind') in kinds],
            'avoid': [{t: line(x.get(t)) for t in ('what', 'why')} for x in rows(d.get('avoid')) if x.get('what')],
            'ours': {'says': line(ours.get('says')), 'url': u} if (u := link(ours.get('url'))) else None,
            'limits': words(d.get('limits'))}


def seen(doc: object) -> Obj:
    """{host: {pages, has, asks}} of one city."""
    return {h: {'pages': x.get('pages') or 0, 'asks': line(x.get('asks')), 'does': words(x.get('does')),
                'has': [{'kind': str(t.get('kind')), 'says': line(t.get('says')), 'url': link(t.get('url')),
                         'away': bool(t.get('away'))} for t in rows(x.get('has'))]}
            for h, v in obj(doc).items() if (x := obj(v))}


def fits(site: Obj, trade: Obj) -> list[Obj]:
    """The tools seen that do the job this trade wants one for: a tour does not stand in the way of a calculator."""
    return [t for t in cast(list[Obj], site.get('has') or []) if t['kind'] in (trade.get('tool'), trade.get('second'))]


def offer(firm: Obj, site: Obj, trade: Obj) -> str:
    """The kind of tool to offer this firm, or '': its trade wants one and it does the job the tool is for, it can pay,
    its site was read and neither shows such a tool nor links to one elsewhere (a hosted one may well be the firm's)."""
    if not trade or not site.get('pages') or fits(site, trade):
        return ''
    if trade.get('needs') and not set(trade['needs']) & set(site.get('does') or []):
        return ''
    good = firm.get('segment') in SELLABLE and firm.get('state') in OPEN and firm.get('wants') != 'no'
    return str(trade['tool']) if good else ''


def tally(firms: list[Obj], sites: Obj, trades: Obj) -> Obj:
    """{niche: {read, have, open, asks}}: of the sites read, how many have such a tool of their own, and how many
    firms could be offered one."""
    out: Obj = {}
    for f in firms:
        site, niche = obj(sites.get(str(f.get('host')))), str(f.get('niche'))
        if not site or niche not in trades or f.get('state') not in OPEN:
            continue
        n = out.setdefault(niche, {'read': 0, 'have': 0, 'open': 0, 'asks': 0})
        free = bool(offer(f, site, trades[niche]))
        n['read'] += 1
        n['have'] += any(not t['away'] for t in fits(site, trades[niche]))
        n['open'] += free
        n['asks'] += free and bool(site['asks'])
    return out


def facts(kind: str, site: Obj, trade: Obj, kinds: Obj) -> list[tuple[str, str]]:
    """What the letter's agent is told about the tool, as facts to check."""
    if not kind:
        return []
    k, example = obj(kinds.get(kind)), next(iter(trade['examples']), obj(None))
    return [('A tool to offer on top of their site', f"{k.get('label')}. {trade['why']}"),
            ('No such tool was seen', f"on the {site['pages']} saved pages of their site; look again before saying so"),
            ('Prices by writing in, their words', site.get('asks') or ''),
            ('Ask about it', trade['ask']), ('What to show them', trade['show']),
            ('A firm that has one', f"{example['firm']}, {example['url']}" if example else ''),
            ('Proof that it brings work', f"{k.get('proof')}: {k.get('proof_says')} Never promise more enquiries."),
            ('The trap', str(k.get('trap') or ''))]

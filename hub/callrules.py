# pyright: strict
"""May he call this firm with an offer? Each lead with a phone number on http://beacon/outreach says so, and why.

Czech law since 2022 (Electronic Communications Act 127/2005, § 96) is a yes-list, not a no-list: an offer by phone
needs the firm's yes, companies included, and a number taken from a public directory carries none unless the directory
says so. The joint guidance of the three authorities (RULES, answers A6, B1, B2, B5) leaves out existing customers and
numbers a firm put on its own website; a law firm reports the regulator fined such a call anyway and called the guidance
not binding (sedlakovalegal.cz/b2b-telemarketing, 2023), so a website is no yes here.
Asking for the yes by phone, e-mail or SMS counts as an offer too.

The state comes from where the number was found (a lead's `phone_from`, set by the list's reader) and from what the firm
told him, which wins:
  ok       the firm said yes, or is a client
  consent  a public directory: only with their yes
  check    their own website, a map, or a source nobody wrote down: nothing here says yes
  no       the firm said no: its number is no link anywhere on the page

POST /api/outreach/call (his login only): {"lead": id, "say": "no" | "yes" | "", "note"}. A yes needs its note (who
said it and when), because a yes that can't be shown counts for nothing. "" takes the last answer back. Market
(hub/marketmap.py) shows the same state from here, through Outreach.may_call. Every answer is
a new row and a lead's newest one counts, so what was said stays on file. A yes is for that lead only. A no also holds for
every lead with the same number, job search included, until the lead that said it takes it back; the answer of a lead no
longer on the page passes to the one that has its number now.
"""
import json
import re
import time
from collections.abc import Iterable
from typing import Any, cast

from store import Store

Obj = dict[str, Any]

SCHEMA = '''
CREATE TABLE IF NOT EXISTS call_answers (
  id INTEGER PRIMARY KEY,
  lead TEXT NOT NULL,      -- the lead's id on the page
  name TEXT NOT NULL,      -- the firm as it was called then
  numbers TEXT NOT NULL,   -- JSON list of the lead's numbers (number_key)
  say TEXT NOT NULL,       -- no | yes | '' (taken back)
  note TEXT NOT NULL,
  at REAL NOT NULL
);
'''
RULES = ('https://uoou.gov.cz/media/verejnost/'
         'telemarketing-vykladove-stanovisko-s-odpovedmi-na-nejcastejsi-dotazy-verejnosti.pdf')
SAYS = ('no', 'yes', '')
NOTE_MAX = 500
# Czech and Slovak: nine digits, and not the hours or extension after them
PHONE = re.compile(r'(?<!\d)(?:(?:\+|00)?42[01][ -]?)?\d{3}[ -]?\d{3}[ -]?\d{3}(?!\d)')
WORDS = {'ok': 'OK to call', 'consent': 'Only with their yes', 'check': 'Check first', 'no': "Don't call"}
# where a number was found -> (what the card calls it, the state, why)
FROM: dict[str, tuple[str, str, str]] = {
    'website': ('Their own website', 'check',
                'The official guidance allows it, but the regulator has fined such calls. Safe only with their yes.'),
    'directory': ('A public directory', 'consent', 'An offer by phone needs their yes, companies included.'),
    'maps': ('Google Maps', 'check', 'Not settled whether Maps counts as a directory. Get their yes first.'),
    'osm': ('OpenStreetMap', 'check', 'Not settled whether an open map counts as a directory. Get their yes first.'),
}
UNKNOWN = ('Not written down', 'check', 'Nobody noted where this number came from. Find out before you call.')


def number_key(text: str) -> str:
    """A number as its last nine digits, so '+420 601 000 001' and '601000001' are one."""
    return re.sub(r'\D', '', text)[-9:]


def _phone_rows(lead: Obj) -> list[Obj]:
    sections = cast(list[Obj], lead.get('detail') or [])
    rows = [r for s in sections for r in cast(list[Obj], s.get('rows') or [])]
    return [r for r in rows if str(r.get('url') or '').startswith('tel:')]


def numbers(lead: Obj) -> list[str]:
    """Every number the lead's phone rows name; one row may hold two."""
    found: list[str] = []
    for r in _phone_rows(lead):
        found += [number_key(n) for n in (*re.split(r'[;,/]', str(r['url'])[4:]), *PHONE.findall(str(r.get('text') or '')))]
    return sorted({n for n in found if len(n) == 9})


def _silenced(lead: Obj) -> Obj:
    """The lead with its numbers as plain text: nothing on the page can dial a firm that said no."""
    dead = {id(r) for r in _phone_rows(lead)}
    detail: list[Obj] = []
    for s in cast(list[Obj], lead.get('detail') or []):
        rows = [{**r, 'url': ''} if id(r) in dead else r for r in cast(list[Obj], s.get('rows') or [])]
        detail.append({**s, 'rows': rows} if rows else s)
    return {**lead, 'detail': detail}


class CallRules:
    def __init__(self, store: Store):
        self.store = store
        with store.connect() as con:
            con.executescript(SCHEMA)

    def mark(self, leads: Iterable[Obj], skip: str = '', listed: Iterable[str] = ()) -> list[Obj]:
        """The leads, each one with a number carrying `call`; the group `skip` (the job search) sells nothing by phone, so
        it carries none, but a refused number is no link there either. `listed`: ids of leads on Outreach's page when these
        are firms of another page (Market), so a no said there still names who said it."""
        page = list(leads)
        here = {str(x['id']) for x in page} | set(listed)
        rows: list[Obj] = []
        with self.store.connect() as con:
            for r in con.execute('SELECT id, lead, name, numbers, say, note, at FROM call_answers ORDER BY id DESC'):
                rows.append({**dict(r), 'numbers': set(json.loads(r['numbers'])), 'here': r['lead'] in here})
        out: list[Obj] = []
        for x in page:
            got = self._one(x, rows)
            out.append(got if x.get('project') != skip else _silenced(x) if got.get('call', {}).get('state') == 'no' else x)
        return out

    @staticmethod
    def _heard(lead: Obj, nums: list[str], rows: list[Obj]) -> tuple[str, Obj]:
        """(no | yes | '', its row): the lead's own newest answer, or a no from another lead with one of its numbers.
        Only a no passes on, never a yes. The no of a lead that left the page (a firm renamed) counts as this lead's
        own, so it can be taken back here: an answer given here later about the same number ends it."""
        newest: dict[str, Obj] = {}  # rows come newest first
        for r in rows:
            newest.setdefault(str(r['lead']), r)
        own = newest.pop(str(lead['id']), None)
        if own and own['say'] == 'no':
            return 'no', own
        noes = [r for r in newest.values() if r['say'] == 'no' and r['numbers'] & set(nums)]
        shared = next((r for r in noes if r['here']), None)
        if shared:
            return 'no', {**shared, 'via': shared['name']}
        for r in noes:
            if not own or own['id'] < r['id'] or not r['numbers'] & set(nums) <= own['numbers']:
                return 'no', r
        return (str(own['say']), own) if own else ('', {})

    def _one(self, lead: Obj, rows: list[Obj]) -> Obj:
        nums = numbers(lead)
        said, row = self._heard(lead, nums, rows)
        if not nums and not said:
            return lead
        source, state, why = FROM.get(str(lead.get('phone_from') or ''), UNKNOWN)
        if lead.get('status') == 'client':
            state, why = 'ok', 'Already a client: the rule leaves out your own customers.'
        if said == 'yes':
            state, why = 'ok', 'They said yes.'
        elif said == 'no':
            state, why = 'no', f'Same number as {row["via"]}, who said no.' if row.get('via') else 'They said no.'
        call = {'state': state, 'word': WORDS[state], 'why': why, 'from': source if nums else '', 'rules': RULES}
        if said:
            call |= {'said': said, 'note': row['note'], 'at': row['at'], 'via': row.get('via', '')}
        return {**(_silenced(lead) if state == 'no' else lead), 'call': call}

    def answer(self, lead: Obj, say: str, note: str) -> None:
        """Keeps what the firm told him. `lead` is the lead as built, its numbers still on it."""
        note = ' '.join(note.split())[:NOTE_MAX]
        if say not in SAYS:
            raise ValueError('say: no, yes or empty')
        if say == 'yes' and not note:
            raise ValueError('a yes needs a note: who said it and when')
        with self.store.connect() as con:
            con.execute('INSERT INTO call_answers (lead, name, numbers, say, note, at) VALUES (?, ?, ?, ?, ?, ?)',
                        (str(lead['id']), str(lead.get('name') or ''), json.dumps(numbers(lead)), say, note, time.time()))

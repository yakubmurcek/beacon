# pyright: strict
"""May he call this firm with an offer? Each lead with a phone number on http://beacon/outreach says so, and why.

Czech law since 2022 (Electronic Communications Act 127/2005, § 96) is a yes-list, not a no-list: an offer by phone
needs the firm's yes, companies included, and a number taken from a public directory carries none unless the directory
says so. The joint guidance of the three authorities (RULES, answers A6, B1, B2, B5) leaves out existing customers and
numbers a firm put on its own website; the regulator has still fined calls to such numbers, so a website is no yes here.
Asking for the yes by phone, e-mail or SMS counts as an offer too.

The state comes from where the number was found (a lead's `phone_from`, set by the list's reader) and from what the firm
told him, which wins:
  ok       the firm said yes, or is a client
  consent  a public directory: only with their yes
  check    their own website, a map, or a source nobody wrote down: nothing here says yes
  no       the firm said no: its number is no link anywhere on the page

POST /api/outreach/call (his login only): {"lead": id, "say": "no" | "yes" | "", "note"}. A yes needs its note (who
said it and when), because a yes that can't be shown counts for nothing. "" takes the last answer back. Every answer is
a new row and the newest one counts, so what was said stays on file. It holds for the lead and for every lead with the
same number, whatever list that one is in.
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
PHONE = re.compile(r'\+?\d(?:[ ()-]{0,2}\d){8,14}')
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
        found += [number_key(n) for n in (str(r['url'])[4:], *PHONE.findall(str(r.get('text') or '')))]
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

    def _answers(self) -> dict[str, Obj]:
        """The newest answer under each lead id and each number."""
        out: dict[str, Obj] = {}
        with self.store.connect() as con:
            for r in con.execute('SELECT lead, numbers, say, note, at FROM call_answers ORDER BY id'):
                for key in (str(r['lead']), *cast(list[str], json.loads(r['numbers']))):
                    out[key] = {'say': str(r['say']), 'note': str(r['note']), 'at': float(r['at'])}
        return out

    def mark(self, leads: Iterable[Obj], skip: str = '') -> list[Obj]:
        """The leads, each one with a number carrying `call`; the group `skip` (the job search) sells nothing by phone."""
        answers = self._answers()
        return [x if x.get('project') == skip else self._one(x, answers) for x in leads]

    @staticmethod
    def _one(lead: Obj, answers: dict[str, Obj]) -> Obj:
        nums = numbers(lead)
        heard = [answers[k] for k in (str(lead['id']), *nums) if k in answers]
        said = max(heard, key=lambda a: float(a['at']), default={'say': ''})
        if not nums and not said['say']:
            return lead
        source, state, why = FROM.get(str(lead.get('phone_from') or ''), UNKNOWN)
        if lead.get('status') == 'client':
            state, why = 'ok', 'Already a client: the rule leaves out your own customers.'
        if said['say'] == 'yes':
            state, why = 'ok', 'They said yes.'
        elif said['say'] == 'no':
            state, why = 'no', 'They said no.'
        call = {'state': state, 'word': WORDS[state], 'why': why, 'from': source if nums else '', 'rules': RULES}
        if said['say']:
            call |= {'said': said['say'], 'note': said['note'], 'at': said['at']}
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

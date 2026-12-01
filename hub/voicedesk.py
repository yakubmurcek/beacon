# pyright: strict
"""Talk to the team from the desk (task 2207): what his spoken words mean, in Czech or English, and what to say back.

The desk's speaker box records a held-button turn, the hub transcribes it (`POST /api/talk/hear`, header
`X-Talk-Lang: cs | auto` for Czech), then `POST /api/talk/intent` turns the words into one intent with a read-back
line. Nothing here sends, stores or calls a model: the box reads the line back, and only a heard "yes"
(`expect: confirm`) lets it act through the paths that already exist (a card answer, a session answer, `tasks add`).

- Intents: a card answer ("ano", "teď ne", "dvojka", own words), a confirm (yes / anything else is no), steering a
  session ("řekni <session>: <message>", resolved against the live session names it is given), dictation (a task or a
  brain note, picked by the opening phrase), the evening handoff and the playtest narrator.
- Each intent names the desk switch it needs (task 2205's keys) and whether it is on. Until those switches are wired,
  every one reports off, so the box keeps its old behaviour.
- Transcripts often drop diacritics ("ted ne", "rekni"): words are compared folded, the message itself is kept as said.
- `plain_failure` turns any talk failure into one plain sentence the box can say, never "the model gave no answer".
"""
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, cast

Intent = dict[str, Any]
Session = Mapping[str, Any]

LANGS = ('en', 'cs')
FEATURE = {  # intent kind -> the desk switch it needs (hub/desk.py, task 2205)
    'yes': 'voice_card', 'later': 'voice_card', 'option': 'voice_card', 'words': 'voice_card',
    'steer': 'steer_agent', 'task': 'dictate', 'note': 'dictate',
    'playtest': 'playtest_narrator', 'handoff': 'evening_handoff',
}
MAX_TEXT = 2000

YES = {'ano', 'jo', 'jj', 'jasne', 'jasne ze jo', 'dobre', 'souhlasim', 'hotovo', 'posli', 'posli to', 'udelej to',
       'no jo', 'yes', 'yeah', 'yep', 'yup', 'ok', 'okay', 'sure', 'done', 'send', 'send it', 'do it', 'go ahead',
       'yes please', 'correct'}
YES_WORDS = {'ano', 'jo', 'jasne', 'posli', 'to', 'prosim', 'yes', 'yeah', 'ok', 'okay', 'sure', 'send', 'it',
             'please', 'do', 'go', 'ahead'}
LATER = {'ted ne', 'pozdeji', 'potom', 'pak', 'zitra', 'odloz', 'odloz to', 'ted ne diky', 'later', 'not now',
         'not yet', 'tomorrow', 'skip', 'snooze'}
ORDINAL = {
    1: {'1', 'jedna', 'jednicka', 'jednicku', 'prvni', 'one', 'first'},
    2: {'2', 'dva', 'dve', 'dvojka', 'dvojku', 'druha', 'druhy', 'druhou', 'druhe', 'two', 'second'},
    3: {'3', 'tri', 'trojka', 'trojku', 'treti', 'three', 'third'},
    4: {'4', 'ctyri', 'ctyrka', 'ctyrku', 'ctvrta', 'ctvrty', 'ctvrtou', 'four', 'fourth'},
    5: {'5', 'pet', 'petka', 'petku', 'pata', 'paty', 'patou', 'five', 'fifth'},
}
ORDINAL_FILLER = {'moznost', 'moznosti', 'cislo', 'tu', 'ta', 'ten', 'to', 'beru', 'chci', 'vyber', 'option',
                  'number', 'the', 'one', 'take', 'pick', 'i', 'want', 'please', 'prosim'}
STEER_VERB = r'(?:rekni|napis|vzkaz|posli|tell|message|say to|write to)'
STEER_SEP = {'ze', 'that', 'aby'}  # dropped between the name and the message ("řekni X, že …"); "ať" stays
TASK_LEAD = ('napis ukol', 'pridej ukol', 'novy ukol', 'zapis ukol', 'ukol', 'add a task', 'add task', 'new task', 'task')
NOTE_LEAD = ('napis poznamku', 'zapis poznamku', 'poznamka do mozku', 'poznamku', 'poznamka', 'zapamatuj si', 'do mozku',
             'brain note', 'note to brain', 'note', 'remember')
HANDOFF = ('dobrou noc', 'konec dne', 'jdu spat', 'koncim na dnes', 'koncim', 'good night', 'goodnight',
           'end of day', 'handoff', 'wrap up', 'wrap up the day')
PLAYTEST = ('playtest', 'hraju', 'jdu hrat', 'zacinam hrat', 'start playtest', 'start the playtest')


def hear_lang(value: object) -> str:
    """X-Talk-Lang for hearing: 'cs-CZ' is Czech, 'auto' lets the service detect it, anything else is English."""
    v = str(value or '').strip().lower()
    return 'cs' if v.startswith('cs') else 'auto' if v == 'auto' else 'en'


def lang_of(value: object) -> str:
    """A request's language: 'cs' when asked for, else English (the old behaviour)."""
    return 'cs' if str(value or '').strip().lower().startswith('cs') else 'en'


def fold(text: object) -> str:
    """Lower case, no diacritics, the same length as the text, so a match's span cuts the original words."""
    out: list[str] = []
    for c in str(text or ''):
        base = unicodedata.normalize('NFKD', c)[:1] or c
        out.append(base.lower()[:1] or base)
    return ''.join(out)


WORD = re.compile(r"[0-9a-z]+(?:'[0-9a-z]+)*")  # one spoken word in folded text; "don't" stays one


def words_of(text: object) -> str:
    """Folded words, punctuation gone: "Teď ne!" -> "ted ne"."""
    return ' '.join(m.group().replace("'", '') for m in WORD.finditer(fold(text)))


def clean(text: object) -> str:
    """One line, composed (a transcript may come decomposed: "teď" as t-e-d-caron), curly apostrophes straight."""
    text = unicodedata.normalize('NFC', str(text or '')).replace('\u2019', "'")
    return ' '.join(text.split())[:MAX_TEXT]


def quote(text: str, lang: str) -> str:
    return f'„{text}“' if lang == 'cs' else f'“{text}”'


def ordinal(w: str) -> int | None:
    """'dvojka' / 'option two' / 'the second one' -> 2; None when it is not just a number."""
    toks = w.split()
    nums = [n for t in toks for n, names in ORDINAL.items() if t in names]
    rest = [t for t in toks if not any(t in names for names in ORDINAL.values())]
    if len(toks) > 5 or not nums or any(t not in ORDINAL_FILLER for t in rest):
        return None
    if len(set(nums)) == 1:
        return nums[0]
    # "the second one": "one" is a filler there, so it is 2, not 1 and 2
    real = {n for t in toks if t != 'one' for n, names in ORDINAL.items() if t in names}
    return real.pop() if len(real) == 1 else None


def answer_card(text: object, options: Iterable[object] = (), lang: str = 'en') -> Intent:
    """His reply to the one card the box just read: yes (the card's own pick), later, an option, or his own words."""
    said = clean(text)
    w = words_of(said)
    # (position in the list he was sent, label): an empty label keeps its number
    numbered = [(i + 1, clean(o)) for i, o in enumerate(options)]
    opts = [o for _, o in numbered if o]
    if not w:
        return unclear(lang)
    for o in opts:  # he said an option's own label: that wins over yes / later ("Ano" on an Ano / Ne card)
        if words_of(o) == w:
            return {'kind': 'option', 'answer': o, 'option': next(i for i, x in numbered if x == o),
                    'say': f'Odpovím {quote(o, lang)}. Poslat?' if lang == 'cs'
                    else f"I'll answer {quote(o, lang)}. Send it?"}
    if w in LATER:
        return {'kind': 'later', 'answer': None,
                'say': 'Odložím to na později. Platí?' if lang == 'cs' else "I'll put it off for later. OK?"}
    if w in YES:
        return {'kind': 'yes', 'answer': 'yes',
                'say': 'Odpovím ano. Poslat?' if lang == 'cs' else "I'll answer yes. Send it?"}
    n = ordinal(w)
    if n is not None:
        pick = next((o for i, o in numbered if i == n and o), None)
        if pick is None:
            have = len(numbered)
            cs_noun = 'možnost' if have == 1 else 'možnosti' if have < 5 else 'možností'
            return unclear(lang, f'Tahle karta má jen {have} {cs_noun}.' if lang == 'cs' and opts
                           else 'Tahle karta nemá číslované možnosti.' if lang == 'cs'
                           else f"This card has only {have} option{'' if have == 1 else 's'}." if opts
                           else 'This card has no numbered options.')
        return {'kind': 'option', 'answer': pick, 'option': n,
                'say': f'Odpovím {quote(pick, lang)}. Poslat?' if lang == 'cs'
                else f"I'll answer {quote(pick, lang)}. Send it?"}
    return {'kind': 'words', 'answer': said,
            'say': f'Odpovím {quote(said, lang)}. Poslat?' if lang == 'cs'
            else f"I'll answer {quote(said, lang)}. Send it?"}


def confirm(text: object, lang: str = 'en') -> Intent:
    """The read-back's answer: only a clear yes acts; anything else (no, silence, other words) does not."""
    w = words_of(text)
    toks = w.split()
    yes = w in YES or (bool(toks) and toks[0] in YES and set(toks) <= YES_WORDS)  # "ano, pošli to", "yes, send it"
    return {'kind': 'confirm', 'yes': yes,
            'say': None if yes else ('Dobře, nic neposílám.' if lang == 'cs' else 'OK, nothing sent.')}


def unclear(lang: str, why: str | None = None) -> Intent:
    ask = 'Nerozuměl jsem, řekni to prosím znovu.' if lang == 'cs' else "I didn't catch that; say it again, please."
    return {'kind': 'unclear', 'say': f'{why} {ask}' if why else ask}


def name_tokens(name: object) -> list[str]:
    return words_of(name).split()


def resolve(rest_words: str, sessions: Sequence[Session]) -> tuple[Session | None, int, list[Session]]:
    """The session whose name the words start with: (session, words used) or (None, candidates)."""
    toks = rest_words.split()
    best_n, tied = 0, list[Session]()
    for s in sessions:
        nt = name_tokens(s.get('name'))
        n = 0
        for start in range(len(nt)):  # the spoken words match a run of the name's words, from any of them
            k = 0
            while k < len(toks) and start + k < len(nt) and same_word(toks[k], nt[start + k]):
                k += 1
            n = max(n, k)
        if n and sum(len(t) for t in toks[:n]) < 3:  # "a" or "to" alone never picks a session
            n = 0
        if n > best_n:
            best_n, tied = n, [s]
        elif n and n == best_n:
            tied.append(s)
    if not best_n:
        return None, 0, []
    whole = [t for t in tied if len(name_tokens(t.get('name'))) == best_n]
    if len(tied) > 1 and len(whole) == 1:  # "beacon" is the session named beacon, not beacon-voice
        tied = whole
    if len(tied) > 1:
        return None, best_n, tied
    return tied[0], best_n, tied


def same_word(said: str, name: str) -> bool:
    """A spoken word is a name's word, Czech case endings allowed: "Beaconu" / "Lighthousovi" is Beacon / Lighthouse."""
    if said == name or len(name) < 3 or len(said) - len(name) > 3:
        return said == name
    # the ending is added ("Beaconu"), or replaces a final vowel ("Lighthousu", "Lucii")
    return said.startswith(name) or (len(name) >= 4 and name[-1] in 'aeiouy' and said.startswith(name[:-1]))


def steer(said: str, sessions: Sequence[Session], lang: str) -> Intent | None:
    f = fold(said)
    m = re.match(rf'\s*{STEER_VERB}\b[\s,:]*(?:(?:to|the|do|pro)\s+)?', f)
    if not m:
        return None
    rest = said[m.end():]
    rest_words = words_of(rest)
    s, used, tied = resolve(rest_words, sessions)
    if not s:
        if tied:
            names = ', '.join(clean(t.get('name')) for t in tied[:3])
            return unclear(lang, f'Myslíš {names}?' if lang == 'cs' else f'Do you mean {names}?')
        return {**unclear(lang, 'Takovou session nevidím.' if lang == 'cs' else "I don't see a session by that name."),
                'miss': True}
    # Cut the spoken name off the original text by the folded words' spans (fold keeps the length), then a separator.
    runs = list(WORD.finditer(fold(rest)))
    cut = runs[used - 1].end() if used <= len(runs) else len(rest)
    msg = rest[cut:].lstrip(' ,:;-\u2013\u2014.')
    first = WORD.match(fold(msg))
    if first and first.group() in STEER_SEP:
        msg = msg[first.end():].lstrip(' ,:;')
    msg = clean(msg)
    if not msg:
        return unclear(lang, 'Co mu mám vzkázat?' if lang == 'cs' else 'What should I tell it?')
    name = clean(s.get('name'))
    return {'kind': 'steer', 'target': s.get('id'), 'name': name, 'message': msg,
            'say': f'Pošlu do {name}: {quote(msg, lang)}. Poslat?' if lang == 'cs'
            else f'To {name}: {quote(msg, lang)}. Send it?'}


def lead(said: str, phrases: Iterable[str]) -> str | None:
    """The words after one of the opening phrases (longest first), or None."""
    f = fold(said)
    for p in sorted(phrases, key=len, reverse=True):
        m = re.match(rf'\s*{re.escape(p)}\b[\s,:.;-]*', f)
        if m:
            return said[m.end():]
    return None


def command(text: object, sessions: Sequence[Session] = (), lang: str = 'en') -> Intent:
    """A held-button turn with no card being read: steer, dictate, playtest or the evening handoff."""
    said = clean(text)
    if not words_of(said):
        return unclear(lang)
    hit = steer(said, sessions, lang)
    if hit and not hit.pop('miss', False):  # a steer, or which of two sessions; a miss may still be dictation
        return hit
    for kind, phrases in (('task', TASK_LEAD), ('note', NOTE_LEAD)):
        body = lead(said, phrases)
        if body is not None:
            body = clean(body)
            if not body:
                return unclear(lang, 'Co mám zapsat?' if lang == 'cs' else 'What should I write down?')
            what = ('Nový úkol' if kind == 'task' else 'Poznámka do mozku') if lang == 'cs' \
                else ('New task' if kind == 'task' else 'Brain note')
            return {'kind': kind, 'text': body,
                    'say': f'{what}: {quote(body, lang)}. Uložit?' if lang == 'cs'
                    else f'{what}: {quote(body, lang)}. Save it?'}
    if hit:  # a steer verb with no session it names ("pošli to"): say so
        return hit
    w = words_of(said)
    if any(w == p or w.startswith(p + ' ') for p in HANDOFF):
        return {'kind': 'handoff', 'say': None}  # the box reads what still runs, then asks about the PC itself
    if any(w == p or w.startswith(p + ' ') for p in PLAYTEST):
        return {'kind': 'playtest', 'say': 'Poslouchám, hraj.' if lang == 'cs' else "I'm listening; go play."}
    return unclear(lang)


def as_dict(o: object) -> dict[str, Any]:
    """A JSON object from a request body, typed."""
    return cast(dict[str, Any], o) if isinstance(o, dict) else {}


def label_of(o: object) -> object:
    """A card option: its label, or the option itself when it is plain text."""
    d = as_dict(o)
    return d.get('label') if isinstance(o, dict) else o


def understand(body: object, feature_on: Callable[[str], object] | None = None) -> Intent:
    """POST /api/talk/intent: {text, lang, expect: card|confirm|command, options, sessions: [{id, name}]}."""
    req = as_dict(body)
    if not isinstance(body, dict):
        raise ValueError('expected a JSON object')
    lang = lang_of(req.get('lang'))
    expect = req.get('expect') or ('card' if req.get('options') is not None else 'command')
    if expect not in ('card', 'confirm', 'command'):
        raise ValueError('expect: card, confirm or command')
    text = req.get('text')
    if expect == 'confirm':
        return confirm(text, lang)
    if expect == 'card':
        opts: object = req.get('options') or []
        if not isinstance(opts, list):
            raise ValueError('options: a list')
        out = answer_card(text, [label_of(o) for o in cast(list[object], opts)], lang)
    else:
        sessions: object = req.get('sessions') or []
        if not isinstance(sessions, list):
            raise ValueError('sessions: a list of {id, name}')
        out = command(text, [d for d in map(as_dict, cast(list[object], sessions)) if d], lang)
    key = FEATURE.get(out['kind'])
    if key:
        out['feature'] = key
        out['enabled'] = bool(feature_on and feature_on(key))
    return out


# (does it match: f(exception class name, lower-case message), English, Czech), first match wins
FAILURES: tuple[tuple[Callable[[str, str], object], str, str], ...] = (
    (lambda name, msg: name == 'CapReached',
     "Today's voice minutes are used up; it works again tomorrow.",
     'Dnešní minuty hlasu jsou vyčerpané, zítra to zase půjde.'),
    (lambda name, msg: 'claude' in msg and any(k in msg for k in ('401', 'login', 'auth', 'expired', 'credential')),
     "The hub's Claude login has run out and needs a fresh sign-in.",
     'Přihlášení hubu ke Claude vypršelo, potřebuje se znovu přihlásit.'),
    (lambda name, msg: 'no openai key' in msg or 'no key' in msg,
     'The hub has no key for the speech service.', 'Hub nemá klíč ke službě pro řeč.'),
    (lambda name, msg: re.match(r'\s*(401|403)\b', msg),
     "The speech service refused the hub's login.", 'Služba pro řeč odmítla přihlášení hubu.'),
    (lambda name, msg: re.match(r'\s*429\b', msg),
     'The speech service is over its limit; try again in a minute.', 'Služba pro řeč je přetížená, zkus to za minutu.'),
    (lambda name, msg: re.match(r'\s*5\d\d\b', msg),
     'The speech service is down right now; try again in a minute.', 'Služba pro řeč teď nejede, zkus to za minutu.'),
    (lambda name, msg: any(k in msg for k in ('timed out', 'timeout', 'urlopen', 'name or service', 'connection',
                                               'unreachable')),
     "The hub can't reach the speech service right now.", 'Hub se teď nedostane ke službě pro řeč.'),
    (lambda name, msg: 'no audio' in msg or 'too long' in msg,
     'I heard nothing; hold the button and speak.', 'Nic jsem neslyšel, podrž tlačítko a mluv.'),
    (lambda name, msg: 'did not parse' in msg,
     'The speech service sent back something I could not read.', 'Služba pro řeč vrátila něco, čemu nerozumím.'),
    (lambda name, msg: 'needs a tap' in msg,
     'This one needs a tap on Decisions, not a spoken yes.', 'Tohle potřebuje ťuknutí v Rozhodnutích, ne hlasové ano.'),
    (lambda name, msg: 'is gone' in msg,
     'That card is already answered or gone.', 'Ta karta už je zodpovězená nebo pryč.'),
    (lambda name, msg: name in ('ValueError', 'JSONDecodeError') or msg.startswith('bad request'),
     'The desk sent the hub something it could not use.', 'Hub nerozuměl tomu, co mu stůl poslal.'),
)


def plain_failure(exc: BaseException | None, lang: str = 'en') -> str:
    """One sentence the desk can say for a failed talk call: what broke, in words he can act on."""
    name, msg = type(exc).__name__, str(exc or '').lower()
    for match, en, cs in FAILURES:
        if match(name, msg):
            return cs if lang == 'cs' else en
    return ('Na hubu se něco pokazilo, podrobnosti jsou v jeho logu.' if lang == 'cs'
            else 'Something on the hub failed; the details are in its log.')

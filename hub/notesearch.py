# pyright: strict
"""Finding the note that answers a question asked in plain words (English or Czech). No model, no cost.

A question is not a list of keywords: "when must an agent stop and wait for a human" shares two or three words
with the note that answers it. So nothing has to match in full. Each note gets the BM25 score of the words it does
share (a rare word counts more than a common one, a word in the title more than one in the text), times how much of
the question it covers, times what kind of note it is: written to be read, or raw material.

  words    accents off, endings off (`stem`: agents / agenti / agentů = agent), question words dropped
  Czech    the notes are English, so a Czech word also looks for its English one (`CZECH`), at a small discount
  order    `standing`: a reference note before a research dump, a dump before the voice log
"""
import functools
import heapq
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

WORD = re.compile(r'[a-z0-9]+')

# Words a question is built from. They say nothing about its subject. Folded (no accents), whole words.
STOP = frozenset(WORD.findall('''
    a about after all also am an and any anything are as at be because been before being best better between both but by can
    could did do does doing done each else even ever every few for from get gets getting give go goes going good got had has
    have having he her here him his how i if in instead into is it its itself just keep keeps know let like made make makes
    many may me mean might more most much must my need needs never no nor not now of off on once one only onto or other our
    out over own please put really same say says she should show so some something still such take takes tell than that the
    their them then there these they thing things this those through to too under until up us use used uses using very want
    wants was way ways we well were what whats when where whether which while who whose why will with within without would
    yes yet you your aby ale ani asi az bez bude budu by byl byla bylo byt byva ci co coz dat dela delam delat den do dobre
    ho i ja jak jake jaka jaky jakou je jeho jeji jen jenom jeste ji jim jinak jsem jsi jsme jsou jste k kam kazdy kde kdo
    kdy kdyz ke kolik kolika ktera ktere ktery kterou kvuli ma maji mam mame mas mel mela melo mezi mi mit mne mnou moc mohu
    moje mozna mu muj musi musim muze muzes muzu na nad nam nas ne nebo neco nej nejak nejde nejvic nejlepsi nekdo nektere
    nekdy neni nez nic o od ona oni ono pak po pod podle pokud potom potrebuju prave pred pres pri pro proc proto protoze s
    se si sve svou svuj svoje ta tady tak take takhle tam te ted ten tento teto ti tim toho tom tomu toto treba tu ty u uz v
    vam vas ve vic vice vsak vse vsechno vy vzdy z za zda ze
'''))

# Czech stem -> the English words a note would use. General words of the notes' subjects, not a dictionary.
CZECH = {
    'schvalen': 'approval approve', 'souhlas': 'approval consent', 'povolen': 'permission', 'pravidl': 'rule',
    'clovek': 'human people', 'lid': 'people', 'lide': 'people', 'pocka': 'wait', 'pockat': 'wait', 'cekat': 'wait',
    'zastavit': 'stop', 'rizik': 'risk', 'nebezpecn': 'risky dangerous', 'bezpecn': 'safe security', 'poslat': 'send',
    'zaplat': 'pay', 'zaplatit': 'pay', 'platit': 'pay', 'mazat': 'delete', 'smazat': 'delete', 'psat': 'write',
    'napsat': 'write', 'prirozen': 'natural', 'cestin': 'czech', 'cesk': 'czech', 'pism': 'font', 'cena': 'price',
    'ceny': 'price', 'cene': 'price', 'stoji': 'price cost', 'naklad': 'cost', 'focen': 'photography', 'fotk': 'photo',
    'akce': 'event', 'akci': 'event', 'setkan': 'meeting event', 'firemn': 'business', 'firma': 'company business',
    'firmy': 'company business', 'podnikan': 'business', 'podnikatel': 'founder owner', 'majitel': 'owner',
    'zakaznik': 'customer client', 'klient': 'client', 'prodej': 'sales', 'nabidk': 'offer', 'hledat': 'find search',
    'najit': 'find', 'vyhledavan': 'search', 'pamet': 'memory', 'misto': 'space', 'zaloh': 'backup', 'zalohovat': 'backup',
    'obnovit': 'restore', 'pocitac': 'computer', 'telefon': 'phone', 'heslo': 'password', 'hesla': 'password', 'klic': 'key',
    'pripojen': 'connection', 'chyba': 'error', 'chyby': 'error', 'opravit': 'fix', 'nastaven': 'setup settings',
    'nastavit': 'setup', 'soubor': 'file', 'slozk': 'folder', 'nahravk': 'recording', 'prepis': 'transcription transcript',
    'hlas': 'voice', 'prohlizec': 'browser', 'strank': 'page site website', 'aplikac': 'app', 'hra': 'game', 'hry': 'game',
    'hrac': 'player', 'spusten': 'launch', 'vydan': 'release', 'reklam': 'ads', 'dane': 'tax', 'odvod': 'levies insurance',
    'pojisten': 'insurance', 'zakon': 'law', 'smlouv': 'contract', 'kod': 'code', 'kvalit': 'quality',
    'kontrol': 'check review', 'sloucit': 'merge', 'samostatn': 'independent', 'nezavisl': 'independent', 'dlouh': 'long',
    'velk': 'big', 'rychl': 'fast', 'pomal': 'slow', 'rozdil': 'difference', 'rozhodnut': 'decision', 'napad': 'idea',
    'penize': 'money', 'penez': 'money', 'vydelat': 'earn money', 'prace': 'work job', 'praci': 'work job',
    'pohovor': 'interview', 'navyk': 'habit', 'elektrin': 'electricity',
}
ENGLISH = {'memory': 'ram', 'pc': 'windows'}  # and a few words the notes know by another name
OTHER_WEIGHT = 0.8  # another word for it is a guess: worth a little less than the one he typed

ENDINGS = ('ations', 'ation', 'ings', 'ing', 'ness', 'edly', 'ied', 'ies',
           'ovi', 'ami', 'emi', 'ich', 'ych', 'ach', 'ech', 'imi', 'ymi',
           'eho', 'emu', 'ed', 'es', 'ly', 'er', 'or', 'ou', 'em', 'um', 'am', 'im', 'ym', 'ej', 'al',
           'y', 's', 'i', 'a', 'e', 'o', 'u')
STEM_MIN = 4  # letters that must stay: code stays code, codes becomes code


def fold(text: str) -> str:
    """Lowercase, accents off."""
    text = text.lower()
    return text if text.isascii() else ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))


@functools.lru_cache(maxsize=200_000)
def stem(word: str) -> str:
    """A folded word without its ending, English or Czech; short words and numbers stay as they are."""
    if word[-1:].isdigit():
        return word
    for end in ENDINGS:
        if word.endswith(end) and len(word) - len(end) >= STEM_MIN:
            return word[:-len(end)]
    return word


def tokens(text: str) -> list[str]:
    return [stem(w) for w in WORD.findall(fold(text))]


def subject(q: str) -> list[dict[str, float]]:
    """What a question is about: one entry per word that matters, each with the stems that meet it and their worth
    (a Czech word is met by its English ones too). Nothing but question words ("what is this"): all of them count."""
    raw = list(dict.fromkeys(WORD.findall(fold(q))))
    kept = [w for w in raw if w not in STOP and (len(w) > 1 or w.isdigit())] or raw
    out: list[dict[str, float]] = []
    for w in kept:
        other = ENGLISH.get(w) or CZECH.get(w) or CZECH.get(stem(w)) or ''
        out.append({**{stem(e): OTHER_WEIGHT for e in other.split()}, stem(w): 1.0})
    return out


def marks(q: str) -> list[str]:
    """What to light up in a result: the starts of the words that count."""
    return sorted({w for group in subject(q) for w in group if len(w) > 1})


def standing(path: str) -> float:
    """How much a note counts by where it lives: written to be read, or material it was written from."""
    parts = path.split('/')
    if 'voice' in parts[:2]:
        return 0.35  # drafts and how he corrected them
    if {'raw', 'sources', 'frag', 'gen'} & set(parts[:-1]):
        return 0.4  # saved pages and transcripts behind a report
    if len(parts) > 3 and parts[1] == 'reference':
        return 0.7 if parts[2] == 'research' else 0.8
    return 1.0


@dataclass
class Doc:
    path: str
    parts: list[Counter[str]]  # the text, a passage at a time: a long note is many subjects, a question is one
    strong: Counter[str]       # title, headings, file name, tags, the one-line summary
    lead: set[str]             # the title's own words


PART = 160  # words in a passage


def read(path: str, title: str, summary: str, tags: str, body: str) -> Doc:
    words, lead = tokens(body), tokens(title)
    strong = Counter(lead * 2 + tokens(path.rsplit('/', 1)[-1].removesuffix('.md')) + tokens(summary) + tokens(tags))
    for line in re.findall(r'^#{2,4} (.+)$', body, re.M):
        strong.update(tokens(line))
    # passages overlap by half, so an answer cut by one edge is whole in the next; raw material is not worth the memory
    step = PART // 2 if standing(path) > 0.5 else 4 * PART
    parts = [Counter(words[i:i + 2 * step]) for i in range(0, max(1, len(words) - step), step)]
    return Doc(path, parts, strong, set(lead))


K1, STRONG = 1.2, 1.5
CLOSE = 200  # notes read passage by passage for one question


class Index:
    def __init__(self, docs: Iterable[Doc]) -> None:
        self.docs = list(docs)
        self.where: dict[str, set[int]] = {}  # word -> the notes that have it
        for n, d in enumerate(self.docs):
            for w in set(d.strong).union(*d.parts):
                self.where.setdefault(w, set()).add(n)

    def rarity(self, word: str) -> float:
        n = len(self.where.get(word, ()))
        return math.log(1 + (len(self.docs) - n + 0.5) / (n + 0.5))

    def _score(self, d: Doc, groups: list[dict[str, float]], weight: list[float]) -> float:
        """A note's best passage: how well it meets each word of the question (by the word's best form, never the sum of
        its translations), times how much of the question it covers. The title and headings count in every passage."""
        rare = {w: self.rarity(w) for g in groups for w in g}
        whole, best = sum(weight) or 1.0, 0.0
        for part in d.parts:
            total = covered = 0.0
            for g, x in zip(groups, weight, strict=True):
                met = 0.0
                for w, worth in g.items():
                    tf = STRONG * min(d.strong[w], 3) + part[w]
                    if tf:
                        met = max(met, worth * rare[w] * tf * (K1 + 1) / (tf + K1))
                total += met
                covered += x if met else 0.0
            best = max(best, total * (0.3 + 0.7 * covered / whole))
        named = sum(x for x, g in zip(weight, groups, strict=True) if d.lead & g.keys()) / whole
        return best * (1 + named) * standing(d.path)

    def search(self, q: str, limit: int = 12) -> list[tuple[float, str]]:
        """(score, path), best first; results far weaker than the best one are left out."""
        # a word no note has (a typo, a name) is not held against the notes: it is left out of the whole
        known = [g for g in subject(q) if any(w in self.where for w in g)]
        weight = [max(self.rarity(w) for w in g if w in self.where) for g in known]
        rough: dict[int, float] = {}  # first the notes with most of the question's rare words, then those read closely
        for g, x in zip(known, weight, strict=True):
            for n in set[int]().union(*(self.where.get(w, set()) for w in g)):
                rough[n] = rough.get(n, 0.0) + x * standing(self.docs[n].path)
        close = heapq.nlargest(CLOSE, rough, key=lambda n: (rough[n], -n))
        hits = [(self._score(self.docs[n], known, weight), self.docs[n].path) for n in close]
        hits.sort(key=lambda x: (-x[0], x[1]))
        return [h for h in hits[:limit] if h[0] >= hits[0][0] * 0.15]


FENCE = re.compile(r'^\s*```')
HEADING = re.compile(r'^(#{1,6})\s+(\S.*)')
STARTS = re.compile(r'^\s*(?:[-*+]\s|\d+[.)]\s|\||>|#{1,6}\s|```|$)')  # a line that begins something new


def blocks(body: str) -> list[str]:
    """A note in pieces that stand or fall together: a paragraph, one bullet with its lines, a table row, a code block."""
    out: list[str] = []
    code = False
    for line in body.splitlines():
        fence = bool(FENCE.match(line))
        if out and (code or (not STARTS.match(line) and out[-1].strip() and not HEADING.match(out[-1]))):
            out[-1] += '\n' + line
        else:
            out.append(line)
        code ^= fence
    return out


def plain(md: str) -> str:
    """Markdown marks out, for one line of a result."""
    md = re.sub(r'\[([^\]\n]*)\]\([^)\s]*\)', r'\1', md)  # [words](link) -> words
    md = re.sub(r'\[\[(?:[^\]|\n]*\|)?([^\]\n]*)\]\]', r'\1', md)
    md = re.sub(r'https?://\S+', '', md)
    md = re.sub(r'`[^`]*`', lambda m: m.group().replace('|', '\x01'), md)  # a | inside code is no edge of a cell
    md = '\n'.join(line for line in md.split('\n') if line.strip(' \t:|-') or '--' not in line)  # no table ruler
    md = re.sub(r'^#+\s*|^\s*(?:[-*+]|\d+[.)])\s+', '', re.sub(r'\*\*|`', '', md), flags=re.M)
    md = re.sub(r'(?<![\w*])\*(?=\S)([^*\n]+)(?<=\S)\*(?![\w*])', r'\1', md)  # *leaning* words
    cells = [c.strip() for c in re.split(r'(?<!\|)\|(?!\|)', md.strip().strip('|'))]
    return ' · '.join(c for c in cells if c not in ('', '—', '-')).replace('\x01', '|')


def answer(md: str, q: str, size: int = 300) -> str:
    """The one paragraph, bullet or table row of a note that says most about the question, as plain words."""
    ask = {w: worth for g in subject(q) for w, worth in g.items()}
    pieces = [(plain(b), bool(HEADING.match(b) or FENCE.match(b))) for b in blocks(md)]
    found = [(text, {w for w in tokens(text) if w in ask}, head) for text, head in pieces if text]
    often = Counter(w for _, words, _ in found for w in words)
    best, out = 0.0, ''
    for text, words, head in found:
        worth = sum(ask[w] / (1 + math.log(often[w])) for w in words) * (0.3 if head or len(text) < 40 else 1)
        if worth > best + 1e-9:
            best, out = worth, text
    out = re.sub(r'\s+', ' ', out or next((t for t, _, head in found if not head), '')).strip()
    return out if len(out) <= size * 1.4 else passage(out, q, size)


def passage(text: str, q: str, size: int = 300) -> str:
    """The part of a note that says most about the question: where its rarest words stand closest together."""
    flat = re.sub(r'\s+', ' ', text).strip()
    ask = {w: worth for g in subject(q) for w, worth in g.items()}
    spots = [(m.start(), stem(m.group())) for m in WORD.finditer(same_length(flat))]
    spots = [(at, w) for at, w in spots if w in ask]
    often = Counter(w for _, w in spots)
    best, start = 0.0, 0
    for i, (at, _) in enumerate(spots):
        inside = {w for a, w in spots[i:i + 40] if a < at + size - 60}
        worth = sum(ask[w] / (1 + math.log(often[w])) for w in inside)
        if worth > best + 1e-9:
            best, start = worth, at
    near = max(flat.rfind(end, max(0, start - 110), start) for end in ('. ', '; ', ': '))
    start = near + 2 if near >= 0 else max(0, start - 50)  # from the start of its sentence when that is near
    if start and near < 0:
        start = flat.find(' ', start) + 1
    end = min(len(flat), start + size)
    if end < len(flat):
        end = max(flat.rfind(' ', start, end), start + size // 2)
    return ('…' if start else '') + flat[start:end].strip() + ('…' if end < len(flat) else '')


def same_length(text: str) -> str:
    """Folded one character for one, so a place found here is the same place in the text."""
    out: list[str] = []
    for c in text:
        f = fold(c)
        out.append(f if len(f) == 1 else ' ')
    return ''.join(out)

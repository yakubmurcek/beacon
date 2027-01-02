"""Outreach (http://beacon/outreach): every lead we researched or scraped, and every research report, in one place.

The data stays where it is; this reads it on request (cached until a source file changes):
  leads     the hand-kept ai-brain/knowledge/reference/outreach/leads.json, plus whatever scraped lists the brain's own
            knowledge/reference/outreach/sources.py reads (each list's format lives there, next to the lists)
  research  ai-brain/knowledge/reference/outreach/artifacts.json (claude.ai artifacts, which the hub cannot list
            itself) + research-files.json + every run folder and .md file in knowledge/reference/research/ and
            market-research/, found live, so a new research run shows up by itself

  OUTREACH_BRAIN     ai-brain checkout (default: settings `paths.brain`, a checkout kept synced)
  OUTREACH_LOGOS     folder caching firms' logos (default: data/logos next to the hub)
  OUTREACH_PROJECTS  folder holding the other checkouts a research file may live in (default: settings `paths.projects`)

The job search is built in: given a data folder (the hub passes jobsearch/data.py's), jobsearch/cards.py makes its
cards, its group comes first and its jobs show as the group's feeds.

A lead group's open decision cards (same project id) ride along as `waiting`, read fresh on every request.
"""
import csv
import html
import importlib.util
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

import settings
from apps import NET_ERRORS
from callrules import CallRules, numbers

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repo root: jobsearch/
jobcards = importlib.import_module('jobsearch.cards')
jobdata = importlib.import_module('jobsearch.data')
jobpay = importlib.import_module('jobsearch.pay')

log = logging.getLogger('beacon.outreach')

REF = 'knowledge/reference/'
OUT = REF + 'outreach/'
SOURCES = OUT + 'sources.py'  # the deployment's own list readers, kept in the brain next to its lists
RESEARCH = (REF + 'research', REF + 'market-research')  # single notes lie here next to the run folders
DOC_TYPES = {'.md', '.html', '.txt', '.csv', '.tsv'}

SINGLE = 'single'  # the shared group of every one-firm group (see Outreach.fold)
PROJECTS = {'business': 'Business', 'hq': 'Team tools', 'other': 'Other', SINGLE: 'Single firms'}  # the brain's sources.py LABELS come first


def _read(path):
    try:
        with open(path, encoding='utf-8-sig') as f:
            return f.read()
    except UnicodeDecodeError:  # a Czech spreadsheet export: Windows' own encoding
        with open(path, encoding='cp1250', errors='replace') as f:
            return f.read()


def _plain(s):
    """Lower case without accents: two spellings of one name compare equal, two different letters never do."""
    return ''.join(c for c in unicodedata.normalize('NFD', (s or '').lower()) if not unicodedata.combining(c))


def _town(s):
    """A town as words, without a district's number: 'Praha 4' and 'Praha 9' are one town."""
    words = (w.strip(',·-') for w in _plain(s).split())
    return tuple(w for w in words if w and not w.isdigit())


def _same_town(a, b):
    """The same town, or one of them also names its part ('Ostrava' and 'Ostrava Poruba')."""
    n = min(len(a), len(b))
    return a[:n] == b[:n] if n else a == b


def _tsv(path):
    lines = [x for x in _read(path).splitlines() if x and not x.startswith('#')]
    return list(csv.DictReader(io.StringIO('\n'.join(lines)), delimiter='\t'))


def _csv(path):
    return list(csv.DictReader(io.StringIO(_read(path))))


def _clip(s, n=170):
    s = re.sub(r'\s+', ' ', (s or '').strip())
    return s if len(s) <= n else s[:n - 1].rsplit(' ', 1)[0] + '…'


MARK = 'Outreach lead:'  # the last lines of a move's task tie it back to its card and say which move it was
MOVE = 'Beacon move:'  # the task agent runs a tapped move first, even while paused (client/task-agent TAPPED)
RECENT = 600  # seconds a finished move keeps its button hidden: the lead's files may take a sync to show the result


def _mark(lead, town=True):
    """'<group> / <name> / <town>', the line that ties a task to its lead. A folded lead keeps its own group's mark.
    Tasks filed before marks had a town carry it without one (town=False)."""
    parts = [lead.get('home') or lead.get('project'), lead.get('name')] + ([lead['town']] if town and lead.get('town') else [])
    return ' '.join(' / '.join(str(p) for p in parts).split())


def lead_id(mark):
    """A lead's id, from its mark: what the page, its links and the moves call it."""
    return re.sub(r'[\W_]+', '-', _plain(mark))


def _lead(**kw):
    base = {'name': '', 'project': 'other', 'town': '', 'segment': '', 'know': '', 'status': 'not contacted',
            'next': '', 'touched': '', 'web': '', 'source': {'label': '', 'url': '', 'path': ''},
            # the detail a tap opens: chance of a deal and why, the person to talk to, and sections of facts
            # [{title, rows: [{label?, text, url?, path?, note?}]}] (a row's path opens in the viewer here)
            'chance': '', 'chance_why': '', 'person': '', 'detail': [],
            'phone_from': ''}  # where its number was found (hub/callrules.py FROM), '' when nobody wrote it down
    base.update(kw)
    return base


CHANCES = {'medium': 'mid'}  # the lists' other words for the page's high / mid / low
PHONE_LABEL = re.compile(r'(?:phone|tel|telefon|mobile|mobil)\.?', re.I)
PHONE = re.compile(r'\+?\d(?:[ ()-]{0,2}\d){8,14}')


def _tel(row):
    """The tel: link of a row that names a phone but came as plain text (most scraped lists), else ''."""
    hit = PHONE.search(str(row.get('text') or '')) if PHONE_LABEL.fullmatch(str(row.get('label') or '').strip()) else None
    return 'tel:' + re.sub(r'[^\d+]', '', hit.group()) if hit else ''


def _reach(lead):
    """A lead's detail cut to what its row and the Up next card use: where its mail goes (to, or a form), one mail
    link, one phone."""
    out, rows = [], []
    for sec in lead.get('detail') or []:
        if sec.get('mail') and not out:
            where = sec['mail'].get('where') or ''  # the form to send it through, when that is a link
            out.append({'mail': {'to': sec['mail'].get('to', ''), **({'where': where} if '://' in where else {})}})
        rows += sec.get('rows') or []
    first = [next((r for r in rows if str(r.get('url') or '').startswith(p)), None) for p in ('mailto:', 'tel:')]
    keep = [{k: r[k] for k in ('url', 'text') if k in r} for r in first if r]
    return out + ([{'rows': keep}] if keep else [])


class Outreach:
    def __init__(self, brain=None, projects=None, questions=None, machines=None, tasks=None, live=None):
        self.brain = os.path.realpath(os.path.expanduser(brain or os.environ.get('OUTREACH_BRAIN') or settings.p('brain')))
        self.projects = os.path.realpath(os.path.expanduser(projects or os.environ.get('OUTREACH_PROJECTS') or settings.p('projects')))
        self.lock = threading.Lock()
        self.cache: tuple[tuple | None, dict] = (None, {})
        self.dates = {}
        self._sources = (None, None)
        self.questions = questions  # the hub's Questions, for the open cards a lead group waits on
        self.machines = machines  # the hub's Machines, for the jobs that keep a lead group fresh
        self.tasks = tasks  # the hub's Tasks: a lead's next move becomes a task for the task agent
        self.live = live  # () -> the live sessions view, to show the agent working a lead's task
        self.calls = None  # keep_calls
        self.move_lock = threading.Lock()  # two taps (two tabs) never file the same move twice
        self.job_search = ''  # the job search's data folder (use_job_search)

    def use_job_search(self, folder=None):
        """Build the job-search group from this data folder (default: the deployment's, jobsearch/data.py)."""
        folder = jobdata.folder() if folder is None else folder
        self.job_search = folder if folder and os.path.isdir(folder) else ''
        self.cache = (None, {})
        return self

    def keep_calls(self, store):
        """Say on each lead whether he may call it, with the firms' own answers kept in this store (hub/callrules.py)."""
        self.calls = CallRules(store)
        return self

    # ------------------------------------------------------------ sources

    def p(self, rel):
        return os.path.join(self.brain, rel)

    def repo(self, rel):
        """A path in another checkout under the projects folder: repo('<repo>/<path>')."""
        return os.path.join(self.projects, rel)

    def git_date(self, rel):
        """The day a file in ai-brain last changed (its mtime on a synced checkout is only the sync time)."""
        if rel not in self.dates:
            try:
                out = subprocess.run(['git', '-C', self.brain, 'log', '-1', '--format=%cs', '--', rel],
                                     capture_output=True, text=True, timeout=10).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                out = ''
            self.dates[rel] = out
        return self.dates[rel]

    def watched(self):
        """Every path whose change rebuilds the view."""
        files = [OUT + 'leads.json', OUT + 'artifacts.json', OUT + 'research-files.json', SOURCES,
                 REF + 'research', REF + 'market-research']
        mod = self.sources()
        files += list(getattr(mod, 'WATCHED', None) or [])
        if self.job_search:
            files += jobcards.Cards(self.job_search).watched()
        if callable(getattr(mod, 'watched', None)):  # paths in other checkouts (absolute), from o.repo(...)
            try:
                files += list(mod.watched(self) or [])
            except Exception as e:
                log.warning('watched(): %s', e)
        if os.path.isdir(self.p(REF + 'research')):
            files += [REF + 'research/' + d for d in os.listdir(self.p(REF + 'research'))]
        return files

    def signature(self):
        sig = []
        for rel in self.watched():
            try:
                st = os.stat(self.p(rel))
                sig.append((rel, st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((rel, 0, 0))
        return tuple(sig)

    def sources(self):
        """The brain's own list readers (knowledge/reference/outreach/sources.py), or None when it has none.
        Loaded fresh whenever the file changes; see that file's docstring for what it provides."""
        path = self.p(SOURCES)
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = (st.st_mtime_ns, st.st_size)
        if self._sources[0] != key:
            try:
                spec = importlib.util.spec_from_file_location('outreach_sources', path)
                mod = importlib.util.module_from_spec(spec)
                was, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no cache file in the brain's checkout
                try:
                    spec.loader.exec_module(mod)
                finally:
                    sys.dont_write_bytecode = was
            except Exception as e:  # a broken sources.py hides its lists, never the page
                log.warning('%s: %s', path, e)
                mod = None
            self._sources = (key, mod)
        return self._sources[1]

    # what a sources.py reader builds leads with
    read, tsv, csv, clip, lead = staticmethod(_read), staticmethod(_tsv), staticmethod(_csv), staticmethod(_clip), staticmethod(_lead)

    def labels(self):
        mod = self.sources()
        own = {jobcards.GROUP: jobcards.LABEL} if self.job_search else {}
        mine = {**own, **(getattr(mod, 'LABELS', None) or {})}
        return {**mine, **{k: v for k, v in PROJECTS.items() if k not in mine}}

    def manual(self):
        try:
            rows = json.loads(_read(self.p(OUT + 'leads.json'))).get('leads') or []
        except (OSError, ValueError):
            return []
        return [_lead(**{k: v for k, v in r.items() if k in _lead()}) for r in rows if r.get('name')]

    def leads(self):
        out, seen = [], {}  # a firm's name -> the towns it is listed in
        self.listed = set()  # groups a list reader fills: a list, even while it holds one row
        mod = self.sources()
        job = [lambda: jobcards.Cards(self.job_search).leads(self)] if self.job_search else []
        for part in (self.manual, *job, *(mod.readers(self) if mod else [])):  # hand-kept first: it wins a duplicate
            try:
                rows = part()
            except Exception as e:  # a broken list reader hides only its own list, never the page
                log.warning('a list reader failed: %r', e)
                rows = []
            for r in rows:
                town, towns = _town(r['town']), seen.setdefault(re.sub(r'[\W_]+', '', _plain(r['name'])), [])
                if any(_same_town(town, t) for t in towns):  # the same business twice: hand-kept and in a scraped list
                    continue
                towns.append(town)
                out.append(r)
                if part != self.manual:
                    self.listed.add(r['project'])
        return out

    def found_research(self):
        """Research runs (one folder each) and single notes in research/ and market-research/: found live."""
        out = []
        base = self.p(REF + 'research')
        for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            full = os.path.join(base, d)
            if not os.path.isdir(full):
                continue
            notes = sorted(f for f in os.listdir(full) if f.endswith('.md'))
            cand = next((f for f in ('page.html', 'report.md', 'prompt.txt', 'topic-check.md', 'README.md', *notes)
                         if os.path.isfile(os.path.join(full, f))), None)
            if not cand:
                continue
            title = ''
            for f in ('report.md', 'topic-check.md', 'prompt.txt', cand):
                if os.path.isfile(os.path.join(full, f)):
                    title = self.title_of(os.path.join(full, f))
                    if title:
                        break
            m = re.match(r'(\d{4}-\d{2}-\d{2})-(.+)', d)
            out.append({'title': title or (m.group(2) if m else d).replace('-', ' ').capitalize(),
                        'project': 'business', 'kind': 'research',
                        'date': m.group(1) if m else self.git_date(REF + 'research/' + d),
                        'done': os.path.isfile(os.path.join(full, 'report.md')),
                        'doc': f'ai-brain/{REF}research/{d}/{cand}'})
        for folder in RESEARCH:
            base = self.p(folder)
            for f in sorted(os.listdir(base)) if os.path.isdir(base) else []:
                if f.endswith('.md') and os.path.isfile(os.path.join(base, f)):
                    m = re.search(r'(\d{4}-\d{2}-\d{2})', f)
                    out.append({'title': self.title_of(os.path.join(base, f)) or f[:-3], 'project': 'business',
                                'date': m.group(1) if m else self.git_date(f'{folder}/{f}'), 'kind': 'research',
                                'doc': f'ai-brain/{folder}/{f}'})
        return out

    @staticmethod
    def title_of(path):
        try:
            for line in _read(path).splitlines()[:62]:
                m = re.match(r'#\s+(.+)', line) or re.search(r'<title>([^<]+)</title>', line)
                if m:
                    return _clip(m.group(1), 120)
                if path.endswith('.txt') and line.strip():
                    return _clip(line, 120)
        except OSError:
            pass
        return ''

    def research(self):
        def load(rel, key):
            try:
                return json.loads(_read(self.p(rel))).get(key) or []
            except (OSError, ValueError):
                return []
        arts = [dict(a, kind=a.get('kind') or 'other', where='artifact') for a in load(OUT + 'artifacts.json', 'artifacts')]
        files = [dict(f, where='file') for f in load(OUT + 'research-files.json', 'files')]
        known = {f['doc'] for f in files if f.get('doc')}
        # one listed file stands for its whole run, but not for the notes that lie beside it
        runs = {k.rsplit('/', 1)[0] for k in known} - {f'ai-brain/{d}' for d in RESEARCH}
        for f in self.found_research():
            if f['doc'] not in known and f['doc'].rsplit('/', 1)[0] not in runs:
                files.append(dict(f, where='file'))
        rows = arts + files
        for r in rows:
            r['project'] = r.get('project') or 'other'
            r['link'] = r.get('url') or ('/outreach/doc?p=' + urllib.parse.quote(r['doc']) if r.get('doc') else '')
        rows.sort(key=lambda r: r.get('date') or '', reverse=True)
        return rows

    # ------------------------------------------------------------ view

    def leads_view(self):
        """Projects and leads only, from the cache: what the spoken brief reads. The agents, decisions and feeds
        that view() adds ask the machines and session views, which took 4-6 s and made the brief drop its lines."""
        with self.lock:
            sig = self.signature()
            if self.cache[0] != sig:
                self.cache = (sig, self.build())
            return self.cache[1]

    def view(self):
        view = self.leads_view()
        leads = self.with_agents(view['leads'])
        if self.calls:
            leads = self.calls.mark(leads, skip=jobcards.GROUP)
        return dict(view, leads=leads, waiting=self.waiting({p['id'] for p in view['projects'] if p['leads']}, view['single']), feeds=self.feeds())

    def with_agents(self, leads):
        """The leads, each with the agent task on it. A task whose mark has no town, or
        the town the list gave before, counts while one lead has that name."""
        agents = self.agents()
        if not agents:
            return leads
        named = Counter(_mark(x, town=False) for x in leads)
        out = []
        for x in leads:
            old = _mark(x, town=False)
            agent = agents.get(_mark(x))
            if not agent and named[old] == 1:
                agent = agents.get(old) or next((a for mark, a in agents.items() if mark.startswith(old + ' / ')), None)
            out.append(dict(x, agent=agent) if agent else x)
        return out

    def page(self):
        """GET /api/outreach?part=list: the view as the page's list reads it, under half the size. A lead's `detail` (the
        sections a tap opens) keeps only how to reach the firm, the rest comes from details() behind the list; a move
        goes without the brief its task is built from."""
        view = self.view()
        leads = [dict(x, detail=_reach(x), moves=[{k: v for k, v in m.items() if k != 'brief'} for m in x.get('moves') or []])
                 for x in view['leads']]
        return dict(view, leads=leads)

    def details(self):
        """GET /api/outreach?part=detail: {'detail': {'<lead id>': sections}} for every lead that has any."""
        return {'detail': {x['id']: x['detail'] for x in self.view()['leads'] if x.get('detail')}}

    def pay(self, him=False):
        """GET /api/outreach?part=pay: what the work pays (jobsearch/pay.py). What he asks for is for him alone."""
        if not self.job_search:
            return {'summary': None}
        cards = jobcards.Cards(self.job_search)
        view = jobpay.view(self.job_search, cards.scout(), cards.json('ads-live.json', 'ads'))
        return view if him else dict(view, ask={})

    def pay_rows(self):
        """Labs source job_market: the same numbers, a row a role."""
        return jobpay.labs(self.job_search)

    # ------------------------------------------------------------ next moves

    def agents(self):
        """The agent task on each lead (open, or done in the last 2 days), keyed by the lead's mark, with the
        session working it now: what a card shows instead of its move buttons."""
        if not self.tasks:
            return {}
        try:
            rows = self.tasks.marked(MARK)
            sessions = {}
            if self.live:
                for m in self.live().get('machines') or []:
                    for x in m.get('sessions') or []:
                        sessions[x.get('id')] = {'state': x.get('state'), 'machine': m.get('machine'), 'doing': x.get('doing')}
        except Exception as e:  # a lead card never breaks on the task store
            log.warning('agents: %s', e)
            return {}
        out = {}
        for t in rows:  # newest first
            body = t.get('body') or ''
            keys = re.findall('^' + re.escape(MARK) + r' (.+)$', body, re.M)
            if not keys:
                continue
            key, moved = keys[-1].strip(), (re.findall('^' + re.escape(MOVE) + r' (\S+)$', body, re.M) or [''])[-1]
            age = time.time() - (t.get('updated_at') or 0)
            if t['status'] == 'done' and age > 2 * 86400:
                continue
            if key in out and not (out[key]['status'] == 'done' and t['status'] != 'done'):
                continue  # the newest task wins, an open one over a finished one
            note = (t.get('last_note') or {}).get('text') or ''
            live = next((sessions[x] for x in reversed(t.get('sessions') or []) if x in sessions), None)
            out[key] = {'task': t['id'], 'title': t['title'], 'status': t['status'], 'handed': 'claude' in (t.get('tags') or []),
                        'waiting': bool(t.get('waiting_on_him')) or note.startswith('⏳'), 'note': note[:300], 'session': live,
                        'move': moved, 'fresh': t['status'] == 'done' and age < RECENT}
        return out

    def move(self, key, move, note='', author=None):
        """Hand a lead's next move to the task agent: a task built from the move the list's reader offers for
        that lead id (never from the page), refused while another agent task on the lead is open."""
        if not self.tasks:
            raise ValueError('no task store')
        with self.move_lock:
            lead = next((x for x in self.view()['leads'] if x['id'] == key), None)
            if not lead:
                raise LookupError('no such lead')
            mv = next((m for m in lead.get('moves') or [] if m.get('id') == move), None)
            if not mv:
                raise ValueError(f'move: {lead["name"]} has no move {move!r} now')
            return self._file(lead, mv, note, author)

    def call(self, key, say, note=''):
        """What a firm told him about calls (hub/callrules.py), kept for that lead id and its numbers."""
        if not self.calls:
            raise ValueError('no store for the answers')
        leads = self.leads_view()['leads']
        lead = next((x for x in leads if x['id'] == key), None)  # as built: with its numbers
        if not lead:
            raise LookupError('no such lead')
        via = next(x for x in self.calls.mark(leads) if x['id'] == key).get('call', {}).get('via')
        if via and say != 'no':  # kept, it would end that no once the other firm leaves the page
            raise ValueError(f'{via} said no on the same number: take it back there')
        self.calls.answer(lead, say, note)

    def may_call(self, leads):
        """The same firms with `call` on them, for a page whose firms are no leads (hub/marketmap.py): the one table and the
        one set of rules. A firm that is a lead here too takes over what its lead knows: a client, and where the number
        came from when it is the same number. [] without a store for the answers: nobody can say then who said no."""
        if not self.calls:
            return []
        known = {x['id']: x for x in self.leads_view()['leads']}
        firms = []
        for x in leads:
            firm = dict(x, id=lead_id(_mark(x)))
            lead = known.get(firm['id'])
            if lead:
                firm['status'] = lead.get('status')
                if not firm.get('phone_from') and set(numbers(firm)) & set(numbers(lead)):
                    firm['phone_from'] = lead.get('phone_from')
            firms.append(firm)
        return self.calls.mark(firms, listed=known)

    def hand(self, lead, mv, note='', author=None):
        """The same for a firm that is no lead yet (hub/marketmap.py): its page built the lead and the move."""
        with self.move_lock:
            return self._file(dict(lead, agent=self.agents().get(_mark(lead))), mv, note, author)

    mark = staticmethod(_mark)

    def _file(self, lead, mv, note, author):
        """The task of a move, refused while another agent task on the lead is open. The caller holds move_lock."""
        if not self.tasks:
            raise ValueError('no task store')
        cur, move = lead.get('agent') or {}, mv['id']
        if cur and cur['status'] != 'done':
            raise ValueError(f'task {cur["task"]} is already on this lead')
        if cur.get('fresh') and cur.get('move') == move:
            raise ValueError(f'task {cur["task"]} just did this; its result shows within minutes')
        body = mv['brief'].rstrip()
        note = str(note or '').strip()[:2000]
        if note:
            body += f"\n\n## His note (from the Outreach card)\n{note}"
        body += f"\n\n{MARK} {_mark(lead)}\n{MOVE} {move}\n"
        fields = {'title': mv.get('task') or f"{mv['label']}: {lead['name']}", 'body': body,
                  'project': mv.get('project') or lead['project'],
                  'tags': ['claude'], 'status': 'todo', 'priority': 2}
        return self.tasks.create(fields, author) if author else self.tasks.create(fields)

    def build(self):
        """Every lead, research row and group count, from the sources as they are now."""
        self.dates = {}  # a source changed: its last-touched day may have too
        leads, research = self.leads(), self.research()
        for x in leads:  # a viewer link only for a file this box has (else the GitHub url, if any, carries it)
            if x['status'] == 'contacted':  # one stage, one word: we reached out and wait (the owner's call 2026-12-15)
                x['status'] = 'sent'
            level = str(x.get('chance') or '').strip().lower()
            x['chance'] = CHANCES.get(level, level)
            if x['source'].get('path') and self.resolve(x['source']['path']):
                x['source']['link'] = '/outreach/doc?p=' + urllib.parse.quote(x['source']['path'])
            for sec in x.get('detail') or []:
                for row in sec.get('rows') or []:
                    if row.get('path') and not row.get('url') and self.resolve(row['path']):
                        row['url'] = '/outreach/doc?p=' + urllib.parse.quote(row['path'])
                    elif not row.get('url') and _tel(row):
                        row['url'] = _tel(row)
        labels = self.labels()
        single = self.fold(leads, labels, self.listed)
        for x in leads:  # after the fold: a folded lead's mark names its own group
            x['id'] = lead_id(_mark(x))
        counts = {}
        for x in leads:
            c = counts.setdefault(x['project'], {'leads': 0, 'research': 0, 'open': 0, 'touched': ''})
            c['leads'] += 1
            c['open'] += x['status'] not in ('dropped', 'rejected', 'client')
            c['touched'] = max(c['touched'], x['touched'] or '')
        for r in research:
            c = counts.setdefault(r['project'], {'leads': 0, 'research': 0, 'open': 0, 'touched': ''})
            c['research'] += 1
            c['touched'] = max(c['touched'], r.get('date') or '')
        order = list(labels) + [SINGLE]
        projects = [{'id': k, 'name': labels.get(k, k), **v} for k, v in
                    sorted(counts.items(), key=lambda kv: (order.index(kv[0]) if kv[0] in order else 99, kv[0]))]
        return {'projects': projects, 'leads': leads, 'research': research, 'single': single}

    @staticmethod
    def fold(leads, labels, listed=()):
        """A hand-kept group holding one firm is that firm, not a category: two or more such groups share one
        'Single firms' group, each lead keeping its own group's name in `group` and id in `home`. Returns the folded group ids."""
        size = {}
        for x in leads:
            size[x['project']] = size.get(x['project'], 0) + 1
        single = sorted(k for k, v in size.items() if v == 1 and k not in listed)
        if len(single) < 2:
            return []
        for x in leads:
            if x['project'] in single:
                x['group'], x['home'] = labels.get(x['project'], x['project']), x['project']
                x['project'] = SINGLE
        return single

    def feeds(self):
        """The jobs that keep each lead group fresh (sources.py FEEDS: {group: [{job, what}]}), each with its live
        state from the machines view, so a list shows what updates it and when, not only /machines."""
        want = {jobcards.GROUP: list(jobcards.FEEDS)} if self.job_search else {}
        for group, rows in (getattr(self.sources(), 'FEEDS', None) or {}).items():  # a deployment adds its own jobs
            have = {f.get('job') for f in want.get(group, [])}
            want[group] = want.get(group, []) + [f for f in rows if f.get('job') not in have]
        if not want:
            return []
        jobs = {}
        try:
            for m in (self.machines.recent().get('machines') if self.machines else None) or []:
                for j in m.get('jobs') or []:
                    jobs.setdefault(j.get('name'), (m.get('machine'), j))
        except Exception as e:  # the page never breaks on the machines view
            log.warning('feeds: %s', e)
        out = []
        for project, rows in want.items():
            for f in rows:
                machine, j = jobs.get(f.get('job'), ('', {}))
                out.append({'project': project, 'job': f.get('job', ''), 'what': f.get('what', ''), 'machine': machine or '',
                            'status': j.get('status') or ('unknown' if not j else ''), 'last_run': j.get('last_run'),
                            'next_run': j.get('next_run'), 'code': j.get('code')})
        return out

    def waiting(self, ids, single=()):
        """Open decision cards filed under a lead group's project: what that group waits on him for (a folded
        one-firm group's cards wait under 'Single firms')."""
        if not self.questions or not ids:
            return []
        try:
            rows = self.questions.list(status='open', limit=500)
        except Exception as e:  # cards never hide the page
            log.warning('waiting: %s', e)
            return []
        return [{'id': q['id'], 'project': SINGLE if q['project'] in single else q['project'], 'question': q['question']}
                for q in rows if q.get('project') in ids or q.get('project') in single]

    # ------------------------------------------------------------ documents

    def resolve(self, ref):
        """'<repo>/<path>' -> a real file under ai-brain or a project checkout, else None."""
        ref = (ref or '').lstrip('/')
        repo, _, rel = ref.partition('/')
        if not repo or not rel or repo.startswith('.'):
            return None
        root = self.brain if repo == 'ai-brain' else os.path.join(self.projects, repo)
        root = os.path.realpath(root)
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            return None
        if os.path.splitext(full)[1].lower() not in DOC_TYPES or '/.git/' in full:
            return None
        if repo == 'ai-brain' and not os.path.relpath(full, root).startswith('knowledge' + os.sep):  # after resolving: no ../ out of it
            return None
        return full

    def doc(self, ref):
        """(content type, body, foreign) for a research file, Markdown rendered as a page; None when not allowed."""
        full = self.resolve(ref)
        if not full:
            return None
        ext = os.path.splitext(full)[1].lower()
        raw = _read(full)
        if ext == '.html':
            return 'text/html; charset=utf-8', raw.encode(), True
        title = self.title_of(full) or os.path.basename(full)
        if ext == '.md':
            body = render_md(raw, os.path.dirname(ref))
        elif ext in ('.csv', '.tsv'):
            body = render_table(raw, '\t' if ext == '.tsv' else ',')
        else:
            body = '<pre>' + html.escape(raw) + '</pre>'
        return 'text/html; charset=utf-8', DOC_PAGE.format(title=html.escape(title), body=body).encode(), False


# ------------------------------------------------------------ logos: a firm's icon by its website, fetched once

LOGO_SRC = 'https://www.google.com/s2/favicons?domain={}&sz=128'  # 404 when the site has no icon
LOGO_DIR = os.environ.get('OUTREACH_LOGOS') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'logos')
LOGO_DAYS = 30


def logo(domain, fetch=None, folder=None):
    """(content type, bytes) of a domain's icon, cached on disk for a month (a miss too); None when it has none."""
    domain = (domain or '').lower().strip().removeprefix('www.')
    if not re.fullmatch(r'[a-z0-9-]+(\.[a-z0-9-]+)+', domain) or len(domain) > 120:
        return None
    folder = folder or LOGO_DIR
    os.makedirs(folder, exist_ok=True)
    img, miss = os.path.join(folder, domain + '.img'), os.path.join(folder, domain + '.none')
    for path in (img, miss):
        if os.path.exists(path) and time.time() - os.path.getmtime(path) < LOGO_DAYS * 86400:
            if path == miss:
                return None
            with open(path, 'rb') as f:
                data = f.read()
            return ('image/jpeg' if data[:2] == b'\xff\xd8' else 'image/png'), data
    try:
        data = (fetch or _fetch_logo)(domain)
    except NET_ERRORS:  # offline or refused: try again next time, show the initials meanwhile
        return None
    with open(img if data else miss, 'wb') as f:
        f.write(data or b'')
    return logo(domain, fetch, folder) if data else None


def _fetch_logo(domain):
    """The site's own large icon (apple-touch-icon, 180 px) when it has one, else the search engine's favicon."""
    head = {'User-Agent': 'Mozilla/5.0 (Beacon outreach logos)'}
    for url in (f'https://{domain}/apple-touch-icon.png', f'https://www.{domain}/apple-touch-icon.png'):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=6) as r:
                data = r.read(400_000)
            if r.headers.get_content_type().startswith('image/') and len(data) > 1500 and data[:4] in (b'\x89PNG', b'\xff\xd8\xff\xe0', b'\xff\xd8\xff\xe1', b'\xff\xd8\xff\xdb'):
                return data
        except NET_ERRORS:
            pass  # no icon of its own there: the search engine's favicon next
    try:
        with urllib.request.urlopen(urllib.request.Request(LOGO_SRC.format(domain), headers=head), timeout=8) as r:
            return r.read(200_000)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return b''
        raise


# ------------------------------------------------------------ a small Markdown renderer (no dependency)

SAFE_SCHEMES = ('http:', 'https:', 'mailto:')


def _inline(s, base):
    s = html.escape(s, quote=False)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)

    def link(m):
        text, href = m.group(1), html.unescape(m.group(2))  # the line is escaped already; the href is once more below
        if re.match(r'[a-z][a-z0-9+.-]*:', href, re.I) and not href.lower().startswith(SAFE_SCHEMES):
            return text  # javascript:, data: and friends would run on the hub's origin: the words only
        if not re.match(r'[a-z]+:|#|/', href):  # a file next to this one: open it through the same viewer
            target = os.path.normpath(os.path.join(base, urllib.parse.unquote(href.split('#')[0])))
            href = '/outreach/doc?p=' + urllib.parse.quote(target)
        return f'<a href="{html.escape(href)}">{text}</a>'

    def bare(m):  # the sentence's own punctuation stays outside the link
        url = re.sub(r'(?:[.,:!?]|(?<!&amp);)+$', '', m.group(0))
        return f'<a href="{url}">{url}</a>{m.group(0)[len(url):]}'
    s = re.sub(r'\[([^\]]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)', link, s)
    # a quote or an angle bracket ends the URL: no way out of href
    s = re.sub(r'(?<!["=])https?://(?:(?!&[lg]t;)[^\s<)"\'])+', bare, s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![\w*])\*([^*\n]+)\*(?![\w*])', r'<em>\1</em>', s)
    s = re.sub(r'\[\[([^\]]+)\]\]', r'<span class="wiki">\1</span>', s)
    return s


def _list_tag(first):
    """(tag, its start attribute): a blank line or a paragraph splits a numbered list, the rest keeps counting."""
    number = re.match(r'\s*(\d+)', first)
    if not number:
        return 'ul', ''
    return 'ol', '' if number.group(1) == '1' else f' start="{number.group(1)}"'


def render_md(text, base=''):
    lines = text.split('\n')
    if lines and lines[0].strip() == '---':  # frontmatter
        for i in range(1, len(lines)):
            if lines[i].strip() == '---':
                lines = lines[i + 1:]
                break
    out, i, para = [], 0, []

    def flush():
        if para:
            out.append('<p>' + _inline(' '.join(para), base) + '</p>')
            para.clear()
    while i < len(lines):
        line = lines[i]
        st = line.strip()
        if st.startswith('```'):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith('```'):
                j += 1
            out.append('<pre>' + html.escape('\n'.join(lines[i + 1:j])) + '</pre>')
            i = j + 1
            continue
        m = re.match(r'(#{1,6})\s+(.*)', st)
        if m:
            flush()
            n = len(m.group(1))
            out.append(f'<h{n}>{_inline(m.group(2), base)}</h{n}>')
        elif st.startswith('|') and i + 1 < len(lines) and re.match(r'\s*(?:\|\s*)?:?-{2,}', lines[i + 1]):
            flush()
            cells = lambda r: [c.strip() for c in r.strip().strip('|').split('|')]  # noqa: E731
            rows = ['<tr>' + ''.join(f'<th>{_inline(c, base)}</th>' for c in cells(line)) + '</tr>']
            i += 2
            while i < len(lines) and lines[i].strip().startswith('|'):
                rows.append('<tr>' + ''.join(f'<td>{_inline(c, base)}</td>' for c in cells(lines[i])) + '</tr>')
                i += 1
            out.append('<div class="tw"><table>' + ''.join(rows) + '</table></div>')
            continue
        elif re.match(r'\s*([-*+]|\d+[.)])\s+', line):
            flush()
            tag, start = _list_tag(line)
            items = []
            while i < len(lines) and (re.match(r'\s*([-*+]|\d+[.)])\s+', lines[i]) or
                                      (lines[i].startswith('  ') and lines[i].strip() and items)):
                if re.match(r'\s*([-*+]|\d+[.)])\s+', lines[i]):
                    items.append(re.sub(r'^\s*([-*+]|\d+[.)])\s+', '', lines[i], count=1))
                else:
                    items[-1] += ' ' + lines[i].strip()
                i += 1
            out.append(f'<{tag}{start}>' + ''.join(f'<li>{_inline(x, base)}</li>' for x in items) + f'</{tag}>')
            continue
        elif st.startswith('>'):
            flush()
            out.append('<blockquote>' + _inline(st.lstrip('> '), base) + '</blockquote>')
        elif re.match(r'^(-{3,}|\*{3,})$', st):
            flush()
            out.append('<hr>')
        elif not st:
            flush()
        else:
            para.append(st)
        i += 1
    flush()
    return '\n'.join(out)


def render_table(text, delim):
    lines = [x for x in text.splitlines() if x and not x.startswith('#')]
    rows = list(csv.reader(io.StringIO('\n'.join(lines)), delimiter=delim))
    if not rows:
        return '<p>Empty.</p>'
    head = '<tr>' + ''.join(f'<th>{html.escape(c)}</th>' for c in rows[0]) + '</tr>'
    body = ''.join('<tr>' + ''.join(f'<td>{html.escape(c)}</td>' for c in r) + '</tr>' for r in rows[1:])
    return f'<p class="meta">{len(rows) - 1} rows</p><div class="tw"><table>{head}{body}</table></div>'


DOC_PAGE = '''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Beacon · {title}</title><link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="stylesheet" href="/brand.css"><link rel="stylesheet" href="/hub.css"><link rel="stylesheet" href="/outreach.css">
</head><body class="doc-page"><nav class="doc-back"><a href="/outreach#research">← Research</a></nav>
<article class="doc">{body}</article></body></html>'''

#!/usr/bin/env python3
"""Agent usage hub: collectors POST events here; the dashboard reads the JSON API.

Binds to loopback only. On its server a dedicated tailscale node ("usage") proxies to it,
so only tailnet devices can reach it. Writes need the bearer token; reads don't.

  USAGE_TOKEN   bearer token collectors send (required for /api/ingest)
  USAGE_DB      SQLite path (default: data/usage.db next to the repo root)
  USAGE_PORT    default 4829
  USAGE_TZ      overrides the settings' `timezone`
  TASKS_OWNER   the tailnet login allowed to write from a browser, checked with tailscaled's whois
                (hub/whois.py); empty turns browser writes off
  TASKS_TOKEN   bearer token agents and scripts write tasks with
"""
import gzip
import hashlib
import hmac
import importlib
import json
import logging
import mimetypes
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import apps
import assets
import featuremap
import voicedesk
from aijobs import AIJobs, without_prompts
from backups import Backups
from beacon_mcp import BeaconMCP
from buildlog import BuildLog
from cardrules import CardRules
from demos import Demos
from desk import Desk
from endings import Endings
from eventscout import EventScout
from factory import Factory, Sources
from featuremap import FeatureMap
from feedback import Feedback
from find import brain, find
from hours import Hours
from jobruns import JobRuns
from journey import Journey
from knowledge import Knowledge
from labs import Labs
from logins import Logins
from loose import Loose
from machines import Machines
from marketmap import MarketMap
from meetings import Meetings
from moves import Moves
from names import Names
from narrate import Narrator
from outcomes import Outcomes
from outreach import Outreach, lead_id
from outreach import logo as outreach_logo
from parts import Used
from progress import Progress, current_index, steps_of
from project import Project
from questions import Questions
from rank import Rank
from routes import ROUTES
from rules import Rules
from settings import CONFIG, HUB, OWNER_ID, OWNER_NAME, TIMEZONE
from settings import path as settings_path
from shownotes import ShowNotes
from steamhits import SteamHits
from storage import Storage
from store import Store, parse_filter
from studio import Studio
from studio import icon_file as studio_icon_file
from swr import SWR
from talk import CapReached, Mirror, Talk, VoiceError
from tasks import Tasks, agent_problem
from titles import Titles, ask_haiku
from today import Today
from trips import Trips
from ux import Ux
from week import Week
from whois import Whois, peer_address
from xfeed import XFeed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, 'web')
log = logging.getLogger('beacon.server')


FOREVER = 'public, max-age=31536000, immutable'  # a file whose link names its version
_STATIC = {}  # (path, etag, gzip) -> body: read and compressed once per version of the file


def open_brain(loops):
    """Knowledge, and the part of it for a shared screen. A live hub reads the notes in ahead, so the first question is quick."""
    knowledge = Knowledge(machines=Handler.machines)
    if loops:
        knowledge.warm()
    return knowledge, ShowNotes(knowledge.show_list, knowledge.brain)


# page path -> its file in web/
PAGE_FILES = {'/decisions': 'questions.html', '/tasks': 'tasks.html', '/usage': 'index.html', '/machines': 'machines.html',
              '/team': 'team.html', '/knowledge': 'knowledge.html', '/notes-only': 'notes-only.html', '/rank': 'rank.html',
              '/ai': 'ai.html',  # every job that runs a model by itself, its model, effort and cost
              '/power': 'power.html', '/outreach': 'outreach.html',  # every lead and research report
              '/buildlog': 'buildlog.html', '/labs': 'labs.html',  # Labs: ask in words, the answer drawn as live cards
              '/usage-map': 'usage-map.html',  # how he uses Beacon itself (hub/ux.py, task 2496)
              '/map': 'map.html',  # Workflows: every automation by group, its hand-offs and state (hub/featuremap.py)
              '/beacon-map': 'beacon-map.html',  # Labs: everything Beacon does, live (hub/featuremap.py, task 2497)
              '/inbox': 'inbox.html',  # every notice, pushed to the phone or held back (hub/notify.py)
              '/journey': 'journey.html',  # what the agents do now, what waits on him, any task's journey (hub/journey.py)
              '/factory': 'factory.html',  # how work moves through Beacon, live (hub/factory.py)
              '/week': 'week.html',  # done, open and waiting on him, from the sessions themselves
              '/events': 'events.html',  # events worth going to, his marks, the scout's runs (hub/eventscout.py)
              '/market': 'market.html',  # who in one city could want a website, whom to approach first (hub/marketmap.py)
              '/today': 'today.html',  # his pillars in one tap, his hours filled in by themselves (hub/today.py)
              '/project': 'project.html',  # one project: money, shipped, AI use, his time, diary (hub/project.py)
              '/meetings': 'meetings.html',  # every recorded meeting and note: talked through, tasks made (hub/meetings.py)
              '/demos': 'demos.html',  # every website demo: link, screenshot, shown to the owner or not (hub/demos.py)
              '/clients': 'clients.html'}  # each app a client pays for: up or not, its parts, past runs (hub/clients.py)

BRIEF_BODY, BRIEF_NOTE = 320, 240
PR_URL = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/pull/\d+')
DONE_TEST = re.compile(r'^#{1,4}\s*done[- ]test', re.I | re.M)


def next_step(t):
    """The step the task stands on, from its whole body (the brief cuts it): {'label', 'mine'}, or None when
    the task has no written steps or every step is done. `mine` = an owner (👤) step, so Today can list it."""
    steps = steps_of(t.get('body') or '')
    i = current_index(steps, t.get('step'))
    if i is None or steps[i]['done']:
        return None
    return {'label': steps[i]['label'], 'mine': steps[i]['owner']}


def brief(rows):
    """A list for a page that shows each task as a row (Tasks home): bodies and the last note cut short,
    whether the body has a Done-test kept as a flag. The whole task comes from /api/tasks/<id> when opened."""
    out = []
    for t in rows:
        t = dict(t, has_done_test=bool(DONE_TEST.search(t.get('body') or '')), next_step=next_step(t))
        if len(t.get('body') or '') > BRIEF_BODY:
            t['body'] = t['body'][:BRIEF_BODY]
        note = t.get('last_note')
        if note and len(note.get('text') or '') > BRIEF_NOTE:
            pr = PR_URL.search(note['text'][BRIEF_NOTE:])  # the list links a PR named in the note: keep it
            t['last_note'] = dict(note, text=note['text'][:BRIEF_NOTE] + (' … ' + pr.group(0) if pr else ''))
        out.append(t)
    return out


def task_priorities(tasks, ids):
    """{task id: 1 urgent .. 4 low} of these tasks, the ones with a priority."""
    with tasks.store.connect() as con:
        return dict(con.execute('SELECT id, priority FROM tasks WHERE priority IS NOT NULL '
                                'AND id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(ids)),)).fetchall())


LONG = ('body', 'last_note', 'sessions', 'next_step')


def rows_only(rows):
    """?brief=rows: a list the page only counts or names (Tasks' closed ones), without the texts: a third of brief()."""
    return [{k: v for k, v in t.items() if k not in LONG} for t in rows]


def static_body(full, etag, ctype, gz, own=False):
    """The bytes to send for a web/ file: a page gets its CSS and JS versioned (hub/assets.py), text is gzipped when asked."""
    key = (full, etag, gz)
    body = _STATIC.get(key)
    if body is None:
        with open(full, 'rb') as f:
            body = f.read()
        if ctype == 'text/html':
            body = assets.page(body.decode('utf-8')).encode('utf-8')
            if own:  # his login: the page may draw the login-only data it kept (web/shared.js snap)
                body = body.replace(b'<html lang="en"', b'<html lang="en" data-own', 1)
        if gz and (ctype.startswith('text/') or ctype in ('application/javascript', 'image/svg+xml')) and len(body) > 1400:
            body = gzip.compress(body, 6)
        if len(_STATIC) > 400:
            _STATIC.clear()
        _STATIC[key] = body
    return body
TOKEN = os.environ.get('USAGE_TOKEN', '')
MAX_BODY = 50 * 1024 * 1024
TASKS_OWNER = os.environ.get('TASKS_OWNER', '')
TASKS_TOKEN = os.environ.get('TASKS_TOKEN', '')
# The certificate authority behind that name, offered at /ca.crt so his devices can trust it once ('' = none).
CA_CERT = os.environ.get('HUB_CA_CERT', '')
# Claude's and ChatGPT's servers can't join the tailnet: the hub server's Caddy lets only their IP ranges reach
# /mcp/<key> (the server's setup). Unset = that door doesn't exist.
MCP_KEY = os.environ.get('BEACON_MCP_KEY', '')
TASK_BODY_MAX = 1024 * 1024
CACHE = SWR()  # the slow reads (usage days, meta, power): see hub/swr.py
PAGE_STALE = 7 * 86400  # how old a build a page may show until the new one is ready (web/load.js asks again)
# Today's numbers are served at most a minute old (older ones wait for a rebuild); a past day hardly changes.
FRESH = lambda today: dict(fresh=15, stale=60) if today else dict(fresh=300, stale=3600)  # noqa: E731
FINISHED_STEP = 'Using StructuredOutput'  # collector/live.py: the last step of a workflow or batch run
TASK_PATH = re.compile(r'^/api/tasks/(\d+)(?:/(comments|sessions))?$')
QUESTION_PATH = re.compile(r'^/api/questions/(\d+)'
                           r'(?:/(answer|reopen|withdraw|applied|claim|release|waiting|handoff|see|flag|later))?$')
# What a box needs to run client/tasks without a checkout (a Windows box's launcher fetches these daily).
CLI_FILES = {
    '/cli/tasks': lambda: os.path.join(ROOT, 'client', 'tasks'),
    '/cli/settings.py': lambda: os.path.join(ROOT, 'hub', 'settings.py'),
    '/cli/config.example.json': lambda: os.path.join(ROOT, 'config.example.json'),
    '/cli/config.json': settings_path,  # this deployment's names; no secrets live in it
}
# Old and short addresses: where each now lives.
MOVED = {'/questions': ('/decisions', 301), '/outcomes': ('/team', 302),  # the results sit on top of Team
         '/system': ('/usage', 302), '/home': ('/power', 302),
         # an iPhone mic needs https: straight to the secure name
         '/talk': (lambda: (HUB.get('https') or '').rstrip('/') + '/labs?talk', 302)}
ENDING_PATH = re.compile(r'^/api/endings/(\d+)/(clear|unclear|act)$')
UX_BODY_MAX = 256 * 1024  # one batch of the pages' usage events (hub/ux.py)
QUESTION_BODY_MAX = 24 * 1024 * 1024  # an ask may carry up to 4 screenshots (base64)

class Handler(BaseHTTPRequestHandler):
    store: Store  # set in main()
    tasks = None
    questions = None
    machines: 'Machines | None' = None
    names = None
    steamhits: 'SteamHits | None' = None
    xfeed: 'XFeed | None' = None
    logins: Logins  # set in main(); a test server without it answers its routes 404
    moves: Moves  # set in main(), like logins
    labs: Labs  # set in main(), like logins
    backups: Backups  # Handler.labs.backups, set in main()
    storage: Storage  # Handler.labs.storage, set in main()
    week: Week  # set in main(), like logins
    journey: Journey  # set in main(): an agent task's timeline (hub/journey.py)
    project: Project  # set in main(): one project's own page (hub/project.py)
    outcomes: Outcomes  # set in main(): the results on Team (hub/outcomes.py)
    studio: Studio  # set in main(): who works on what (hub/studio.py)
    today: Today  # set in main(): his pillars, hours and line about the day (hub/today.py)
    factory: Factory  # set in main(): how work moves through Beacon (hub/factory.py)
    meetings: Meetings  # set in main(): every recorded meeting and note (hub/meetings.py)
    outreach: Outreach | None = None  # set in main(): leads, research and their next moves (hub/outreach.py)
    market: MarketMap  # set in main(): who could want a website in one city (hub/marketmap.py)
    demos: Demos  # set in main(): every website demo (hub/demos.py)
    eventscout: EventScout  # set in main(): the networking scout's runs (hub/eventscout.py)
    trips: Trips  # set in main(): the way to an event and a bed there (hub/trips.py)
    ux: Ux  # set in main(): how he uses Beacon (hub/ux.py)
    featuremap: FeatureMap  # set in main(): the Beacon map (hub/featuremap.py)
    loose: Loose  # set in main(), like logins
    knowledge: Knowledge | None = None
    shown: ShowNotes | None = None  # the notes for a shared screen (hub/shownotes.py)
    rules = None
    endings = None
    server_version = 'agent-usage'
    whois = Whois()  # the caller's tailnet identity, asked of tailscaled (tests put a fake here)
    head = False
    timeout = 60  # a client that stalls mid-request gives its thread back instead of holding it

    def handle_one_request(self):
        # A browser that navigates away mid-response closes the socket: nothing to report.
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, fmt, *args):
        if not self.path.startswith('/api/ingest'):
            return
        sys.stderr.write('%s %s\n' % (self.address_string(), fmt % args))

    def send_json(self, code, obj, stale=False):
        """An API answer. A read carries an ETag and is asked again every time (no-cache), so a poll that finds nothing
        new costs a 304, and a login is still checked on each read. `stale`: a newer answer is being built (send_cached)."""
        body = json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode()  # UTF-8 as is: Czech and emoji cost 2-4 bytes, not 6-12
        etag = f'"{hashlib.blake2b(body, digest_size=12).hexdigest()}"' if code == 200 and self.command in ('GET', 'HEAD') else ''
        if etag and self.headers.get('If-None-Match') == etag:  # the browser holds this very answer: nothing to send again
            self.send_response(304)
            self.send_header('ETag', etag)
            self.send_header('X-Stale', '1' if stale else '0')  # said either way: a browser keeps the held answer's old headers
            self.send_header('Cache-Control', 'private, no-cache')
            self.end_headers()
            return
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('X-Content-Type-Options', 'nosniff')  # a browser never sniffs an echoed value into HTML
        if stale:
            self.send_header('X-Stale', '1')
        if len(body) > 1400 and 'gzip' in self.headers.get('Accept-Encoding', ''):
            body = gzip.compress(body, 5)
            self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(body)))
        if etag:
            self.send_header('ETag', etag)
            self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Cache-Control', 'private, no-cache' if etag else 'no-store')
        self.end_headers()
        if not self.head:
            # NOSONAR(pythonsecurity:S5131) on the next line: json.dumps output served as application/json with nosniff, never
            # rendered as HTML
            self.wfile.write(body)  # NOSONAR

    @classmethod
    def meta(cls):
        """What Usage reads first, plus the code this hub runs (hub/freshness.py Running)."""
        code = {'code': cls.machines.code.view(time.time())} if cls.machines else {}
        return {**cls.store.meta(), **code}

    def send_cached(self, key, build, fresh=15, stale=0, view=lambda val: val):
        """A read that takes the hub long to build. A page (it sends X-Stale-Ok: web/shared.js api()) gets the last build at
        once, however old, marked stale when a newer one is on its way, and asks again. Anyone else gets one at most
        `stale` seconds old, built while they wait when there is none. `view`: this caller's part of the shared build."""
        if self.headers.get('X-Stale-Ok') == '1':
            val, old = CACHE.look(key, build, fresh=fresh, stale=PAGE_STALE)
            return self.send_json(200, view(val), stale=old)
        return self.send_json(200, view(CACHE.get(key, build, fresh=fresh, stale=stale) if stale else build()))

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        base = apps.backend_for(url.path)
        if base:  # budget and Lighthouse, passed through from the box they run on
            return apps.proxy(self, base)
        if url.path == '/api/power':
            return self.get_power(url.query)
        if self.buildlog_refused(url):
            return None
        try:
            if self.route_get(url.path, q) is not NOT_MINE:
                return None
            if url.path.startswith('/api/'):
                return self.send_json(404, {'error': 'not found'})
        except (BrokenPipeError, ConnectionResetError):
            raise  # the client left; answering it with a 500 would only fail again
        except Exception as e:  # the last net under every route: the page gets a 4xx or 500, the log the traceback
            return self.get_failed(url.path, e)
        return self.serve_static(url.path, url.query)

    def get_failed(self, path, e):
        """A GET route raised: a missing query parameter or a bad value is the caller's 400, anything else a 500."""
        if isinstance(e, KeyError) and e.args and e.args[0] in ('from', 'to', 'q', 'machine', 'session', 'project'):
            return self.send_json(400, {'error': f'bad request: missing {e.args[0]}'})
        if isinstance(e, ValueError):
            return self.send_json(400, {'error': f'bad request: {e}'})
        log.exception('GET %s', path, exc_info=e)  # a KeyError from inside the store is a bug, not a bad request
        return self.send_json(500, {'error': 'server error'})

    def buildlog_refused(self, url):
        """The build log shows Claude's replies (an ai-corpus source, gated like Knowledge) and screenshots that can
        show his desktop: only he or an agent with the token. Sends the 401, or the screenshot; True when it did."""
        img = url.path.startswith('/buildlog/img/')
        if (img or url.path.startswith('/api/buildlog')) and not self.task_writer():
            self.send_json(401, {'error': 'unauthorized'})
            return True
        if img and getattr(self, 'buildlog', None):
            self.buildlog.image(self, url.path[len('/buildlog/img/'):], url.query)
            return True
        return False

    def route_get(self, path, q):
        """Answer a GET from the route tables; NOT_MINE when no route (or its service on this box) takes it."""
        route = GET_ROUTES.get(path)
        if route is None:
            route = next((r for prefix, r in GET_PREFIXES if path.startswith(prefix)), None)
        if route is None:
            return NOT_MINE
        service, handler = route
        if service and not getattr(self, service, None):
            return NOT_MINE
        handler(self, path, q)
        return None

    def get_power(self, query):
        """The power meter takes 0.5 s: its last answer at once, a fresh one behind it."""
        path = '/api/data' + ('?' + query if query else '')
        try:
            return self.send_cached(('power', path), lambda: apps.fetch_json(apps.url('power'), path), fresh=20, stale=60)
        except apps.NET_ERRORS:
            return self.send_json(502, {'error': 'the power meter is not answering'})

    def get_live(self, path, q):
        live = self.store.live_now()
        if getattr(self, 'titles', None):  # the session's own name or task title, never "projects-e4"
            self.titles.annotate([x for m in live['machines'] for x in m['sessions']])
        if getattr(self, 'narrator', None):
            self.narrator.annotate(live)  # `now`: what a working agent does, in one plain sentence
        if self.machines:
            live['alarms'] = self.machines.health  # the home server's hub-watch checks the alarm path is alive
        if not self.task_writer():  # any other tailnet device: who runs where and in what state, not the words
            for m in live['machines']:
                m['sessions'] = [self.without_words(x) for x in m['sessions']]
        return self.send_json(200, live)

    def get_team_icon(self, path, q):
        """A project's own picture for its Team card (hub/studio.py icon_file)."""
        got = studio_icon_file(q.get('k', ''))
        if not got:
            return self.send_json(404, {'error': 'no icon'})
        with open(got[0], 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', got[1])
        self.send_header('Cache-Control', 'public, max-age=604800')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        return self.wfile.write(data)

    def get_outreach_logo(self, path, q):
        """A firm's icon by its website, cached."""
        got = outreach_logo(q.get('d', ''))
        if not got:
            return self.send_json(404, {'error': 'no logo'})
        self.send_response(200)
        self.send_header('Content-Type', got[0])
        self.send_header('Cache-Control', 'public, max-age=604800')
        self.send_header('Content-Length', str(len(got[1])))
        self.end_headers()
        return self.wfile.write(got[1])

    def get_day(self, path, q):
        """0.7 s to build: the last build at once, a fresh one behind it."""
        date, filt = q.get('date') or self.store.today(), parse_filter(q)
        return self.send_cached(('day', date, filt), lambda: self.titled(self.store.day(date, filt)),
                                view=self.own_text, **FRESH(date >= self.store.today()))

    def get_range(self, path, q):
        a, b, filt = q['from'], q['to'], parse_filter(q)
        return self.send_cached(('range', a, b, filt), lambda: self.titled(self.store.range(a, b, filt)),
                                view=self.own_text, **FRESH(b >= self.store.today()))

    def own_text(self, data):
        """A day or range for this caller: what he typed (each session's first prompt, and a name written from
        it) only for him or an agent with the token. Any other tailnet device gets the numbers and a task's
        title, which /api/tasks shows anyway; the cached build is never changed."""
        if self.task_writer() or not isinstance(data.get('sessions'), list):
            return data
        return {**data, 'sessions': [self.without_text(s) for s in data['sessions']]}

    @staticmethod
    def without_text(session):
        return Handler.without_name({**session, 'first_prompt': None})

    @staticmethod
    def without_name(out):
        """Drops a session's name unless it is its task's title (in place: pass a copy)."""
        if out.get('title_from') != 'task':
            out.pop('title', None)
            out.pop('title_from', None)
        return out

    @staticmethod
    def without_words(session):
        """A live session for a caller who is not him (task 2089): no last prompt, no current step or steps (they
        quote its replies and commands), no sentence written from them; state, project, model and times stay.
        The one step that marks a finished batch run stays: it is a tool's name, nobody's words, and the public
        counter of running agents drops such a run by it."""
        doing = session.get('doing') if session.get('doing') == FINISHED_STEP else None
        out = Handler.without_name({**session, 'doing': doing, 'prompt': None, 'steps': []})
        if 'title' in session:
            out.setdefault('title', None)  # the key stays, as for the other fields
        out.pop('now', None)
        return out

    @staticmethod
    def without_card_text(card):
        """An ending card or a missed turn without the session's name and words, or the answer he tapped or typed."""
        out = {**card, 'title': None, 'line': None}
        out.pop('title_from', None)
        if 'next' in out:
            out.update(next=None, actions=[], acted=None)
        return out

    @staticmethod
    def without_agent_words(lead):
        session = (lead.get('agent') or {}).get('session')
        if not session or not session.get('doing'):
            return lead
        return {**lead, 'agent': {**lead['agent'], 'session': {**session, 'doing': None}}}

    def get_session(self, path, q):
        """One session with every prompt in full. Only he (his tailnet login) or an agent with the token reads it,
        like Knowledge; any other tailnet device gets a 401."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        s = self.store.session(q.get('machine'), q['session'])
        return self.send_json(200 if s else 404, s or {'error': 'not found'})

    def get_week(self, path, q):
        """The Week page (hub/week.py): it shows what the agents wrote back, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        back = 1 if q.get('back') == '1' else 0
        return self.send_cached(('week', back), lambda: self.week.view(back), fresh=60, stale=900)

    def get_talk_mirror(self, path, q):
        """A speaker box's talk, live for an open Labs page (long poll, his login or the token only)."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        mirror = getattr(self, 'mirror', None)
        if not mirror:
            return self.send_json(200, {'seq': 0, 'events': []})
        try:
            after = int(q.get('after', '-1'))
        except ValueError:
            after = -1
        return self.send_json(200, mirror.since(after))

    def get_labs_views(self, path, q):
        """Labs: his saved answers (his own questions: owner only, like Knowledge)."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        if not getattr(self, 'labs', None):
            return self.send_json(200, {'views': []})
        self.labs.warm()  # the numbers get ready while he speaks
        return self.send_json(200, {'views': self.labs.views()})

    def get_question_file(self, path, q):
        """A screenshot for a decision: can show anything, so his login only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_file(self.questions.file(path[len('/api/questions/file/'):]))

    def get_rules(self, path, q):
        if not self.rules:
            return self.send_json(200, {'rules': [], 'weeks': [], 'decided': [], 'last_sweep': None})
        return self.send_json(200, {'rules': self.rules.list(), 'weeks': self.rules.weekly(),
                                    'decided': self.rules.decided(), 'last_sweep': self.rules.last_sweep()})

    def get_gate_approval(self, path, q):
        x = self.questions.approval(q.get('session'), q.get('category'))
        return self.send_json(200, {'id': x['id'], 'answer': x['answer'], 'question': x['question']} if x else {})

    def get_gate_log(self, path, q):
        return self.send_json(200, self.questions.gate_report(float(q['since']) if q.get('since') else None,
                                                              int(q.get('limit') or 200)))

    # ------------------------------------------------------------ knowledge

    def get_shown(self, path, q):
        """/notes-only: the notes on his show list and nothing else (hub/shownotes.py), behind the same login as
        Knowledge: the page is for his own screen while someone else can see it."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        view = SHOWN_VIEWS.get(path[len('/api/shown/'):])
        if not view or not self.shown:
            return self.send_json(404, {'error': 'not found'})
        try:
            x = view(self.shown, q)
        except (LookupError, OSError, ValueError, subprocess.SubprocessError) as e:
            log.warning('notes only: %s: %s', type(e).__name__, e)
            # a 503 would read as a restarting hub
            return self.send_json(500, {'error': 'The notes are not ready. Try again in a minute.'})
        return self.send_json(200, x) if x else self.send_json(404, {'error': 'not found'})

    def get_knowledge(self, path, q):
        """/knowledge: his mail, messages, chats, calls and notes. Only he (his tailnet login) or an
        agent with the token reads them; any other tailnet device gets a 401, unlike the rest of the hub."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        k = self.knowledge
        if not k:
            return self.send_json(404, {'error': 'not found'})
        what = path[len('/api/knowledge/'):]
        view = KNOWLEDGE_VIEWS.get(what)
        if not view:
            return self.send_json(404, {'error': 'not found'})
        try:
            x = view(k, q)
        except KeyError as e:
            if e.args and e.args[0] in ('q', 'id', 'path', 'slug'):
                return self.send_json(400, {'error': f'bad request: missing {e.args[0]}'})
            raise
        except (LookupError, OSError, sqlite3.Error, subprocess.SubprocessError) as e:  # that source isn't on this box, or is down
            return self.send_json(503, {'error': str(e)})
        if what in KNOWLEDGE_LOOKUPS and not x:
            return self.send_json(404, {'error': 'not found'})
        return self.send_json(200, x)

    # ------------------------------------------------------------ labs

    def mcp_allowed(self, path):
        """True for the connector key in the link, or his login or the token on the tailnet; else the refusal is sent."""
        if path.startswith('/mcp/'):
            if MCP_KEY and len(MCP_KEY) >= 32 and hmac.compare_digest(path[5:], MCP_KEY):
                return True
            return self.send_json(404, {'error': 'not found'})
        who = self.task_writer()
        if not who:
            return self.send_json(401, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32001, 'message': 'unauthorized'}})
        if who == 'owner' and self.cross_site():
            return self.send_json(403, {'error': 'forbidden: cross-site write'})
        return True

    def post_mcp(self, path):
        """Beacon inside Claude and ChatGPT (hub/beacon_mcp.py): MCP over HTTP, one JSON answer per POST.
        His login or the token on the tailnet; from Claude's and ChatGPT's servers, the connector key in the link
        is the login. Like Knowledge, it reads his numbers."""
        if not self.mcp_allowed(path):
            return None
        mcp = getattr(self, 'mcp', None)
        if not mcp:
            return self.send_json(404, {'error': 'not found'})
        raw = self.read_body(200000, required=True)
        if raw is None:
            return None
        try:
            msg = json.loads(raw)
        except ValueError:
            return self.send_json(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'parse error'}})
        out = [r for r in (mcp.handle(m) for m in msg) if r] if isinstance(msg, list) else mcp.handle(msg)
        if not out:  # only notifications
            self.send_response(202)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return None
        return self.send_json(200, out)

    def get_logins(self, path, q):
        """Every box's Claude sign-in: days left, and a sign-in going on (its link only for his own login)."""
        return self.send_json(200, self.logins.view(with_url=self.task_writer() == 'owner'))

    def post_logins(self, path):
        """His tap on Sign in, or the code he pasted: POST /api/logins/<box>/start | /code. His login only."""
        who, body = self.writer_body(4000)
        if not who:
            return None
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he signs a box in'})
        m = re.fullmatch(r'/api/logins/([\w.-]+)/(start|code)', path)
        if not m:
            return self.send_json(404, {'error': 'not found'})
        box, act = m.groups()
        try:
            out = self.logins.start(box) if act == 'start' else self.logins.code(box, (body or {}).get('code'))
            return self.send_json(200, out)
        except KeyError:
            return self.send_json(404, {'error': f'no sign-in set up for {box}'})
        except ValueError as e:
            return self.send_json(400, {'error': str(e)})

    def post_labs(self, path):
        """Labs spends his model budget and reads his own data: his login or the token only."""
        if not self.writer():
            return None
        labs = getattr(self, 'labs', None)
        if not labs:
            return self.send_json(404, {'error': 'not found'})
        body = self.read_json(20000, required=True)
        if body is None:
            return None
        if path == '/api/labs/forget':
            return self.send_json(200, labs.forget(str(body.get('key') or '')))
        if path != '/api/labs/ask':
            return self.send_json(404, {'error': 'not found'})
        # One JSON event per line, written as it happens (no length, no gzip), so cards appear one by one.
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Accel-Buffering', 'no')
        self.end_headers()
        self.close_connection = True
        # a speaker box asks out loud: an open Labs page shows the same answer live, without speaking it
        mirror = getattr(self, 'mirror', None) if self.headers.get('X-Talk-Mirror') == '1' else None
        turn = uuid.uuid4().hex[:12]
        if mirror:
            mirror.push({'type': 'asked', 'turn': turn, 'q': str(body.get('q') or '')[:500],
                         'device': (self.headers.get('X-Talk-Device') or '')[:20]})
        try:
            for ev in labs.ask(str(body.get('q') or ''), body.get('history') if isinstance(body.get('history'), list) else None,
                               str(body['key']) if body.get('key') else None):
                if mirror:
                    mirror.push({'type': 'event', 'turn': turn, 'event': ev})
                self.wfile.write((json.dumps(ev, ensure_ascii=False, separators=(',', ':')) + '\n').encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # he asked something else, or left
        finally:
            if mirror:
                mirror.push({'type': 'end', 'turn': turn})

    def talk_writer(self, path):
        """His login or the token, or None once refused. Another site's page must not answer his decisions or spend
        his voice minutes; a recorded turn is sent as audio, so only the browser's own site header can say so."""
        who = self.task_writer()
        if not who:
            return self.send_json(401, {'error': 'unauthorized'})
        if who == 'owner':
            site = self.headers.get('Sec-Fetch-Site')
            if (site and site not in ('same-origin', 'none')) if path == '/api/talk/hear' else self.cross_site():
                return self.send_json(403, {'error': 'forbidden: cross-site write'})
        return who

    def post_talk(self, path):
        """Labs talk mode (hub/talk.py): hears, speaks and acts for him, on his money: his login or the token only."""
        if not self.talk_writer(path):
            return None
        talk = getattr(self, 'talk', None)
        if not talk:
            return self.send_json(404, {'error': 'not found'})
        raw = self.read_body(4 * 1024 * 1024, required=True)
        if raw is None:
            return None
        device = (self.headers.get('X-Talk-Device') or '')[:20]
        lang = voicedesk.lang_of(self.headers.get('X-Talk-Lang'))
        try:
            if path == '/api/talk/hear':  # the body is the recorded turn itself
                return self.talk_hear(talk, raw, device)
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError('expected a JSON object')
            action = TALK_ACTIONS.get(path)
            if not action:
                return self.send_json(404, {'error': 'not found'})
            return action(self, talk, body, device)
        # 'say': one plain sentence a speaker box can read out instead of going quiet (task 2207)
        except CapReached as e:
            return self.send_json(429, {'error': str(e), 'say': voicedesk.plain_failure(e, lang)})
        except VoiceError as e:
            return self.send_json(502, {'error': f'voice: {e}', 'say': voicedesk.plain_failure(e, lang)})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}', 'say': voicedesk.plain_failure(e, lang)})

    def talk_hear(self, talk, raw, device):
        secs = self.headers.get('X-Talk-Seconds') or '0'
        kind = 'wake' if self.headers.get('X-Talk-Kind') == 'wake' else 'hear'
        lang = voicedesk.hear_lang(self.headers.get('X-Talk-Lang'))  # cs / auto: Czech heard (task 2207)
        text = talk.hear(raw, self.headers.get('Content-Type') or 'audio/webm',
                         float(secs) if secs.replace('.', '', 1).isdigit() else 0, kind, device, lang)
        return self.send_json(200, {'text': text})

    def talk_say(self, talk, body, device):
        data, ctype = talk.say(body.get('text'), device)
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def talk_played(self, talk, body, device):
        """Did the page's speaker play a line: a silent talk diagnoses itself."""
        how = 'play-ok' if body.get('ok') else 'play-fail'
        why = ''.join(ch for ch in str(body.get('why') or '') if ch.isalnum() or ch in ' -_/.')[:40]
        talk.log(f'{how} {why}'.strip(), 0, device)
        return self.send_json(200, {'ok': True})

    def talk_start(self, talk, body, device):
        """One talk began (the talks per day are counted)."""
        talk.log('session', 0, device)
        return self.send_json(200, {'ok': True, **talk.stats(1)})

    # ------------------------------------------------------------ build log

    def get_buildlog(self, path, q):
        if path == '/api/buildlog':
            return self.send_json(200, self.buildlog.view())
        if path == '/api/buildlog/game':
            return self.send_json(200, self.buildlog.game(q['project']))
        if path == '/api/buildlog/session':
            s = self.buildlog.session(q.get('machine'), q['session'])
            return self.send_json(200 if s else 404, s or {'error': 'not found'})
        return self.send_json(404, {'error': 'not found'})

    # ------------------------------------------------------------ tasks

    def get_task_list(self, path, q):
        rows = self.tasks.list(q.get('status') or 'open', q.get('project'), q.get('q'), q.get('due'),
                               q.get('stale') in ('1', 'true'), int(q.get('limit') or 500), q.get('session'))
        short = {'1': brief, 'true': brief, 'rows': rows_only}.get(q.get('brief') or '', list)
        return self.send_json(200, {'tasks': short(rows),
                                    'agent_pickup': self.tasks.last_pickup()})

    def get_task_auth(self, path, q):
        """The vault's probe for TASKS_TOKEN, and a CLI self-check."""
        who = self.task_writer()
        return self.send_json(200 if who else 401, {'writer': who} if who else {'error': 'unauthorized'})

    def get_task(self, path, q):
        """One task, each linked session with what it is doing now (None: not open on any machine)."""
        m = TASK_PATH.match(path)
        t = self.tasks.get(int(m.group(1))) if m and not m.group(2) else None
        if not t:
            return self.send_json(404, {'error': 'not found'})
        live = {x['id']: x for mach in self.store.live_now()['machines'] for x in mach['sessions']}
        own = self.task_writer()  # a session's name and steps are its words: his, like /api/live
        for s in t['sessions']:
            x = live.get(s['session_id']) or {}
            x = x if own else self.without_words(x)
            s.update(state=x.get('state'), machine=x.get('machine'), title=x.get('title'), doing=x.get('doing'),
                     last=x.get('last'), steps=x.get('steps') or [])
        return self.send_json(200, dict(t, next_step=next_step(t)))

    def caller(self):
        """The calling device's tailnet identity (whois of the address `tailscale serve` forwarded), or None."""
        ip = peer_address(self.client_address, self.headers)
        return self.whois(ip) if ip else None

    def task_writer(self):
        """Who may write: an agent with the token, or the owner's own device, as tailscaled names it."""
        auth = self.headers.get('Authorization', '')
        if TASKS_TOKEN and hmac.compare_digest(auth, 'Bearer ' + TASKS_TOKEN):
            return 'agent'
        caller = self.caller() if TASKS_OWNER else None
        if caller and hmac.compare_digest(caller.login, TASKS_OWNER):
            return 'owner'
        return None

    def cross_site(self):
        """A write another site's page could fire with his login attached: not JSON (a form or a
        no-cors fetch needs no preflight), or a browser saying it comes from elsewhere."""
        if (self.headers.get('Content-Type') or '').split(';')[0].strip().lower() != 'application/json':
            return True
        site = self.headers.get('Sec-Fetch-Site')
        if site:  # every current browser sends it, and a page can't forge it
            return site not in ('same-origin', 'none')
        origin = self.headers.get('Origin')
        if origin and origin != 'null':
            name = lambda h: (h or '').split(':')[0].split('.')[0].lower()  # beacon == beacon.<tailnet>.ts.net
            return name(urllib.parse.urlparse(origin).netloc) != name(self.headers.get('Host'))
        return False

    def send_ca(self):
        """The certificate authority of the hub's secure short name, for his devices to install once."""
        try:
            with open(CA_CERT, 'rb') as f:
                body = f.read()
        except OSError:
            self.send_json(404, {'error': 'not found'})
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-x509-ca-cert')
        self.send_header('Content-Disposition', 'attachment; filename="beacon-ca.crt"')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if not self.head:
            self.wfile.write(body)

    def send_file(self, got):
        if not got:
            return self.send_json(404, {'error': 'not found'})
        body, ctype = got
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'private, max-age=31536000, immutable')  # named by its hash
        self.end_headers()
        if not self.head:
            self.wfile.write(body)

    def read_body(self, limit, required=False):
        """The raw request body, or None once a 413 is sent: over `limit`, or empty where a body is `required`."""
        length = self.headers.get('Content-Length') or ''
        length = int(length) if length.isdigit() else 0
        if length > limit or (required and length <= 0):
            self.send_json(413, {'error': 'body size'})
            return None
        return self.rfile.read(length)

    def read_json(self, limit, required=False, kinds=(dict,)):
        """The request's JSON (an object unless `kinds` allows more), or None once the refusal is sent.
        An empty body reads as {} where none is `required`."""
        raw = self.read_body(limit, required)
        if raw is None:
            return None
        try:
            body = json.loads(raw or b'{}')
        except ValueError:
            return self.send_json(400, {'error': 'bad request: body is not JSON'})
        if not isinstance(body, kinds):
            return self.send_json(400, {'error': 'bad request: expected a JSON object'})
        return body

    def writer(self, cross_site_ok=False):
        """Who writes ('owner' or 'agent'), or None once the 401 or 403 is sent. His login also needs the write
        to come from Beacon's own pages: another site's page could fire it with his login attached."""
        who = self.task_writer()
        if not who:
            return self.send_json(401, {'error': 'unauthorized'})
        if who == 'owner' and not cross_site_ok and self.cross_site():
            return self.send_json(403, {'error': 'forbidden: cross-site write'})
        return who

    def writer_body(self, limit=TASK_BODY_MAX):
        """(who, JSON object) of an allowed write, or (None, None) once the refusal is sent."""
        who = self.writer()
        body = self.read_json(limit) if who else None
        return (who, body) if body is not None else (None, None)

    def signed_author(self, who, body):
        """The name a write is signed with, or None once the 403 is sent. Only his own device signs as him: a note
        or task under his name answers that task's open cards and counts as his OK, so an agent's token never
        may (the Telegram bridge that once did is gone; task 1963, 2026-11-24)."""
        author = (str(body.get('author') or '').strip() or (OWNER_ID if who == 'owner' else 'agent'))[:80]
        claimed = (author, str(body.get('asked_by') or '').strip())  # a card's asker is a signature too
        if who != 'owner' and OWNER_ID.casefold() in (n.casefold() for n in claimed):
            self.send_json(403, {'error': 'forbidden: only his own device signs as him'})
            return None
        return author

    def post_outreach_move(self, path):
        """A tap on a lead's next move (Write the draft, Drop it…): the hub files the task for the agent."""
        who, body = self.writer_body()
        if not who:
            return
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he hands a lead to the agent'})
        try:
            t = self.outreach.move(str(body.get('lead') or ''), str(body.get('move') or ''), body.get('note') or '', OWNER_ID)
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        return self.send_json(201, {'task': t['id'], 'title': t['title']})

    def post_outreach_call(self, path):
        """What a firm told him about being called: no, yes (with a note), or '' to take it back."""
        who, body = self.writer_body()
        if not who:
            return
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he says what a firm told him'})
        try:
            self.outreach.call(str(body.get('lead') or ''), str(body.get('say') or ''), str(body.get('note') or ''))
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        return self.send_json(200, {'ok': True})

    def get_journey(self, path, q):
        """The Journey page: the board, or one task's timeline (hub/journey.py)."""
        tid = path.removeprefix('/api/journey').strip('/')
        if not tid:
            return self.send_json(200, CACHE.get('journey', self.journey.board, fresh=10, stale=60))
        got = self.journey.one(int(tid)) if tid.isdigit() else None
        return self.send_json(404, {'error': 'not found'}) if got is None else self.send_json(200, got)

    def get_meetings(self, path, q):
        """The Meetings page (hub/meetings.py): what was said in his meetings, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_json(200, self.meetings.view())  # the slow part, the corpus search, is cached inside

    def get_clients(self, path, q):
        """The Clients page (hub/clients.py): file names of a client's jobs, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_json(200, self.labs.clients.view())

    def get_demos(self, path, q):
        """The Demos page (hub/demos.py): whom he is about to approach, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        if path != '/api/demos/shot':
            return self.send_json(200, self.demos.view())
        try:
            ctype, body = self.demos.shot(q.get('id') or '')
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})
        return self.send_bytes(body, ctype, 'private, max-age=86400')

    def get_project(self, path, q):
        """One project's page, or every project without `k` (hub/project.py): what the agents wrote back is his to read."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        key = (q.get('k') or '')[:80]
        if not key:
            return self.send_project('', self.project.index)
        if not self.project.known(key):
            return self.send_json(404, {'error': 'No project of that name has a task, a session or a place in the settings.'})
        return self.send_project(key, lambda: self.project.view(key))

    def send_project(self, key, build):
        """A page drawn from an old base is old itself: built again until the base behind it is new."""
        if self.headers.get('X-Stale-Ok') != '1':
            self.project.base(stale=900)  # an agent's one read waits rather than get last week's hours
        return self.send_cached(('project', key), build, fresh=60 if self.project.settled(key) else 0, stale=900)

    def get_today(self, path, q):
        """The Today page (hub/today.py): his own day, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        try:
            return self.send_json(200, self.today.view(q.get('date')))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_today(self, path):
        """A tap on the Today page: a pillar, an hour, his line, or one outward act. Only he says what his day was."""
        who, body = self.writer_body()
        if not who or body is None:
            return None
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he marks his day'})
        try:
            return self.send_json(200, self.today.save(path.rpartition('/')[2], body))
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        except OSError:
            # not a 502: shared.js reads that as this hub restarting. The act may be in, and its id makes a retry safe.
            return self.send_json(424, {'error': 'the sales counter did not answer. Tap again, it counts once'})

    def post_meetings(self, path):
        """His Done / Skip on a recording, or one suggested task filed from it."""
        who, body = self.writer_body()
        if not who or body is None:
            return None
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he marks his meetings'})
        try:
            if path == '/api/meetings/task':
                t = self.meetings.make_task(str(body.get('base') or ''), str(body.get('text') or ''),
                                            body.get('project') or None)
                out = {'task': t['id'], 'title': t['title']}
            else:
                out = self.meetings.mark(str(body.get('base') or ''), str(body.get('state') or ''))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        return self.send_json(201 if path == '/api/meetings/task' else 200, out)

    def post_notify(self, path):
        """A notice from any sender (agents and boxes with the task token), or his read marks on the inbox."""
        who, body = self.writer_body(64 * 1024)
        if not who:
            return
        try:
            if path == '/api/notify/read':
                return self.send_json(200, self.notify.done(body))
            if path in ('/api/notify/subscribe', '/api/notify/test'):
                if who != 'owner' or not self.webpush.ready():
                    return self.send_json(403 if who != 'owner' else 503,
                                          {'error': 'only his own phone' if who != 'owner' else 'web push is not set up'})
                if path == '/api/notify/subscribe':
                    return self.send_json(201, self.webpush.subscribe(body.get('subscription'), body.get('device')))
                ok, _, err = self.webpush.send('urgent' if body.get('urgent') else 'digest', '🔔 Beacon pings work',
                                               'This is what a notice looks like. Tap it to open the inbox.',
                                               self.notify.base + '/inbox')
                return self.send_json(200 if ok else 502, {'ok': ok, 'error': err})
            return self.send_json(201, self.notify.post(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def get_moves(self, path, q):
        """A page's next moves (hub/moves.py): his own login or an agent's token, like his saved Labs answers."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        try:
            return self.send_json(200, self.moves.view(q.get('page') or ''))
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})

    def post_moves(self, path):
        """A tap on a page's next move: the hub files the task for the agent, from the move it offers now."""
        who, body = self.writer_body()
        if not who or body is None:
            return
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he hands a move to the agent'})
        try:
            t = self.moves.hand(str(body.get('page') or ''), str(body.get('move') or ''), body.get('note') or '', OWNER_ID)
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        return self.send_json(201, {'task': t['id'], 'title': t['title']})

    def post_tasks(self, path):
        who, body = self.writer_body()
        if not who:
            return
        author = self.signed_author(who, body)
        if author is None:
            return
        m = TASK_PATH.match(path)
        if path != '/api/tasks' and not m:
            return self.send_json(404, {'error': 'not found'})
        sub = m.group(2) if m else None
        try:
            if who != 'owner' and not sub:  # an agent's task must carry a plan and a done-test (hub/tasks.py)
                why = agent_problem(body, path == '/api/tasks')
                if why:
                    return self.send_json(400, {'error': f'refused: {why}'})
            if path == '/api/tasks':
                t = self.tasks.create(body, author)
                return self.send_json(201, dict(t, next_step=next_step(t)))
            out = self.task_write(int(m.group(1)), sub, body, author)
            if out is None:
                return self.send_json(404, {'error': 'not found'})
            if not sub:  # the page swaps its list row for this answer: it needs the step, like brief()
                out = dict(out, next_step=next_step(out))
            return self.send_json(201 if sub else 200, out)
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def task_write(self, tid, sub, body, author):
        if sub == 'comments':
            return self.tasks.comment(tid, body.get('text'), author)
        if sub == 'sessions':
            return self.tasks.link(tid, body.get('session_id'))
        return self.tasks.update(tid, body)

    # ------------------------------------------------------------ rules (his only: an agent never turns a rule on)

    def post_rules(self, path):
        who, body = self.writer_body()
        if not who:
            return
        if path == '/api/rules/sweep':  # the evening review on the home server: only proposes, his yes still turns a rule on
            return self.send_json(200, self.rules.sweep())
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: rules are his to change'})
        try:
            m = re.match(r'^/api/rules/uses/(\d+)/undo$', path)
            if m:
                out = self.rules.undo_use(int(m.group(1)))
            else:
                m = re.match(r'^/api/rules/(\d+)$', path)
                if not m:
                    return self.send_json(404, {'error': 'not found'})
                out = self.rules.update(int(m.group(1)), body)
            return self.send_json(200, out) if out else self.send_json(404, {'error': 'not found'})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_feedback(self, path):
        """A page's feedback button: his marked-up screenshot and note become a task an agent starts on (hub/feedback.py)."""
        who, body = self.writer_body(QUESTION_BODY_MAX)
        if not who:
            return
        try:
            got = self.feedback.file(body, OWNER_ID if who == 'owner' else 'agent')
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        except Exception:  # noqa: BLE001 - logged; the page keeps his note and says it wasn't sent
            log.exception('post_feedback failed')
            return self.send_json(500, {'error': 'the hub failed to file it'})
        return self.send_json(201, {'task': got['task']['id'], 'question': got['question']['id'],
                                    'project': got['task']['project']})

    # ------------------------------------------------------------ questions

    def get_question_list(self, path, q):
        task = q.get('task')
        rows = self.questions.list(
            q.get('status') or 'open', q.get('project'), q.get('kind'), q.get('q'), since(q),
            True if task in ('true', 'any') else int(task) if task else None,  # task=1 is task #1
            q.get('pending') in ('1', 'true'), int(q.get('limit') or 500), q.get('session'))
        on_him = self.questions.on_him()['count']  # the header's number, whatever this list was narrowed to
        if q.get('brief') in ('1', 'true'):  # the header's count on every page: which cards wait, and what the newest asks
            return self.send_json(200, {'questions': [{k: x.get(k) for k in ('id', 'question', 'later_until')} for x in rows],
                                        'on_him': on_him})
        rank = task_priorities(self.tasks, {x['task_id'] for x in rows if x['status'] == 'open' and x['task_id']})
        rows = [dict(x, task_priority=rank.get(x['task_id'])) for x in rows]  # the deck puts an urgent task's card first
        return self.send_json(200, {'questions': self.rules.annotate(rows) if self.rules else rows, 'on_him': on_him})

    def get_question(self, path, q):
        m = QUESTION_PATH.match(path)
        x = self.questions.get(int(m.group(1))) if m and not m.group(2) else None
        if x and self.rules:
            self.rules.annotate([x])  # which rule answered it, for its own page
        return self.send_json(200, x) if x else self.send_json(404, {'error': 'not found'})

    def post_endings(self, path):
        who, body = self.writer_body(64 * 1024)
        if not who:
            return
        try:
            if path == '/api/endings':
                return self.send_json(201, self.endings.post(body))
            if path == '/api/endings/clear':  # the done pile's "Clear all": the cards he saw
                if 'ids' in body:
                    return self.send_json(200, self.endings.clear(ids=body.get('ids')))
                return self.send_json(200, self.endings.clear(state=body.get('state')))
            if path == '/api/endings/unclear':  # its undo
                return self.send_json(200, self.endings.unclear_many(body.get('ids')))
            m = ENDING_PATH.match(path)
            if not m:
                return self.send_json(404, {'error': 'not found'})
            eid, act = int(m.group(1)), m.group(2)
            if act == 'clear':
                out = self.endings.clear(eid)
            elif act == 'unclear':
                out = self.endings.unclear(eid)
            else:  # a tap on his phone is his answer (page); an agent's token logs it as cli
                out = self.endings.act(eid, body.get('label'), 'page' if who == 'owner' else 'cli', body.get('words'))
            return self.send_json(200, out) if out else self.send_json(404, {'error': 'not found'})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_ux(self, path):
        """The pages' usage batches (web/ux.js): kept only from his own device's login, never from a token or a tagged
        server, so an agent's headless check can't fill his numbers (204 either way: the page has nothing to fix)."""
        if self.task_writer() != 'owner' or self.cross_site():
            self.send_response(204)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return None
        body = self.read_json(UX_BODY_MAX, required=True)
        if body is None:
            return None
        try:
            return self.send_json(200, self.ux.save(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def get_map(self, path, q):
        """The Beacon map (a Labs experiment): it carries his own use of Beacon, so his login or the agents' token."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_json(200, self.featuremap.view())

    def get_factory(self, path, q):
        """The factory map (hub/factory.py): it carries his own use of Beacon, so his login or the agents' token."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        view = CACHE.get('factory', self.factory.view, fresh=15, stale=120)
        return self.send_json(200, {**view, 'taps': self.factory.dead_taps()})

    def get_job_runs(self, path, q):
        """A job's last runs, or one run's log (hub/jobruns.py): private text, so his login or the token."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        got = self.featuremap.job_runs(q.get('job') or '', (q.get('id') or '') if path.endswith('/log') else None,
                                       (q.get('machine'), q.get('unit')))
        return self.send_json(200 if got else 404, got or {'error': 'no such job or run'})

    def get_ux(self, path, q):
        """The Usage map page: his own use of Beacon, counted (his login or the agents' token)."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_json(200, self.ux.view(int(q.get('days') or 14), q.get('device')))

    def post_names(self, path):
        who, body = self.writer_body()
        if not who:
            return
        try:
            return self.send_json(200, self.names.save(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_setup_used(self, path):
        """A part of the owner's setup says it was just used on a machine (hub/parts.py)."""
        who, body = self.writer_body()
        if not who:
            return
        try:
            if self.machines is None:
                return self.send_json(404, {'error': 'not set up here'})
            return self.send_json(200, self.machines.part_used(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_steamhits(self, path):
        who, body = self.writer_body()
        if not who:
            return
        try:
            hits = self.steamhits
            if hits is None:
                return self.send_json(404, {'error': 'steam hits are not set up here'})
            return self.send_json(200, hits.save(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def get_eventscout(self, path, q):
        """The networking scout's runs: they say where he plans to be, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_json(200, self.eventscout.view(q.get('run')))

    def get_event_file(self, path, q):
        """One event for his calendar app; the link is a plain download, so his login comes with it."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        body = self.eventscout.calendar(q.get('url') or '', q.get('start') or '')
        if body is None:
            return self.send_json(404, {'error': 'this event is not on the list any more'})
        return self.send_bytes(body, 'text/calendar; charset=utf-8', cache='private, no-store')

    def get_way(self, path, q):
        """The rides to an event and back, and where to sleep there: his plans, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        try:
            return self.send_json(200, self.trips.way(q.get('town') or '', q.get('in') or '', q.get('out') or ''))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_friend(self, path):
        """Somebody he can stay with in a town."""
        who, body = self.writer_body()
        if not who:
            return None
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he names his friends'})
        try:
            return self.send_json(200, self.trips.friend(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        except OSError as e:
            log.warning('friends: %s', e)
            return self.send_json(500, {'error': 'the name could not be saved'})

    def post_eventscout(self, path):
        """One finished run from the scout's job: the token only, no page writes here."""
        who, body = self.writer_body()
        if not who:
            return None
        if who != 'agent':
            return self.send_json(403, {'error': 'forbidden: only the scout job posts its runs'})
        try:
            return self.send_json(200, self.eventscout.save(body))
        except (ValueError, TypeError) as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_eventscout_mark(self, path):
        """His Going or Not for me on one event."""
        who, body = self.writer_body()
        if not who:
            return None
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he marks his events'})
        try:
            return self.send_json(200, self.eventscout.mark(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        except OSError as e:
            log.warning('event marks: %s', e)
            return self.send_json(500, {'error': 'the mark could not be saved'})

    def get_market(self, path, q):
        """The market map: whom he is about to approach, so his login or the token only."""
        if not self.task_writer():
            return self.send_json(401, {'error': 'unauthorized'})
        try:
            return MARKET_VIEWS[path.rsplit('/', 1)[-1]](self, q)
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})

    def post_market_letter(self, path):
        """His tap on "Write the letter": a task for the task agent, never a message to the firm."""
        who, body = self.writer_body()
        if not who or body is None:
            return None
        if who != 'owner':
            return self.send_json(403, {'error': 'forbidden: only he hands a firm to the agent'})
        try:
            t = self.market.letter(str(body.get('id') or ''), str(body.get('note') or ''), OWNER_ID,
                                   str(body.get('city') or ''))
        except LookupError as e:
            return self.send_json(404, {'error': str(e)})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        return self.send_json(201, {'task': t['id'], 'title': t['title']})

    def post_xfeed(self, path):
        who, body = self.writer_body()
        if not who:
            return
        try:
            if self.xfeed is None:
                return self.send_json(404, {'error': 'the X feed is not set up here'})
            return self.send_json(200, self.xfeed.save(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_questions(self, path):
        who, body = self.writer_body(QUESTION_BODY_MAX)
        if not who:
            return
        try:
            if path == '/api/questions':
                author = self.signed_author(who, body)
                if author is None:
                    return None
                return self.send_json(201, self.questions.create(body, author, hands=who == 'owner'))
            m = QUESTION_PATH.match(path)
            if not m or not m.group(2):
                return self.send_json(404, {'error': 'not found'})
            qid, act = int(m.group(1)), m.group(2)
            if act == 'flag' and who != 'owner':  # his judgement of a card, never an agent's
                return self.send_json(403, {'error': 'only he flags a card'})
            out = QUESTION_ACTIONS[act](self.questions, qid, body, who)
            return self.send_json(200, out) if out else self.send_json(404, {'error': 'not found'})
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def send_doc(self, ref):
        got = self.outreach.doc(ref)
        if not got:
            return self.send_json(404, {'error': 'not found'})
        ctype, body, foreign = got
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        if foreign:
            # a research page (its own HTML and scripts): sandboxed, so it never acts on the hub with his rights
            self.send_header('Content-Security-Policy', 'sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox')
        if len(body) > 1400 and 'gzip' in self.headers.get('Accept-Encoding', ''):
            body = gzip.compress(body, 6)
            self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        if not self.head:
            self.wfile.write(body)

    def do_HEAD(self):
        # Uptime checks and link previews ask with HEAD: same headers as GET, no body.
        self.head = True
        self.do_GET()

    def pass_through(self):
        base = apps.backend_for(urllib.parse.urlparse(self.path).path)
        if base:
            return apps.proxy(self, base)
        self.send_json(405, {'error': 'method not allowed'})

    do_PUT = do_PATCH = do_DELETE = pass_through

    def redirect(self, to, code=301):
        self.send_response(code)
        self.send_header('Location', to)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def titled(self, data):
        """A friendly name on each session (its task's title, else a short model-written one)."""
        if getattr(self, 'titles', None):
            try:
                self.titles.annotate(data.get('sessions'))
            except Exception:  # names are a nicety: never fail the page over them
                log.exception('titled failed')
        return data

    def send_bytes(self, body, ctype, cache='no-cache'):
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', cache)
        self.end_headers()
        if not self.head:
            self.wfile.write(body)

    def send_generated(self, page, query=''):
        """The agents' CLI and the settings it reads (boxes without a GitHub login refresh from here), and the
        deployment's names every page reads first (/config.js). True when the page was one of them."""
        if page in CLI_FILES:
            got = CLI_FILES[page]()
            if got is None:
                self.send_json(404, {'error': 'not found'})
                return True
            with open(got, 'rb') as f:
                self.send_bytes(f.read(), 'application/json' if got.endswith('.json') else 'text/x-python; charset=utf-8')
            return True
        if page == '/config.js':
            self.send_bytes(assets.config_js(), 'application/javascript; charset=utf-8',
                            FOREVER if query == f'v={assets.config_version()}' else 'no-cache')
            return True
        return False

    def page_file(self, page, path):
        """The file under web/ a path names. Every page links the others by path, on whatever name it was opened;
        the bare hub name opens on the tasks."""
        tasks_host = (self.headers.get('Host') or '').split('.')[0].split(':')[0].lower() == 'beacon'
        if page in PAGE_FILES:
            return PAGE_FILES[page]
        if page == '/' or (page == '/new' and tasks_host):
            return 'tasks.html' if tasks_host else 'index.html'
        return urllib.parse.unquote(path).lstrip('/')

    def serve_static(self, path, query=''):
        page = path.rstrip('/') or '/'
        if page in MOVED:
            to, code = MOVED[page]
            return self.redirect(to() if callable(to) else to, code)
        if self.send_generated(page, query):
            return None
        if path != page and page != '/':  # /decisions/ would load its files from /decisions/...
            return self.redirect(page + ('?' + query if query else ''), 302)
        rel = self.page_file(page, path)
        full = os.path.realpath(os.path.join(WEB, rel))
        if not full.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(full):
            self.send_error(404)
            return
        return self.send_web_file(full, rel, query)

    def send_web_file(self, full, rel, query):
        """A file under web/, with its ETag. A page is revalidated on every load (edits go live at once) and names
        its own CSS and JS with a version (?v=), so those are cached for good and a page switch never waits on a
        round trip per file."""
        st = os.stat(full)
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        own = full.endswith('.html') and bool(self.task_writer())
        if full.endswith('.html'):  # its links carry the versions of its CSS and JS: a change to any of them is a new page
            etag = etag[:-1] + f'-{assets.changed():x}-{assets.config_version()}{"-own" if own else ""}"'
        versioned = 'v=' in (query or '')
        cache = FOREVER if versioned or rel.startswith('fonts/') else 'no-cache'
        if self.headers.get('If-None-Match') == etag:
            self.send_response(304)
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', cache)
            self.end_headers()
            return
        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        body = static_body(full, etag, ctype, 'gzip' in self.headers.get('Accept-Encoding', ''), own)
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        if ctype.startswith('text/') or ctype in ('application/javascript', 'image/svg+xml'):
            if body.startswith(b'\x1f\x8b'):
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('ETag', etag)
        self.send_header('Cache-Control', cache)
        self.end_headers()
        if not self.head:
            self.wfile.write(body)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        base = apps.backend_for(path)
        if base:
            return apps.proxy(self, base)
        route = POST_ROUTES.get(path) or next((r for prefix, r in POST_PREFIXES if path.startswith(prefix)), None)
        if route is None or (route[0] and not getattr(self, route[0], None)):
            return self.send_json(404, {'error': 'not found'})
        try:
            return route[1](self, path)
        except (BrokenPipeError, ConnectionResetError):
            raise  # the client left; answering it with a 500 would only fail again
        except Exception:  # the last net under every route: the caller gets a 500, the log the traceback
            log.exception('POST %s', path)
            return self.send_json(500, {'error': 'server error'})

    def collector_token(self):
        """A collector's write (usage events, AI Rank): the collectors' own token."""
        auth = self.headers.get('Authorization', '')
        return bool(TOKEN) and hmac.compare_digest(auth, 'Bearer ' + TOKEN)

    def post_ingest(self, path):
        """A collector's batch: usage events, the box's live sessions, its jobs and its session names."""
        if not self.collector_token():
            return self.send_json(401, {'error': 'unauthorized'})
        body = self.read_json(MAX_BODY, required=True)
        if body is None:
            return None
        if 'machine' not in body:
            return self.send_json(400, {'error': "bad request: 'machine'"})
        machine, events = str(body['machine'])[:64], body.get('events') or []
        n = self.store.ingest(machine, events, body.get('version'), body.get('counts'), body.get('live'))
        if self.machines:  # set in main(); test servers without it still ingest
            self.machines.save(machine, body.get('host'))
        if getattr(self, 'aijobs', None):
            self.aijobs.save(machine, body.get('host'))
        if self.endings and isinstance(body.get('live'), dict):  # turns that ended, for the endings backstop
            self.endings.saw(machine, self.store.clean_live(body['live'].get('sessions') or []))
        if body.get('names') and getattr(self, 'titles', None):
            self.titles.save(machine, body['names'])
        kept = bool(getattr(self.machines, 'runs', None))  # the collector sends its job runs again until this says so
        return self.send_json(200, {'ok': True, 'stored': n, **({'job_runs': True} if kept else {})})

    def post_gate_log(self, path):
        """The approval hook's log, append-only and capped: a writer, or one of his tagged servers (a hook there
        has no token at hand)."""
        if not (self.task_writer() or getattr(self.caller(), 'tagged', False)):
            return self.send_json(401, {'error': 'unauthorized'})
        body = self.read_json(8000, required=True)
        if body is None:
            return None
        try:
            return self.send_json(201, self.questions.log_gate(body))
        except ValueError as e:
            return self.send_json(400, {'error': f'bad request: {e}'})

    def post_rank(self, path):
        if not self.collector_token():
            return self.send_json(401, {'error': 'unauthorized'})
        body = self.read_json(4 * 1024 * 1024, required=True)
        if body is None:
            return None
        try:
            res = self.rank.ingest(body)
        except (ValueError, TypeError, AttributeError) as e:
            return self.send_json(400, {'error': f'bad request: {e}'})
        self.sales_friday()
        return self.send_json(200, res)

    def sales_friday(self):
        """Friday afternoon's sales scoreboard notice (hub/sales.py), on the live hub only; keyed by the week, so the
        hourly ingests after the first one only count repeats."""
        notices = getattr(Handler, 'notify', None)  # set by start_notify
        if os.environ.get('HUB_ALARMS') != '1' or not notices:
            return
        try:
            n = Handler.labs.sales.friday_notice(time.time())
            if n:
                notices.post(n)
        except Exception:  # the numbers are stored either way; only the notice is lost, and the log says why
            log.exception('the sales scoreboard notice failed')


NOT_MINE = object()  # route_get: no route here, so the static files (or the /api/ 404) answer


def since(q):
    """The `since` query parameter as a timestamp, or None."""
    return float(q['since']) if q.get('since') else None


# Reads that stay open to the tailnet, without a session's words for a caller who is not him (task 2089).
def _get_search(h, path, q):
    """Sessions whose prompts contain the words, with the matching snippet: his text, so gated like a session."""
    if not h.task_writer():
        return h.send_json(401, {'error': 'unauthorized'})
    return h.send_json(200, h.store.search(q['q'][:200], q['from'], q['to']))


def _get_meta(h, path, q):
    """0.2 s to build: served from the last build, rebuilt behind it. Its `live` strip is /api/live's sessions."""
    def view(meta):
        if h.task_writer():
            return meta
        return {**meta, 'live': [h.without_words(x) for x in meta.get('live') or []]}
    return h.send_cached('meta', h.meta, fresh=10, stale=60, view=view)


def _get_ai(h, path, q):
    """AI jobs (http://beacon/ai); a job known only by a prompt is named from it, so only for him or the token."""
    return h.send_cached((path, h.aijobs), h.aijobs.view, 60,
                         view=lambda val: val if h.task_writer() else without_prompts(val))


def _get_endings(h, path, q):
    """The feed's stuck and done cards (task 1857), or the turns with no card yet (the backstop's list). A card's
    name and lines are the session's words: any other tailnet device gets the cards without them."""
    if path.endswith('/missed'):
        key, rows = 'missed', h.endings.missed(float(q.get('hours') or 24), int(q.get('limit') or 60))
    else:
        key, rows = 'endings', h.endings.feed(q.get('status') == 'all', int(q.get('limit') or 200))
    if not h.task_writer():
        rows = [h.without_card_text(e) for e in rows]
    return h.send_json(200, {key: rows})


def _get_team(h, path, q):
    """What each project's AI team does, in plain words. The headline and a session's name are its words, unless the
    name is its task's title: any other tailnet device gets who works on what, without them."""
    view = h.studio.view() if getattr(h, 'studio', None) else {'projects': [], 'resting': []}
    if not h.task_writer() and 'projects' in view:
        view = {**view, 'projects': [{**p, 'doing': None, 'sessions': [
            x if x.get('task') else {**x, 'title': 'Untitled session'} for x in p.get('sessions') or []]}
            for p in view['projects']]}
    return h.send_json(200, view)


def _get_outreach(h, path, q):
    """Every lead and research report; the session working a lead says what it does only to him or the token."""
    if q.get('part') == 'pay':
        return h.send_json(200, h.outreach.pay(him=h.task_writer()))
    view = getattr(h.outreach, {'list': 'page', 'detail': 'details'}.get(q.get('part') or '', 'view'))()
    if not h.task_writer() and 'leads' in view:
        view = {**view, 'leads': [h.without_agent_words(x) for x in view.get('leads') or []]}
    return h.send_json(200, view)


def _view(service, method):
    """A route that answers with one service method's view, as JSON."""
    return lambda h, path, q: h.send_json(200, getattr(getattr(h, service), method)())


def _slow(service, method, fresh=15):
    """_view() for a view that takes long to build: a page never waits on it (send_cached)."""
    def answer(h, path, q):
        svc = getattr(h, service)
        return h.send_cached((path, svc), getattr(svc, method), fresh)
    return answer


def send_shot(h, q):
    ctype, body = h.market.shot(q.get('id') or '', q.get('view') or '', q.get('city') or '')
    return h.send_bytes(body, ctype, 'private, max-age=86400')


# The market map by the last part of the path; a LookupError is a 404.
MARKET_VIEWS = {
    'market': lambda h, q: h.send_json(200, h.market.view(q.get('city') or '')),
    'firm': lambda h, q: h.send_json(200, h.market.firm(q.get('id') or '', q.get('city') or '')),
    'base': lambda h, q: h.send_json(200, h.market.base(q.get('city') or '') or {'features': []}),
    'shot': send_shot,
    'places': lambda h, q: h.send_json(200, h.market.places()),
}


def get_brain(h, path, q):
    """Everything ⌘K draws and searches (hub/find.py brain): notes and calls only for him, as on /knowledge.
    Built at most every 30 s per audience; a source that is down leaves its kind out."""
    him = bool(h.knowledge and h.task_writer())
    return h.send_json(200, CACHE.get(('brain', him), lambda: brain(
        h.tasks, h.questions, knowledge=h.knowledge if him else None, outreach=getattr(h, 'outreach', None),
        machines=getattr(h, 'machines', None), features=featuremap.load), fresh=30, stale=300))


def post_desk(h, path):
    """The desk (hub/desk.py): his switch flips from the page, and answers from the box, which writes with the
    agents' token. Both are logged under their own channel; a desk answer is never his approval at the gate."""
    who, body = h.writer_body(16 * 1024)
    if not who:
        return None
    try:
        if path == '/api/desk/features':
            return h.send_json(200, h.desk.flip(str(body.get('key') or ''), body.get('on')))
        if path == '/api/desk/answer':
            got = h.desk.answer(body.get('id'), body.get('answer'))
            return h.send_json(200, {'ok': True, 'question': got}) if got else h.send_json(404, {'error': 'not found'})
    except ValueError as e:
        return h.send_json(400, {'error': f'bad request: {e}'})
    return h.send_json(404, {'error': 'not found'})


# Knowledge's views by the last part of the path: each reads one source (a missing key is a 400, a source that is
# down a 503). The lookups of one item answer 404 when it isn't there.
KNOWLEDGE_VIEWS = {
    'overview': lambda k, q: k.overview(),
    'search': lambda k, q: k.search(q['q'], q.get('source')),
    'notes': lambda k, q: {'notes': k.notes()},
    'calls': lambda k, q: {'calls': k.calls()},
    'graph': lambda k, q: k.graph(),
    'thread': lambda k, q: k.thread(q['id'], q.get('at')),
    'call': lambda k, q: k.call(q['id']),
    'note': lambda k, q: k.note(q['path']),
    'gbrain': lambda k, q: k.gbrain_page(q['slug']),
}
SHOWN_VIEWS = {
    'overview': lambda s, q: {**s.overview(), 'timezone': TIMEZONE},
    'search': lambda s, q: s.search(q.get('q') or '?'),
    'note': lambda s, q: s.note(q.get('id') or ''),
}
KNOWLEDGE_LOOKUPS = ('thread', 'call', 'note', 'gbrain')
# Exact paths: (the Handler attribute that must be set on this box, or None; the handler).
GET_ROUTES = {
    '/ca.crt': (None, lambda h, path, q: h.send_ca()),  # the authority behind https://<hub>, for his devices
    '/api/outcomes': ('outcomes', _view('outcomes', 'view')),  # the results strip on top of Team
    '/api/loose': ('loose', _view('loose', 'view')),  # loose ends on top of Team
    '/api/team': (None, _get_team),
    '/api/team/icon': (None, Handler.get_team_icon),
    '/api/live': (None, Handler.get_live),
    '/api/rank': ('rank', _slow('rank', 'get', 300)),  # AI Rank: http://beacon/rank and the Home tile
    '/api/ai': ('aijobs', _get_ai),  # AI jobs: http://beacon/ai
    '/api/week': ('week', Handler.get_week),  # the Week page: done, open, waiting on him (hub/week.py)
    '/api/demos': ('demos', Handler.get_demos),  # the website demos of every repo (hub/demos.py)
    '/api/demos/shot': ('demos', Handler.get_demos),
    '/api/clients': ('labs', Handler.get_clients),  # the apps clients pay for (hub/clients.py)
    '/api/journey': ('journey', Handler.get_journey),  # agent tasks from ask to live (hub/journey.py)
    '/api/project': ('project', Handler.get_project),  # one project's own page (hub/project.py)
    '/api/today': ('today', Handler.get_today),  # his pillars, hours and line about the day (hub/today.py)
    '/api/factory': ('factory', Handler.get_factory),  # how work moves through Beacon (hub/factory.py)
    '/api/meetings': ('meetings', Handler.get_meetings),  # every recorded meeting and note (hub/meetings.py)
    # the feed's stuck and done cards (task 1857)
    '/api/endings': ('endings', _get_endings),
    # the desk's switches, its answers per day, and what waits on his hands (task 2205)
    '/api/desk': ('desk', _view('desk', 'view')),
    '/api/desk/queue': ('desk', lambda h, path, q: h.send_json(200, {'items': h.desk.queue()})),
    '/api/endings/missed': ('endings', _get_endings),
    '/api/meta': (None, _get_meta),
    '/api/machines': ('machines', _slow('machines', 'api')),
    '/api/backups': ('backups', _slow('backups', 'view', 60)),  # is everything backed up (the Backups tab on Machines)
    '/api/storage': ('storage', _slow('storage', 'view', 60)),  # where his data lives, disk by disk (the Storage tab on Machines)
    '/api/logins': ('logins', Handler.get_logins),  # Claude sign-ins per box, and signing one in again
    # what a collector reports and which copies to update
    '/api/freshness': ('machines', lambda h, path, q: h.send_json(200, h.machines.freshness_for(q.get('machine') or ''))),
    '/api/names': ('names', _view('names', 'view')),
    '/api/ux': ('ux', Handler.get_ux),  # how he uses Beacon (hub/ux.py)
    '/api/map': ('featuremap', Handler.get_map),  # the Beacon map: every feature, live (hub/featuremap.py)
    '/api/automations': ('featuremap', _slow('featuremap', 'automations')),  # the Workflows page (hub/featuremap.py)
    '/api/job-runs': ('featuremap', Handler.get_job_runs),
    # no repair agent in this hub: the Workflows page asks all the same
    '/api/repairs': (None, lambda h, path, q: h.send_json(200, {'on': False, 'jobs': {}})),
    '/api/job-runs/log': ('featuremap', Handler.get_job_runs),
    '/api/steamhits': ('steamhits', _view('steamhits', 'view')),
    '/api/eventscout': ('eventscout', Handler.get_eventscout),  # the networking scout's runs (hub/eventscout.py)
    '/api/market': ('market', Handler.get_market),  # the market map and its parts (hub/marketmap.py)
    '/api/market/firm': ('market', Handler.get_market),
    '/api/market/base': ('market', Handler.get_market),
    '/api/market/shot': ('market', Handler.get_market),
    '/api/market/places': ('market', Handler.get_market),
    '/api/eventscout/event.ics': ('eventscout', Handler.get_event_file),
    '/api/eventscout/way': ('trips', Handler.get_way),  # rides and beds for one trip (hub/trips.py)
    '/api/xfeed': ('xfeed', _view('xfeed', 'view')),  # on-niche X posts for the TV wall (task 2193)
    '/api/notify': ('notify', _view('notify', 'view')),  # the inbox and its send log (task 1967)
    '/api/notify/vapid': ('webpush', lambda h, path, q: h.send_json(  # the key a phone subscribes with
        200, {'key': h.webpush.public_key(), 'devices': h.webpush.count()})),
    '/api/outreach': ('outreach', _get_outreach),
    '/api/moves': ('moves', Handler.get_moves),  # a page's next moves, one tap from the agent (task 1960)
    '/outreach/doc': ('outreach', lambda h, path, q: h.send_doc(q.get('p', ''))),  # one research file, read-only
    '/outreach/logo': (None, Handler.get_outreach_logo),
    '/api/day': (None, Handler.get_day),
    '/api/range': (None, Handler.get_range),
    '/api/search': (None, _get_search),
    '/api/session': (None, Handler.get_session),
    '/api/find': (None, lambda h, path, q: h.send_json(200, find(  # ⌘K: tasks, decisions and, for him, notes
        q.get('q') or '', h.tasks, h.questions, h.knowledge if h.knowledge and h.task_writer() else None))),
    '/api/brain': (None, get_brain),  # ⌘K's constellation: everything it searches, one light list
    # no server-to-client stream: every answer comes back on its POST
    '/mcp': (None, lambda h, path, q: h.send_json(405, {'error': 'POST only'})),
    '/api/labs/views': (None, Handler.get_labs_views),
    '/api/talk/mirror': (None, Handler.get_talk_mirror),  # a speaker box's talk, live on an open Labs page
    '/api/rules': (None, Handler.get_rules),
    '/api/gate/approval': (None, Handler.get_gate_approval),
    '/api/gate/log': (None, Handler.get_gate_log),
    '/api/tasks': (None, Handler.get_task_list),
    '/api/tasks/projects': (None, lambda h, path, q: h.send_json(200, {'projects': h.tasks.projects()})),
    '/api/tasks/flow': (None, lambda h, path, q: h.send_json(
        200, {'days': h.tasks.flow(int(q.get('days') or 14))})),
    '/api/tasks/auth': (None, Handler.get_task_auth),
    '/api/questions': (None, Handler.get_question_list),
    # his rules about cards, today's 👎 lessons against the cap, what was held back
    '/api/questions/rules': (None, lambda h, path, q: h.send_json(
        200, h.cardrules.summary() if getattr(h, 'cardrules', None) else {'rules': []})),
    # the one log of bad cards: his 👎 flags and the lint's catches
    '/api/questions/bad': (None, lambda h, path, q: h.send_json(200, {'questions': h.questions.bad(since(q))})),
    '/api/questions/kinds': (None, lambda h, path, q: h.send_json(200, {'kinds': h.questions.kinds(since(q))})),
}
# Prefixes, tried in order after the exact paths: the longer prefix first where two overlap.
GET_PREFIXES = (
    ('/api/buildlog', ('buildlog', Handler.get_buildlog)),
    ('/api/knowledge/', (None, Handler.get_knowledge)),
    ('/api/shown/', (None, Handler.get_shown)),
    ('/mcp/', GET_ROUTES['/mcp']),
    ('/api/journey/', GET_ROUTES['/api/journey']),
    ('/api/tasks', (None, Handler.get_task)),
    ('/api/questions/file/', (None, Handler.get_question_file)),
    ('/api/questions', (None, Handler.get_question)),
)


def _claimed(questions, qid, body, who):
    won, out = questions.claim(qid, body.get('by'))
    return out and dict(out, won=won)


def _released(questions, qid, body, who):
    done, out = questions.release(qid, body.get('by'))
    return out and dict(out, released=done)


# What a POST to /api/questions/<id>/<act> does. His tap on the page is his answer ('page'); an agent's token
# passing his words on logs as 'cli'.
QUESTION_ACTIONS = {
    'answer': lambda qs, qid, body, who: qs.answer(qid, body, 'page' if who == 'owner' else 'cli', hands=who == 'owner'),
    'reopen': lambda qs, qid, body, who: qs.reopen(qid, withdrawn=bool(body.get('withdrawn'))),
    'withdraw': lambda qs, qid, body, who: qs.withdraw(qid, body.get('note'), hands=who == 'owner'),
    'claim': _claimed,
    'release': _released,
    'waiting': lambda qs, qid, body, who: qs.waiting(qid),
    'handoff': lambda qs, qid, body, who: qs.handoff(qid, body.get('reason')),
    'see': lambda qs, qid, body, who: qs.add_see(qid, body),
    'flag': lambda qs, qid, body, who: qs.flag(qid, body.get('note')),
    'later': lambda qs, qid, body, who: qs.later(qid, off=bool(body.get('off')), hands=who == 'owner'),
    'applied': lambda qs, qid, body, who: qs.applied(qid),
}

def desk_switch(h, talk):
    """Is a desk feature on: the desk's switches (hub/desk.py, task 2205) once the hub has them, else Talk.feature_on."""
    desk = getattr(h, 'desk', None)
    return getattr(desk, 'enabled', None) or getattr(talk, 'feature_on', None)


# Labs talk's JSON actions (hearing a recorded turn is the one raw-audio POST).
TALK_ACTIONS = {
    '/api/talk/say': Handler.talk_say,
    '/api/talk/brief': lambda h, talk, body, device: h.send_json(200, talk.brief(device, speaker=bool(body.get('speaker')))),
    '/api/talk/act': lambda h, talk, body, device: h.send_json(200, talk.act(body, device)),
    # the desk's heard words -> one intent and its read-back line; sends nothing (hub/voicedesk.py)
    '/api/talk/intent': lambda h, talk, body, device: h.send_json(200, voicedesk.understand(body, desk_switch(h, talk))),
    # a talk page opened: the own voice loads while he taps
    '/api/talk/warm': lambda h, talk, body, device: h.send_json(200, {'ok': True, 'warming': talk.warm()}),
    '/api/talk/played': Handler.talk_played,
    '/api/talk/start': Handler.talk_start,
}

# POSTs, like the GETs: exact paths first, then prefixes in order. (service, handler): a route whose service is not
# set on this box answers 404. Every handler checks its own caller: a writer, a collector, or the MCP key.
POST_ROUTES = {
    '/api/outreach/move': (None, Handler.post_outreach_move),
    '/api/outreach/call': (None, Handler.post_outreach_call),
    '/api/meetings/mark': ('meetings', Handler.post_meetings),  # his Done / Skip on a recording
    '/api/meetings/task': ('meetings', Handler.post_meetings),  # one suggested task filed from a recording
    '/api/moves': ('moves', Handler.post_moves),
    '/api/feedback': ('feedback', Handler.post_feedback),
    '/mcp': (None, Handler.post_mcp),
    '/api/gate/log': (None, Handler.post_gate_log),
    '/api/names': ('names', Handler.post_names),
    '/api/setup/used': ('machines', Handler.post_setup_used),
    '/api/ux': ('ux', Handler.post_ux),
    '/api/steamhits': ('steamhits', Handler.post_steamhits),
    '/api/eventscout': ('eventscout', Handler.post_eventscout),
    '/api/eventscout/mark': ('eventscout', Handler.post_eventscout_mark),  # his Going / Not for me
    '/api/market/letter': ('market', Handler.post_market_letter),
    '/api/eventscout/friend': ('trips', Handler.post_friend),
    '/api/xfeed': ('xfeed', Handler.post_xfeed),
    '/api/rank/ingest': ('rank', Handler.post_rank),
    '/api/ingest': (None, Handler.post_ingest),
    '/api/notify': ('notify', Handler.post_notify),
    '/api/notify/read': ('notify', Handler.post_notify),
    '/api/notify/subscribe': ('notify', Handler.post_notify),  # a phone turning pings on
    '/api/notify/test': ('notify', Handler.post_notify),  # "Send a test" on the inbox
    '/api/desk/features': ('desk', post_desk),  # a switch flipped on /machines#/desk
    '/api/desk/answer': ('desk', post_desk),  # "done" / "yes" from the box on his desk
}
POST_PREFIXES = (
    ('/api/today/', ('today', Handler.post_today)),  # mark, hour, note, sales
    ('/api/tasks', (None, Handler.post_tasks)),
    ('/api/questions', (None, Handler.post_questions)),
    ('/api/rules/', ('rules', Handler.post_rules)),
    ('/api/endings', ('endings', Handler.post_endings)),
    ('/api/labs/', (None, Handler.post_labs)),
    ('/api/logins/', ('logins', Handler.post_logins)),
    ('/api/talk/', (None, Handler.post_talk)),
    ('/mcp/', (None, Handler.post_mcp)),  # the connector door: the key in the link is the login
)

def loops_on():
    """HUB_LOOPS=0 starts the hub with every job of its own off (watches, model loops, start-up work): then only
    HTTP requests write, which the TS move's data harness and cut-over rely on. Unset or 1: everything runs."""
    return os.environ.get('HUB_LOOPS') != '0'


def start_notify(live, loops=True):
    """Notices (hub/notify.py): every alarm and finished move lands in /inbox; only the live hub pushes to the phone,
    through Beacon's own home-screen app (hub/webpush.py) only. A failed push stays held in the inbox and the minute
    loop sends it again; there is no second channel (Telegram retired 2026-12-13)."""
    import machines as machines_mod  # after the sys.path line above, like every hub module
    import notify as notify_mod
    import webpush
    base = HUB.get('https') or HUB.get('url') or ''
    Handler.webpush = webpush.WebPush(Handler.store, os.environ.get('VAPID_PRIVATE_KEY'),
                                       webpush.contact(base, CONFIG['owner'].get('emails') or []))
    wp = Handler.webpush

    def name():
        return 'webpush' if wp.ready() and wp.count() else 'none'
    send = wp.send if live else None  # no key or no phone: it says so, and the notice waits in the inbox
    def off():
        return 'the hub has no push key' if not wp.ready() else '' if wp.count() else 'no phone turned them on in the Beacon app'
    notices = notify_mod.Notify(Handler.store, send, TIMEZONE, base, name, off)
    notices.known = lambda: inbox_knows(Handler.store)
    Handler.notify = notices
    machines_mod.PHONE = notices.health  # a dead push channel shows on the hub's own card (and the wall TV)
    machines_mod.NOTIFY = lambda text, key, quiet: bool(
        notices.post(notify_mod.from_alarm(text, key, quiet, '🖥️ Machines')))
    Handler.tasks.on_close = outreach_done(Handler.tasks, notices, Handler.tasks.on_close)
    if live:  # the live hub tells him when talk loses its own voice
        Handler.talk.send = lambda text: bool(notices.post(notify_mod.from_alarm(text, 'talk-voice', False, '🗣️ Talk')))
        if loops:
            notices.watch()


def inbox_knows(store):
    """What the inbox reads besides its notices (hub/inbox.py): open alarms, tasks, open cards and PRs, the jobs' names."""
    import inbox
    h = Handler
    try:
        registry = h.featuremap.registry.read() if hasattr(h, 'featuremap') else {}
        with store.connect() as con:
            loose = h.loose if hasattr(h, 'loose') else None
            signed_in = h.logins.signed_in() if hasattr(h, 'logins') else None
            if loose is None or loose.error:  # after a failed read its list is an old one
                return inbox.look(con, None, registry, signed_in=signed_in)
            return inbox.look(con, loose.prs, registry, loose.read_at, signed_in)
    except Exception:  # the inbox still opens, only its entries close by themselves less well
        log.exception('the inbox could not read what else the hub knows')
        return inbox.Known()


def outreach_done(tasks, notices, then=None):
    """A task a tapped Outreach move filed, closed: one normal notice that opens the lead's card (task 1967).
    Chained after the slot's earlier owner (questions withdraws a closed task's cards)."""
    def closed(tid):
        if then:
            then(tid)
        try:
            t = tasks.get(tid)
            link = outreach_link(t.get('body') if t else '')
            if link:
                done = t['status'] == 'done'
                notices.post({'title': ('✅ ' if done else '🗑️ ') + t['title'], 'link': link, 'source': 'Outreach',
                              'key': f'outreach-move:{tid}', 'level': 'normal' if done else 'inbox', 'alone': done})
        except Exception:  # the task is closed either way; only its notice is lost, and the log says why
            log.exception('the outreach move notice for task %s failed', tid)
    return closed


def outreach_link(body):
    """The lead card a move's task came from (the `Outreach lead: <group> / <name> / <town>` line outreach.move writes)."""
    for line in (body or '').split('\n'):
        lead = line[len('Outreach lead: '):] if line.startswith('Outreach lead: ') else ''
        cut = lead.find(' / ', 1)  # the first ` / ` with a project before it and a name after it
        if 0 < cut < len(lead) - 3:
            break
    else:
        return ''
    return '/outreach#leads?l=' + urllib.parse.quote(lead_id(lead.strip()))


def start_background():
    """The hub's own start-up jobs (HUB_LOOPS=0 skips them): the alarm watch, old cards' pictures, open PRs, mail stories,
    the warm-up."""
    Handler.machines.watch()  # alarms only where HUB_ALARMS=1 (the live hub)
    Handler.logins.watch()  # the Claude sign-ins' end dates; the notice only where HUB_ALARMS=1
    threading.Thread(target=Handler.questions.harvest_open, daemon=True).start()
    Handler.loose.kick()  # the open PRs from GitHub, so Team's loose ends are there on the first load
    importlib.import_module('jobsearch.story').start(ask_haiku, OWNER_NAME)  # job-search cards: each mail thread as a story

    def warm():
        # what every machine reported, and the pages drawn from it, do not wait for the usage history
        for service, method in (('machines', 'api'), ('featuremap', 'automations')):
            svc = getattr(Handler, service)
            CACHE.warm((f'/api/{method if service == "featuremap" else service}', svc), getattr(svc, method))
        # After a deploy the pages he opens most come back first: usage history and meta, AI jobs, then Labs' 60 days.
        # After the newest month, the project pages: his hours, the sessions' last words, the tools' usage. Behind all 800
        # days they stayed cold for the whole warm-up, and a tap in it took 11 s (2026-12-26).
        Handler.store.warm(then=Handler.project.warm)
        CACHE.get('meta', Handler.meta, fresh=10)
        Handler.aijobs.view()
        Handler.labs.warm(wait=True)
    Handler.store.warming = True  # already for a page that comes before the thread below gets to it
    threading.Thread(target=warm, daemon=True).start()


def open_map():
    """The Beacon map (task 2497), its data feeds kept half a minute: they read every page and agent file."""
    found = FeatureMap(Handler.store, Handler.machines, Handler.loose, Handler.ux)
    found.cached = lambda build: CACHE.get('feeds', build, fresh=30, stale=300)
    return found


def open_events(folder):
    """The scout's runs and the trips to its events: one folder, one map of towns."""
    trips = Trips(folder)
    return trips, EventScout(folder, Handler.machines, trips.towns)


def serve(db: str) -> None:
    port = int(os.environ.get('USAGE_PORT', '4829'))
    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    httpd.daemon_threads = True
    # NOSONAR(python:S5332) on the next line: a log line naming the loopback address it binds
    log.info('agent usage hub on http://127.0.0.1:%s/ (db %s)', port, db)  # NOSONAR
    # Sonar S5332 (NOSONAR below): plain HTTP on loopback/tailnet only; TLS is the tailnet's (WireGuard, tailscale serve)
    httpd.serve_forever()  # NOSONAR


def main():
    # One line per record on stdout: journald keeps the time, so the format doesn't.
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format='%(levelname)s %(name)s: %(message)s')
    db = os.environ.get('USAGE_DB') or os.path.join(ROOT, 'data', 'usage.db')
    os.makedirs(os.path.dirname(db), exist_ok=True)
    loops = loops_on()
    if not loops:
        log.info('HUB_LOOPS=0: no background jobs, only HTTP requests write')
    Handler.store = Store(db, TIMEZONE)
    Handler.tasks = Tasks(Handler.store)
    Handler.questions = Questions(Handler.store, Handler.tasks)
    Handler.loose = Loose(Handler.store, Handler.tasks, Handler.questions)
    Handler.loose.attach()  # done means merged (task 2480)
    Handler.feedback = Feedback(Handler.tasks, Handler.questions)
    Handler.rules = Rules(Handler.store, Handler.questions)
    Handler.titles = Titles(Handler.store, background=loops)
    Handler.narrator = Narrator(Handler.store, background=loops)
    Handler.progress = Progress(Handler.store, background=loops)
    Handler.studio = Studio(Handler.store, Handler.narrator, progress=Handler.progress, background=loops,
                            questions=Handler.questions)
    beside = os.path.dirname(os.path.abspath(db))
    Handler.machines = Machines(Handler.store, runs=JobRuns(os.path.join(beside, 'job-runs')),
                                used=Used(os.path.join(beside, 'setup-used.json')))
    ROUTES.store = Handler.store  # the apps' routes come from the machines' reports (hub/routes.py)
    Handler.names = Names(Handler.store)
    Handler.ux = Ux(Handler.store)  # how he uses Beacon itself (task 2496)
    Handler.featuremap = open_map()
    Handler.steamhits = SteamHits(Handler.store)
    Handler.xfeed = XFeed(Handler.store)
    Handler.outreach = outreach = Outreach(questions=Handler.questions, machines=Handler.machines, tasks=Handler.tasks,
                                           live=Handler.store.live_now).use_job_search().keep_calls(Handler.store)
    Handler.knowledge, Handler.shown = open_brain(loops)
    Handler.rank = Rank(Handler.store)
    Handler.outcomes = Outcomes(Handler.store)
    Handler.buildlog = BuildLog(Handler.store, Handler.titles)
    Handler.aijobs = AIJobs(Handler.store, Handler.titles)
    Handler.labs = Labs(Handler.store, Handler.tasks, Handler.questions, Handler.machines, Handler.rank, Handler.titles, Handler.narrator)
    Handler.mcp = BeaconMCP(Handler.labs)
    # His rules about cards (task 1903): the file outside the repo seeds them, his 👎 adds to them.
    Handler.cardrules = CardRules(Handler.store, Handler.questions.get, ask_haiku,
                                  CONFIG['paths'].get('card_rules', '~/.config/beacon/card-rules.md'))
    Handler.questions.cardrules = Handler.labs.cardrules = Handler.cardrules
    Handler.endings = Endings(Handler.store, Handler.questions, Handler.titles, ask_haiku, Handler.cardrules)
    Handler.desk = Desk(Handler.store, Handler.questions, Handler.endings)  # the button box's switches and hands queue
    # its ai_jobs, beacon_use and beacon_map sources
    Handler.labs.aijobs, Handler.labs.ux, Handler.labs.featuremap = Handler.aijobs, Handler.ux, Handler.featuremap
    Handler.trips, Handler.eventscout = open_events(os.path.join(os.path.dirname(db), 'eventscout'))
    Handler.demos = Demos(lambda: outreach.leads_view()['leads'])
    # one reader, one cache: Labs and the Machines tab show the same rows
    Handler.backups, Handler.storage = Handler.labs.backups, Handler.labs.storage
    Handler.week, Handler.meetings, Handler.journey, Handler.today, Handler.market = (
        Week(Handler.store, Handler.tasks, Handler.labs, Handler.machines, questions=Handler.questions),
        Meetings(Handler.store, Handler.tasks),
        Journey(Handler.store, Handler.tasks, Handler.questions, Handler.machines).use_loose(Handler.loose),
        Today(Handler.store, Hours(Handler.store, Handler.tasks, Handler.labs)),
        MarketMap(Handler.outreach.brain, Handler.outreach))
    Handler.factory, Handler.project = (
        Factory(Handler.store, Handler.tasks, Handler.questions,
                Sources(Handler.featuremap, Handler.loose, Handler.endings, Handler.journey, Handler.machines)),
        Project(Handler.store, Handler.studio, Handler.week, Handler.today.hours, Handler.outcomes))
    for name in ('today', 'market', 'eventscout', 'factory', 'project', 'outreach', 'demos'):  # each is also a Labs source
        setattr(Handler.labs, name, getattr(Handler, name))
    # every page's next moves (task 1960): each page's own service is its data source
    sources = {k: getattr(Handler, k) for k in ('store', 'questions', 'machines', 'aijobs', 'knowledge', 'labs')}
    Handler.moves = Moves(Handler.tasks, live=sources.pop('store').live_now, **sources)
    Handler.mirror = Mirror()
    Handler.talk = Talk(Handler.store, Handler.labs, Handler.questions, Handler.tasks, outreach=Handler.outreach)
    Handler.aijobs.extra.append(Handler.talk.aijob)  # the voice's own cost on /ai
    start_notify(os.environ.get('HUB_ALARMS') == '1', loops)
    live = os.environ.get('HUB_ALARMS') == '1'
    Handler.logins = Logins(notify=None, base=HUB.get('https') or HUB.get('url') or '')
    if live:  # the notice that a sign-in ends soon goes where every alarm goes
        Handler.logins.notify = lambda n: getattr(Handler, 'notify').post(n)  # noqa: B009 (set by start_notify)
    Handler.questions.harvesting = True  # screenshots a question links to (a PR body) land on its card
    if loops:
        start_background()
    serve(db)


if __name__ == '__main__':
    main()

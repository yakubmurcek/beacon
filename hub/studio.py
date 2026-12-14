"""The studio view behind http://beacon/team: what each PROJECT's AI team is doing right now, true and tappable.

Each card answers the coffee-machine question in at most five plain words ("Animating the paywall", "Building the
feature map"; his spec 2026-11-22 and 2026-12-14: no task labels on the face, a friend gets it at once). The line is
Haiku's rewrite of the working sessions' own job titles only (all waiting: the waiting ones'), never goals or
last words (fed those, it once wrote "Recording game dev YouTube videos" while nothing recorded), asked when that set
of jobs changes (at most every 5 min; the last good line stands meanwhile), and kept only when it is short and
shares a word with those titles; a project's first line takes one sample to come.

Every live session is folded into its project (its task's project, else its folder, else Haiku picks one of the
known projects in the settings' `projects`, at most DAILY_CALLS calls a day). The team's own tools (the folders of
`projects.hq`) are one card of kind "hq", named in the settings (Beacon). Under the line, folded, a card lists its sessions as
themselves (task title, working or waiting, linked). A step bar shows only for a working session.
Each card's face is the project's own picture (ICON_DIR/<key>.png …, served by /api/team/icon?k=), else its emoji
in the settings' `project_icons`, else its initial (2026-12-14: the same worker emoji on every card said nothing).
GET /api/team returns {"now", "warming"?, "projects": [{key, name, what, doing, icon, kind, working, waiting, helpers,
busy, stage,
since, sessions: [{id, title, task, working, last}], jobs}], "resting": [...]}; "warming" until the first sample after
a start, so the page keeps its last picture instead of showing an empty team.
"""
import logging
import os
import re
import sqlite3
import threading
import time

from settings import CONFIG, PROJECT_NAMES
from titles import ask_haiku

log = logging.getLogger('beacon.studio')

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_SEC = 30
MIN_GAP_SEC = 300           # a project's line is asked again at most this often (sessions flip working/idle a lot)
ACTIVE_SEC = 6 * 3600       # a project whose helpers waited on him longer than this is resting
DAILY_CALLS = int(os.environ.get('STUDIO_DAILY_CALLS', '240'))
LOOSE = re.compile(r'^\(|^(scratch|r|tmp|review|grade|\d+)$')  # folders that say nothing about the project

MAX_WORDS = 5
DOING = '''Your manager walks past the coffee machine and asks each team "what are you working on?". Answer for each
team below in at most 5 plain words, like a person would: "Animating the paywall", "Building the interactive feature map",
"Fixing the login crash", "Making TikToks for launch". Use only what the job titles say; never add anything they do not
say. No jargon (no task, session, PR, deploy, repo, API). If the titles are Czech, answer in English.
Reply with JSON only: {{"1": "...", ...}}

{items}'''
STOP = {'a', 'an', 'the', 'and', 'or', 'of', 'for', 'to', 'in', 'on', 'with', 'by', 'at', 'from', 'is', 'are', 'be', 'it',
        'its', 'his', 'her', 'their', 'this', 'that', 'each', 'every', 'one', 'all', 'no', 'not', 'new', 'now'}


def words(text):
    return {w for w in re.findall(r'[a-z0-9]+', (text or '').lower()) if w not in STOP and len(w) > 2}


def grounded(line, titles):
    """A caption to keep: at most MAX_WORDS words and at least one of them taken from the jobs it describes."""
    t = tidy(line)
    if not t or len(t.split()) > MAX_WORDS:
        return None
    src = set().union(*(words(x) for x in titles)) if titles else set()
    stems = {w[:5] for w in src}
    return t if any(w in src or w[:5] in stems for w in words(t)) else None


CLASSIFY = '''Which project is each piece of work for? Projects: {projects}. Answer "other" if none fits.
Reply with JSON only: {{"1": "project-key", ...}}

{items}'''


ICON_DIR = os.path.expanduser((CONFIG.get('paths') or {}).get('project_icons') or '~/.config/beacon/icons')
ICON_TYPES = {'.png': 'image/png', '.svg': 'image/svg+xml', '.jpg': 'image/jpeg', '.webp': 'image/webp'}


def icon_file(key):
    """The project's own picture (its app icon or logo) in ICON_DIR as <key>.png/.svg/.jpg/.webp, else None."""
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,80}', key or '') or key.startswith('.'):
        return None
    for ext, kind in ICON_TYPES.items():
        f = os.path.join(ICON_DIR, key + ext)
        if os.path.isfile(f):
            return f, kind
    return None


def icon_of(key):
    """A card's face: the project's own picture, else its emoji from the settings' `project_icons`, else None."""
    got = icon_file(key)
    if got:
        return {'img': f'/api/team/icon?k={key}&v={int(os.path.getmtime(got[0]))}'}
    emoji = (CONFIG.get('project_icons') or {}).get(key)
    return {'emoji': emoji} if emoji else None


def load_projects():
    return {k: v for k, v in CONFIG['projects'].items() if not k.startswith('_')}


def goal_of(body):
    m = re.search(r'## Goal\s*\n(.+?)(\n##|\Z)', body or '', re.S)
    return re.sub(r'\s+', ' ', m.group(1) if m else (body or '')[:200]).strip()[:240]


def tidy(text):
    t = re.sub(r'\s+', ' ', str(text or '')).strip().strip('"\'').rstrip('.').strip()
    return t[:80] if len(t) >= 4 else None


class Studio:
    def __init__(self, store, narrator=None, model=ask_haiku, background=True, progress=None):
        self.store = store
        self.narrator = narrator
        self.progress = progress  # progress.Progress: a running task's own steps and time left
        self.model = model
        self.projects = load_projects()
        self.hq_folders = set(self.projects['hq'].get('folders', []))
        self.lock = threading.Lock()
        self.picked = {}     # session id -> project key Haiku chose for a session in a loose folder
        self.state = {'now': time.time(), 'projects': [], 'resting': [], 'warming': True}  # until the first sample: the page keeps its last picture
        self.calls = []
        self.said = {}       # project key -> {'sig': its working jobs, 'line': the five words or None}
        if background:
            threading.Thread(target=self.loop, daemon=True).start()

    # ------------------------------------------------------------ grouping

    def tasks_of(self, ids):
        if not ids:
            return {}
        try:
            with self.store.connect() as con:
                rows = con.execute('SELECT l.session_id, t.id, t.project, t.title, t.body, t.status, t.step FROM task_sessions l '
                                   f'JOIN tasks t ON t.id = l.task_id WHERE l.session_id IN ({",".join("?" * len(ids))}) '
                                   'ORDER BY l.linked_at', ids).fetchall()
        except sqlite3.OperationalError:  # no tasks tables
            return {}
        return {r['session_id']: {'id': r['id'], 'project': r['project'], 'title': r['title'], 'body': r['body'],
                                  'status': r['status'], 'step': r['step'], 'goal': goal_of(r['body'])} for r in rows}

    def key_of(self, folder):
        if not folder:
            return None
        if folder in self.hq_folders:
            return 'hq'  # every tool folder is the one tools card (his call 2026-12-14: one "Beacon" card, not one per repo)
        if folder in self.projects:
            return folder
        return None if LOOSE.search(folder) else folder

    def gather(self, machines):
        """Live sessions worth showing, each with its project key (None: not known yet)."""
        out = []
        for m in machines:
            for x in m.get('sessions') or ():
                if x.get('state') == 'done' or (x.get('state') != 'working' and (x.get('idle_s') or 0) > ACTIVE_SEC):
                    continue
                if (x.get('doing') or '').startswith('✅'):
                    continue  # finished, just left open
                out.append(x)
        tasks = self.tasks_of([x['id'] for x in out])
        rows = []
        for x in out:
            t = tasks.get(x['id']) or {}
            key = self.key_of(t.get('project')) or self.key_of(x.get('project')) or self.picked.get(x['id'])
            rows.append({'id': x['id'], 'key': key, 'task': t.get('title') or '', 'task_id': t.get('id'), 'title': x.get('title') or '', 'task_row': t if t.get('status') == 'doing' else None, 'working': x.get('state') == 'working' and (x.get('idle_s') or 0) < 600,
                         'job': t.get('title') or x.get('title') or '', 'goal': t.get('goal') or '',
                         'words': (x.get('now') or x.get('doing') or x.get('prompt') or '')[:160], 'last': x.get('last') or 0})
        return rows

    def classify(self, rows):
        loose = [r for r in rows if r['key'] is None and r['id'] not in self.picked][:20]
        if not loose or not self.budget_left():
            return
        self.calls.append(time.time())
        names = ', '.join(f'{k} ({v["name"]}: {v["what"]})' for k, v in self.projects.items())
        items = '\n'.join(f'{i + 1}. {r["job"][:100]}: {r["goal"][:160]} {r["words"][:120]}'.replace('\n', ' ')
                          for i, r in enumerate(loose))
        got = self.model(CLASSIFY.format(projects=names, items=items))
        if not isinstance(got, dict) or not got:
            return  # the call failed: ask again next time, never file them all under "other" for good
        for i, r in enumerate(loose):
            k = got.get(str(i + 1))
            self.picked[r['id']] = k if k in self.projects else 'other'
        for r in rows:
            if r['key'] is None:
                r['key'] = self.picked.get(r['id'])

    # ------------------------------------------------------------ captions

    def budget_left(self):
        now = time.time()
        self.calls = [t for t in self.calls if now - t < 86400]
        return len(self.calls) < DAILY_CALLS

    def caption(self, groups):
        """Five words per project from its working jobs, asked once per change of those jobs, all projects in one call."""
        due = []
        for key, rs in groups.items():
            titles = sorted({r['job'] for r in self.work_of(rs)})
            sig = '\n'.join(titles)
            old = self.said.get(key) or {}
            if not titles or old.get('sig') == sig or time.time() - old.get('at', 0) < MIN_GAP_SEC:
                continue
            due.append((key, sig, titles))
        if not due or not self.budget_left():
            return
        self.calls.append(time.time())
        items = '\n'.join(f'{i + 1}. team "{self.card_of(k)["name"]}", jobs: ' + '; '.join(t[:120] for t in ts[:4])
                          for i, (k, _, ts) in enumerate(due))
        got = self.model(DOING.format(items=items))
        if not isinstance(got, dict) or not got:
            return  # failed: ask again on the next sample
        for i, (key, sig, titles) in enumerate(due):
            line = grounded(got.get(str(i + 1)), titles)
            # a dropped line keeps the last good one (minutes old, still that team's work) rather than blank the card
            self.said[key] = {'sig': sig, 'at': time.time(), 'line': line or (self.said.get(key) or {}).get('line')}

    @staticmethod
    def work_of(rs):
        """The jobs the line speaks for: the working ones, else (all waiting on him) the waiting ones."""
        return [r for r in rs if r['working'] and r['job']] or [r for r in rs if r['job']]

    def doing_of(self, key, rs):
        work = self.work_of(rs)
        if not work:
            return None
        return (self.said.get(key) or {}).get('line')  # none yet: the page says so plainly, never a job label

    # ------------------------------------------------------------ the view

    def card_of(self, key):
        if key in self.projects:  # 'hq' too: a session Haiku filed under the tools shows "The studio's HQ", never "Hq"
            return self.projects[key]
        name = PROJECT_NAMES.get(key) or key.replace('-', ' ').capitalize()
        return {'name': name, 'what': self.projects['hq']['what'] if key in self.hq_folders else '', 'stage': None}

    def build(self, groups):
        out = []
        for key, rs in groups.items():
            busy = sum(r['working'] for r in rs)
            newest = max(rs, key=lambda r: r['last'])
            p = self.card_of(key)
            hq = key == 'hq' or key in self.hq_folders
            sessions = [{'id': r['id'], 'title': tidy(r['task']) or tidy(r['title']) or 'Untitled session', 'task': r['task_id'],
                         'working': r['working'], 'last': r['last']} for r in sorted(rs, key=lambda r: (not r['working'], -r['last']))]
            out.append({'key': key, 'name': p['name'], 'what': p.get('what', ''), 'doing': self.doing_of(key, rs),
                        'icon': icon_of(key), 'kind': 'hq' if hq else 'update',
                        'working': bool(busy), 'waiting': not busy, 'helpers': len(rs), 'busy': busy, 'stage': p.get('stage'),
                        'since': newest['last'], 'sessions': sessions, 'jobs': self.jobs_of([r for r in rs if r['working']])})
        out.sort(key=lambda p: (p['waiting'], p['kind'] == 'hq', -p['since']))
        busy = {p['key'] for p in out}
        resting = [{'key': k, 'name': v['name'], 'what': v['what'], 'stage': v.get('stage'), 'icon': icon_of(k)}
                   for k, v in self.projects.items() if k not in busy and k != 'hq']
        return {'now': time.time(), 'projects': out, 'resting': resting,
                'guesses': self.progress.accuracy() if self.progress else None}

    def jobs_of(self, rs):
        """Each running task's own steps and time left, newest first, at most two; [] without written steps."""
        if not self.progress:
            return []
        out, seen = [], set()
        for r in sorted(rs, key=lambda r: -r['last']):
            t = r['task_row']
            if not t or t['id'] in seen:
                continue
            seen.add(t['id'])
            try:
                job = self.progress.of(t)
            except Exception:  # a guess that fails never blanks the card
                log.exception('jobs_of failed')
                job = None
            if job:
                out.append(job)
        return out[:2]

    def run_once(self):
        live = self.store.live_now()
        if self.narrator:
            self.narrator.annotate(live)  # each working session's plain sentence, the best words we have
        rows = self.gather(live['machines'])
        self.classify(rows)
        groups = {}
        for r in rows:
            if r['key'] and r['key'] != 'other':
                groups.setdefault(r['key'], []).append(r)
        self.caption(groups)
        view = self.build(groups)
        with self.lock:
            self.state = view
        return view

    def view(self):
        with self.lock:
            return self.state

    def loop(self):
        while True:
            try:
                self.run_once()
            except Exception:
                log.exception('loop failed')
            time.sleep(SAMPLE_SEC)

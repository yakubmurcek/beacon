#!/usr/bin/env python3
"""The hub's navigation, defined once and written into every page's header.

Four main tabs (the 2026-12-21 redesign: Tasks, Decisions, Business, System), the logo opens Team; a main tab with more
than one page gets one group row; the other pages are a ⌘K search away (HIDDEN).
Grouped by what he does there (2026-11-22, "home under System doesn't make sense"):
  Team       his day and what the agents did: results, Today (his pillars and hours), one task's journey, how the
             work moves, the week, the build log and the wall TV (Lighthouse's own phone page is a ⌘K search away
             since Today is Beacon's). Team is the home: no tab of its own (his call 2026-12-14), the Beacon logo
             opens it and its row shows on its pages.
  Tasks      the work
  Decisions  his say
  Business   users and money: leads, website demos, money, the apps clients pay for
  Knowledge  what the agents know (its own tab with a brain icon, 2026-11-24)
AI Rank is no tab (2026-11-22, "a little flex on top"): a slim badge on Team > Results opens /rank, which sits under Team.
  System     what it runs on and costs: usage, AI jobs, machines, their power, labs

Run after changing the nav: `python3 scripts/nav.py` (add --check to only report pages that differ).
It rewrites the header of web/*.html in place and the HEADER strings of the budget and Lighthouse copies
(../budget, ../lighthouse: src/components/hub-header.tsx) when those checkouts sit next to this one.
The header stays static HTML on purpose: rendering it from JS would bring back the blink on page switch.
It also writes the inline script that must run before first paint (the Decisions badge), so it is defined
once here; it keeps its names in a block, so no page script declares a global. One theme, no theme script (2026-12-21).
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / 'web'

_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
ICONS = {
    'team': '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><path d="M16 4.6a3.2 3.2 0 0 1 0 6.8"/><path d="M18 14.2c1.8.8 3 2.7 3 5.8"/>',
    'tasks': '<rect x="3" y="3" width="18" height="18" rx="5"/><path d="m8 12 3 3 5-6"/>',
    'decisions': '<path d="M12 21v-9"/><path d="M12 12 6.5 6.5"/><path d="m12 12 5.5-5.5"/><path d="M5 10V5h5"/><path d="M19 10V5h-5"/>',
    'business': '<path d="M3 17l6-6 4 4 8-8"/><path d="M14 7h7v7"/>',
    'knowledge': '<path d="M12 5a3 3 0 1 0-6 .1 4 4 0 0 0-2.5 5.8 4 4 0 0 0 .5 6.6A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 6 .1 4 4 0 0 1 2.5 5.8 4 4 0 0 1-.5 6.6A4 4 0 1 1 12 18Z"/><path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4"/><path d="M17.6 6.5a3 3 0 0 0 .4-1.4"/><path d="M6 5.1a3 3 0 0 0 .4 1.4"/><path d="M6 18a4 4 0 0 1-2-.5"/><path d="M20 17.5a4 4 0 0 1-2 .5"/>',
    'system': '<path d="M4 6h9"/><path d="M17 6h3"/><circle cx="15" cy="6" r="2"/><path d="M4 12h3"/><path d="M11 12h9"/><circle cx="9" cy="12" r="2"/><path d="M4 18h11"/><path d="M19 18h1"/><circle cx="17" cy="18" r="2"/>',
}

# the logo, first in every header: the tab icon (its windows glow) and the name, home on tap
BRAND = ('<a class="brand" href="/team" aria-label="Beacon home">'
         '<img src="/favicon.svg?v=tower2" width="28" height="28" alt=""><span>Beacon</span></a>')

# Right under the header: the last Decisions count, so the badge never pops in (hub.js keeps it fresh).
# It also starts the backdrop's motion where the last page left it (--cy-t, a negative delay on the wall clock).
BADGE = ('try{document.documentElement.style.setProperty("--cy-t",-(Date.now()%60000)/1000+"s");'
         'const n=Number(localStorage.getItem("hub.decisionsOpen"));'
         'if(n>0)document.getElementById("hub-decisions-badge").textContent=String(n)}catch(e){}')
BOOT = [  # (what finds the script on a page, what replaces it)
    (re.compile(r'<script>try\{(?:(?!hub\.decisionsOpen)[^<])*hub\.decisionsOpen.*?</script>'), f'<script>{BADGE}</script>'),
]

HOME = 'team'  # the group the logo opens; it gets no main tab (2026-12-14: "you still left the team card in the bar")

# (key, label, [(page id, label, href)]); the first page is where the main tab goes
NAV = [
    ('team', 'Team', [('team', 'Results', '/team'), ('today', 'Today', '/today'), ('journey', 'Journeys', '/journey'),
                      ('factory', 'Factory', '/factory'), ('week', 'Week', '/week'), ('buildlog', 'Build log', '/buildlog'),
                      ('wall', 'Wall', '/lighthouse/dashboard')]),
    ('tasks', 'Tasks', [('tasks', 'Tasks', '/tasks')]),
    ('decisions', 'Decisions', [('decisions', 'Decisions', '/decisions')]),
    ('business', 'Business', [('outreach', 'Leads', '/outreach#leads'), ('market', 'Market', '/market'),
                              ('demos', 'Demos', '/demos'),
                              ('research', 'Research', '/outreach#research'),
                              ('money', 'Money', '/budget'), ('meetings', 'Meetings', '/meetings'),
                              ('events', 'Events', '/events'),
                              ('clients', 'Clients', '/clients')]),
    ('system', 'System', [('usage', 'Usage', '/usage'), ('machines', 'Machines', '/machines'), ('map', 'Workflows', '/map')]),
]

# pages reached from another page or ⌘K, not from the nav: page id -> the page whose tab and row they show.
# The 2026-12-21 redesign keeps four tabs and three System pages; the rest stay one ⌘K away
# (Knowledge is the second brain behind "Search or ask").
HIDDEN = {'rank': 'team', 'project': 'team', 'agenda': 'team', 'usage-map': 'usage', 'inbox': 'decisions',
          'knowledge': 'research', 'ai': 'usage', 'power': 'machines', 'labs': 'usage', 'beacon-map': 'usage'}

# hub pages: file -> page id
PAGES = {'team.html': 'team', 'buildlog.html': 'buildlog', 'tasks.html': 'tasks', 'questions.html': 'decisions',
         'outreach.html': 'outreach', 'rank.html': 'rank', 'knowledge.html': 'knowledge', 'index.html': 'usage',
         'ai.html': 'ai', 'machines.html': 'machines', 'power.html': 'power', 'labs.html': 'labs',
         'inbox.html': 'inbox', 'week.html': 'week', 'journey.html': 'journey', 'usage-map.html': 'usage-map', 'map.html': 'map',
         'meetings.html': 'meetings', 'beacon-map.html': 'beacon-map',
         'today.html': 'today', 'project.html': 'project', 'events.html': 'events', 'clients.html': 'clients',
         'market.html': 'market', 'demos.html': 'demos', 'factory.html': 'factory'}


def header_nav(page):
    """The main tabs, plus the group row when the page's group has more than one page."""
    apps, group, home = [], '', ''
    hidden, page = page in HIDDEN, HIDDEN.get(page, page)
    for key, label, pages in NAV:
        ids = [p[0] for p in pages]
        cur = ' aria-current="page"' if page in ids else ''
        if key == HOME:
            home = cur
            if cur and len(pages) > 1:
                group = _group_row(label, pages, page, hidden)
            continue
        badge = '<span class="badge" id="hub-decisions-badge"></span>' if key == 'decisions' else ''
        apps.append(f'<a class="app" href="{pages[0][2]}" data-app="{key}"{cur}>{_SVG}{ICONS[key]}</svg>'
                    f'<span>{label}</span>{badge}</a>')
        if cur and len(pages) > 1:
            group = _group_row(label, pages, page, hidden)
    brand = BRAND.replace('<a class="brand"', f'<a class="brand"{home}', 1) if home else BRAND
    return f'{brand}<nav class="apps" aria-label="Hub">{"".join(apps)}</nav>{group}'


def _group_row(label, pages, page, hidden):
    links = ''.join(f'<a href="{h}" class="on" aria-current="page">{t}</a>' if pid == page and not hidden else f'<a href="{h}">{t}</a>'
                    for pid, t, h in pages)
    return f'<nav class="sys" aria-label="{label}">{links}</nav><span class="row-break" aria-hidden="true"></span>'


# the old header: main tabs, an optional System row, and the old Home row of tools on some pages
OLD = re.compile(r'(?:<a class="brand".*?</a>)?<nav class="apps" aria-label="Hub">.*?</nav>'
                 r'(?:<nav class="sys" aria-label="[^"]*">.*?</nav><span class="row-break" aria-hidden="true"></span>)?'
                 r'(?:\s*<nav class="tabs" aria-label="Home">.*?</nav>)?', re.S)


def write_pages(check):
    changed = []
    for name, page in PAGES.items():
        f = WEB / name
        s = f.read_text()
        new, n = OLD.subn(lambda _: header_nav(page), s, count=1)
        if n != 1:
            sys.exit(f'{name}: header not found')
        for find, script in BOOT:
            new, n = find.subn(lambda _, script=script: script, new, count=1)
            if n != 1:
                sys.exit(f'{name}: no {find.pattern[:40]}… script')
        if new != s:
            changed.append(name)
            if not check:
                f.write_text(new)
    return changed


# The page list ⌘K offers (web/cmdk.js imports it): every nav page and every hidden one, with its tab's icon.
HIDDEN_LABELS = {'rank': ('AI Rank', '/rank'), 'project': ('Projects', '/project'), 'agenda': ('Lighthouse', '/lighthouse/today'),
                 'usage-map': ('Usage map', '/usage-map'), 'inbox': ('Inbox', '/inbox'),
                 'knowledge': ('Knowledge', '/knowledge'), 'ai': ('AI jobs', '/ai'), 'power': ('Power', '/power'),
                 'labs': ('Labs', '/labs'), 'beacon-map': ('Beacon map', '/beacon-map')}
PAGES_JS = WEB / 'nav-pages.js'


def _dump(v):
    import json
    return json.dumps(v, ensure_ascii=False, separators=(', ', ': '))


def pages_js():
    groups = [{'key': k, 'label': lab, 'icon': ICONS[k]} for k, lab, _ in NAV]
    pages = [{'id': pid, 'label': t, 'href': h, 'group': k} for k, _, ps in NAV for pid, t, h in ps]
    group_of = {pid: k for k, _, ps in NAV for pid, _, _ in ps}
    pages += [{'id': pid, 'label': t, 'href': h, 'group': group_of[HIDDEN[pid]], 'hidden': True}
              for pid, (t, h) in HIDDEN_LABELS.items()]
    return ('// Written by scripts/nav.py from its NAV: do not edit here (`python3 scripts/nav.py` rewrites it).\n'
            '/** @type {{key: string, label: string, icon: string}[]} */\n'
            f'export const GROUPS = {_dump(groups)};\n'
            '/** @type {{id: string, label: string, href: string, group: string, hidden?: boolean}[]} */\n'
            f'export const PAGES = {_dump(pages)};\n')


def write_pages_js(check):
    new = pages_js()
    if PAGES_JS.exists() and PAGES_JS.read_text() == new:
        return []
    if not check:
        PAGES_JS.write_text(new)
    return [PAGES_JS.name]


def header_html(page):
    """The whole header for the Next.js copies, in one line (they have no page views of their own)."""
    return (f'<header class="top"> <div class="top-row"> {header_nav(page)} '
            f'<div class="tools"></div> </div> </header>')


TSX = {  # checkout -> {constant name: page id}
    'budget': {'HEADER': 'money'},
    'lighthouse': {'HEADER_TODAY': 'agenda', 'HEADER_WALL': 'wall'},
}


def write_tsx(check):
    changed = []
    for repo, consts in TSX.items():
        f = ROOT.parent / repo / 'src/components/hub-header.tsx'
        if not f.exists():
            print(f'skip {repo}: no checkout at {f.parent.parent.parent}')
            continue
        s = f.read_text()
        new = s
        for const, page in consts.items():
            line = re.compile(rf"^const {const} = '.*';$", re.M)
            if not line.search(new):
                sys.exit(f'{repo}: no `const {const} = \'...\';` line in {f}')
            new = line.sub(lambda _: f"const {const} = '{header_html(page)}';", new, count=1)
        badge = re.compile(r"^const BADGE = '.*';?$", re.M)
        if not badge.search(new):
            sys.exit(f"{repo}: no `const BADGE = '...';` line in {f}")
        new = badge.sub(lambda _: f"const BADGE = '{BADGE}';", new, count=1)
        if new != s:
            changed.append(repo)
            if not check:
                f.write_text(new)
    return changed


if __name__ == '__main__':
    check = '--check' in sys.argv
    out = write_pages(check) + write_pages_js(check) + write_tsx(check)
    print(('differ: ' if check else 'written: ') + (', '.join(out) or 'nothing'))
    sys.exit(1 if check and out else 0)

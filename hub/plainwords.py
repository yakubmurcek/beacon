# pyright: strict
"""The workflow registry in plain words: what a job's steps do and what it gives the owner.

The registry (hub/flows.py) is written for agents: `claude -p --model x`, `restic -> S3`, a path, a unit name. On the
Workflows page the owner reads "Claude reads and decides", "Backs up off-site", "A ping on your phone". The rules below
are the only translation, so a step reads the same on every job. A step no rule knows is cleaned of code and still
shown; tests/test_plainwords.py fails on one in the box's own registry, so a new job gets its words with it.
"""
import re
from typing import Any

Obj = dict[str, Any]
Rule = tuple[re.Pattern[str], str, str, str]


def _rules(*rows: tuple[str, str, str, str]) -> list[Rule]:
    return [(re.compile(rx, re.I), title, sub, icon) for rx, title, sub, icon in rows]


# (what the registry says, the step in plain words, one more line or '', icon name in web/map.js STEP); first match wins
STEPS = _rules(
    # one of a kind first: a wide rule below would call these something vaguer
    (r'failure triage', 'Claude triages failures', '', 'ai'),
    (r'core audio', 'Pauses for other sound', 'when another app plays audio', 'mic'),
    (r'lighthouse src', 'Updates the Lighthouse page', '', 'web'),
    (r'^post http', 'Sends it to the hub', '', 'sync'),
    (r'^roblox search', 'Searches Roblox', '', 'web'),
    (r'^roblox stats', 'Reads Roblox stats', '', 'web'),
    (r'^steam$', 'Reads Steam', '', 'web'),
    (r'^tiktok$', 'Reads TikTok', '', 'web'),
    (r'^x accounts', 'Reads X accounts', '', 'web'),
    (r'tailscale services', 'Opens it on your tailnet', '', 'web'),
    (r'tasks ready', 'Wakes the merge gate', '', 'git'),
    (r'agent-usage hub', 'Reads agent usage', '', 'file'),
    (r'marketing-playbook', 'Reads the marketing playbook', '', 'file'),
    (r'logs/days', 'Writes your day log', 'in your second brain', 'file'),
    (r'asc cli', 'Reads App Store numbers', '', 'web'),
    (r'browsing-2h', 'Reads your browsing', '', 'web'),
    (r'build\.py', 'Builds the page', '', 'file'),
    (r'claude --resume', 'Resumes the agent', 'or starts a fresh run', 'ai'),
    (r'claude remote control', 'Keeps Claude reachable', 'from your phone', 'ai'),
    (r'\bharvest|-harvest', 'Collects your fixes', '', 'file'),
    (r'event-scout skill', 'Uses the event sources', '', 'file'),
    (r'beacon-friend', "Reads friends' usage", '', 'web'),
    (r'roblox-analytics', 'Reads game analytics', '', 'web'),
    (r'game-buildlog capture', 'Takes game screenshots', '', 'file'),
    (r'gpu worker', 'Runs on the PC graphics card', '', 'gear'),
    (r'herdr-core', 'Runs Herdr', '', 'gear'),
    (r'dns-watch|systemd-resolved', 'Watches the internet', 'addresses keep resolving', 'web'),
    (r'^immich', 'Runs the photo library', '', 'disk'),
    (r'-preview\b', 'Shows the preview', '', 'web'),
    (r'-refresh\b', 'Refreshes the data', '', 'sync'),
    (r'project signals', 'Reads project signals', '', 'file'),
    (r'quiet nights', 'Pauses at night', '', 'clock'),
    (r'releases in', 'Keeps old versions', 'to roll back', 'disk'),
    (r'sent-mail-learner', 'Learns from your sent mails', '', 'ai'),
    (r'session discovery', 'Finds Claude sessions', '', 'file'),
    (r'ssh -l', 'Opens a tunnel', '', 'sync'),
    (r'voice/edits', 'Saves the writing lesson', 'in your second brain', 'file'),
    (r'ads-live\.json', 'Marks closed ads', 'in Leads', 'check'),
    # the kinds of step
    (r'claude -p.*worktree|ship-task', 'Claude does the task', 'in its own copy of the code', 'ai'),
    (r'judge', 'Claude picks the best', '', 'ai'),
    (r'\bllm\b|claude -p|--model|\bsonnet\b|\bopus\b|\bhaiku\b|deepseek|gemini|opencode|model call|\bmodel:',
     'Claude reads and decides', '', 'ai'),
    (r'on failure|on errors|onfailure|when stale|alarm@|alarm after|unit-alarm', 'Alarms you if it breaks',
     'a message on your phone', 'bell'),
    (r'notify|telegram|macos notification', 'Pings you', 'a message on your phone', 'bell'),
    (r'tasks note|tasks: follow|tasks hub|files a task|task list', 'Updates your tasks', 'in Beacon', 'check'),
    (r'beacon /decisions|decisions answers', 'Reads your answers', 'from Beacon Decisions', 'check'),
    (r'hub api|beacon /api|/api/machines|beacon /rank|card on /outreach', 'Talks to Beacon', '', 'sync'),
    (r'gh pr|gh run|gh api|ls-remote|github rest|gh \(', 'Checks GitHub', '', 'git'),
    (r'github actions', 'Runs on GitHub', '', 'git'),
    (r'restic restore|restore test|fsck', 'Test-restores the backup', 'proves it can be brought back', 'check'),
    (r'python-github-backup', 'Copies your GitHub', 'every repo, with its issues', 'git'),
    (r'git ↔ github|\bgit\b|github: prs', 'Syncs with GitHub', '', 'git'),
    (r'restic', 'Backs up off-site', '', 'disk'),
    (r'zfs snapshot|\.backup snapshot', 'Takes a snapshot', '', 'disk'),
    (r'sqlite.*backup|sqlite3 backup|pg_dump', 'Backs up the database', '', 'disk'),
    (r'sops|\bvault\b(?!/)|age \+ ssh', 'Unlocks its secrets', 'from the encrypted vault', 'gear'),
    (r'transcri|scribe|soniox', 'Turns speech into text', '', 'mic'),
    (r'wispr', 'Reads Wispr meetings', '', 'mic'),
    (r'voice memos', 'Reads your voice memos', '', 'mic'),
    (r'ffmpeg', 'Cuts the audio', '', 'mic'),
    (r'embeddings', 'Makes it searchable', '', 'ai'),
    (r'gbrain', 'Updates your second brain', '', 'ai'),
    (r'imap|mbsync', 'Reads your mail', '', 'file'),
    (r'chrome history', 'Reads your browsing', '', 'web'),
    (r'chrome|xvfb|browser', 'Uses a browser', '', 'web'),
    (r'ps \+ kill|systemctl stop', 'Stops stuck jobs', '', 'gear'),
    (r'zpool|smartctl', 'Checks disk health', '', 'check'),
    (r'\bdf\b', 'Checks free space', '', 'check'),
    (r'ssh to each|ssh to every|tailscale status|ssh login|collectors? on every|\bcollector\b', 'Checks every machine', '',
     'check'),
    (r'rsync|\bscp\b|sftp|\btar\b|push-only|deliverables', 'Copies files', '', 'sync'),
    (r'piper|\btts\b', 'Speaks it out loud', '', 'mic'),
    (r'\bled\b|gpio', 'Lights the LED', '', 'gear'),
    (r'oled', 'Shows it on the screen', '', 'web'),
    (r'\bcec', 'Controls the TV', '', 'gear'),
    (r'nginx|caddy|flask|beacon-tv|/wall', 'Shows it on a page', '', 'web'),
    (r'coingecko|price', 'Reads the price', '', 'web'),
    (r'shelly', 'Reads the power plugs', '', 'gear'),
    (r'\bfan|openrgb|\bddc\b', 'Controls the PC', 'fans, lights, screen', 'gear'),
    (r'postgres|sqlite|corpus|database|metrics\.db', 'Saves to its database', '', 'disk'),
    (r'usage api|usage\.json|claude-usage', 'Reads Claude usage', '', 'file'),
    (r'plain-code check|check --|registry claims|cards-check|rules-review|quality|layout|ui-review', 'Checks the results', '',
     'check'),
    (r'state |state\.json|seen\.json|queue in|undo log|\.tsv', 'Remembers what it did', '', 'file'),
    (r'fetchers|plain http|curl|lookup|\bapi\b|presence', 'Fetches from the web', '', 'web'),
    (r'langfuse', 'Logs every rating', 'so the ratings can be graded', 'file'),
    (r'launchd|systemd|caffeinate|swiftbar|scheduled task|windows services|\bunits?\b|socket', 'Runs on a schedule', '',
     'clock'),
    (r': /\w+/', 'Copies files', '', 'sync'),  # a bare folder on another machine
)

PAGES = {'decisions': 'Decisions in Beacon', 'tasks': 'Tasks in Beacon', 'machines': 'Machines in Beacon',
         'power': 'Power in Beacon', 'budget': 'Money in Beacon', 'lighthouse': 'Lighthouse in Beacon',
         'rank': 'Project ranking in Beacon', 'labs': 'Labs in Beacon'}
LOG = 'A log on the machine'
# (what `outputs` says, what he gets, how much it matters to him): the most useful two are shown. {0} is the first group.
GIVES: list[tuple[re.Pattern[str], str, int]] = [(re.compile(rx), label, rank) for rx, label, rank in (
    (r'ads-live\.json', 'Closed ads marked in Leads', 9),
    (r'found\.md', 'A list of good-fit jobs', 9),
    (r'artifact', 'A shareable page', 8),
    (r'playbook', 'Your marketing playbook', 8),
    (r'on failure|when it fails|on a dead|\balarm\b|outage', 'An alarm if it breaks', 3),
    (r'telegram|phone ping|phone message|app push', 'A ping on your phone', 7),
    (r'^lighthouse$', 'Lighthouse in Beacon', 7),
    (r'/shots/', 'Game screenshots', 7),
    (r'herdr app', 'The Herdr app', 7),
    (r'http://<project>', 'A preview link per project', 7),
    (r'decisions cards', 'Decisions in Beacon', 8),
    (r'\bprs?\b|pull request', 'Pull requests', 8),
    (r'task notes|a note on the task|notes on http', 'Notes on its task', 6),
    (r'http://beacon/(\w+)', '', 8),
    (r'\btasks?\b', 'Tasks in Beacon', 6),
    (r'http://beacon\b', 'Beacon', 8),
    (r'mcp tools', 'Search tools for Claude', 7),
    (r'gbrain|corpus', 'Your second brain', 7),
    (r'calls\.md|output-scribe', 'Call transcripts', 8),
    (r'writing-as-', "Claude's notes on how you write", 8),
    (r'voice/edits', 'Examples of your voice', 8),
    (r'drafts/|move.s result', 'The finished work in its repo', 8),
    (r'wispr meetings', 'Meetings in Wispr', 8),
    (r'sessions in the claude app', 'Sessions in the Claude app', 8),
    (r'snapshot', 'Daily snapshots', 6),
    (r'~/\.claude on (\w+)', 'Settings copied to {0}', 6),
    (r'checkouts? on|checkout$', 'Up-to-date code on each machine', 6),
    (r'restic|off-?site|/backups?\b|\bbackups$|vault|tarball', 'A safe copy', 6),
    (r'(-config|-memory|-brain|-backup)( repo)?$', 'Saved to GitHub', 5),
    (r'\btv\b', 'The TV wall', 7),
    (r'\boled\b', 'The small price display', 7),
    (r'\bled\b', 'The desk light', 7),
    (r'spoken audio', 'The price, spoken aloud', 7),
    (r'menu bar', 'Your Mac menu bar', 7),
    (r'paused jobs', 'Paused jobs when usage spikes', 7),
    (r'restarted servers', 'Servers back up', 7),
    (r'gate pass', 'A merge check', 7),
    (r'the asking session', 'Your answer, back to the agent', 7),
    (r'report|digest|summary|\blist in\b', 'A short report', 6),
    (r'ledger|power csvs', 'Energy data', 5),
    (r'log for game analytics', 'Data for game analytics', 6),
    (r'agent-usage hub|claude-usage', 'Usage numbers', 6),
    (r'localhost|tunnel', 'A private connection', 4),
    (r'https?://[\w-]+:\d+', 'A page on your network', 7),
    (r'https?://(?:www\.)?([\w-]+)', 'The {0} site', 7),
    (r'journal|\blog\b|\.log\b|\.jsonl|\.json|\.txt|/run/|\.last-ok|state|logs/', LOG, 1),
)]
SPLIT = re.compile(r';|,(?![^()]*\))|\s\+\s|->')
# code left in a step no rule knows: ticks, links, paths, flags, NAMES_LIKE_THIS, file names, brackets, arrows
CODE = re.compile(r'`[^`]*`|https?://\S+|(?:~|/)[\w.\-/<>*{},]+|\s--?[\w-]+|\b[A-Z][A-Z0-9_]{3,}\b'
                  r'|\b[\w-]+\.(?:py|mjs|js|json|md|db|toml|yaml|sh|tsv|key|html)\b|\([^)]*\)?|[⇄→↔+=]')
TAKES_IN = re.compile(r'^(reads|fetches|checks (?!the results)|searches|talks|finds|collects|uses|copies your'
                      r'|syncs|watches|takes game)', re.I)
HE = tuple((re.compile(rx), word) for rx, word in (
    (r'\bHe (\w+?)s\b', r'You \1'), (r'\bHe\b', 'You'), (r'\bhe (\w+?)s\b', r'you \1'), (r'\bhe\b', 'you'),
    (r'\bHis\b', 'Your'), (r'\bhis\b', 'your'), (r'\bhim\b', 'you')))

# notes for agents inside a sentence: "(task 12)", "Name, 2026-11-28: "
NOTES = re.compile(r'\s*\([^)]*\btask \d+[^)]*\)|\s*\(\d{4}-\d\d-\d\d\)|^\w+, \d{4}-\d\d-\d\d:\s*')


def you(text: object) -> str:
    """The registry talks about the owner ("his chats"); the page talks to them ("your chats")."""
    t = NOTES.sub('', str(text or '')).strip()
    for rx, word in HE:
        t = rx.sub(word, t)
    return t[:1].upper() + t[1:]


def known(part: str) -> bool:
    """Whether a rule names this step; a part that says what is not used ("no LLM") is a note and needs no name."""
    return is_note(part) or any(rx.search(part) for rx, *_ in STEPS)


def is_note(part: str) -> bool:
    return not part.strip() or bool(re.match(r'\s*(⇄\s*)?no\b', part, re.I))


def step(part: str, machines: tuple[str, ...] = ()) -> Obj:
    """One registry part -> {t: title, s: a second line or '', icon, ext: it calls something outside}."""
    ext = '⇄' in part
    for rx, title, sub, icon in STEPS:
        if not rx.search(part):
            continue
        if title == 'Copies files':
            box = next((m for m in machines if re.search(rf'\b{re.escape(m)}\b', part, re.I)), '')
            way = 'from' if re.search(r'from', part, re.I) else 'to'
            return {'t': title, 's': f'{way} {box}' if box else '', 'icon': icon, 'ext': ext}
        return {'t': title, 's': sub, 'icon': icon, 'ext': ext}
    t = re.split(r'[:,;]', re.sub(r'\s{2,}', ' ', CODE.sub(' ', part)).strip(' ,;:-.'))[0].strip()
    return {'t': t[:1].upper() + t[1:] if t else 'Does its own step', 's': '', 'icon': 'gear', 'ext': ext}


def steps(parts: list[Any], machines: tuple[str, ...] = ()) -> list[Obj]:
    """A job's parts in reading order: what it takes in (phase 'in', at most three), then what it does ('do')."""
    seen: dict[str, Obj] = {}
    for p in map(str, parts):
        if is_note(p):
            continue
        s = step(p, machines)
        old = seen.setdefault(str(s['t']), s)
        old['ext'] = old['ext'] or s['ext']
    rows = list(seen.values())
    into = [s for s in rows if TAKES_IN.match(str(s['t']))][:3] or [s for s in rows[:1] if s['icon'] != 'bell']
    if len(into) == len(rows):  # everything reads as input: the last one is what it does with the rest
        into = into[:-1]
    return [dict(s, phase='in') for s in into] + [dict(s, phase='do') for s in rows if s not in into]


def gives(outputs: object) -> list[str]:
    """The registry's `outputs` -> the one or two things he gets, the most useful first."""
    got: list[tuple[int, str]] = []
    for item in SPLIT.split(str(outputs or '').lower()):
        for rx, label, rank in GIVES:
            m = rx.search(item.strip())
            if m:
                name = str(m.group(1)) if m.groups() and m.group(1) else ''
                got.append((rank, label.format(name.replace('-', ' ').title()) if label else PAGES.get(name, 'Beacon')))
                break
    out = list(dict.fromkeys(label for _, label in sorted(got, key=lambda g: -g[0])))
    if len(out) > 1:
        out = [x for x in out if x != LOG and not (x == 'Beacon' and any(o.endswith(' in Beacon') for o in out))]
    return out[:2]

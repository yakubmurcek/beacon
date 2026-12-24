# pyright: strict
"""The workflow registry in plain words: what a job's steps do and what it gives the owner.

The registry (hub/flows.py) is written for agents: `claude -p --model x`, `restic -> S3`, a path, a unit name. On the
Workflows page the owner reads "Claude reads and decides", "Backs up off-site", "A ping on your phone". The rules below
are the only translation, so a step reads the same on every job. A step no rule knows is cleaned of code and still
shown. A rule may only say what the registry says: match the words that mean the step, not a word that happens to be
in it ("vault" is a folder of notes as often as a store of secrets).
"""
import re
from typing import Any

Obj = dict[str, Any]
Rule = tuple[re.Pattern[str], str, str, str]


def _rules(*rows: tuple[str, str, str, str]) -> list[Rule]:
    return [(re.compile(rx, re.I), title, sub, icon) for rx, title, sub, icon in rows]


# (what the registry says, the step in plain words, one more line or '', icon name in web/map.js STEP); first match wins
STEPS = _rules(
    # one of a kind first: a wider rule below would call these something vaguer or wrong
    (r'^→ .*voice/edits', 'Saves the writing lesson', 'in your second brain', 'file'),
    (r'^→', 'Hands it to the next job', '', 'sync'),
    (r'failure triage', 'Claude triages failures', '', 'ai'),
    (r'core audio', 'Pauses for other sound', 'when another app plays audio', 'mic'),
    (r'mic held', 'Mutes the mic and speakers', 'and puts them back after', 'mic'),
    (r'notetaker', 'Records it in Wispr', '', 'mic'),
    (r'\bmp3\b', 'Downloads the episode', '', 'web'),
    (r'src/lib/data', 'Keeps its data', '', 'file'),
    (r'^post http', 'Sends it to the hub', '', 'sync'),
    (r'^roblox search', 'Searches Roblox', '', 'web'),
    (r'^roblox stats', 'Reads Roblox stats', '', 'web'),
    (r'^steam$', 'Reads Steam', '', 'web'),
    (r'^tiktok$', 'Reads TikTok', '', 'web'),
    (r'^x accounts', 'Reads X accounts', '', 'web'),
    (r'tailscale services', 'Opens it on your tailnet', '', 'web'),
    (r'tasks ready', 'Hears when a change is handed over', '', 'git'),
    (r'^agent-usage hub$', 'Runs inside Beacon', '', 'gear'),
    (r'marketing-playbook', 'Updates the marketing playbook', '', 'file'),
    (r'logs/days', 'Writes your day log', 'in your second brain', 'file'),
    (r'asc cli', 'Reads App Store numbers', '', 'web'),
    (r'browsing-2h', 'Reads your browsing', '', 'web'),
    (r'build\.py', 'Builds the page', '', 'file'),
    (r'claude --resume', 'Resumes the agent', 'or starts a fresh run', 'ai'),
    (r'claude remote control', 'Keeps Claude reachable', 'from your phone', 'ai'),
    (r'\bharvest|-harvest', 'Collects your fixes', '', 'file'),
    (r'event-scout skill', 'Reads the event sources', '', 'file'),
    (r'beacon-friend', "Reads friends' usage", '', 'web'),
    (r'roblox-analytics', 'Reads game analytics', '', 'web'),
    (r'game-buildlog capture', 'Takes game screenshots', '', 'file'),
    (r'gpu worker', 'Runs on the PC graphics card', '', 'gear'),
    (r'herdr-core', 'Runs Herdr', '', 'gear'),
    (r'dns-watch|systemd-resolved', 'Watches the internet', 'addresses keep resolving', 'web'),
    (r'^immich', 'Runs the photo library', '', 'disk'),
    (r'-preview units', 'Runs the previews', '', 'web'),
    (r'-preview$', 'Watches for the next preview', '', 'web'),
    (r'-refresh$', 'Refreshes the data', '', 'sync'),
    (r'project signals', 'Reads project signals', '', 'file'),
    (r'quiet nights', 'Pauses at night', '', 'clock'),
    (r'releases in', 'Keeps old versions', 'to roll back', 'disk'),
    (r'sent-mail', 'Learns from your sent mails', '', 'ai'),
    (r'session discovery', 'Finds Claude sessions', '', 'file'),
    (r'ssh -l', 'Opens a tunnel', '', 'sync'),
    (r'ads-live\.json', 'Marks closed ads', 'in Leads', 'check'),
    (r'transcribe repo', 'Reads your call transcripts', '', 'file'),
    (r'\bscan\b', 'Looks through your notes', '', 'file'),
    (r'originals/sessions', 'Reads your past sessions', '', 'file'),
    (r'\bslim\b.*copies|slim_sessions', 'Makes smaller copies', '', 'file'),
    # models: Claude only where the registry says Claude
    (r'claude -p.*worktree|ship-task', 'Claude does the task', 'in its own copy of the code', 'ai'),
    (r'\bsonnet judge\b', 'Claude picks the best', '', 'ai'),
    (r'deepseek|gemini|opencode|openrouter', 'An AI model reads and decides', '', 'ai'),
    (r'claude -p|\bsonnet\b|\bopus\b|\bhaiku\b', 'Claude reads and decides', '', 'ai'),
    (r'\bllm\b|--model|model call|\bmodel:', 'An AI model reads and decides', '', 'ai'),
    # telling the owner
    (r'telegram-alarm \(digest', 'Pings you', 'a message on your phone', 'bell'),
    (r'^ssh login', 'Checks the machine answers', 'and alarms you if not', 'check'),
    (r'on failure|on errors|onfailure|when stale|alarm@|alarm after|unit-alarm', 'Alarms you if it breaks',
     'a message on your phone', 'bell'),
    (r'telegram|notify \(phone|--notify', 'Pings you', 'a message on your phone', 'bell'),
    (r'macos notification', 'Shows a notification', 'on your Mac', 'bell'),
    (r'card on /outreach', 'Shows progress in Leads', '', 'check'),
    (r'tasks note|tasks: follow|tasks hub|files a task', 'Updates your tasks', 'in Beacon', 'check'),
    (r'^task list', 'Reads your tasks', 'in Beacon', 'check'),
    (r'decisions answers', 'Reads your answers', 'from Beacon Decisions', 'check'),
    (r'beacon /decisions', 'Asks you in Decisions', '', 'check'),
    (r'hub api|beacon /api|/api/machines|beacon /rank', 'Talks to Beacon', '', 'sync'),
    # code and backups
    (r'gh pr|gh run|gh api|ls-remote|github rest|gh \(', 'Checks GitHub', '', 'git'),
    (r'github actions', 'Runs the GitHub checks', '', 'git'),
    (r'github: prs', 'Works with pull requests', '', 'git'),
    (r'restic restore|restore test|fsck', 'Test-restores the backup', 'proves it can be brought back', 'check'),
    (r'python-github-backup', 'Copies your GitHub', 'every repo, with its issues', 'git'),
    (r'git ↔ github', 'Syncs with GitHub', '', 'git'),
    (r'\bgit push\b', 'Saves it with git', '', 'git'),
    (r'\bgit (pull|fetch|clone)\b', 'Gets the latest version', 'with git', 'git'),
    (r'\bgit log\b', 'Reads the code history', '', 'git'),
    (r'^git$', 'Works in the code folders', 'with git', 'git'),
    (r'restic', 'Backs up off-site', '', 'disk'),
    (r'zfs snapshot|\.backup snapshot', 'Takes a snapshot', '', 'disk'),
    (r'sqlite.*backup|sqlite3 backup|pg_dump', 'Backs up the database', '', 'disk'),
    (r'\bage \+ ssh', 'Sends an encrypted copy', 'to another machine', 'disk'),
    (r'\bimap\b|mbsync', 'Reads your mail', '', 'file'),
    (r'\bsops\b', 'Opens the secrets vault', '', 'gear'),
    # sound, pages, devices
    (r'wispr', 'Reads Wispr meetings', '', 'mic'),
    (r'transcription:', 'Turns speech into text', '', 'mic'),
    (r'voice memos', 'Reads your voice memos', '', 'mic'),
    (r'split at silence', 'Cuts the audio', '', 'mic'),
    (r'ffmpeg', 'Converts audio or video', '', 'mic'),
    (r'embeddings', 'Makes it searchable', '', 'ai'),
    (r'gbrain read-only', 'Searches your second brain', '', 'ai'),
    (r'gbrain cli', 'Runs your second brain', '', 'ai'),
    (r'gbrain', 'Updates your second brain', '', 'ai'),
    (r'chrome history', 'Reads your browsing', '', 'web'),
    (r'drives chrome|xvfb', 'Uses a browser', '', 'web'),
    (r'ps \+ kill', 'Stops stuck programs', '', 'gear'),
    (r'systemctl stop', 'Pauses and restarts jobs', '', 'gear'),
    (r'zpool|smartctl', 'Checks disk health', '', 'check'),
    (r'\bdf\b', 'Checks free space', '', 'check'),
    (r'ssh to each|ssh to every|tailscale status|collectors on every', 'Checks every machine', '', 'check'),
    (r'^collector$', 'Reports how the machine is doing', '', 'check'),
    (r'^tar$', 'Packs it into one file', '', 'disk'),
    (r'rsync|\bscp\b|sftp|\btar\b|push-only|deliverables', 'Copies files', '', 'sync'),
    (r'piper|\btts\b', 'Speaks it out loud', '', 'mic'),
    (r'\bled\b|gpio', 'Lights the LED', '', 'gear'),
    (r'\boled\b', 'Shows it on the screen', '', 'web'),
    (r'\bcec', 'Controls the TV', '', 'gear'),
    (r'nginx|caddy|flask|beacon-tv|/wall', 'Shows it on a page', '', 'web'),
    (r'coingecko|price:', 'Reads the price', '', 'web'),
    (r'shelly', 'Reads the power plugs', '', 'gear'),
    (r'\bfan|openrgb|\bddc\b', 'Controls the PC', 'fans, lights, screen', 'gear'),
    (r'usage api|usage\.json|claude-usage', 'Reads Claude usage', '', 'file'),
    (r'sqlite.*\(read\)', 'Reads its database', '', 'disk'),
    (r'postgres|sqlite|metrics\.db', 'Uses its database', '', 'disk'),
    (r'plain-code check|check --|registry claims|cards-check|rules-review|quality|layout|ui-review', 'Checks the results', '',
     'check'),
    (r'^state |state\.json|seen\.json|queue in|undo log', 'Remembers what it did', '', 'file'),
    (r'^curl', 'Checks the page answers', '', 'web'),
    (r'fetchers|plain http|lookup|\bapi\b', 'Fetches from the web', '', 'web'),
    (r'langfuse', 'Logs every rating', 'so the ratings can be graded', 'file'),
    (r'caffeinate', 'Keeps the screen on', '', 'gear'),
    (r'windows services', 'Keeps services running', '', 'gear'),
    (r'\.socket\b', 'Starts on a connection', '', 'sync'),
    (r'swiftbar', 'Shows it in the menu bar', '', 'web'),
    (r'scheduled task', 'Runs on a schedule', '', 'clock'),
    (r'^launchd$|^systemd$', 'Runs in the background', '', 'gear'),
    (r': /\w+/', 'Copies files', '', 'sync'),  # a bare folder on another machine
)

# what each step does, in one sentence anybody understands: a tap on a step opens it (every title above has one)
SAYS = {
    'Saves the writing lesson': 'Keeps what your edit taught it, so the next text needs fewer fixes.',
    'Hands it to the next job': 'Passes its result on; another job takes over from there.',
    'Claude triages failures': 'Claude looks at a failed job and works out the likely cause.',
    'Pauses for other sound': 'Waits while another app plays sound, so two things never talk at once.',
    'Mutes the mic and speakers': 'Turns sound off while it works and puts it back after.',
    'Records it in Wispr': 'The meeting is recorded by the Wispr note taker.',
    'Downloads the episode': 'Fetches the sound file of the episode.',
    'Keeps its data': 'Stores its data in a file the page reads.',
    'Sends it to the hub': 'Sends what it found to Beacon, which shows it on its pages.',
    'Searches Roblox': 'Searches Roblox for games that match.',
    'Reads Roblox stats': 'Fetches the current numbers of Roblox games.',
    'Reads Steam': 'Fetches game data from Steam.',
    'Reads TikTok': 'Fetches videos and their numbers from TikTok.',
    'Reads X accounts': 'Fetches new posts from the X accounts you picked.',
    'Opens it on your tailnet': 'Gives it an address only your own devices can open.',
    'Hears when a change is handed over': 'Listens for an agent saying its code change is ready.',
    'Runs inside Beacon': 'This part is Beacon itself, no separate program.',
    'Updates the marketing playbook': 'Adds what it learned to your marketing notes.',
    'Writes your day log': 'Writes a page about the day.',
    'Reads App Store numbers': 'Downloads the sales and visitor reports of your apps from Apple.',
    'Reads your browsing': 'Reads which pages you opened, from the browser on that machine.',
    'Builds the page': 'Puts the data together into a finished page.',
    'Resumes the agent': 'Wakes the same agent with your answer, so it goes on where it stopped.',
    'Keeps Claude reachable': 'Keeps a Claude session open that you can talk to from the app.',
    'Collects your fixes': 'Compares what was drafted with what you sent, to learn from the difference.',
    'Reads the event sources': 'Goes through the event sites it knows.',
    "Reads friends' usage": 'Reads the usage numbers your friends chose to share.',
    'Reads game analytics': 'Fetches how people play your games.',
    'Takes game screenshots': 'Pulls the pictures out of the game sessions.',
    'Runs on the PC graphics card': 'The heavy part runs on the PC, which has the fast graphics card.',
    'Runs Herdr': 'Keeps the terminal program your agents run in alive.',
    'Watches the internet': 'Checks that web addresses still open, and repairs it when they do not.',
    'Runs the photo library': 'Runs the app that stores and shows your photos.',
    'Runs the previews': 'Keeps the preview sites of your projects online.',
    'Watches for the next preview': 'Notices a new preview and puts it online.',
    'Refreshes the data': 'Fetches the newest data again.',
    'Reads project signals': 'Collects what changed in each project.',
    'Pauses at night': 'Stops the noisy work at night and starts it again in the morning.',
    'Keeps old versions': 'Keeps earlier versions, so a bad one can be undone.',
    'Learns from your sent mails': 'Reads mails you sent to learn how you write.',
    'Finds Claude sessions': 'Looks for Claude sessions on the machine.',
    'Opens a tunnel': 'Opens a private connection between two machines.',
    'Marks closed ads': 'Checks whether each job ad is still open and marks the closed ones.',
    'Reads your call transcripts': 'Reads the written record of your calls.',
    'Looks through your notes': 'Goes through your notes for what it needs.',
    'Reads your past sessions': 'Reads what was said in earlier sessions.',
    'Makes smaller copies': 'Makes shorter copies that are quicker to search.',
    'Claude does the task': 'Claude works on the task by itself and hands over the finished change.',
    'Claude picks the best': 'Claude compares the candidates and picks the best ones.',
    'An AI model reads and decides': 'A language model reads the input and writes its answer or choice.',
    'Claude reads and decides': 'Claude reads the input and writes its answer or choice.',
    'Pings you': 'Sends you a short message.',
    'Checks the machine answers': 'Tries to reach the machine.',
    'Alarms you if it breaks': 'Stays quiet while all is well; you hear from it only when a run fails.',
    'Shows a notification': 'Shows a short message in the corner of the screen.',
    'Shows progress in Leads': 'Shows how far it is on its card in Leads.',
    'Updates your tasks': 'Writes the result to your task list.',
    'Reads your tasks': 'Reads the open tasks.',
    'Reads your answers': 'Picks up what you answered.',
    'Asks you in Decisions': 'Puts a question in front of you when it needs your say.',
    'Talks to Beacon': 'Reads from Beacon or sends it what it found.',
    'Checks GitHub': 'Asks GitHub about the state of your code.',
    'Runs the GitHub checks': 'Starts the automatic tests on GitHub.',
    'Works with pull requests': 'Opens, updates or reads code changes waiting to be merged.',
    'Test-restores the backup': 'Brings a file back from the backup and compares it with the original.',
    'Copies your GitHub': 'Downloads a full copy of your code from GitHub.',
    'Syncs with GitHub': 'Sends new changes to GitHub and gets the ones made elsewhere.',
    'Saves it with git': 'Saves the change with its history and sends it to GitHub.',
    'Gets the latest version': 'Downloads the newest version of the code.',
    'Reads the code history': 'Reads what changed in the code and when.',
    'Works in the code folders': 'Works right in the folders where the code lives.',
    'Backs up off-site': 'Sends a locked copy to storage outside your home.',
    'Takes a snapshot': 'Freezes a copy of everything as it is now.',
    'Backs up the database': 'Makes a safe copy of the database.',
    'Sends an encrypted copy': 'Locks the copy with a key, then sends it over.',
    'Reads your mail': 'Reads the mailbox. It never sends anything.',
    'Opens the secrets vault': 'Gets the passwords it needs from the locked vault.',
    'Reads Wispr meetings': 'Reads the meetings the Wispr note taker recorded.',
    'Turns speech into text': 'Listens to the recording and writes down what was said.',
    'Reads your voice memos': 'Picks up new recordings from Voice Memos.',
    'Cuts the audio': 'Cuts long recordings into parts at the quiet moments.',
    'Converts audio or video': 'Turns the file into a format the next step can use.',
    'Makes it searchable': 'Turns text into numbers that let you search by meaning, not by exact words.',
    'Searches your second brain': 'Looks up what your notes and past talks say.',
    'Runs your second brain': 'Keeps the search over your notes and talks running.',
    'Updates your second brain': 'Adds the new text to what your agents can search.',
    'Uses a browser': 'Clicks through a website in a real browser, like a person would.',
    'Stops stuck programs': 'Finds programs that hang and ends them.',
    'Pauses and restarts jobs': 'Stops other jobs for a while and starts them again.',
    'Checks disk health': 'Asks the disks whether they are fine.',
    'Checks free space': 'Looks how full the disks are.',
    'Checks every machine': 'Goes to each machine and asks how it is doing.',
    'Reports how the machine is doing': 'Collects memory, disk and job state of the machine.',
    'Packs it into one file': 'Packs many files into one.',
    'Copies files': 'Copies only what is new; it does not touch the originals.',
    'Speaks it out loud': 'Says the text through a speaker.',
    'Lights the LED': 'Switches a small light on, off or to blinking.',
    'Shows it on the screen': 'Draws it on a small screen.',
    'Controls the TV': 'Switches the TV over its HDMI cable.',
    'Shows it on a page': 'Draws the result on a web page.',
    'Reads the price': 'Fetches the current price.',
    'Reads the power plugs': 'Reads how much power each smart plug measures.',
    'Controls the PC': 'Sets the fans, lights and screen of the PC.',
    'Reads Claude usage': 'Reads how much of the Claude limit is used up.',
    'Reads its database': 'Looks things up in its own database. It changes nothing there.',
    'Uses its database': 'Stores the new data in its own database, so the history stays.',
    'Checks the results': 'Plain code checks the result against fixed rules.',
    'Remembers what it did': 'Notes what is already handled, so nothing is done twice.',
    'Checks the page answers': 'Opens the page to see whether it works.',
    'Fetches from the web': 'Downloads the data from a website.',
    'Logs every rating': 'Keeps each rating the model gave.',
    'Keeps the screen on': 'Stops the machine from going to sleep.',
    'Keeps services running': 'Starts a service again when it stopped.',
    'Starts on a connection': 'Sleeps until something connects, then starts at once.',
    'Shows it in the menu bar': 'Shows the number at the top of the Mac screen.',
    'Runs on a schedule': 'The machine starts it at the set time.',
    'Runs in the background': 'The machine keeps it running all the time.',
}
OWN = 'One of its own steps; no plain words for it yet.'
# where a model decides, as against plain code that does the same thing every time
MODEL = re.compile(r'^(Claude (?!sessions)|An AI model|Resumes the agent|Learns from)')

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
    (r"telegram|phone ping|phone message|app push|beacon's inbox", 'A ping on your phone', 7),
    (r'^lighthouse$', 'Lighthouse in Beacon', 7),
    (r'/shots/', 'Game screenshots', 7),
    (r'herdr app', 'The Herdr app', 7),
    (r'//<project>', 'A preview link per project', 7),
    (r'decisions cards', 'Decisions in Beacon', 8),
    (r'gate pass', 'A merge check', 7),
    (r'the asking session', 'Your answer, back to the agent', 7),
    (r'\bprs?\b|pull request', 'Pull requests', 8),
    (r'task notes|a note on the task|notes on http', 'Notes on its task', 6),
    (r'//beacon/(\w+)', '', 8),
    (r'\btasks?\b', 'Tasks in Beacon', 6),
    (r'//beacon\b', 'Beacon', 8),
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
    (r'restic|off-?site|/backups?\b|\bbackups$|vault|tarball|\.last-ok', 'A safe copy', 6),
    (r'(-config|-memory|-brain|-backup)( repo)?$', 'Saved to GitHub', 5),
    (r'^tv$|\btv wall', 'The TV wall', 7),
    (r'\boled\b', 'A small screen', 7),
    (r'\bled\b', 'A status light', 7),
    (r'spoken audio', 'Spoken aloud', 7),
    (r'menu bar', 'Your Mac menu bar', 7),
    (r'paused jobs', 'Paused jobs when usage spikes', 7),
    (r'restarted servers', 'Servers back up', 7),
    (r'report|digest|summary|\blist in\b', 'A short report', 6),
    (r'ledger|power csvs', 'Energy data', 5),
    (r'log for game analytics', 'Data for game analytics', 6),
    (r'agent-usage hub|claude-usage', 'Usage numbers', 6),
    (r'localhost|tunnel', 'A private connection', 4),
    (r'https?://[\w-]+:\d+', 'A page on your network', 7),
    (r'https?://(?:www\.)?([\w-]+)', 'The {0} site', 7),
    (r'journal|\blog\b|\.log\b|\.jsonl|\.json|\.txt|/run/|state|logs/', LOG, 1),
)]
SPLIT = re.compile(r';|,(?![^()]*\))|\s\+\s|->')
# code left in a step no rule knows: ticks, links, paths, flags, NAMES_LIKE_THIS, file names, brackets, arrows
CODE = re.compile(r'`[^`]*`|https?://\S+|(?:~|/)[\w.\-/<>*{},]+|\s--?[\w-]+|\b[A-Z][A-Z0-9_]{3,}\b'
                  r'|\b[\w-]+\.(?:py|mjs|js|json|md|db|toml|yaml|sh|tsv|key|html)\b|\([^)]*\)?|[⇄→↔+=]')
TAKES_IN = re.compile(r'^(reads|fetches|checks (?!the results)|searches|talks|finds|collects|downloads|gets|hears|looks'
                      r'|watches)', re.I)

# notes for agents inside a sentence: "(task 12)", "Name, 2026-11-28: ", a bracket holding a path, a link or a file name
NOTES = re.compile(r'\s*\([^)]*\btask \d+[^)]*\)|\s*\(\d{4}-\d\d-\d\d\)|^\w+,? \d{4}-\d\d-\d\d:\s*'
                   r'|\s*\([^()]*(?:https?://|`|\w/[\w-]+[./]|\.(?:sh|py|js|mjs|json|toml|md)\b)[^()]*\)')
HE = re.compile(r'\b(he)((?: (?:never|always|only|also|still|just))?) (\w+)', re.I)
OWNER = tuple((re.compile(rx), word) for rx, word in (
    (r'\bhimself\b', 'yourself'), (r'\bHis\b', 'Your'), (r'\bhis\b', 'your'), (r'\b(?:him|he)\b', 'you')))
VERBS = {'is': 'are', 'was': 'were', 'has': 'have', 'does': 'do'}
OTHER = re.compile(r'\b[Ww]hen (\w+) \w+s\b')  # "when Sam opens it, what he changed": this "he" is Sam


def _verb(v: str) -> str:
    """The verb after "he" as it reads after "you": watches -> watch, tries -> try, sees -> see, asked -> asked."""
    if v in VERBS:
        return VERBS[v]
    if re.search(r'[^aeiou]ies$', v) and len(v) > 4:
        return v[:-3] + 'y'
    if re.search(r'(ch|sh|ss|x|zz|o)es$', v):
        return v[:-2]
    return v[:-1] if re.search(r'[^su]s$', v) else v


def _he(m: re.Match[str]) -> str:
    return ('You' if m[1][0] == 'H' else 'you') + m[2] + ' ' + _verb(m[3])


def you(text: object) -> str:
    """The registry talks about the owner ("his chats"); the page talks to them ("your chats")."""
    t = NOTES.sub('', str(text or '')).strip()
    if not any(m[1][0].isupper() for m in OTHER.finditer(t)):
        t = HE.sub(_he, t)
        for rx, word in OWNER:
            t = rx.sub(word, t)
    return t if t.startswith('http') else t[:1].upper() + t[1:]


def known(part: str) -> bool:
    """Whether a rule names this step; a part that says what is not used ("no LLM") is a note and needs no name."""
    return is_note(part) or any(rx.search(part) for rx, *_ in STEPS)


def is_note(part: str) -> bool:
    return not part.strip() or bool(re.match(r'\s*(⇄\s*)?no\b', part, re.I))


def step(part: str, machines: tuple[str, ...] = ()) -> Obj:
    """One registry part -> {t: title, s: a second line or '', icon, ext: it calls something outside}."""
    ext = '⇄' in part
    for rx, title, sub, icon in STEPS:
        if not rx.search(part.strip()):
            continue
        if title == 'Copies files':
            box = next((m for m in machines if re.search(rf'\b{re.escape(m)}\b', part, re.I)), '')
            way = 'from' if re.search(r'from', part, re.I) else 'to'
            return {'t': title, 's': f'{way} {box}' if box else '', 'icon': icon, 'ext': ext}
        return {'t': title, 's': sub, 'icon': icon, 'ext': ext}
    t = re.split(r'[:,;]', re.sub(r'\s{2,}', ' ', CODE.sub(' ', part)).strip(' ,;:-.'))[0].strip()
    return {'t': t[:1].upper() + t[1:] if t else 'Does its own step', 's': '', 'icon': 'gear', 'ext': ext}


def by(title: str) -> str:
    """Who does a step: 'ai' (a model decides), 'code' (the same every time), '' when the registry does not say."""
    return 'ai' if MODEL.match(title) else 'code' if title in SAYS else ''


def steps(parts: list[Any], machines: tuple[str, ...] = ()) -> list[Obj]:
    """A job's parts in reading order: what it takes in (phase 'in', at most three, or none when no part reads
    anything), then what it does ('do'). Each step says what it does in one sentence (`says`), whether a model decides
    there (`by`), and which registry lines it was made from (`raw`)."""
    seen: dict[str, Obj] = {}
    for p in map(str, parts):
        if is_note(p):
            continue
        s = step(p, machines)
        title = str(s['t'])
        old = seen.setdefault(title, dict(s, says=SAYS.get(title, OWN), by=by(title), raw=[]))
        old['raw'].append(re.sub(r'^\s*⇄\s*', '', p))
        old['ext'] = old['ext'] or s['ext']
        old['s'] = old['s'] or s['s']
    rows = list(seen.values())
    into = [s for s in rows if TAKES_IN.match(str(s['t']))][:3]
    if into and len(into) == len(rows):  # everything reads as input: the last one is what it does with the rest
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

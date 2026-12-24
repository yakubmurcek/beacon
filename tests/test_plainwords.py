"""The Workflows page says what a job does in plain words (hub/plainwords.py), never the registry's code.

The owner on a step reading "claude -p --model sonnet": it should never show. A wrong plain word is worse than code,
so the steps that were once misread are kept here as cases.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
import plainwords  # noqa: E402


def titles(*parts, machines=()):
    return [(s['phase'], s['t'], s['s']) for s in plainwords.steps(list(parts), machines)]


class Steps(unittest.TestCase):
    def test_a_job_reads_as_what_it_takes_in_and_does(self):
        self.assertEqual(
            titles('fetchers (public JSON/HTML)', '⇄ LLM: claude -p --model x', 'plain-code check: ids', '⇄ notify: Telegram'),
            [('in', 'Fetches from the web', ''), ('do', 'Claude reads and decides', ''), ('do', 'Checks the results', ''),
             ('do', 'Pings you', 'a message on your phone')])

    def test_an_alarm_is_not_a_ping_and_no_llm_is_not_a_step(self):
        self.assertEqual(titles('no LLM', '⇄ notify: telegram-alarm on failure'),
                         [('do', 'Alarms you if it breaks', 'a message on your phone')])

    def test_the_same_step_twice_shows_once_and_keeps_calls_out(self):
        rows = plainwords.steps(['GitHub: PRs', '⇄ GitHub: PRs of the repo', 'restic → S3 store'])
        self.assertEqual([(r['t'], r['ext']) for r in rows], [('Works with pull requests', True), ('Backs up off-site', False)])

    def test_a_copy_names_its_machine(self):
        self.assertEqual(titles('zpool status', 'scp from pi', machines=('pi',))[1], ('do', 'Copies files', 'from pi'))
        self.assertEqual(titles('zpool status', '⇄ pi: /srv/files', machines=('pi',))[1], ('do', 'Copies files', 'to pi'))

    def test_a_step_no_rule_knows_shows_without_its_code(self):
        self.assertFalse(plainwords.known('Counts pears --deep in ~/pears/box.json'))
        self.assertEqual(plainwords.step('Counts pears --deep in ~/pears/box.json (SECRET_KEY)')['t'], 'Counts pears in')
        self.assertEqual(plainwords.step('~/x/run.py --all')['t'], 'Does its own step')


class EveryStepSaysSomething(unittest.TestCase):
    """A tap on a step opens what it does. The owner on steps without words: "clicking does nothing"."""

    def test_every_title_has_its_sentence(self):
        titles = {t for _, t, _, _ in plainwords.STEPS}
        self.assertEqual(titles - set(plainwords.SAYS), set())
        self.assertEqual(set(plainwords.SAYS) - titles, set())  # no sentence for a step that is gone

    def test_a_step_keeps_the_lines_it_was_made_from(self):
        rows = plainwords.steps(['GitHub: PRs', '⇄ GitHub: PRs of the repo', 'Counts pears'])
        self.assertEqual(rows[0]['raw'], ['GitHub: PRs', 'GitHub: PRs of the repo'])
        self.assertEqual((rows[1]['says'], rows[1]['by']), (plainwords.OWN, ''))

    def test_a_model_is_told_from_plain_code(self):
        self.assertEqual([s['by'] for s in plainwords.steps(['⇄ LLM: claude -p', 'zpool status', 'Claude session discovery'])],
                         ['code', 'code', 'ai'])


class Gives(unittest.TestCase):
    def test_the_most_useful_two_first(self):
        self.assertEqual(plainwords.gives('journal; Telegram, http://beacon/tasks'), ['Tasks in Beacon', 'A ping on your phone'])
        self.assertEqual(plainwords.gives('ads-live.json -> Beacon list'), ['Closed ads marked in Leads'])
        self.assertEqual(plainwords.gives('~/logs/x.log'), ['A log on the machine'])
        self.assertEqual(plainwords.gives('—'), [])

    def test_a_site_is_named_and_a_port_is_not(self):
        self.assertEqual(plainwords.gives('https://my-shop.example.com'), ['The My Shop site'])
        self.assertEqual(plainwords.gives('http://box:8097'), ['A page on your network'])


class You(unittest.TestCase):
    def test_the_page_talks_to_the_owner(self):
        self.assertEqual(plainwords.you('Agents search his chats when he asks (task 12).'),
                         'Agents search your chats when you ask.')
        self.assertEqual(plainwords.you('Your first system (2026-01-02).'), 'Your first system.')
        self.assertEqual(plainwords.you('Sam, 2026-01-02: run it all.'), 'Run it all.')


class SaysOnlyWhatIsTrue(unittest.TestCase):
    """Each of these once matched a word that only happened to be in the step."""

    def test_a_step_is_not_named_after_a_stray_word(self):
        for part, title in (
                ('Git Bash + tar over ssh', 'Copies files'),
                ('age + ssh to box', 'Sends an encrypted copy'),
                ('voice.py scan in the synced vault /srv/notes', 'Looks through your notes'),
                ('IMAP read-only (password from the vault)', 'Reads your mail'),
                ('sops vault', 'Opens the secrets vault'),
                ('lookup → mp3 (browser user agent)', 'Downloads the episode'),
                ('→ other-job saves the meetings to transcribe', 'Hands it to the next job'),
                ('⇄ notify: macOS notification', 'Shows a notification'),
                ('⇄ notify: telegram-alarm (digest; login lost), alarm@', 'Pings you'),
                ('Beacon /decisions', 'Asks you in Decisions'),
                ('Beacon /decisions answers', 'Reads your answers'),
                ('gbrain read-only via tunnel', 'Searches your second brain'),
                ('SQLite corpus (read)', 'Reads its database'),
                ('systemctl stop/start of model jobs', 'Pauses and restarts jobs'),
                ('caffeinate', 'Keeps the screen on')):
            self.assertEqual(plainwords.step(part)['t'], title, part)

    def test_only_claude_is_called_claude(self):
        for part in ('⇄ LLM: DeepSeek v4 flash', '⇄ LLM/voice: Gemini', '⇄ LLM: opencode run, claude sonnet fallback'):
            self.assertEqual(plainwords.step(part)['t'], 'An AI model reads and decides', part)
        self.assertEqual(plainwords.step('⇄ LLM: claude -p')['t'], 'Claude reads and decides')

    def test_nothing_is_taken_in_when_no_step_reads(self):
        self.assertEqual([p for p, *_ in titles('pg_dump', 'restore test')], ['do', 'do'])

    def test_outputs_are_not_guessed(self):
        self.assertEqual(plainwords.gives('nothing user-facing yet'), [])
        self.assertEqual(plainwords.gives('/run/tv-power/last'), ['A log on the machine'])
        self.assertEqual(plainwords.gives('the asking session or task'), ['Your answer, back to the agent'])
        self.assertEqual(plainwords.gives('a gate pass (pr-sync), as on its timer'), ['A merge check'])

    def test_verbs_follow_you(self):
        for said, reads in (('He watches it.', 'You watch it.'), ('He has it and he is glad.', 'You have it and you are glad.'),
                            ('He never goes.', 'You never go.'), ('He tries himself.', 'You try yourself.'),
                            ('He missed it because he heard late.', 'You missed it because you heard late.'),
                            ('It reaches him.', 'It reaches you.')):
            self.assertEqual(plainwords.you(said), reads)

    def test_another_persons_he_stays(self):
        t = 'A message when Sam opens the editor, plus what he changed.'
        self.assertEqual(plainwords.you(t), t)

    def test_a_bracket_with_code_in_it_is_dropped(self):
        self.assertEqual(plainwords.you('One per project (FOLDERS of apps/box/app.sh).'), 'One per project.')
        self.assertEqual(plainwords.you('Runs on both (home, server).'), 'Runs on both (home, server).')


if __name__ == '__main__':
    unittest.main()

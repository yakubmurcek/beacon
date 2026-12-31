"""The `tasks` command line, end to end against a fake hub: every subcommand's requests and printout.

A characterization test: tests/fixtures/tasks-cli.json holds what each command sent and printed, recorded from the
CLI as it was before its `main` became one function per subcommand. `BEACON_RECORD=1` rewrites the fixture; any
other difference is a change in behaviour.
"""
import contextlib
import copy
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
FIXTURE = os.path.join(ROOT, 'tests', 'fixtures', 'tasks-cli.json')
NOW = 1_800_000_000.0


def load_cli():
    loader = importlib.machinery.SourceFileLoader('tasks_cli', os.path.join(ROOT, 'client', 'tasks'))
    spec = importlib.util.spec_from_loader('tasks_cli', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


TASK = {'id': 7, 'title': 'Fix the login', 'project': 'beacon', 'status': 'todo', 'tags': ['claude'],
        'priority': 2, 'due': '2026-11-30', 'updated_at': 5, 'body': 'Why.\n\n## Steps\n1. 🤖 a\n2. 👤 b',
        'plan': [{'label': 'a', 'owner': False, 'done': False}, {'label': 'b', 'owner': True, 'done': False}],
        'comments': [{'author': 'Claude Code abc', 'text': 'started'}],
        'sessions': [{'session_id': 'Claude Code:abc', 'state': 'working', 'machine': 'box'}], 'source': 'chat'}
QUESTION = {'id': 41, 'question': 'Which name?', 'project': 'beacon', 'kind': 'naming', 'status': 'open',
            'blocking': False, 'default_answer': 'Beacon', 'answer': None, 'task_id': 7, 'see': [], 'steps': [],
            'session_id': 'Claude Code:abc12345-0000'}


# ideas (2026-12-13): one filed after the cutover and over 14 days old, one too new, one he picked, one from the old pile
IDEA = {**TASK, 'id': 9, 'tags': ['auto'], 'created_at': 1_798_000_000.0}
IDEA_FRESH = {**TASK, 'id': 10, 'tags': ['auto'], 'created_at': NOW - 86400}
IDEA_PICKED = {**TASK, 'id': 11, 'tags': ['auto', 'claude'], 'created_at': 1_790_000_000.0}
IDEA_OLD_PILE = {**TASK, 'id': 12, 'tags': ['auto'], 'created_at': 1_790_000_000.0}
IDEA_REVIVED = {**IDEA, 'id': 13, 'tags': ['auto', 'expired-idea']}  # brought back once: never expired again
IDEA_TAKEN = {**IDEA, 'id': 14, 'status': 'doing'}  # a session works it
OPEN_IDEAS = {'/api/tasks?status=open&limit=2000': {'tasks': [TASK, IDEA, IDEA_FRESH, IDEA_PICKED, IDEA_OLD_PILE,
                                                             IDEA_REVIVED, IDEA_TAKEN]}}


class FakeHub:
    """Answers the CLI's `call(path, body, auth)` from canned rows; `script` overrides a path with a list of
    answers given in turn (the last one repeats), or an exception to raise."""

    def __init__(self, script=None):
        self.log, self.script = [], {k: list(v) if isinstance(v, list) else [v] for k, v in (script or {}).items()}

    def answer(self, path, body):
        if path in self.script:
            got = self.script[path][0] if len(self.script[path]) == 1 else self.script[path].pop(0)
            if isinstance(got, BaseException):
                raise got
            return copy.deepcopy(got)
        base = path.split('?')[0]
        task = {**TASK, **(body or {})} if re.fullmatch(r'/api/tasks/\d+', base) else TASK
        question = {**QUESTION, **{k: v for k, v in (body or {}).items() if k in ('blocking', 'see', 'steps')}}
        routes = [
            (r'/api/tasks', {'tasks': [TASK, {**TASK, 'id': 8, 'tags': ['parked'], 'priority': 1, 'due': None}]}
             if body is None else TASK),
            (r'/api/tasks/auth', {'writer': 'owner'}),
            (r'/api/tasks/\d+', task),
            (r'/api/tasks/\d+/(comments|sessions)', TASK),
            (r'/api/questions', {'questions': [QUESTION]} if body is None else {**QUESTION, 'blocking': body.get('blocking', False)}),
            (r'/api/questions/kinds', {'kinds': [{'kind': 'naming', 'answered': 3, 'took_default': 1, 'standing': 0}]}),
            (r'/api/questions/bad', {'questions': [{**QUESTION, 'id': 2, 'flagged_at': 1, 'flag': 'vague'}]}),
            (r'/api/questions/rules', {'rules': [{'text': 'One plain line.'}]}),
            (r'/api/questions/\d+/(waiting|claim|handoff)', {}),
            (r'/api/questions/\d+/answer', {**QUESTION, 'status': 'answered', 'answer': (body or {}).get('answer')}),
            (r'/api/questions/\d+/withdraw', {**QUESTION, 'status': 'withdrawn'}),
            (r'/api/questions/\d+/see', question),
            (r'/api/questions/\d+', QUESTION),
        ]
        for pattern, rows in routes:
            if re.fullmatch(pattern, base):
                return copy.deepcopy(rows)
        raise AssertionError(f'no fake answer for {path}')

    def __call__(self, path, body=None, auth=True):
        self.log.append([path, body, auth])
        return self.answer(path, body)


NOBODYS = {k: v for k, v in QUESTION.items() if k != 'session_id'}
THEIRS = {**QUESTION, 'question': 'Is the Samsung T7 plugged into your Mac?',
          'session_id': 'Claude Code:d3ffa27e-0000'}
ANSWERED = {**QUESTION, 'status': 'answered', 'answer': 'Lighthouse', 'applied_at': None}
CASES = [
    ('ls', [], {}),
    ('ls everything', ['ls', '--all', '-p', 'beacon', '--due', 'today', '-q', 'login', '--claude'], {}),
    ('ls stale json', ['ls', '--stale', '--json'], {}),
    ('ls none', ['ls'], {'/api/tasks?status=open&limit=2000': {'tasks': []}}),
    ('auth', ['auth'], {}),
    ('add', ['add', 'Ship it', '-b', 'the body', '--priority', '2', '--due', '2026-12-01', '-t', 'x', '--doing'], {}),
    ('add no link json', ['add', 'Ship it', '--no-link', '--json', '-p', 'other'], {}),
    ('add progress refused', ['add', 'DONE: shipped'], {}),
    ('add where', ['add', 'Pick up the card', '--where', 'out', '--no-link'], {}),
    ('idea', ['idea', 'Try a dark mode', '-b', 'why'], {}),
    ('ls ideas', ['ls', '--ideas'], {'/api/tasks?status=open&limit=2000': {'tasks': [TASK, IDEA]}}),
    ('ls hides ideas', ['ls'], {'/api/tasks?status=open&limit=2000': {'tasks': [TASK, IDEA, IDEA_PICKED]}}),
    ('expire ideas dry run', ['expire-ideas', '--dry-run'], OPEN_IDEAS),
    ('expire ideas', ['expire-ideas'], OPEN_IDEAS),
    ('show', ['show', '7'], {}),
    ('show json', ['show', '7', '--json'], {}),
    ('done', ['done', '7', '-m', 'merged'], {}),
    ('drop', ['drop', '7'], {}),
    ('todo', ['todo', '7'], {}),
    ('doing', ['doing', '7'], {}),
    ('doing parked', ['doing', '7'], {'/api/tasks/7': [{**TASK, 'tags': ['parked', 'claude']}, TASK, {**TASK, 'step': 1}]}),
    ('doing no plan', ['doing', '7'], {'/api/tasks/7': {**TASK, 'plan': []}}),
    ('step', ['step', '7', '2'], {}),
    ('step out of range', ['step', '7', '5'], {}),
    ('set', ['set', '7', 'priority=1', 'tags=a,b', 'due=', 'title=New'], {}),
    ('set bad field', ['set', '7', 'colour=red'], {}),
    ('set no equals', ['set', '7', 'priority'], {}),
    ('handoff', ['handoff', '7', 'finish step 2'], {'/api/tasks/7': {**TASK, 'tags': []}}),
    ('handoff auto', ['handoff', '7', 'later'], {'/api/tasks/7': {**TASK, 'tags': ['auto']}}),
    ('handoff running', ['handoff', '7', 'later'], {'/api/tasks/7': {**TASK, 'status': 'doing'}}),
    ('handoff closed', ['handoff', '7', 'later'], {'/api/tasks/7': {**TASK, 'status': 'done'}}),
    ('note', ['note', '7', 'progress'], {}),
    ('ready bad link', ['ready', '7', 'https://github.com/o/app/issues/4'], {}),
    ('link', ['link', '7', 'abc'], {}),
    ('link full id', ['link', '7', 'Codex:xyz'], {}),
    ('ask', ['ask', 'Which name?', '-o', 'Beacon :: short', '-o', 'Hub', '-c', '- 💰 free', '--task', '7',
             '-k', 'naming', '-d', 'Beacon'], {}),
    ('ask blocking', ['decide', 'Which name?', '-o', 'Beacon', '--blocking', '-p', 'other'], {}),
    ('ask gate', ['ask', 'Which name?', '-o', 'Beacon'],
     {'/api/questions': {**QUESTION, 'task_id': None, 'gate_blocking': True}}),
    ('ask json', ['ask', 'Which name?', '--json'], {}),
    ('ask other work', ['ask', 'Which name?', '-p', 'other'],
     {'/api/questions': {**QUESTION, 'project_asked': True, 'project': 'other'}}),
    ('ask too long', ['ask', 'x' * 130], {}),
    ('ask dev words refused', ['ask', 'PR #43 is stacked on #42; merge #42 first?'], {}),
    ('ask dev words in an option', ['ask', 'Which first?', '-o', 'Rebase it on main', '-o', 'Wait'], {}),
    ('ask plain merge words pass', ['ask', 'Merge two accounts? I commit to Friday', '-o', 'Yes', '-c', '- 🔁 PR #3',
                                    '--no-see', 'n/a'], {}),
    ('ask look refused', ['ask', 'Does the landing page look good?'], {}),
    ('ask look seen', ['ask', 'Does the landing page look good?', '--see', 'http://beacon', '--no-see', 'n/a'], {}),
    ('ask hands refused', ['ask', 'Sign the agreement?', '-o', 'Done'], {}),
    ('ask hands steps', ['ask', 'Sign the agreement?', '-o', 'Done', '--step', 'Open it :: https://example.com/a'], {}),
    ('ask refused by hub', ['ask', 'Which name?'], {'/api/questions': SystemExit('tasks: refused by the hub')}),
    ('block', ['block', '?41'], {}),
    ('see', ['see', '41', 'https://example.com/shot'], {}),
    ('steps', ['steps', '#41', 'Open it :: https://example.com', 'Tap Accept'], {}),
    ('questions', ['questions'], {}),
    ('questions none', ['questions', '--answered', '-k', 'naming', '-p', 'beacon', '--since', '2'],
     {'/api/questions?status=answered&limit=2000&kind=naming&project=beacon&since=1799827200.0': {'questions': []}}),
    ('questions open none', ['questions'], {'/api/questions?status=open&limit=2000': {'questions': []}}),
    ('questions json', ['questions', '--all', '--json'], {}),
    ('questions kinds', ['questions', '--kinds', '--since', '1'], {}),
    ('questions kinds json', ['questions', '--kinds', '--json'], {}),
    ('answer', ['answer', '41', 'Beacon', '-m', 'why', '--always', '--chat'], {}),
    ('withdraw', ['withdraw', '41', '-m', 'moot'], {}),
    # a guessed number (2026-12-27): his iPhone "It's ready" was logged on another session's disk question
    ('answer not my card', ['answer', '41', "It's ready", '--chat'], {'/api/questions/41': THEIRS}),
    ('answer card with no session', ['answer', '41', "It's ready", '--chat'], {'/api/questions/41': NOBODYS}),
    ('answer wrong words', ['answer', '41', "It's ready", '--chat', '--about', 'Is the iPhone plugged in'],
     {'/api/questions/41': THEIRS}),
    ('answer part of the question', ['answer', '41', "It's ready", '--chat', '--about', 'samsung t7 plugged into'],
     {'/api/questions/41': THEIRS}),
    ('answer theirs on purpose', ['answer', '41', 'Yes', '--about', 'is the samsung t7 plugged into your mac'],
     {'/api/questions/41': THEIRS}),
    ('answer theirs and carry it out here', ['answer', '41', 'Yes', '--here', '--about', THEIRS['question']],
     {'/api/questions/41': THEIRS,
      '/api/questions/41/answer': {**THEIRS, 'status': 'answered', 'answer': 'Yes', 'applied_at': 1}}),
    ('answer theirs here by number alone', ['answer', '41', 'Yes', '--here'], {'/api/questions/41': THEIRS}),
    ('answer theirs as my chat', ['answer', '41', 'Yes', '--chat', '--about', THEIRS['question']],
     {'/api/questions/41': THEIRS}),
    ('wait not my card', ['wait', '41'],
     {'/api/questions/41': {**THEIRS, 'status': 'answered', 'answer': 'Yes', 'applied_at': None}}),
    ('see not my card', ['see', '41', 'Try it :: https://example.com'], {'/api/questions/41': THEIRS}),
    ('block not my card', ['block', '41'], {'/api/questions/41': THEIRS}),
    ('steps not my card', ['steps', '41', 'Tap Accept'], {'/api/questions/41': THEIRS}),
    ('withdraw not my card', ['withdraw', '41', '-m', 'moot'], {'/api/questions/41': THEIRS}),
    ('wait withdrawn', ['wait', '41'], {'/api/questions/41': {**QUESTION, 'status': 'withdrawn', 'answer_note': 'moot'}}),
    ('wait timeout', ['wait', '41', '--timeout', '10'], {}),
    ('wait claimed', ['wait', '41', '42'], {'/api/questions/41': ANSWERED, '/api/questions/41/claim': {'won': True}}),
    ('wait lost claim', ['wait', '41', '--timeout', '6'],
     {'/api/questions/41': [ANSWERED, ANSWERED, QUESTION], '/api/questions/41/claim': {'won': False}}),
    ('wait applied', ['wait', '41', '42'], {'/api/questions/41': {**ANSWERED, 'applied_at': 1, 'answered_via': 'chat'}}),
    ('wait handed earlier', ['wait', '41'], {'/api/questions/41': {**ANSWERED, 'handoff_at': 1, 'handoff_reason': 'big'}}),
    ('wait hand off', ['wait', '41'],
     {'/api/questions/41': {**ANSWERED, 'project_asked': True, 'project': 'other'}, '/api/questions/41/handoff': {}}),
    ('wait unreachable', ['wait', '41', '--timeout', '6'],
     {'/api/questions/41': [SystemExit('tasks: hub unreachable at x'), QUESTION]}),
    ('wait handoff fails', ['wait', '41'],
     {'/api/questions/41': {**ANSWERED, 'project_asked': True, 'project': 'other'},
      '/api/questions/41/handoff': SystemExit('tasks: hub server error 502'), '/api/questions/41/claim': {'won': True}}),
    ('wait claim fails', ['wait', '41'],
     {'/api/questions/41': ANSWERED, '/api/questions/41/claim': SystemExit('tasks: hub unreachable at x')}),
    ('wait started for it', ['wait', '41'], {'/api/questions/41': {**ANSWERED, 'applied_at': 1}}, '41'),
    ('wait hub error', ['wait', '41'], {'/api/questions/41': SystemExit('tasks: no such question')}),
]


def run(cli, argv, script, qid='', tty=False):
    """What one command line sends and prints: the requests, stdout, and how it exited."""
    hub = FakeHub(script)
    stdin = io.StringIO('from stdin')
    stdin.isatty = lambda: tty
    out, clock = io.StringIO(), iter(NOW + i * 5 for i in range(10_000))
    patches = [mock.patch.object(cli, 'call', hub), mock.patch.object(cli, 'current_project', lambda: 'beacon'),
               mock.patch.object(cli, 'manual_here', lambda: False), mock.patch.object(cli, 'session_log', lambda sid: None),
               mock.patch.object(cli, 'session_size', lambda sid=None: (None, None)),
               mock.patch.object(cli.time, 'time', lambda: next(clock)), mock.patch.object(cli.time, 'sleep', lambda s: None),
               mock.patch.object(cli, 'task_news', lambda *a, **k: ''),  # its own tests: test_task_news.py
               mock.patch.object(cli.os, 'getppid', lambda: 1), mock.patch.object(cli.datetime, 'date', FixedDate),
               mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'abc12345-0000', 'BEACON_QID': qid}),
               mock.patch('sys.stdin', stdin)]
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        stack.enter_context(contextlib.redirect_stdout(out))
        try:
            cli.main(argv)
            code = None
        except SystemExit as e:
            code = e.code
    return {'requests': hub.log, 'stdout': out.getvalue(), 'exit': code}


class FixedDate(__import__('datetime').date):
    @classmethod
    def today(cls):
        return cls(2026, 11, 24)


class TasksCliTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.cli = load_cli()
        cls.got = {name: run(cls.cli, *case) for name, *case in CASES}
        if os.environ.get('BEACON_RECORD'):
            with open(FIXTURE, 'w') as f:
                json.dump(cls.got, f, ensure_ascii=False, indent=1)
                f.write('\n')
        with open(FIXTURE) as f:
            cls.want = json.load(f)

    def test_every_command_sends_and_prints_what_it_did(self):
        self.assertEqual(sorted(self.want), sorted(self.got))
        for name, *_ in CASES:
            with self.subTest(name):
                self.assertEqual(self.want[name], json.loads(json.dumps(self.got[name])))

    def test_an_agent_never_settles_a_card_it_did_not_ask(self):
        """Not left to the fixture alone: a re-record must not wave a silent write through."""
        for name in ('answer not my card', 'answer card with no session', 'answer wrong words', 'answer part of the question',
                     'withdraw not my card', 'answer theirs as my chat', 'answer theirs here by number alone',
                     'wait not my card', 'see not my card',
                     'block not my card', 'steps not my card'):
            with self.subTest(name):
                self.assertEqual([body for _, body, _ in self.got[name]['requests'] if body is not None], [])
                self.assertIn('nothing changed', self.got[name]['exit'])
        self.assertIsNone(self.got['answer theirs on purpose']['exit'])

    def test_without_a_session_only_a_terminal_is_trusted(self):
        for tty, ok in ((True, True), (False, False)):  # him typing; ssh or another harness
            with self.subTest(tty=tty), mock.patch.object(self.cli, 'session_id', lambda: None):
                got = run(self.cli, ['answer', '41', 'Yes'], {'/api/questions/41': THEIRS}, tty=tty)
                self.assertEqual(got['exit'] is None, ok)

    def test_the_cases_reach_every_subcommand(self):
        commands = {argv[0] if argv else 'ls' for _, argv, *_ in CASES}
        with open(os.path.join(ROOT, 'client', 'tasks')) as f:
            parser_names = set(re.findall(r"add_parser\('([\w-]+)'", f.read()))
        self.assertEqual(parser_names - commands - {'hook-ask', 'hook-stop', 'hook-prompt', 'hook-gate', 'hook-name'},
                         set())


if __name__ == '__main__':
    unittest.main()


class SameQuestionTest(unittest.TestCase):
    def test_the_recommended_mark_on_a_chat_button_still_matches_the_card(self):
        # 2026-11-24: the card said "Build it", the chat buttons "Build it (Recommended)", and he answered twice
        cli = load_cli()
        card = {'question': 'Build the twice-daily relevance check for cards and tasks?',
                'options': [{'label': 'Build it'}, {'label': 'Cards only'}]}
        self.assertTrue(cli.same_question(card, 'Build the twice-daily relevance check? A cheap model reads each card.',
                                          ['Build it (Recommended)', 'Cards only']))
        self.assertFalse(cli.same_question(card, 'Something else?', ['Build it (Recommended)', 'Tasks only']))


class RetryAfterTest(unittest.TestCase):
    """A 503 with Retry-After (the hub frozen for a move) is waited out, for up to TASKS_RETRY_BUDGET in all."""

    def serve(self, answers):
        """A real local hub: each GET takes the next (status, body) from answers; the last one repeats."""
        import http.server
        import threading
        hits = []

        class Hub(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                code, body = answers[min(len(hits), len(answers) - 1)]
                hits.append(code)
                data = json.dumps(body).encode()
                self.send_response(code)
                if code == 503:
                    self.send_header('Retry-After', '1')
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Hub)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        cli = load_cli()
        cli.URL = f'http://127.0.0.1:{httpd.server_address[1]}'
        return cli, hits

    def setUp(self):
        env = mock.patch.dict(os.environ, {'TASKS_TOKEN': 'x'})
        env.start()
        self.addCleanup(env.stop)

    def test_waits_out_a_busy_hub(self):
        cli, hits = self.serve([(503, {'error': 'moving'}), (200, {'tasks': []})])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.call('/api/tasks'), {'tasks': []})
        self.assertEqual(hits, [503, 200])
        self.assertIn('hub busy (503), trying again in 1 s', err.getvalue())

    def test_gives_up_cleanly_past_the_budget(self):
        import time
        cli, hits = self.serve([(503, {'error': 'moving'})])
        start = time.monotonic()
        with (mock.patch.dict(os.environ, {'TASKS_RETRY_BUDGET': '2'}), contextlib.redirect_stderr(io.StringIO()),
              self.assertRaises(SystemExit) as e):
            cli.call('/api/tasks')
        self.assertIn('moving', str(e.exception.code))
        self.assertGreaterEqual(len(hits), 2)
        self.assertLess(time.monotonic() - start, 6)

    def test_a_503_without_the_header_keeps_the_short_retries(self):
        e = mock.Mock(code=503, headers={})
        self.assertIsNone(load_cli().retry_after(e))
        self.assertEqual(load_cli().retry_after(mock.Mock(code=503, headers={'Retry-After': '30'})), 30)
        self.assertIsNone(load_cli().retry_after(mock.Mock(code=502, headers={'Retry-After': '30'})))


class DecisionNoteTest(unittest.TestCase):
    """A session's note may not land on an open task that only holds his question (2026-12-15)."""

    def test_refused_only_on_an_open_decision_task_from_a_session(self):
        cli = load_cli()
        held = {'id': 9, 'tags': ['decision'], 'status': 'todo', 'waiting_on_him': True}
        self.assertIn('only holds his open question', cli.decision_note_refusal(held, 'Claude Code abc12345'))
        self.assertEqual(cli.decision_note_refusal({**held, 'waiting_on_him': False}, 'Claude Code abc12345'), '')
        self.assertEqual(cli.decision_note_refusal({**held, 'tags': ['claude']}, 'Claude Code abc12345'), '')
        self.assertEqual(cli.decision_note_refusal(held, None), '')

    def test_note_writes_nothing_when_refused(self):
        cli = load_cli()
        sent = []

        def hub(path, body=None, **_):
            sent.append((path, body))
            return {'id': 9, 'tags': ['decision'], 'status': 'todo', 'waiting_on_him': True}
        with mock.patch.object(cli, 'call', hub), mock.patch.object(cli, 'author', lambda: 'Claude Code abc12345'), \
                self.assertRaises(SystemExit):
            cli.cmd_note(mock.Mock(id=9, text='his other ask'))
        self.assertEqual(sent, [('/api/tasks/9', None)])


def user(text, **more):
    return json.dumps({'type': 'user', 'message': {'content': text}, **more}, ensure_ascii=False)


class HisNoTest(unittest.TestCase):
    """The approval gate reads his latest message first: a no in it wins over an older yes."""

    def yes(self, *newest_first):
        return load_cli().chat_yes(None, 'send', [(t, None) for t in newest_first])

    def test_a_no_typed_on_a_phone_is_a_no(self):
        self.assertIsNone(self.yes('Don\u2019t send it'))  # the curly apostrophe a phone types
        self.assertIsNone(self.yes("Don't send it"))

    def test_a_plain_english_no_beats_an_older_yes(self):
        for no in ('No.', 'no', 'Nope, leave it', 'No, the other one first'):
            self.assertIsNone(self.yes(no, 'send it to Petr'), no)
        self.assertEqual(self.yes('no tak to pošli'), 'no tak to pošli')  # Czech "well, send it then"

    def test_a_message_with_a_unicode_line_separator_is_still_read(self):
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
            f.write(user('send it') + '\n' + user('pasted\u2028text: do not send') + '\n')
        self.addCleanup(os.unlink, f.name)
        cli = load_cli()
        self.assertEqual([t for t, _ in cli.his_words(f.name)], ['pasted\u2028text: do not send', 'send it'])
        self.assertIsNone(cli.chat_yes(f.name, 'send'))


class WindowsPipesTest(unittest.TestCase):
    """A Windows pipe is cp1252: the hooks read and answer in UTF-8 whatever the console's encoding is."""

    def test_the_gate_denies_a_send_with_a_question_mark_emoji_in_it(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        ev = {'tool_name': 'Bash', 'session_id': 's1', 'cwd': home.name,
              'tool_input': {'command': 'mail -s "❓ Příští týden" petr@example.com < body.txt'}}
        env = {**os.environ, 'HOME': home.name, 'USERPROFILE': home.name, 'GATE_MODE': 'enforce',
               'TASKS_URL': 'http://127.0.0.1:9', 'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'}
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'client', 'tasks'), 'hook-gate'], env=env, timeout=60,
                           input=json.dumps(ev, ensure_ascii=False).encode(), capture_output=True, check=False)
        out = json.loads(r.stdout.decode('utf-8'))['hookSpecificOutput']
        self.assertEqual((r.returncode, out['permissionDecision']), (0, 'deny'))


class WritesTest(unittest.TestCase):
    """What a command reports is what the hub holds."""

    def test_a_withdraw_he_answered_first_fails_and_says_his_answer(self):
        got = run(load_cli(), ['withdraw', '41', '-m', 'moot'],
                  {'/api/questions/41/withdraw': {**QUESTION, 'status': 'answered', 'answer': 'Lighthouse'}})
        self.assertIn('not withdrawn, he already answered', got['exit'])
        self.assertIn('Lighthouse', got['exit'])

    def test_a_filed_task_whose_link_failed_says_it_is_filed(self):
        got = run(load_cli(), ['add', 'Ship it'], {'/api/tasks/7/sessions': SystemExit('tasks: hub unreachable')})
        self.assertIn("#7 is filed, don't add it again", got['exit'])
        self.assertIn('tasks link 7', got['exit'])

    def test_a_result_from_stdin_is_noted_not_a_dash(self):
        got = run(load_cli(), ['done', '7', '-m', '-'], {})
        self.assertEqual(got['requests'][0][1]['text'], 'from stdin')

    def test_the_last_step_is_not_sent_to_a_step_after_it(self):
        cli = load_cli()
        last = cli.his_step_left({**TASK, 'step': 2})
        self.assertNotIn('tasks step 7 3', last)
        self.assertIn('tasks done 7', last)
        self.assertIn('tasks step 7 2', cli.his_step_left({**TASK, 'step': 1, 'plan': TASK['plan'][::-1]}))


class WordingTest(unittest.TestCase):
    def test_a_heading_that_only_contains_a_progress_word_is_filed(self):
        cli = load_cli()
        for body in ('## Swipe gestures', '## Abandoned carts', '## Platba v hotovosti', '## Goal: unblocked signups'):
            cli.guard_progress({'body': body})  # no SystemExit
        for body in ('## Done', '## What is DONE so far', '## Hotovo', '## ⏳ waiting', 'WIP: half of it', '✅ shipped'):
            with self.subTest(body), self.assertRaises(SystemExit):
                cli.guard_progress({'body': body})

    def test_a_name_with_underscores_reads_whole_on_a_card(self):
        cli = load_cli()
        self.assertEqual(cli.plain('✅ **Fixed** `hub_now` in _tasks_cli_ and __twice__'),
                         '✅ Fixed hub_now in tasks_cli and twice')

    def test_czech_filler_words_match_no_task(self):
        self.assertEqual(load_cli().words('Udělej to, protože když není'), set())

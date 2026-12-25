"""The session hooks' catch-alls (client/tasks): a helper that breaks never holds the session, and it never breaks
silently either: each catch writes one stderr line and the hook goes on as if the helper had found nothing."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from test_tasks_cli import load_cli


class HookCatchAlls(unittest.TestCase):
    def setUp(self):
        self.cli = load_cli()
        self.cli.NAMES_DIR = tempfile.mkdtemp()
        home = tempfile.TemporaryDirectory()  # the hooks' cache files never touch the real home
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {'HOME': home.name, 'USERPROFILE': home.name})
        patch.start()
        self.addCleanup(patch.stop)

    def run_quiet(self, fn, *a, **k):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = fn(*a, **k)
        return got, out.getvalue(), err.getvalue()

    def test_a_broken_answered_box_check_logs_and_the_other_checks_go_on(self):
        check = self.cli._StopCheck({'transcript_path': None}, 's1', 'Plain reply.')
        with mock.patch.object(self.cli, 'stale_box', side_effect=RuntimeError('boom')), \
                mock.patch.object(self.cli, 'unshown_question', return_value=None), \
                mock.patch.object(check, 'plan_block', return_value=False) as plan, \
                mock.patch.object(check, 'offer_block', return_value=False):
            _, out, err = self.run_quiet(check.run)
        self.assertEqual(out, '')  # nothing blocked
        plan.assert_called_once()  # the checks after it still ran
        self.assertIn('tasks hook-stop: answered-box check skipped: boom', err)

    def test_a_broken_unshown_question_check_logs_and_adds_no_note(self):
        check = self.cli._StopCheck({'transcript_path': None}, 's1', 'Plain reply.')
        with mock.patch.object(self.cli, 'unshown_question', side_effect=RuntimeError('boom')):
            note, out, err = self.run_quiet(check.unshown_note)
        self.assertEqual((note, out), ('', ''))
        self.assertIn('tasks hook-stop: unshown-question check skipped: boom', err)

    def test_a_broken_task_title_logs_and_the_name_comes_from_the_prompts(self):
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
            f.write(json.dumps({'type': 'user', 'cwd': '/x/beacon', 'message': {'content': 'Fix the login'}}) + '\n')
        self.addCleanup(os.unlink, f.name)
        with mock.patch.object(self.cli, 'task_name', side_effect=RuntimeError('boom')), \
                mock.patch.object(self.cli, 'name_budget', return_value=True), \
                mock.patch.object(self.cli, 'ask_haiku_name', return_value='Login fix'):
            _, _, err = self.run_quiet(self.cli.name_session, 's1', f.name)
        self.assertEqual(self.cli.log_titles(f.name), ['Login fix'])
        self.assertIn('tasks hook-name: task title not read: boom', err)

    def test_an_unreadable_log_still_posts_the_card_without_a_title(self):
        sent = []
        ev = {'session_id': 's1', 'transcript_path': '/nowhere.jsonl', 'cwd': '/x/beacon'}
        with mock.patch.object(self.cli, '_ending_wanted', return_value=True), \
                mock.patch.object(self.cli, 'last_box', return_value=None), \
                mock.patch.object(self.cli, 'ending_of', return_value=('✅ Done', '', [])), \
                mock.patch.object(self.cli, 'log_titles', side_effect=RuntimeError('boom')), \
                mock.patch.object(self.cli, 'retry_ending_later') as later, \
                mock.patch.object(self.cli, 'quick', side_effect=lambda path, body, **k: sent.append(body)):
            _, _, err = self.run_quiet(self.cli.post_ending, ev, '✅ Done')
        self.assertEqual(len(sent), 1)
        self.assertIsNone(sent[0]['title'])
        later.assert_not_called()
        self.assertIn('tasks hook-stop: session title not read: boom', err)

    def test_background_naming_writes_its_errors_to_a_log_not_nowhere(self):
        started = []
        with mock.patch.object(self.cli.subprocess, 'Popen', side_effect=lambda *a, **k: started.append(k)):
            self.cli._start_naming('s1', '/x.jsonl')
        self.assertEqual(started[0]['stderr'].name, os.path.join(self.cli.NAMES_DIR, '.naming.log'))
        self.assertTrue(started[0]['stderr'].closed)  # the child holds its own copy; ours is not leaked

    def test_an_unopenable_naming_log_still_starts_the_naming(self):
        os.mkdir(os.path.join(self.cli.NAMES_DIR, '.naming.log'))  # a directory: open() fails
        started = []
        with mock.patch.object(self.cli.subprocess, 'Popen', side_effect=lambda *a, **k: started.append(k)):
            self.cli._start_naming('s1', '/x.jsonl')
        self.assertEqual(started[0]['stderr'], self.cli.subprocess.DEVNULL)

    def test_the_naming_log_starts_over_once_it_is_big(self):
        log = os.path.join(self.cli.NAMES_DIR, '.naming.log')
        with open(log, 'w', encoding='utf-8') as f:
            f.write('x' * (self.cli.NAMING_LOG_MAX + 1))
        with self.cli._naming_log() as f:
            f.write('new\n')
        with open(log, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'new\n')


def user(content):
    return {'type': 'user', 'message': {'content': content}}


def bash(call, command):
    return {'type': 'assistant', 'message': {'content': [
        {'type': 'tool_use', 'id': call, 'name': 'Bash', 'input': {'command': command}}]}}


def result(call, text):
    return user([{'type': 'tool_result', 'tool_use_id': call, 'content': text}])


class HookCase(unittest.TestCase):
    """The hooks against a stubbed hub, in a home of their own."""

    def setUp(self):
        self.cli = load_cli()
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        for patch in (mock.patch.dict(os.environ, {'HOME': self.home.name, 'USERPROFILE': self.home.name,
                                                   'TASKS_HOOKS': '1', 'BEACON_AGENT': '0'}),
                      mock.patch.object(self.cli, 'manual_here', return_value=False),
                      mock.patch.object(self.cli, 'project_of', return_value='beacon')):
            patch.start()
            self.addCleanup(patch.stop)

    def log(self, *lines):
        path = os.path.join(self.home.name, 't.jsonl')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in lines))
        return path


class TaskCommandsThisTurn(HookCase):
    def ran(self, command, text='ok', pattern=None):
        path = self.log(user('go'), bash('t1', command), result('t1', text))
        return self.cli.task_touched_this_turn(path, pattern or self.cli.TASK_CMD)

    def test_every_way_an_agent_really_runs_it_counts(self):
        for cmd in ('tasks note 5 "x"', 'cd /x && tasks note 5 "x"', 'TASKS_URL=http://h tasks note 5 "x"',
                    'timeout 60 tasks note 5 "x"', 'if true; then tasks note 5 "x"; fi', 'cat n.md | tasks note 5 -'):
            self.assertTrue(self.ran(cmd), cmd)
        self.assertFalse(self.ran('echo "run tasks note 5"'))

    def test_decide_asks_and_an_idea_writes_down_what_is_left(self):
        self.assertTrue(self.ran('tasks decide "Which?" -o a', pattern=self.cli.ASK_CMD))
        self.assertTrue(self.ran('tasks idea "Later"', pattern=self.cli.LEFT_CMD))

    def test_a_refused_ask_is_not_asked(self):
        refused = 'Exit code 1\ntasks: refused: "look" means he has to look at or try something to decide'
        self.assertFalse(self.ran('tasks ask "Look ok?" -o Yes', refused, self.cli.ASK_CMD))
        self.assertFalse(self.ran('tasks ask "Ok?" --nope', [{'type': 'text', 'text': 'tasks ask: error: no --nope'}],
                                  self.cli.ASK_CMD))
        self.assertTrue(self.ran('tasks ask "Ok?" -o Yes', 'tasks: hub busy (503), trying again in 1 s\n?5  Ok?',
                                 self.cli.ASK_CMD))
        self.assertTrue(self.ran('tasks note 5 "x"; tasks ask "Look?" -o Yes', refused))  # the note did land

    def test_another_commands_failure_is_not_the_notes(self):
        gone = 'tasks: no such task\nnoted on #5'
        self.assertTrue(self.ran('tasks show 99999; tasks note 5 "x"', gone))
        self.assertTrue(self.ran('tasks step 5 x; tasks note 5 "x"', 'tasks step: error: argument n: invalid int\nnoted on #5'))
        self.assertFalse(self.ran('tasks note 99999 "x"', gone.split('\n')[0]))
        self.assertFalse(self.ran('tasks show 5; tasks ask "Look?" -o Yes', '#5  T\ntasks: refused: "look" means he has to',
                                  self.cli.ASK_CMD))  # a read is never refused: it was the ask

    def test_a_task_filed_without_its_link_is_filed(self):
        from test_tasks_cli import run
        got = run(self.cli, ['add', 'Ship it'], {'/api/tasks/7/sessions': SystemExit('tasks: hub unreachable')})
        self.assertTrue(self.ran('tasks add "Ship it"', 'Exit code 1\n' + got['exit']))


class ReplyWords(HookCase):
    def test_a_promise_with_a_curly_apostrophe_is_a_promise(self):
        self.assertTrue(self.cli.offers_work('Fine.\n\nI\u2019ll fix the footer too.'))

    def test_quoted_and_fenced_words_promise_nothing(self):
        self.assertFalse(self.cli.offers_work('The card says \u201cI will pay later\u201d.'))
        self.assertFalse(self.cli.offers_work('Its log:\n```\nran `date` and I will retry\n```\nAll fine.'))

    def test_a_czech_report_is_not_a_plan_for_him(self):
        report = '✅ Hotovo\n- Vytvořená stránka\n- Nastavil jsem DNS\n- Zapnuté zálohy\n- Nastavení je v repu'
        self.assertEqual(self.cli.hands_plan(report), 0)
        plan = '1. Otevři nastavení\n2. Klikni na Uložit\n3. Zapni zálohy\n4. Pošli mi kód\n5. Stáhněte aplikaci'
        self.assertEqual(self.cli.hands_plan(plan), 5)


class DoneReply(HookCase):
    def blocked(self, *linked):
        check = self.cli._StopCheck({'transcript_path': None}, 's1', '✅ Done')
        out = io.StringIO()
        with mock.patch.object(check, 'linked_tasks', return_value=list(linked)), contextlib.redirect_stdout(out):
            check.open_tasks_block()
        return out.getvalue()

    def test_only_a_task_left_open_sends_it_back(self):
        task = {'id': 5, 'title': 'T', 'status': 'doing', 'tags': []}
        self.assertIn('#5', self.blocked(task))
        self.assertEqual(self.blocked({**task, 'id': 6, 'tags': ['awaiting-merge']}), '')  # closed, waits for its merge
        self.assertEqual(self.blocked({**task, 'id': 7, 'status': 'todo', 'tags': ['auto']}), '')  # an idea, no task

    def test_the_hubs_own_ending_card_is_no_unshown_question(self):
        path = self.log({'type': 'assistant', 'timestamp': '2026-12-01T10:00:00Z', 'message': {'content': [
            {'type': 'tool_use', 'name': self.cli.BOX_TOOL, 'input': {'recap': 'r'}}]}})
        q = {'id': 3, 'question': 'Shipped, look?', 'kind': 'ending', 'session_id': 'Claude Code:s1', 'options': []}
        with mock.patch.object(self.cli, 'quick', return_value={'questions': [q]}):
            self.assertIsNone(self.cli.unshown_question(path, 's1'))
        with mock.patch.object(self.cli, 'quick', return_value={'questions': [q, {**q, 'id': 4, 'kind': 'design'}]}):
            self.assertEqual(self.cli.unshown_question(path, 's1')['id'], 4)


class BoxAnswer(HookCase):
    def test_a_page_answer_is_handed_to_the_chat_once(self):
        self.cli._write_box('s1', 9, ['Yes', 'No'])
        q = {'id': 9, 'question': 'Ship it?', 'status': 'answered', 'answer': 'Yes', 'answered_via': 'page', 'kind': 'next-step',
             'session_id': 'Claude Code:s1', 'answered_at': self.cli.time.time() - 60, 'applied_at': None}

        def hub(path, body=None, timeout=3):
            if path.endswith('/claim'):
                q.update(applied_at=1.0, taken_by=body['by'])
                return {'won': True}
            return dict(q) if path == '/api/questions/9' else {'questions': [dict(q)]}
        with mock.patch.object(self.cli, 'quick', side_effect=hub):
            news = self.cli._answers_news('s1', 'go on')
        self.assertEqual(news.count('?9'), 1, news)

    def test_a_claim_that_landed_but_timed_out_still_hands_the_answer_in(self):
        self.cli._write_box('s1', 9, ['Yes', 'No'])
        q = {'id': 9, 'question': 'Ship it?', 'status': 'answered', 'answer': 'Yes', 'answered_via': 'page', 'kind': 'next-step',
             'session_id': 'Claude Code:s1', 'answered_at': self.cli.time.time() - 60, 'applied_at': None}

        def hub(path, body=None, timeout=3):
            if path.endswith('/claim'):
                q.update(applied_at=1.0, taken_by=body['by'])
                raise TimeoutError('timed out')
            return dict(q) if path == '/api/questions/9' else {'questions': [dict(q)]}
        with mock.patch.object(self.cli, 'quick', side_effect=hub):
            news = [self.cli._answers_news('s1', 'go on') for _ in range(2)]
        self.assertIn('?9 answered: Yes', news[0])
        self.assertEqual(news[1], '')  # handed in once


if __name__ == '__main__':
    unittest.main()

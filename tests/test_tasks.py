"""Tasks: the store, the API and the ClickUp import mapping."""
import datetime
import json
import os
import re
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'hub'), os.path.join(ROOT, 'scripts')]

from store import Store  # noqa: E402
from tasks import Tasks, split_paste  # noqa: E402
from questions import Questions  # noqa: E402

DAY = 86400


class TasksStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def today(self, days=0):
        return (datetime.datetime.now(self.store.tz).date() + datetime.timedelta(days=days)).isoformat()

    def test_a_title_is_enough(self):
        t = self.tasks.create({'title': 'koupit stebla'})
        self.assertEqual((t['project'], t['status'], t['priority'], t['due'], t['tags'], t['body']),
                         ('personal', 'todo', None, None, [], ''))
        self.assertIsInstance(t['id'], int)

    def test_a_paste_splits_into_title_and_body(self):
        self.assertEqual(split_paste('Fix login\n\nSteps:\n1. run it'), ('Fix login', 'Steps:\n1. run it'))
        long = 'Create a task to look at the new pricing page and compare it with the old one. ' * 8
        title, body = split_paste(long.strip())
        self.assertEqual(title, 'Create a task to look at the new pricing page and compare it with the old one.')
        self.assertTrue(body.startswith('Create a task'))  # nothing dictated is lost
        title, _ = split_paste('x' * 300)
        self.assertLessEqual(len(title), 120)
        t = self.tasks.create({'body': 'Call Dominik\nabout the invoice'})
        self.assertEqual((t['title'], t['body']), ('Call Dominik', 'about the invoice'))

    def test_bad_fields_name_themselves(self):
        for fields, name in (({'title': 'x', 'status': 'open'}, 'status'), ({'title': 'x', 'priority': 7}, 'priority'),
                             ({'title': 'x', 'due': 'tomorrow'}, 'due'), ({'title': ' '}, 'title'),
                             ({'title': 'x', 'tags': 'claude'}, 'tags')):
            with self.assertRaises(ValueError) as e:
                self.tasks.create(fields)
            self.assertTrue(str(e.exception).startswith(name), e.exception)

    def test_a_long_title_edit_keeps_the_body(self):
        t = self.tasks.create({'title': 'Short', 'body': 'the runbook'})
        got = self.tasks.update(t['id'], {'title': 'New title\nwith a second line'})
        self.assertEqual((got['title'], got['body']), ('New title', 'with a second line\n\nthe runbook'))
        got = self.tasks.update(t['id'], {'title': 'Plain rename'})
        self.assertEqual((got['title'], got['body']), ('Plain rename', 'with a second line\n\nthe runbook'))
        got = self.tasks.update(t['id'], {'title': 'Both', 'body': 'a new runbook'})
        self.assertEqual((got['title'], got['body']), ('Both', 'a new runbook'))

    def test_done_stamps_closed_and_reopening_clears_it(self):
        t = self.tasks.create({'title': 'x'})
        done = self.tasks.update(t['id'], {'status': 'done'})
        self.assertIsNotNone(done['closed_at'])
        self.assertIsNone(self.tasks.update(t['id'], {'status': 'todo'})['closed_at'])
        self.assertIsNone(self.tasks.update(999, {'status': 'done'}))

    def test_of_many_claims_at_once_one_wins(self):
        tid, won = self.tasks.create({'title': 'x'})['id'], []
        gate = threading.Barrier(8)
        def claim(i):
            gate.wait()
            try:
                self.tasks.update(tid, {'status': 'doing', 'if_status': 'todo'})
                won.append(i)
            except ValueError as e:
                self.assertIn('if_status', str(e))
        threads = [threading.Thread(target=claim, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(won), self.tasks.get(tid)['status']), (1, 'doing'))
        self.tasks.update(tid, {'status': 'todo'})  # a plain change asks for nothing
        self.assertEqual(self.tasks.get(tid)['status'], 'todo')

    def test_the_same_claim_sent_again_is_still_its_own(self):
        tid = self.tasks.create({'title': 'x'})['id']
        mine = {'status': 'doing', 'if_status': 'todo', 'claim': 'Claude Code:a'}
        self.tasks.update(tid, mine)
        self.assertEqual(self.tasks.update(tid, mine)['status'], 'doing')  # the first answer was lost on the way
        with self.assertRaises(ValueError):
            self.tasks.update(tid, dict(mine, claim='Claude Code:b'))
        self.tasks.update(tid, {'status': 'done'})
        with self.assertRaises(ValueError):  # over since: not its own any more
            self.tasks.update(tid, mine)

    def test_a_session_that_claims_its_task_again_is_its_newest(self):
        tid = self.tasks.create({'title': 'x'})['id']
        mine = {'status': 'doing', 'if_status': 'todo', 'claim': 'Claude Code:a'}
        self.tasks.update(tid, mine)
        self.tasks.link(tid, 'Claude Code:b')
        self.tasks.update(tid, {'status': 'todo'})
        self.tasks.update(tid, mine)
        self.assertEqual([x['session_id'] for x in self.tasks.get(tid)['sessions']], ['Claude Code:b', 'Claude Code:a'])

    def test_the_list_is_open_tasks_with_newest_activity_first(self):
        a = self.tasks.create({'title': 'a'})
        self.tasks.create({'title': 'b'})
        c = self.tasks.create({'title': 'c'})
        self.tasks.update(c['id'], {'status': 'dropped'})
        self.tasks.update(a['id'], {'priority': 2})
        self.assertEqual([t['title'] for t in self.tasks.list()], ['a', 'b'])
        self.assertEqual([t['title'] for t in self.tasks.list(status='all')][:1], ['a'])
        self.assertEqual([t['title'] for t in self.tasks.list(status='dropped')], ['c'])

    def test_due_today_includes_overdue_in_prague_time(self):
        self.tasks.create({'title': 'late', 'due': self.today(-3)})
        self.tasks.create({'title': 'now', 'due': self.today() + 'T23:30'})
        self.tasks.create({'title': 'later', 'due': self.today(2)})
        self.tasks.create({'title': 'never'})
        self.assertEqual(sorted(t['title'] for t in self.tasks.list(due='today')), ['late', 'now'])

    def test_stale_means_open_and_untouched_for_two_weeks(self):
        old = self.tasks.create({'title': 'old', 'updated_at': time.time() - 20 * DAY})
        self.tasks.create({'title': 'fresh'})
        gone = self.tasks.create({'title': 'gone', 'updated_at': time.time() - 20 * DAY})
        self.tasks.update(gone['id'], {'status': 'done'})
        self.assertEqual([t['title'] for t in self.tasks.list(stale=True)], ['old'])
        self.tasks.update(old['id'], {})  # "keep" touches it
        self.assertEqual(self.tasks.list(stale=True), [])

    def test_a_task_planned_ahead_is_never_stale(self):
        days = {'no day': None, 'late': self.today(-3), 'due now': self.today() + 'T23:30', 'planned': self.today(20)}
        for title, due in days.items():
            self.tasks.create({'title': title, 'due': due, 'updated_at': time.time() - 30 * DAY})
        self.assertEqual(sorted(t['title'] for t in self.tasks.list(stale=True)), ['late', 'no day'])

    def test_search_reads_title_and_body(self):
        self.tasks.create({'title': 'Invoice', 'body': 'send to Dominik'})
        self.tasks.create({'title': 'Other'})
        self.assertEqual([t['title'] for t in self.tasks.list(q='dominik')], ['Invoice'])
        self.assertEqual([t['title'] for t in self.tasks.list(q='INVO')], ['Invoice'])

    def test_one_source_is_one_task(self):
        a = self.tasks.create({'title': 'x', 'source': 'clickup:abc'})
        b = self.tasks.create({'title': 'x again', 'source': 'clickup:abc'})
        self.assertEqual(a['id'], b['id'])
        self.assertEqual(len(self.tasks.list(status='all')), 1)

    def test_comments_and_sessions_come_with_the_task(self):
        t = self.tasks.create({'title': 'x', 'project': 'clean-the-snow'})
        self.tasks.comment(t['id'], '✅ Saved in Studio', author='Claude Code')
        self.tasks.link(t['id'], 'Claude Code:bcab5cd8')
        self.tasks.link(t['id'], 'Claude Code:bcab5cd8')
        got = self.tasks.get(t['id'])
        self.assertEqual([c['text'] for c in got['comments']], ['✅ Saved in Studio'])
        self.assertEqual([s['session_id'] for s in got['sessions']], ['Claude Code:bcab5cd8'])
        self.assertIsNone(self.tasks.comment(999, 'x'))
        with self.assertRaises(ValueError):
            self.tasks.comment(t['id'], '  ')

    def test_closing_every_task_a_session_filed_ends_its_wait(self):
        now = time.time()
        snap = {'scanned_at': now, 'sessions': [
            {'agent': 'Claude Code', 'id': s, 'state': 'waiting', 'last': now - 60, 'project': 'demo'}
            for s in ('asked', 'half', 'old', 'plain')]}
        self.store.ingest('mac', [], 2, {}, snap)
        a = self.tasks.create({'title': 'Save Studio'})
        b1 = self.tasks.create({'title': 'Merge PR'})
        b2 = self.tasks.create({'title': 'Reply to Dominik'})
        c = self.tasks.create({'title': 'ancient'})
        self.tasks.link(a['id'], 'Claude Code:asked')
        self.tasks.link(b1['id'], 'Claude Code:half')
        self.tasks.link(b2['id'], 'Claude Code:half')
        self.tasks.link(c['id'], 'Claude Code:old')
        with self.store.connect() as con:  # filed long before that session's latest reply
            con.execute("UPDATE task_sessions SET linked_at = ? WHERE session_id = 'Claude Code:old'", (now - 86400,))
        for t in (a, b1, c):
            self.tasks.update(t['id'], {'status': 'done'})
        got = {x['id'].split(':')[1]: x['state'] for x in self.store.live_now()['machines'][0]['sessions']}
        self.assertEqual(got, {'asked': 'done', 'half': 'waiting', 'old': 'waiting', 'plain': 'waiting'})
        self.assertNotIn('Claude Code:asked', [x['id'] for x in self.store.live()])  # not "running"

    def test_projects_count_open_tasks(self):
        self.tasks.create({'title': 'a', 'project': 'clean-the-snow'})
        self.tasks.create({'title': 'b', 'project': 'clean-the-snow'})
        d = self.tasks.create({'title': 'c', 'project': 'weddings'})
        self.tasks.update(d['id'], {'status': 'done'})
        self.assertEqual(self.tasks.projects(), [{'project': 'clean-the-snow', 'open': 2}, {'project': 'weddings', 'open': 0}])

    def test_flow_counts_new_and_done_per_local_day(self):
        def noon(days):
            return datetime.datetime.combine(datetime.date.fromisoformat(self.today(days)), datetime.time(12),
                                             tzinfo=self.store.tz).timestamp()
        old = self.tasks.create({'title': 'filed long ago', 'created_at': noon(-30)})
        self.tasks.create({'title': 'filed three days ago', 'created_at': noon(-3)})
        gone = self.tasks.create({'title': 'filed and dropped today'})
        self.tasks.update(gone['id'], {'status': 'dropped'})  # filed today, but a drop is not work done
        self.tasks.update(old['id'], {'status': 'done'})        # done today, filed outside the window
        days = self.tasks.flow(14)
        self.assertEqual(len(days), 14)
        self.assertEqual(days[-1], {'day': self.today(), 'new': 1, 'done': 1})
        self.assertEqual(days[-4], {'day': self.today(-3), 'new': 1, 'done': 0})
        self.assertEqual(sum(d['new'] for d in days), 2)
        self.assertEqual(len(self.tasks.flow(500)), 90)  # capped


class ProjectColorsTest(unittest.TestCase):
    def test_pages_get_each_projects_one_colour_without_the_note(self):
        import settings
        colors = settings.browser()['project_colors']
        self.assertNotIn('_about', colors)
        palette = {'cyan', 'violet', 'pink', 'yellow', 'blue', 'green', 'orange', 'lime', 'teal', 'sky', 'rose'}
        self.assertTrue(colors and set(colors.values()) <= palette, colors)
        with open(os.path.join(ROOT, 'web', 'tokens.css'), encoding='utf-8') as f:
            tokens = f.read()
        for name in palette:  # names.js PALETTE: each name is a colour token
            self.assertIn(f'--{name}:', tokens)


class LiveHub:
    """A real hub server on a free port, with a temporary database. tailscaled is faked: OWNER_IP is the
    owner's phone, SERVER_IP one of his tagged servers, any other address is unknown to it."""
    OWNER = 'me@example.com'
    OWNER_IP, SERVER_IP = '100.100.1.1', '100.100.2.2'

    def setUp(self):
        import server
        from http.server import ThreadingHTTPServer
        self.server = server
        self.tmp = tempfile.TemporaryDirectory()
        server.Handler.store = Store(os.path.join(self.tmp.name, 'u.db'))
        server.Handler.tasks = Tasks(server.Handler.store)
        server.Handler.questions = Questions(server.Handler.store, server.Handler.tasks)
        self.saved = (server.TASKS_OWNER, server.TASKS_TOKEN, server.Handler.whois)
        server.TASKS_OWNER, server.TASKS_TOKEN = self.OWNER, 'tok'
        from whois import Caller
        devices = {self.OWNER_IP: Caller(self.OWNER, False), self.SERVER_IP: Caller('tagged-devices', True)}
        server.Handler.whois = staticmethod(devices.get)
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, args=(0.01,), daemon=True).start()
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}'

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.server.TASKS_OWNER, self.server.TASKS_TOKEN, self.server.Handler.whois = self.saved
        self.tmp.cleanup()

    def call(self, path, body=None, headers=None, raw=None):
        headers = dict(headers or {})
        if body is not None:
            headers.setdefault('Content-Type', 'application/json')
        req = urllib.request.Request(self.base + path, headers=headers,
                                     data=raw if raw is not None else None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if r.headers.get('Content-Type') == 'application/json' else raw)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def me(self):
        """What `tailscale serve` sends for a request from his phone."""
        return {'X-Forwarded-For': self.OWNER_IP}


class TasksServerTest(LiveHub, unittest.TestCase):

    def test_one_task_says_its_next_step_like_the_list_does(self):
        body = '## Goal\nx\n## Steps\n1. 👤 Owner: pick the photo\n2. 🤖 crop it\n## Done-test\nok'
        made = self.call('/api/tasks', {'title': 'a photo', 'body': body}, self.me())[1]
        path = f"/api/tasks/{made['id']}"
        listed = self.call('/api/tasks?brief=1')[1]['tasks'][0]['next_step']
        self.assertTrue(listed['mine'])
        saved = self.call(path, {'priority': 2}, self.me())[1]
        self.assertEqual([t.get('next_step') for t in (made, self.call(path)[1], saved)], [listed] * 3)

    def test_a_brief_list_cuts_bodies_and_keeps_the_done_test_flag(self):
        body = 'x' * 900 + '\n## Done-test\nit works'
        self.assertEqual(self.call('/api/tasks', {'title': 'long one', 'body': body}, self.me())[0], 201)
        _, full = self.call('/api/tasks')
        _, short = self.call('/api/tasks?brief=1')
        self.assertEqual(full['tasks'][0]['body'], body)
        self.assertEqual(len(short['tasks'][0]['body']), 320)
        self.assertTrue(short['tasks'][0]['has_done_test'])
        row = self.call('/api/tasks?brief=rows')[1]['tasks'][0]
        self.assertEqual((row['title'], {'body', 'sessions', 'last_note'} & set(row)), ('long one', set()))

    def test_writes_need_the_owner_or_the_token(self):
        self.assertEqual(self.call('/api/tasks', {'title': 'x'})[0], 401)
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, {'Tailscale-User-Login': 'guest@x.com'})[0], 401)
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, {'Authorization': 'Bearer nope'})[0], 401)
        code, t = self.call('/api/tasks', {'title': 'mine'}, self.me())
        self.assertEqual((code, t['title']), (201, 'mine'))
        self.assertEqual(self.call('/api/tasks', {'title': 'agent', 'body': '## Goal\nx\n## Done-test\ny\n## Steps\n1. z'}, {'Authorization': 'Bearer tok'})[0], 201)

    def test_an_agent_files_an_idea_in_one_line_but_a_task_needs_its_plan(self):
        tok = {'Authorization': 'Bearer tok'}
        self.assertEqual(self.call('/api/tasks', {'title': 'Try a dark mode', 'body': 'why'}, tok)[0], 400)
        code, t = self.call('/api/tasks', {'title': 'Try a dark mode', 'body': 'why', 'tags': ['auto']}, tok)
        self.assertEqual((code, t['tags']), (201, ['auto']))
        self.assertEqual(self.call('/api/tasks', {'title': 'Try (a) dark mode', 'tags': ['auto']}, tok)[0], 400)

    def test_only_his_own_device_signs_as_him(self):
        """A note or task under his name answers its task's open cards: an agent's token never signs with it."""
        OWNER_ID = sys.modules['settings'].OWNER_ID  # loaded by the hub modules above, from config.example.json
        tok = {'Authorization': 'Bearer tok'}
        dt = '## Goal\nx\n## Done-test\ny\n## Steps\n1. z'
        _, t = self.call('/api/tasks', {'title': 'mine'}, self.me())
        notes, ask = f"/api/tasks/{t['id']}/comments", {'question': 'Ship it?', 'options': ['Yes']}
        for owner in (OWNER_ID, f' {OWNER_ID.upper()} '):
            self.assertEqual(self.call(notes, {'text': 'merge', 'author': owner}, tok)[0], 403)
            self.assertEqual(self.call('/api/tasks', {'title': 'Ship it', 'body': dt, 'author': owner}, tok)[0], 403)
            self.assertEqual(self.call('/api/questions', dict(ask, author=owner), tok)[0], 403)
            self.assertEqual(self.call('/api/questions', dict(ask, asked_by=owner), tok)[0], 403)
        for blank in ('', '  ', None):  # no name given: an agent's write is the agent's, never his
            self.assertEqual(self.call(notes, {'text': 'blank', 'author': blank}, tok)[0], 201)
        self.assertEqual(self.call(notes, {'text': 'started', 'author': 'Claude Code ab'}, tok)[0], 201)
        self.assertEqual(self.call(notes, {'text': 'ok'}, self.me())[0], 201)
        self.assertEqual([(c['author'], c['text']) for c in self.call(f"/api/tasks/{t['id']}")[1]['comments']],
                         [*[('agent', 'blank')] * 3, ('Claude Code ab', 'started'), (OWNER_ID, 'ok')])

    def test_another_site_cannot_write_with_his_login(self):
        me = self.me()
        # a no-cors fetch or a form: text/plain body, no preflight, his login attached by tailscale
        self.assertEqual(self.call('/api/tasks', raw=b'{"title":"x"}', headers=dict(me, **{'Content-Type': 'text/plain'}))[0], 403)
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, dict(me, Origin='https://evil.example'))[0], 403)
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, dict(me, **{'Sec-Fetch-Site': 'cross-site'}))[0], 403)
        host = self.base.split('//')[1]
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, dict(me, Origin=f'http://{host}', **{'Sec-Fetch-Site': 'same-origin'}))[0], 201)
        # agents with the token are not browsers
        self.assertEqual(self.call('/api/tasks', raw=b'{"title":"x","body":"## Goal\\nx\\n## Done-test\\ny\\n## Steps\\n1. z"}', headers={'Authorization': 'Bearer tok', 'Content-Type': 'application/json'})[0], 201)

    def test_the_auth_probe_says_who_may_write(self):
        self.assertEqual(self.call('/api/tasks/auth')[0], 401)
        self.assertEqual(self.call('/api/tasks/auth', headers={'Authorization': 'Bearer tok'}), (200, {'writer': 'agent'}))

    def test_no_owner_configured_means_no_header_writes(self):
        self.server.TASKS_OWNER = ''
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, {'Tailscale-User-Login': ''})[0], 401)

    def test_an_agent_title_is_a_plain_checkable_outcome(self):
        tok = {'Authorization': 'Bearer tok'}
        dt = '## Goal\nx\n## Done-test\n5 downloads.\n## Steps\n1. z'
        for bad in ('Sleep Like CEO: first strangers via a TikTok slideshow series (needs your OK)',
                    'Wedding mail: finish text, send tonight', 'Merge PR #7', 'Decide: keep or park'):
            code, err = self.call('/api/tasks', {'title': bad, 'body': dt}, tok)
            self.assertEqual(code, 400, bad)
        self.assertIn('Done-test', self.call('/api/tasks', {'title': 'Ship it'}, tok)[1]['error'])
        self.assertIn('Steps', self.call('/api/tasks', {'title': 'Ship it', 'body': '## Goal\nx\n## Done-test\ny'}, tok)[1]['error'])
        code, t = self.call('/api/tasks', {'title': 'Sleep Like CEO: 5 downloads from 3 TikTok slideshows', 'body': dt}, tok)
        self.assertEqual(code, 201)
        self.assertEqual(self.call(f"/api/tasks/{t['id']}", {'title': 'Do it tomorrow'}, tok)[0], 400)
        self.assertEqual(self.call(f"/api/tasks/{t['id']}", {'status': 'done'}, tok)[0], 200)
        # his own writes from the page are never checked
        self.assertEqual(self.call('/api/tasks', {'title': 'koupit stebla (zítra)'}, self.me())[0], 201)

    def test_the_task_api_round_trip(self):
        _, t = self.call('/api/tasks', {'title': 'Ship it', 'project': 'weddings', 'priority': 1}, self.me())
        code, err = self.call('/api/tasks', {'title': 'x', 'due': 'soon'}, self.me())
        self.assertEqual(code, 400)
        self.assertIn('due', err['error'])
        self.assertEqual(self.call(f"/api/tasks/{t['id']}", {'status': 'doing'}, self.me())[1]['status'], 'doing')
        self.assertEqual(self.call(f"/api/tasks/{t['id']}/comments", {'text': 'started'}, self.me())[0], 201)
        self.assertEqual(self.call(f"/api/tasks/{t['id']}/sessions", {'session_id': 'Claude Code:abc'}, self.me())[0], 201)
        code, got = self.call(f"/api/tasks/{t['id']}")
        self.assertEqual((code, got['status'], len(got['comments'])), (200, 'doing', 1))
        self.assertEqual(got['sessions'][0]['state'], None)  # not live anywhere
        self.assertEqual(self.call('/api/tasks?project=weddings')[1]['tasks'][0]['id'], t['id'])
        self.assertEqual(self.call('/api/tasks/projects')[1]['projects'], [{'project': 'weddings', 'open': 1}])
        self.assertEqual(self.call('/api/tasks/999')[0], 404)
        self.assertEqual(self.call('/api/tasks/999', {'status': 'done'}, self.me())[0], 404)

    def test_the_beacon_name_serves_the_task_app(self):
        _, page = self.call('/', headers={'Host': 'beacon.example.ts.net'})
        self.assertIn(b'tasks.js', page)
        self.assertIn(b'content="Beacon"', page)
        _, page = self.call('/', headers={'Host': 'usage'})
        self.assertNotIn(b'tasks.js', page)

    def test_every_name_serves_the_pages_as_they_are(self):
        web = os.path.join(os.path.dirname(self.server.__file__), '..', 'web')
        for host, path, rel in (('beacon', '/', 'tasks.html'), ('usage', '/', 'index.html'),
                                ('cloud:4829', '/', 'index.html'), ('beacon', '/new', 'tasks.html'),
                                # each page links the other two by path, on any name
                                ('beacon', '/usage', 'index.html'), ('usage', '/tasks', 'tasks.html'),
                                ('beacon', '/decisions', 'questions.html'), ('beacon', '/team', 'team.html')):
            _, page = self.call(path, headers={'Host': host})
            # as they are, apart from the versions on their CSS and JS links and the list of their modules (hub/assets.py)
            page = re.sub(rb'<script type="importmap">.*?</script>\s*|<link rel="modulepreload"[^>]*>\s*', b'', page)
            with open(os.path.join(web, rel), 'rb') as f:
                self.assertEqual(re.sub(rb'\?v=\w+"', b'"', page), re.sub(rb'\?v=\w+"', b'"', f.read()), f'{host}{path}')

    def test_the_list_says_when_the_agent_last_picked_a_task_up(self):
        tasks = self.server.Handler.tasks
        for i in range(6):
            tasks.create({'title': f't{i}', 'updated_at': 1000 + i})
        code, got = self.call('/api/tasks')
        self.assertEqual((code, got['agent_pickup']), (200, None))
        tasks.comment(3, '🤖 Picked up by the agent on devbox (session x)', author='task-agent', at=5000)
        tasks.comment(4, '🤖 Picked up by the agent on devbox (session y)', author='task-agent', at=7000)
        tasks.comment(5, '🤖 Picked up by the agent, said someone else', author='guest', at=9000)
        tasks.comment(5, 'A note that is no pickup', author='task-agent', at=9500)
        self.assertEqual(self.call('/api/tasks')[1]['agent_pickup'], 7000)
        self.assertEqual(self.call('/api/tasks?brief=1')[1]['agent_pickup'], 7000)

    def test_an_undo_can_put_a_task_back_without_touching_it(self):
        t = self.server.Handler.tasks.create({'title': 'old', 'updated_at': 1000})
        _, gone = self.call(f"/api/tasks/{t['id']}", {'status': 'dropped', 'touch': False}, self.me())
        self.assertEqual((gone['status'], gone['updated_at']), ('dropped', 1000))
        self.assertIsNotNone(gone['closed_at'])
        _, back = self.call(f"/api/tasks/{t['id']}", {'status': 'todo', 'touch': False}, self.me())
        self.assertEqual((back['status'], back['closed_at'], back['updated_at']), ('todo', None, 1000))  # still stale
        _, same = self.call(f"/api/tasks/{t['id']}", {'touch': False}, self.me())  # nothing to write
        self.assertEqual(same['updated_at'], 1000)
        _, kept = self.call(f"/api/tasks/{t['id']}", {}, self.me())  # "keep" still touches
        self.assertGreater(kept['updated_at'], 1000)


class TasksCliTest(LiveHub, unittest.TestCase):
    """The `tasks` command against a real hub: what an agent runs."""

    def run_cli(self, *argv):
        import contextlib
        import importlib.machinery
        import importlib.util
        import io
        loader = importlib.machinery.SourceFileLoader('tasks_cli', os.path.join(ROOT, 'client', 'tasks'))
        spec = importlib.util.spec_from_loader('tasks_cli', loader)
        cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cli)
        cli.URL = self.base
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(list(argv))
        return out.getvalue()

    def setUp(self):
        super().setUp()
        self.env = {k: os.environ.get(k) for k in ('TASKS_TOKEN', 'CLAUDE_CODE_SESSION_ID')}
        os.environ['TASKS_TOKEN'] = 'tok'
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'abc-123'

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def test_an_agent_files_works_and_closes_a_task(self):
        out = self.run_cli('add', 'Save Studio', '-p', 'clean-the-snow', '--priority', '1', '-t', 'claude', '-b', '## Goal\nx\n## Done-test\nIt works.\n## Steps\n1. y')
        self.assertTrue(out.startswith('#1  Save Studio  [clean-the-snow]  urgent  #claude'), out)
        t = self.server.Handler.tasks.get(1)
        self.assertEqual([s['session_id'] for s in t['sessions']], ['Claude Code:abc-123'])
        self.assertIn('Save Studio', self.run_cli('ls', '--claude'))
        self.run_cli('set', '1', 'due=2026-10-09', 'priority=')
        self.assertEqual((self.server.Handler.tasks.get(1)['due'], self.server.Handler.tasks.get(1)['priority']), ('2026-10-09', None))
        self.run_cli('done', '1', '-m', '✅ saved, version 41')
        t = self.server.Handler.tasks.get(1)
        self.assertEqual((t['status'], t['comments'][0]['text'], t['comments'][0]['author']),
                         ('done', '✅ saved, version 41', 'Claude Code abc-123'))
        self.assertEqual(self.run_cli('ls').strip(), 'nothing open')
        self.assertEqual(self.run_cli('auth').strip(), 'agent')

    def test_a_task_for_this_sessions_own_work_is_filed_doing(self):
        out = self.run_cli('add', 'Fix the sync', '--doing', '-b', '## Goal\nx\n## Done-test\nIt works.\n## Steps\n1. y')
        self.assertIn('doing', out)
        t = self.server.Handler.tasks.get(1)
        self.assertEqual((t['status'], [s['session_id'] for s in t['sessions']]), ('doing', ['Claude Code:abc-123']))

    def test_taking_a_task_links_the_session_doing_it(self):
        self.run_cli('add', 'Fix the sync', '--no-link', '-b', '## Goal\nx\n## Done-test\nIt works.\n## Steps\n1. y')
        self.run_cli('doing', '1')
        t = self.server.Handler.tasks.get(1)
        self.assertEqual((t['status'], [s['session_id'] for s in t['sessions']]), ('doing', ['Claude Code:abc-123']))

    def test_progress_goes_in_the_status_not_the_text(self):
        self.run_cli('add', 'Save Studio', '-p', 'x', '-b', '## Goal\nSaved.\n## Steps\n1. Open Studio, press Save.\n## Done-test\nVersion 41 exists.')
        for bad in ('body=## ✅ Done\nsaved', 'body=- [x] saved', 'title=DONE: Save Studio', 'body=⚠️ Partial: half'):
            with self.assertRaises(SystemExit) as e:
                self.run_cli('set', '1', bad)
            self.assertIn('refused', str(e.exception), bad)
        with self.assertRaises(SystemExit):
            self.run_cli('add', 'y', '-p', 'x', '-b', '✅ Done: already')
        self.run_cli('set', '1', 'status=done', 'body=## ✅ Done\nsaved')  # status in the same call: fine
        self.run_cli('set', '1', 'body=Everything is done once the PR lands.')  # a sentence, not a claim
        self.run_cli('set', '1', 'body=## Done-test\nversion 41 exists')  # the done-test heading the skill asks for
        self.run_cli('set', '1', 'body=## Done when\nversion 41 exists')
        self.assertEqual(self.server.Handler.tasks.get(1)['status'], 'done')

    def test_ls_hides_parked_unless_asked(self):
        self.run_cli('add', 'live one', '-p', 'x', '--due', '2026-01-01', '-b', '## Goal\nx\n## Done-test\nIt works.\n## Steps\n1. y')
        self.run_cli('add', 'set aside', '-p', 'x', '--due', '2026-01-01', '-t', 'parked', '-b', '## Goal\nx\n## Done-test\nIt works.\n## Steps\n1. y')
        self.assertNotIn('set aside', self.run_cli('ls', '--due', 'today'))
        self.assertIn('live one', self.run_cli('ls', '--due', 'today'))
        self.assertIn('set aside', self.run_cli('ls', '--parked'))

    def test_without_a_token_nothing_is_written(self):
        os.environ['TASKS_TOKEN'] = 'wrong'
        with self.assertRaises(SystemExit) as e:
            self.run_cli('add', 'x', '-p', 'personal')
        self.assertIn('not allowed', str(e.exception))


class TasksCliRetryTest(unittest.TestCase):
    """The client against a flaky hub: a restart or a blip is waited out, a dead hub is a clean exit."""

    def cli(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader('tasks_cli', os.path.join(ROOT, 'client', 'tasks'))
        spec = importlib.util.spec_from_loader('tasks_cli', loader)
        cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cli)
        cli.RETRY_WAITS = (0, 0, 0)
        return cli

    def flaky(self, codes):
        """A server answering with the given status codes in turn, then 200 {"ok": n}."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        seen = []

        class H(BaseHTTPRequestHandler):
            def answer(self):
                seen.append(self.command)
                code = codes[len(seen) - 1] if len(seen) <= len(codes) else 200
                body = json.dumps({'ok': len(seen)} if code == 200 else {'error': 'busy'}).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            do_GET = do_POST = answer

            def log_message(self, *a):
                pass
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return f'http://127.0.0.1:{httpd.server_address[1]}', seen

    def test_a_hub_restart_is_waited_out(self):
        cli = self.cli()
        cli.URL, seen = self.flaky([502, 503])
        self.assertEqual(cli.call('/api/tasks', auth=False), {'ok': 3})
        cli.URL, seen = self.flaky([502])
        self.assertEqual(cli.call('/api/tasks/1/comments', {'text': 'x'}, auth=False), {'ok': 2})  # the hub never saw it

    def test_a_dead_hub_is_a_clean_exit_after_the_retries(self):
        import socket
        cli = self.cli()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            cli.URL = f'http://127.0.0.1:{sock.getsockname()[1]}'  # bound, not listening: refused
        with self.assertRaises(SystemExit) as e:
            cli.call('/api/tasks', auth=False)
        self.assertIn('hub unreachable', str(e.exception))

    def test_a_server_error_says_so(self):
        cli = self.cli()
        cli.URL, seen = self.flaky([500])
        with self.assertRaises(SystemExit) as e:
            cli.call('/api/tasks', auth=False)
        self.assertIn('server error 500', str(e.exception))
        self.assertEqual(seen, ['GET'])  # a hub bug is not retried


if __name__ == '__main__':
    unittest.main()

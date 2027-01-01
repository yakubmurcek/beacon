"""The factory map (hub/factory.py, web/factory.json): every part has a lamp, a lamp is green only on a fresh sign, red
says what is wrong, a source that fails turns grey, and the words name things that are in the code."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT  # sets the example settings, never the box's own

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import endings
import factory
from questions import Questions
from store import Store
from tasks import PICKUP, Tasks
from ux import Ux

HOUR, DAY = 3600, 86400
VIA = {'hook', 'api', 'timer', 'channel', 'github', 'tap', 'none'}

with open(factory.WORDS, encoding='utf-8') as words:
    DOC = json.load(words)


class Jobs:
    """Stands in for hub/featuremap.py: job name -> [(status, online)]."""

    def __init__(self, stuck=0, **jobs):
        self.rows = {n.replace('_', '-'): [{'status': s, 'online': on, 'machine': 'box'} for s, on in rows]
                     for n, rows in jobs.items()}
        self.stuck = stuck

    def machine_list(self):
        return []

    def jobs(self, _machines):
        return self.rows

    def task_agent(self, _jobs, _now):
        return {'tasks': {'stuck': self.stuck, 'stuck_hours': 48}}

    def units(self):
        return ''


class Loose:
    def __init__(self, error=None, **counts):
        self.error, self.own_pr = error, []
        self.counts = {'stalled': 0, 'unmerged': 0, 'red': 0, 'no_path': 0, **counts}

    def view(self):
        return {'counts': self.counts, 'error': self.error, 'own_pr': self.own_pr}


class Endings:
    def __init__(self, missed=0):
        self.n = missed

    def missed(self, _hours, _most):
        return [{}] * self.n


class Machines:
    def __init__(self, ago=0, **state):
        self.state, self.ago = state, ago

    def gate(self):
        return self.state, time.time() - self.ago


class Journey:
    def __init__(self, state='on', now='Merges now', running=0):
        self.gate_now, self.n = {'state': state, 'now': now}, running

    def gate_state(self):
        return self.gate_now

    def running(self):
        return [{}] * self.n


class Down:
    """A source that fails whatever is asked of it."""

    def __getattr__(self, name):
        raise OSError('down')


class FactoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(os.path.join(tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.questions = Questions(self.store, self.tasks)
        endings.Endings(self.store)  # both make their tables
        Ux(self.store)
        self.now = time.time()

    def page(self, **sources):
        fine = {'featuremap': Jobs(task_agent_0=[('ok', True)], answer_dispatcher=[('ok', True)]), 'loose': Loose(),
                'endings': Endings(), 'journey': Journey(), 'machines': Machines(stopped=False, repos={})}
        return factory.Factory(self.store, self.tasks, self.questions, factory.Sources(**{**fine, **sources}))

    def parts(self, **sources):
        return self.page(**sources).view(self.now)['parts']

    def at(self, sql, *args):
        with self.store.connect() as con:
            con.execute(sql, args)

    def task(self, **more):
        made = self.tasks.create({'title': 'A new page for notes', 'project': 'demo',
                                  'body': '## Goal\nx\n\n## Done when\nx', **more})
        return (made or {})['id']

    def card(self, by):
        self.at('INSERT INTO questions (project, question, options, status, kind, asked_by, created_at, updated_at) '
                "VALUES ('demo', 'Which draft goes out?', '[]', 'open', 'question', ?, ?, ?)",
                by, self.now - HOUR, self.now - HOUR)
        with self.store.connect() as con:
            return con.execute('SELECT max(id) FROM questions').fetchone()[0]

    def note(self, author, text, ago=HOUR):
        tid = self.task()
        self.at('INSERT INTO task_comments (task_id, author, at, text) VALUES (?, ?, ?, ?)',
                tid, author, self.now - ago, text)
        return tid

    # ------------------------------------------------------------ the words

    def test_every_part_has_a_lamp_a_place_and_what_it_does(self):
        for pid, p in DOC['parts'].items():
            self.assertTrue(hasattr(factory.Reads, 'p_' + pid.replace('-', '_')), pid)
            self.assertTrue(p['what'], pid)
        for pid, p in self.parts().items():
            self.assertIn(p['lamp'], {'ok', 'bad', 'unknown', 'you'}, pid)
            self.assertTrue(p['now'], pid)
            self.assertTrue(p['place']['name'], pid)

    def test_every_line_says_how_and_joins_two_parts_of_its_flow(self):
        ids = {st['id'] for st in DOC['stages']}
        flows = [(ids, DOC['ring'])] + [({i for col in st['cols'] for i in col}, st['lines']) for st in DOC['stages']]
        for known, lines in flows:
            for e in lines:
                self.assertTrue(e['how'], e)
                self.assertIn(e['via'], VIA)
                self.assertLessEqual({e['from'], e['to']}, known)
        self.assertEqual(set(factory.HEART), ids)
        for st in DOC['stages']:
            self.assertIn(factory.HEART[st['id']], [i for col in st['cols'] for i in col])

    def test_every_number_says_what_it_counts(self):
        self.note(factory.DISPATCHER, '🤖 The session carried on after his answer ?1')
        for pid, p in self.parts().items():
            if p['n'] is not None and pid != 'copy':  # one count for woken and copied: said once, at `wakes`
                self.assertTrue(p.get('unit'), pid)
        self.assertEqual(2, self.parts(journey=Journey(running=2))['workers']['n'], 'those at work, not all there are')

    def test_what_the_words_claim_is_in_the_code(self):
        for pid, p in DOC['parts'].items():
            for path, text in p.get('proof', []):
                with open(os.path.join(ROOT, path), encoding='utf-8') as f:
                    self.assertIn(text, f.read(), f'{pid}: {path} no longer has it, so the map may be wrong')

    # ------------------------------------------------------------ the lamps

    def test_a_source_that_fails_turns_grey_never_green(self):
        with self.assertLogs('beacon.factory', 'WARNING'):
            v = self.page(featuremap=Down(), loose=Down(), endings=Down(), journey=Down(), machines=Down()).view(self.now)
        for pid in ('workers', 'sweeper', 'dispatcher', 'gate', 'ending', 'task-list', 'agent-pr', 'no-way', 'stuck', 'queue'):
            self.assertEqual('unknown', v['parts'][pid]['lamp'], pid)
        self.assertEqual({'tasks': 'unknown', 'agents': 'unknown', 'merging': 'unknown', 'answers': 'unknown'},
                         {s['id']: s['lamp'] for s in v['stages'] if s['id'] in ('tasks', 'agents', 'merging', 'answers')})

    def test_a_stage_is_green_only_when_the_part_it_lives_on_is(self):
        silent = self.page(featuremap=Jobs(task_agent_0=[('ok', False)])).view(self.now)
        lamps = {s['id']: s['lamp'] for s in silent['stages']}
        self.assertEqual('ok', silent['parts']['stuck']['lamp'])
        self.assertEqual('unknown', lamps['agents'])

    def test_workers_failed_stopped_and_fine(self):
        self.assertEqual('ok', self.parts()['workers']['lamp'])
        failed = self.parts(featuremap=Jobs(task_agent_0=[('failed', True)], task_agent_1=[('ok', True)]))['workers']
        self.assertEqual(('bad', '1 of 2 did not run well'), (failed['lamp'], failed['now']))

    def test_a_switch_stops_the_runs_not_the_sweep_and_an_old_report_says_nothing(self):
        off = self.parts(machines=Machines(stopped='by hand'))
        self.assertEqual(('bad', 'All agents are stopped'), (off['workers']['lamp'], off['workers']['now']))
        self.assertEqual('ok', off['sweeper']['lamp'])
        self.assertEqual('bad', self.parts(machines=Machines(paused=True))['workers']['lamp'])
        old = self.parts(machines=Machines(ago=DAY, stopped='by hand', repos={'o/r': {'merged_24h': 3}}))
        self.assertEqual(('ok', 'unknown'), (old['workers']['lamp'], old['merged']['lamp']))

    def test_a_job_that_did_not_run_is_not_a_failed_run(self):
        for status, lamp, says in (('never', 'unknown', 'Has not run yet'), ('overdue', 'bad', 'did not run'),
                                   ('gone', 'bad', 'gone'), ('failed', 'bad', 'last run failed')):
            p = self.parts(featuremap=Jobs(cards_check=[(status, True)]))['relevance']
            self.assertEqual(lamp, p['lamp'], status)
            self.assertIn(says, p['now'])

    def test_each_source_down_alone_never_reads_as_none(self):
        for name, pids in (('journey', ('workers', 'agent-chats', 'gate')), ('loose', ('agent-pr', 'no-way', 'task-list')),
                           ('machines', ('merged',)), ('endings', ('ending',)), ('featuremap', ('sweeper', 'dispatcher'))):
            with self.assertLogs('beacon.factory', 'WARNING'):
                parts = self.parts(**{name: Down()})
            for pid in pids:
                self.assertEqual('unknown', parts[pid]['lamp'], f'{name}: {pid}')
        stale = self.parts(loose=Loose('GitHub not read', unmerged=5, red=1))
        self.assertEqual('unknown', stale['agent-pr']['lamp'], 'numbers of an old GitHub read')

    def test_a_worker_signs_as_its_chat(self):
        tid = self.note(factory.AGENT, PICKUP + ' it (session ab12cd34, task-agent-1)')
        for pid in ('asks-you', 'made-pr', 'from-agents'):
            self.assertFalse(self.parts()[pid]['n'], pid)
        self.at('INSERT INTO task_comments (task_id, author, at, text) VALUES (?, ?, ?, ?)',
                tid, 'Claude Code ab12cd34', self.now - HOUR, '👉 PR https://github.com/o/demo/pull/7')
        self.card('Claude Code ab12cd34')
        self.card('Claude Code ffffffff')
        parts = self.parts()
        self.assertEqual([1, 1, 1, 1], [parts[p]['n'] for p in ('asks-you', 'made-pr', 'from-agents', 'from-chats')])

    def test_an_answer_is_late_only_after_every_hold(self):
        q = self.card('Claude Code ffffffff')
        self.at("UPDATE questions SET status = 'answered', answered_at = ? WHERE id = ?", self.now - HOUR, q)
        fine = self.parts()['dispatcher']
        self.assertEqual(('ok', '1 answer on the way'), (fine['lamp'], fine['now']))
        self.at('UPDATE questions SET answered_at = ? WHERE id = ?', self.now - 3 * HOUR, q)
        self.assertEqual('bad', self.parts()['dispatcher']['lamp'])

    def test_only_the_last_new_agent_decides(self):
        self.note(factory.DISPATCHER, '🤖 Resumed after his answer ?1 („go“):\n⚠️ It broke', ago=2 * HOUR)
        self.assertEqual('bad', self.parts()['fresh']['lamp'])
        self.note(factory.DISPATCHER, '🤖 Resumed after his answer ?2 („go“):\n✅ Done\n⚠️ one thing to know', ago=HOUR)
        self.assertEqual('ok', self.parts()['fresh']['lamp'])

    def test_red_says_what_is_wrong(self):
        parts = self.parts(loose=Loose(stalled=2, unmerged=5, red=1, no_path=3), endings=Endings(1),
                           journey=Journey('broken', 'Stopped'), featuremap=Jobs(stuck=4))
        for pid, says in (('task-list', '2 tasks'), ('agent-pr', '1 of 5'), ('no-way', '3 PRs'), ('ending', '1 reply never'),
                          ('gate', 'Stopped'), ('stuck', '4 agent tasks')):
            self.assertEqual('bad', parts[pid]['lamp'], pid)
            self.assertIn(says, parts[pid]['now'])

    def test_prs_whose_way_in_is_not_read_yet_are_said_to_be(self):
        part = self.parts(loose=Loose(unmerged=5, no_path=2, path_unread=3))['no-way']
        self.assertEqual(('bad', '2 PRs nothing can merge, 3 not read yet'), (part['lamp'], part['now']))
        part = self.parts(loose=Loose(unmerged=5, path_unread=3))['no-way']
        self.assertEqual(('unknown', '3 not read yet'), (part['lamp'], part['now']))

    def test_a_queued_task_nobody_picks_up(self):
        tid = self.task(tags=['claude'])
        self.at("UPDATE tasks SET status = 'todo', updated_at = ? WHERE id = ?", self.now - HOUR, tid)
        self.assertEqual('bad', self.parts()['queue']['lamp'])
        self.assertEqual('ok', self.parts(journey=Journey(running=1))['queue']['lamp'], 'the workers are only busy')
        self.at("UPDATE tasks SET body = 'Not before 2999-01-01' WHERE id = ?", tid)
        self.assertEqual((0, 'ok'), (self.parts()['queue']['n'], self.parts()['queue']['lamp']))

    def test_a_task_held_until_the_open_prs_are_finished_is_not_stuck(self):
        ids = [self.task(tags=['claude']) for _ in range(3)]
        ids.append(self.task(tags=['claude'], body='Beacon move: draft:1'))
        self.at("UPDATE tasks SET status = 'todo', updated_at = ?", self.now)
        self.at('UPDATE tasks SET updated_at = ? WHERE id IN (?, ?)', self.now - HOUR, *ids[:2])
        loose = Loose()
        loose.own_pr = [ids[2]]
        with mock.patch.object(factory.limits, 'agent_units', return_value=[{'TASK_AGENT_FINISH_ONLY': '1'}]):
            part = self.parts(loose=loose)['queue']
            self.assertEqual(('ok', 2), (part['lamp'], part['n']))
            self.assertEqual('2 waiting for a run, 2 held until the open PRs are finished', part['now'])
            loose.own_pr = ids[:1]  # this one may start, and nobody takes it
            self.assertEqual('bad', self.parts(loose=loose)['queue']['lamp'])
            loose.own_pr = None  # GitHub not read: nobody knows which are held
            self.assertEqual('unknown', self.parts(loose=loose)['queue']['lamp'])
            self.at("UPDATE tasks SET status = 'done'")
            self.assertEqual('ok', self.parts(loose=loose)['queue']['lamp'], 'nothing waits, so nothing to know')

    def test_a_risky_step_check_that_only_watches_is_red(self):
        self.assertEqual('unknown', self.parts()['risky']['lamp'])
        for ago, box, mode, lamp in ((5, 'a', 'shadow', 'bad'), (4, 'a', 'enforce', 'ok'), (3, 'b', 'shadow', 'bad'),
                                     (2, 'b', 'enforce', 'ok'), (1, 'a', 'shadow', 'bad')):
            self.at('INSERT INTO gate_log (ts, machine, mode, received_at) VALUES (?, ?, ?, ?)',
                    self.now - ago * HOUR, box, mode, self.now)
            self.assertEqual(lamp, self.parts()['risky']['lamp'], (box, mode))
        self.assertIn('on 1 of 2 machines', self.parts()['risky']['now'])

    def test_a_narrowed_enforce_says_what_it_stops(self):
        def now(**modes):
            self.at('DELETE FROM gate_log')
            for box, mode in modes.items():
                self.at('INSERT INTO gate_log (ts, machine, mode, received_at) VALUES (?, ?, ?, ?)',
                        self.now - HOUR, box, mode, self.now)
            part = self.parts()['risky']
            return part['lamp'], part['now']
        self.assertEqual(('bad', 'Stops only delete, send; the rest is only watched: 1 risky step this week'),
                         now(a='enforce delete send'))
        self.assertEqual(('bad', 'Stops only chats nobody typed in; the rest is only watched: 1 risky step this week'),
                         now(a='enforce alone'))
        self.assertEqual(('bad', 'Stops only pay in chats nobody typed in; the rest is only watched: 1 risky step this week'),
                         now(a='enforce alone pay'))
        self.assertEqual(('bad', 'Stops only delete on 1 of 2 machines; the rest is only watched: 2 risky steps this week'),
                         now(a='enforce', b='enforce delete'))
        lamp, text = now(a='shadow', b='enforce delete', c='enforce')
        self.assertEqual('bad', lamp)
        self.assertIn('Only watches on 1 of 3 machines', text)
        self.assertIn('stops only delete on 1 of 3 machines', text)
        self.assertEqual(('ok', '2 risky steps this week'), now(a='enforce', b='enforce'))

    def test_how_answers_went_back_this_week(self):
        self.assertEqual('unknown', self.parts()['terminal']['lamp'])
        self.note(factory.DISPATCHER, '📨 His answer „go“ went into the chat')
        self.note(factory.DISPATCHER, '📨 His answer „go“ went into the chat', ago=30 * DAY)
        self.assertEqual(1, self.parts()['terminal']['n'])

    # ------------------------------------------------------------ the pages, the taps, Labs

    def test_page_links_come_from_the_code_of_the_pages(self):
        pages = {p['path']: p for p in factory.page_links()}
        self.assertIn('/journey', pages['/factory']['to'])
        self.assertIn('/map', pages['/factory']['to'])
        for page, to in (('/labs', '/beacon-map'), ('/usage', '/usage-map'), ('/team', '/rank')):  # written in the page's HTML
            self.assertIn(to, pages[page]['to'])
        self.assertNotIn('/week', pages['/power']['to'], 'the menu is no link of the page')
        listed = json.loads(factory.read_web('ux-map.json'))['pages'].values()
        known = {str(x['href']).split('#')[0] for x in listed}
        for path, p in pages.items():
            self.assertNotIn(path, p['to'])
            self.assertLessEqual(set(p['to']), known)

    def test_taps_that_did_nothing_are_named_and_counted(self):
        for kind, page, what in (('dead', '/team', 'Example'), ('dead', '/team', 'Example'), ('view', '/map', None)):
            self.at('INSERT INTO ux_events (at, got, device, page, part, kind, data) VALUES (?, ?, ?, ?, NULL, ?, ?)',
                    self.now - HOUR, self.now, 'desktop', page, kind, json.dumps({'what': what}))
        taps = self.page().dead_taps(self.now)
        self.assertEqual({'/team': [{'label': '', 'what': 'Example', 'n': 2}]}, taps['pages'])
        self.assertEqual(['/map'], taps['measured'])
        self.assertNotIn('taps', self.page().view(self.now), 'his own taps are not in the open answer')

    def test_labs_lists_what_is_broken_first(self):
        items = self.page(endings=Endings(2)).labs()['items']
        self.assertEqual(('🔴', 'Chats: Reply card'), (items[0]['icon'], items[0]['title']))
        self.assertEqual(len(DOC['stages']), sum(i['title'] in {s['title'] for s in DOC['stages']} for i in items))


if __name__ == '__main__':
    unittest.main()

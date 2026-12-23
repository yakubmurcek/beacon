"""The factory map (hub/factory.py, web/factory.json): every part has a lamp, a lamp is green only on a fresh sign, red
says what is wrong, a source that fails turns grey, and the words name things that are in the code."""
import json
import os
import sys
import tempfile
import time
import unittest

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
    def __init__(self, **counts):
        self.counts = {'stalled': 0, 'unmerged': 0, 'red': 0, 'no_path': 0, **counts}

    def view(self):
        return {'counts': self.counts}


class Endings:
    def __init__(self, missed=0):
        self.n = missed

    def missed(self, _hours, _most):
        return [{}] * self.n


class Machines:
    def __init__(self, **state):
        self.state = state

    def gate(self):
        return self.state, None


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

    def test_what_the_words_claim_is_in_the_code(self):
        for pid, p in DOC['parts'].items():
            for path, text in p.get('proof', []):
                with open(os.path.join(ROOT, path), encoding='utf-8') as f:
                    self.assertIn(text, f.read(), f'{pid}: {path} no longer has it, so the map may be wrong')

    # ------------------------------------------------------------ the lamps

    def test_a_source_that_fails_turns_grey_never_green(self):
        with self.assertLogs('beacon.factory', 'WARNING'):
            v = self.page(featuremap=Down(), loose=Down(), endings=Down(), journey=Down(), machines=Down()).view(self.now)
        for pid in ('workers', 'router', 'dispatcher', 'gate', 'ending', 'task-list', 'agent-pr', 'no-way', 'stuck', 'queue'):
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
        self.assertEqual(('bad', '1 of 2 failed their last run'), (failed['lamp'], failed['now']))
        self.assertEqual('All agents are stopped', self.parts(machines=Machines(stopped=True))['workers']['now'])

    def test_red_says_what_is_wrong(self):
        parts = self.parts(loose=Loose(stalled=2, unmerged=5, red=1, no_path=3), endings=Endings(1),
                           journey=Journey('broken', 'Stopped'), featuremap=Jobs(stuck=4))
        for pid, says in (('task-list', '2 tasks'), ('agent-pr', '1 of 5'), ('no-way', '3 PRs'), ('ending', '1 reply never'),
                          ('gate', 'Stopped'), ('stuck', '4 agent tasks')):
            self.assertEqual('bad', parts[pid]['lamp'], pid)
            self.assertIn(says, parts[pid]['now'])

    def test_a_queued_task_nobody_picks_up(self):
        tid = self.task(tags=['claude'])
        self.at("UPDATE tasks SET status = 'todo', updated_at = ? WHERE id = ?", self.now - HOUR, tid)
        self.assertEqual('bad', self.parts()['queue']['lamp'])
        self.note(factory.AGENT, PICKUP + ' it', ago=60)
        self.assertEqual('ok', self.parts()['queue']['lamp'])

    def test_a_risky_step_check_that_only_watches_is_red(self):
        self.assertEqual('unknown', self.parts()['risky']['lamp'])
        self.at("INSERT INTO gate_log (ts, mode, received_at) VALUES (?, 'shadow', ?)", self.now - HOUR, self.now)
        self.assertEqual('bad', self.parts()['risky']['lamp'])
        self.at("INSERT INTO gate_log (ts, mode, received_at) VALUES (?, 'enforce', ?)", self.now - HOUR, self.now)
        self.assertEqual('ok', self.parts()['risky']['lamp'])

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

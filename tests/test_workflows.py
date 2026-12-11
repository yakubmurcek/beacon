import os

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                           'config.example.json')  # the example settings, never the box's own
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub"))
from labs import Labs
from store import Store
from workflows import Workflows, job_id

REGISTRY = '''
[[workflow]]
name = "feed"
machine = "laptop"
purpose = "Plays a dropped file into the notetaker."
trigger = "launchd WatchPaths"
parts = ["split at silence", "→ sync on devbox saves the meetings"]
outputs = "meetings"
check = { type = "launchd", label = "com.example.feed" }

[[workflow]]
name = "sync"
machine = "devbox"
purpose = "Saves finished meetings."
trigger = "systemd timer every minute"
parts = ["MCP poll"]
outputs = "transcripts, brain"
check = { type = "systemd", unit = "sync.service" }

[[workflow]]
name = "other-feed"
machine = "cloud"
purpose = "Another source of the brain."
outputs = "brain"
check = { type = "systemd", unit = "other-feed.service" }

[[workflow]]
name = "brain"
machine = "cloud"
purpose = "Search over everything."
check = { type = "manual" }

[[workflow]]
name = "win"
machine = "gamer"
check = { type = "schtask", task = "win-task" }

[[workflow]]
name = "paused"
machine = "devbox"
state = "off"
off_reason = "2026-12-01: he turned it off"
check = { type = "systemd", unit = "paused.service" }
'''


class FakeMachines:
    def __init__(self):
        self.status = {'systemd:sync': 'ok'}

    def view(self):
        return {'machines': [
            {'machine': 'devbox', 'jobs': [
                {'id': 'systemd:sync', 'name': 'sync', 'status': self.status['systemd:sync'], 'last_run': 1000.4,
                 'why': 'exit 1'}]},
            {'machine': 'notebook', 'jobs': [
                {'id': 'launchd:com.example.feed', 'name': 'com.example.feed', 'status': 'ok'}]},
            {'machine': 'gamer', 'jobs': [
                {'id': 'schtask:\\win-task', 'name': 'win-task', 'status': 'failed', 'why': 'error 2'}]},
            {'machine': 'cloud', 'jobs': []},
        ]}


class WorkflowsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'registry.toml')
        with open(self.path, 'w') as f:
            f.write(REGISTRY)
        self.machines = FakeMachines()
        self.wf = Workflows(self.machines, self.path)

    def tearDown(self):
        self.dir.cleanup()

    def test_job_ids(self):
        self.assertEqual(job_id({'type': 'systemd', 'unit': 'a.timer'}), 'systemd:a')
        self.assertEqual(job_id({'type': 'launchd', 'label': 'x.y'}), 'launchd:x.y')
        self.assertEqual(job_id({'type': 'schtask', 'task': '\\t'}), 'schtask:t')
        self.assertIsNone(job_id({'type': 'cmd', 'run': 'rm -rf /'}))
        self.assertIsNone(job_id(None))

    def test_flow_is_the_path_not_the_siblings(self):
        f = self.wf.flow('feed')
        self.assertEqual([s['name'] for s in f['steps']], ['feed', 'sync', 'brain'])  # other-feed also feeds brain: left out
        self.assertEqual(f['steps'][0]['next'], ['sync'])
        self.assertEqual(f['focus'], 'feed')
        # asked from the middle, the upstream step still comes first
        self.assertEqual([s['name'] for s in self.wf.flow('sync')['steps']], ['feed', 'sync', 'brain'])

    def test_live_status_joined_by_check(self):
        steps = {s['name']: s for s in self.wf.flow('feed')['steps']}
        self.assertEqual(steps['sync']['status'], 'ok')
        self.assertEqual(steps['sync']['last_run'], 1000)
        self.assertEqual(steps['sync']['machine'], 'devbox')
        self.assertNotIn('why', steps['sync'])  # a reason only on a broken job
        self.assertEqual(steps['feed']['status'], 'ok')  # laptop vs notebook: found by its id on the one machine listing it
        self.assertEqual(steps['brain']['status'], 'unwatched')
        self.assertEqual(steps['brain']['tone'], '')
        self.machines.status['systemd:sync'] = 'failed'
        s = self.wf.flow('feed')['steps'][1]
        self.assertEqual((s['status'], s['tone'], s['why']), ('failed', 'bad', 'exit 1'))

    def test_schtask_off_and_missing(self):
        st = {x['title']: x for x in self.wf.overview()['items']}
        self.assertIn('failed', st['win']['sub'])
        self.assertEqual(st['paused']['sub'], 'devbox · off · 2026-12-01: he turned it off')
        self.assertIn('missing', st['other-feed']['sub'])
        self.assertEqual(self.wf.overview()['items'][0]['tone'], 'bad')  # broken first

    def test_unknown_or_unreadable_registry(self):
        self.assertEqual(self.wf.flow('nope')['steps'], [])
        self.assertEqual(Workflows(None, os.path.join(self.dir.name, 'none.toml')).entries(), [])
        with open(self.path, 'w') as f:
            f.write('[[workflow]\nname = ')
        os.utime(self.path, (time.time() + 5, time.time() + 5))
        self.assertEqual(self.wf.entries(), [])

    def test_odd_entries_do_not_break_labs(self):
        with open(self.path, 'a') as f:
            f.write('\n[[workflow]]\nname = 7\nparts = 5\noutputs = "to /var/feed/x"\n')
        os.utime(self.path, (time.time() + 5, time.time() + 5))
        self.assertIn('7 (?)', self.wf.index())  # no TypeError: one bad entry never breaks every question
        self.assertEqual(self.wf.flow('7')['steps'][0]['parts'], [])
        self.assertEqual(self.wf.links(self.wf.entries())['7'], [])  # a path segment named like a workflow is no link

    def test_index_names_every_workflow(self):
        idx = self.wf.index()
        self.assertIn('feed (laptop): Plays a dropped file', idx)
        self.assertEqual(len(idx.splitlines()), 6)


class LabsFlowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.dir.name, 't.db'), 'Europe/Prague')
        path = os.path.join(self.dir.name, 'registry.toml')
        with open(path, 'w') as f:
            f.write(REGISTRY)
        self.machines = FakeMachines()
        self.path = path

    def tearDown(self):
        self.dir.cleanup()

    def test_flow_card_is_cleaned_against_the_registry(self):
        names = ['feed', 'sync']
        c = Labs.clean_card({'type': 'flow', 'title': 'Pipeline', 'workflow': 'feed', 'size': 'half', 'onclick': 'x'}, names)
        self.assertEqual(c, {'type': 'flow', 'title': 'Pipeline', 'workflow': 'feed'})
        self.assertIsNone(Labs.clean_card({'type': 'flow', 'workflow': 'rm -rf'}, names))
        self.assertIsNone(Labs.clean_card({'type': 'flow', 'workflow': 'feed'}))  # no registry: nothing to draw

    def test_saved_flow_view_reloads_with_todays_status(self):
        answer = '\n'.join([
            '{"view":"notes-pipeline","title":"Notes pipeline","changed":""}',
            '{"type":"say","text":"Three steps, all fine."}',
            '{"type":"flow","title":"Notes pipeline","workflow":"feed"}',
            '{"type":"flow","title":"Sync","workflow":"sync"}',
            '{"type":"suggest","items":["What broke?"]}',
        ])
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            yield answer
        lab = Labs(self.store, machines=self.machines, model=model)
        lab.workflows = Workflows(self.machines, self.path)
        lab.digest = lambda: '- workflows: test'
        first = [e for e in lab.ask('show the notes pipeline') if e['type'] == 'card']
        self.assertIn('feed (laptop): Plays a dropped file into the notetaker. → sync', prompts[0])  # every name and link
        self.assertEqual(sum(e['card']['type'] == 'flow' for e in first), 1)  # sync is inside feed's diagram already
        flow = next(e['card'] for e in first if e['card']['type'] == 'flow')
        self.assertEqual([s['status'] for s in flow['data']['steps']], ['ok', 'ok', 'unwatched'])
        self.assertNotIn('data', lab.view('notes-pipeline')['cards'][1])  # saved unresolved
        self.machines.status['systemd:sync'] = 'failed'
        lab.cache.clear()
        again = list(lab.ask('show the notes pipeline'))
        self.assertTrue(again[0]['cached'])
        flow = next(e['card'] for e in again if e['type'] == 'card' and e['card']['type'] == 'flow')
        self.assertEqual(flow['data']['steps'][1]['status'], 'failed')  # the saved view shows today's status


if __name__ == '__main__':
    unittest.main()

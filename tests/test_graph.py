"""The system graph (hub/graph.py) and the job labels it is built from (collector/host.py "Beacon labels")."""
import importlib
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')

sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'hub')]
graph = importlib.import_module('graph')
host = importlib.import_module('host')

UNIT = '''[Unit]
Description=Copies every repo onto the vault mirror, snapshot, encrypted off-site copy

[X-Beacon]
Workflow=backups
Title=GitHub to the vault
Next=vault-snapshot

[Service]
ExecStart=/usr/local/bin/github-backup
'''


def job(name, status='ok', label=None, own=True):
    return {'name': name, 'status': status, 'own': own, 'beacon': label, 'last_run': 1, 'next_run': 2}


class Labels(unittest.TestCase):
    def test_unit_file_section(self):
        self.assertEqual(host.labels(host.unit_label_pairs(UNIT)),
                         {'workflow': 'backups', 'title': 'GitHub to the vault', 'next': ['vault-snapshot']})

    def test_drop_in_overrides_the_unit(self):
        with tempfile.TemporaryDirectory() as d:
            unit, drop = os.path.join(d, 'a.service'), os.path.join(d, 'beacon.conf')
            with open(unit, 'w') as f:
                f.write(UNIT)
            with open(drop, 'w') as f:
                f.write('[X-Beacon]\nTitle=Repos to the vault\n')
            got = host.unit_labels({'FragmentPath': unit, 'DropInPaths': drop + ' ' + os.path.join(d, 'gone.conf')})
        self.assertEqual(got['title'], 'Repos to the vault')
        self.assertEqual(got['workflow'], 'backups')

    def test_no_workflow_is_no_label(self):
        self.assertIsNone(host.labels(host.unit_label_pairs('[X-Beacon]\nTitle=Lonely\n')))
        self.assertIsNone(host.unit_labels({'FragmentPath': '/nonexistent/x.service'}))
        self.assertIsNone(host.plist_labels({'Label': 'com.example.x'}))

    def test_other_sections_are_not_labels(self):
        self.assertEqual(host.unit_label_pairs('[Service]\nWorkflow=nope\n[X-Other]\nWorkflow=nope\n'), [])

    def test_plist_and_task(self):
        self.assertEqual(host.plist_labels({'XBeacon': {'Workflow': 'wispr', 'Next': 'a, b'}})['next'], ['a', 'b'])
        desc, label = host.task_labels('Pushes deliverables\nX-Beacon: workflow=deliverables; title=Push; next=atlas:vault')
        self.assertEqual(desc, 'Pushes deliverables')
        self.assertEqual(label, {'workflow': 'deliverables', 'title': 'Push', 'next': ['atlas:vault']})
        self.assertEqual(host.task_labels('Plain task'), ('Plain task', None))


MACHINES = [
    {'machine': 'server', 'state': 'bad', 'online': True, 'jobs': [
        job('github-backup', 'failed', {'workflow': 'backups', 'title': 'GitHub to the vault', 'next': ['vault-snapshot']}),
        job('vault-snapshot', 'failed', {'workflow': 'backups', 'next': ['laptop:offsite']}),
        job('new-watcher'),
        job('apt-daily', own=False),
        job('old-thing', 'gone'),
    ]},
    {'machine': 'laptop', 'state': 'asleep', 'online': False, 'jobs': [
        job('offsite', 'ok', {'workflow': 'backups', 'next': ['nowhere']}),
        job('notes-sync', 'ok', {'workflow': 'notes'}),
    ]},
]
REGISTRY = {'workflow': [{'name': 'backups', 'title': 'Backups', 'purpose': 'Every file kept twice'}]}


class Graph(unittest.TestCase):

    def setUp(self):
        self.g = graph.build(MACHINES, REGISTRY)

    def test_edges_follow_next_labels(self):
        self.assertEqual(self.g['edges'], [{'from': 'server:github-backup', 'to': 'server:vault-snapshot'},
                                           {'from': 'server:vault-snapshot', 'to': 'laptop:offsite'}])
        self.assertEqual(self.g['dangling'], [{'from': 'laptop:offsite', 'to': 'nowhere'}])

    def test_unlabelled_lists_only_his_live_jobs(self):
        self.assertEqual(self.g['unlabelled'], ['server:new-watcher'])

    def test_workflow_joins_registry_meta_and_state(self):
        w = {x['id']: x for x in self.g['workflows']}
        self.assertEqual(w['backups']['title'], 'Backups')
        self.assertEqual(w['backups']['purpose'], 'Every file kept twice')
        self.assertEqual(w['backups']['machines'], ['server', 'laptop'])
        self.assertEqual(w['backups']['state'], 'bad')
        self.assertEqual(w['notes']['state'], 'asleep')  # every box it runs on sleeps
        self.assertEqual(w['notes']['title'], 'notes')  # no registry entry: its own name

    def test_one_problem_per_cause(self):
        self.assertEqual(self.g['problems'], [{'workflow': 'backups', 'title': 'Backups', 'machines': ['server'],
                                               'jobs': ['server:github-backup', 'server:vault-snapshot']}])

    def test_job_titles(self):
        titles = {j['id']: j['title'] for j in self.g['jobs']}
        self.assertEqual(titles['server:github-backup'], 'GitHub to the vault')
        self.assertEqual(titles['server:vault-snapshot'], 'vault-snapshot')  # no title: its name

    def test_same_name_on_two_boxes_needs_the_box(self):
        machines = [{'machine': a, 'jobs': [job('watch', label={'workflow': 'w'})]} for a in ('a', 'b')]
        machines[0]['jobs'].append(job('start', label={'workflow': 'w', 'next': ['watch', 'b:watch']}))
        g = graph.build(machines, {})
        self.assertEqual([e['to'] for e in g['edges']], ['a:watch', 'b:watch'])


if __name__ == '__main__':
    unittest.main()

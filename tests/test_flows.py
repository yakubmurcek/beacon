"""Workflows (hub/flows.py): every pipeline from the registry file, each step joined with the live job state."""
import os

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')
import sys
import tempfile
import tomllib
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
import flows

REGISTRY = '''
[[workflow]]
name = "sync"
machine = "laptop"
purpose = "Copies notes"
check = { type = "systemd", unit = "sync.service" }

[[workflow]]
name = "agent"
machine = "laptop"
check = { type = "launchd", label = "com.example.agent" }

[[workflow]]
name = "site"
machine = "box"
check = { type = "http", url = "http://box/" }

[[pipeline]]
name = "notes"
title = "Notes end to end"
why = "So nothing is lost"

[[pipeline.step]]
id = "write"
label = "You write a note"
kind = "you"
next = ["sync"]

[[pipeline.step]]
id = "sync"
label = "It is copied"
workflow = "sync"
machine = "box"
next = ["agent", "site"]
breaks = "An alarm says so"

[[pipeline.step]]
id = "agent"
label = "The laptop agent runs"
workflow = "agent"

[[pipeline.step]]
id = "site"
label = "The site shows it"
workflow = "site"
unit = "site-server"
'''


def machines(sync='ok', box_state='ok', laptop_state='asleep', site=True):
    jobs = [{'name': 'sync', 'status': sync, 'last_run': 100, 'why': 'exit 1' if sync == 'failed' else None}]
    if site:
        jobs.append({'name': 'site-server', 'status': 'ok'})
    return [{'machine': 'box', 'state': box_state, 'jobs': jobs},
            {'machine': 'mac', 'state': laptop_state, 'jobs': []}]


class Flows(unittest.TestCase):
    def build(self, **kw):
        return flows.build(tomllib.loads(REGISTRY), machines(**kw), {'laptop': 'mac'})[0]

    def by_id(self, p):
        return {s['id']: s for s in p['steps']}

    def test_each_step_gets_the_state_of_its_job(self):
        p = self.build()
        s = self.by_id(p)
        self.assertEqual(s['write']['state'], 'unwatched')   # his own step: never drawn as fine
        self.assertEqual(s['sync']['state'], 'ok')           # the step's machine wins over the workflow's
        self.assertEqual(s['sync']['purpose'], 'Copies notes')
        self.assertEqual(s['agent']['machine'], 'mac')       # registry names map to Beacon's
        self.assertEqual(s['agent']['state'], 'asleep')      # a sleeping laptop, not a missing job
        self.assertEqual(s['site']['job'], 'site-server')    # an explicit unit beats an http check
        self.assertEqual(p['state'], 'ok')                   # sleep alone does not colour the workflow

    def test_a_failing_job_makes_the_workflow_bad(self):
        p = self.build(sync='failed')
        self.assertEqual(self.by_id(p)['sync']['state'], 'bad')
        self.assertEqual(self.by_id(p)['sync']['why'], 'exit 1')
        self.assertEqual(p['state'], 'bad')

    def test_a_job_beacon_does_not_see_is_missing_not_fine(self):
        p = self.build(site=False)
        self.assertEqual(self.by_id(p)['site']['state'], 'missing')
        self.assertEqual(p['state'], 'missing')

    def test_the_file_is_read_again_only_when_it_changes(self):
        with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False) as f:
            f.write(REGISTRY)
        try:
            f2 = flows.Flows(f.name)
            self.assertEqual(f2.view(machines())['pipelines'][0]['title'], 'Notes end to end')
            with open(f.name, 'a') as g:
                g.write('\n[[pipeline]]\nname = "broken"\n[[pipeline.step]\n')  # not TOML: keep the last good copy
            v = f2.view(machines())
            self.assertEqual(len(v['pipelines']), 1)
            self.assertIn('does not parse', v['error'])
        finally:
            os.unlink(f.name)

    def test_a_box_that_stopped_reporting_is_not_drawn_working(self):
        boxes = [dict(m, online=m['machine'] != 'box') for m in machines(box_state='bad')]
        p = flows.build(tomllib.loads(REGISTRY), boxes, {'laptop': 'mac'})[0]
        self.assertEqual(self.by_id(p)['sync']['state'], 'bad')
        self.assertIn('stopped reporting', self.by_id(p)['sync']['why'])

    def test_a_workflow_name_with_a_typo_is_missing(self):
        doc = tomllib.loads(REGISTRY.replace('workflow = "agent"', 'workflow = "agnet"'))
        s = self.by_id(flows.build(doc, machines(), {'laptop': 'mac'})[0])
        self.assertEqual(s['agent']['state'], 'missing')

    def test_a_moved_job_is_said_not_drawn_fine(self):
        ms = machines()
        ms[0]['jobs'][0] = {'name': 'sync', 'status': 'moved', 'moved_to': 'other'}
        s = self.by_id(flows.build(tomllib.loads(REGISTRY), ms, {'laptop': 'mac'})[0])
        self.assertEqual(s['sync']['state'], 'moved')
        self.assertEqual(s['sync']['why'], 'moved to other')
        self.assertEqual(flows.build(tomllib.loads(REGISTRY), ms, {'laptop': 'mac'})[0]['state'], 'ok')  # never an alarm

    def test_dates_and_numbers_become_text(self):
        import json
        doc = tomllib.loads(REGISTRY.replace('why = "So nothing is lost"', 'why = 2026-12-13'))
        json.dumps(flows.build(doc, machines(), {}))  # a raw date would break /api/machines

    def test_bad_bytes_or_a_single_table_never_raise(self):
        with tempfile.NamedTemporaryFile('wb', suffix='.toml', delete=False) as f:
            f.write(REGISTRY.encode() + b'\n# \xe8\n')
        try:
            v = flows.Flows(f.name).view(machines())
            self.assertIn('does not parse', v['error'])
        finally:
            os.unlink(f.name)
        with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False) as f:
            f.write('[pipeline]\nname = "x"\n')
        try:
            v = flows.Flows(f.name).view(machines())
            self.assertEqual(v['pipelines'], [])
            self.assertIn('[[pipeline]]', v['error'])
        finally:
            os.unlink(f.name)

    def test_no_registry_set_is_an_empty_list(self):
        self.assertEqual(flows.Flows('').view(machines())['pipelines'], [])


class Automations(unittest.TestCase):
    DOC = tomllib.loads('''
[[workflow]]
name = "sync-laptop"
title = "Notes sync"
area = "brain"
machine = "laptop"
check = { type = "systemd", unit = "sync.service" }

[[workflow]]
name = "sync-box"
title = "Notes sync"
area = "brain"
machine = "box"
check = { type = "systemd", unit = "sync.timer" }

[[workflow]]
name = "agents"
title = "Agents"
area = "agents"
machine = "box"
jobs = ["worker@*", "pi:collector"]
check = { type = "cmd", run = "true" }

[[workflow]]
name = "old"
machine = "box"
state = "off"
check = { type = "manual", how = "-" }
''')

    def machines(self, **over):
        boxes = [
            {'machine': 'laptop', 'state': 'ok', 'online': True,
             'jobs': [{'name': 'sync', 'status': 'ok', 'own': True, 'ai': True}]},
            {'machine': 'box', 'state': 'ok', 'online': True, 'always_on': True, 'jobs': [
                {'name': 'sync', 'status': 'failed', 'own': True, 'why': 'exit 1'},
                {'name': 'worker@a', 'status': 'ok', 'own': True}, {'name': 'worker@b', 'status': 'running', 'own': True},
                {'name': 'stray', 'status': 'ok', 'own': True}, {'name': 'cron', 'status': 'ok', 'own': False}]},
            {'machine': 'pi', 'state': 'bad', 'online': False, 'always_on': True,
             'jobs': [{'name': 'collector', 'status': 'ok', 'own': True}]},
        ]
        for b in boxes:
            b.update(over.get(b['machine'], {}))
        return boxes

    def tiles(self, **over):
        out = flows.automations(self.DOC, self.machines(**over), {})
        return {t['title']: t for t in out['automations']}, out['loose']

    def test_same_title_on_two_machines_is_one_tile_with_its_worst_state(self):
        tiles, _ = self.tiles()
        sync = tiles['Notes sync']
        self.assertEqual(sorted((j['machine'], j['name']) for j in sync['jobs']), [('box', 'sync'), ('laptop', 'sync')])
        self.assertEqual(sync['state'], 'bad')
        self.assertTrue(next(j for j in sync['jobs'] if j['machine'] == 'laptop')['ai'])

    def test_jobs_list_owns_globs_and_other_machines(self):
        tiles, _ = self.tiles()
        self.assertEqual(sorted(j['name'] for j in tiles['Agents']['jobs']), ['collector', 'worker@a', 'worker@b'])

    def test_an_always_on_box_gone_silent_is_down_not_working(self):
        tiles, _ = self.tiles()
        self.assertEqual(next(j for j in tiles['Agents']['jobs'] if j['name'] == 'collector')['state'], 'down')
        self.assertEqual(tiles['Agents']['state'], 'down')

    def test_his_jobs_nobody_owns_are_loose_never_hidden(self):
        _, loose = self.tiles()
        self.assertEqual([(j['machine'], j['name']) for j in loose], [('box', 'stray')])
        self.assertEqual(flows.automations({}, self.machines(), {})['loose'], [])

    def test_an_entry_without_title_or_area_still_shows(self):
        tiles, _ = self.tiles()
        self.assertEqual((tiles['Old']['area'], tiles['Old']['state']), ('other', 'off'))

    def test_a_named_job_its_machine_does_not_run_is_missing(self):
        tiles, _ = self.tiles(laptop={'jobs': []})
        self.assertEqual(tiles['Notes sync']['state'], 'bad')
        tiles, _ = self.tiles(laptop={'jobs': []}, box={'jobs': []})
        self.assertEqual(tiles['Notes sync']['state'], 'missing')

    def test_a_socket_or_user_unit_is_unwatched_not_missing(self):
        doc = tomllib.loads('[[workflow]]\nname = "wake"\nmachine = "box"\ncheck = { type = "systemd", unit = "wake.socket" }\n'
                            '[[workflow]]\nname = "led"\nmachine = "box"\n'
                            'check = { type = "systemd", unit = "led", user = true }\n')
        states = {t['key']: t['state'] for t in flows.automations(doc, self.machines(), {})['automations']}
        self.assertEqual(states, {'wake': 'unwatched', 'led': 'unwatched'})

    def test_a_job_two_entries_claim_shows_once_and_colours_only_its_tile(self):
        doc = tomllib.loads('[[workflow]]\nname = "all"\nmachine = "box"\njobs = ["*"]\ncheck = { type = "manual", how = "-" }\n'
                            '[[workflow]]\nname = "s"\nmachine = "box"\ncheck = { type = "systemd", unit = "sync.service" }\n')
        tiles = {t['key']: t for t in flows.automations(doc, self.machines(), {})['automations']}
        self.assertNotEqual(tiles['s']['state'], 'bad')  # its job sits on the first tile: no red tile without a job
        self.assertEqual(tiles['all']['state'], 'bad')

    def test_a_job_that_never_ran_is_not_drawn_working(self):
        tiles, _ = self.tiles(laptop={'jobs': [{'name': 'sync', 'status': 'never', 'own': True}]})
        laptop = next(j for j in tiles['Notes sync']['jobs'] if j['machine'] == 'laptop')
        self.assertEqual(laptop['state'], 'unwatched')

    def test_a_colon_in_a_job_name_is_not_a_machine(self):
        doc = tomllib.loads('[[workflow]]\nname = "w"\nmachine = "box"\njobs = ["Odd: name", "pi:collector"]\n'
                            'check = { type = "manual", how = "-" }\n')
        boxes = self.machines(box={'jobs': [{'name': 'Odd: name', 'status': 'ok', 'own': True}]})
        jobs = flows.automations(doc, boxes, {})['automations'][0]['jobs']
        self.assertEqual(sorted((j['machine'], j['name']) for j in jobs), [('box', 'Odd: name'), ('pi', 'collector')])

    def test_each_pipeline_step_knows_its_tile(self):
        with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False) as f:
            f.write(REGISTRY)
        view = flows.Flows(f.name).view([])
        os.unlink(f.name)
        step = next(s for s in view['pipelines'][0]['steps'] if s.get('workflow') == 'sync')
        self.assertEqual(step['auto'], 'sync')
        self.assertEqual(step['title'], step['id'])


if __name__ == '__main__':
    unittest.main()

"""Finished pitches that never went out: which leads count, the order, and a big group folded into one line."""
import json
import os
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = '''const { unsent } = await import(process.argv[1]);
const leads = JSON.parse((await import('node:fs')).readFileSync(0, 'utf8'));
const u = unsent(leads, (d) => 24 - Number(d.slice(8)));
console.log(JSON.stringify({ ...u, items: u.items.map((x) => [x.lead.name, x.days]) }));'''


def run(leads):
    out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', JS, os.path.join(ROOT, 'web', 'unsent.js')],
                         input=json.dumps(leads), capture_output=True, text=True, timeout=60, check=False)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def lead(name, project='sites', status='drafted', touched='2026-12-10', **more):
    return {'name': name, 'project': project, 'status': status, 'touched': touched, 'next': '', **more}


class Unsent(unittest.TestCase):
    def test_only_finished_open_drafts_count_and_the_longest_wait_is_first(self):
        got = run([lead('Bakery', touched='2026-12-20'), lead('Gym', touched='2026-12-04'), lead('No day', touched=''),
                   lead('Sent', status='sent'), lead('New', status='not contacted'), lead('Closed ad', ad='closed'),
                   lead('On hold', next='Do not send yet: new design first'), lead('On hold too', next="Don't send: moved away")])
        self.assertEqual(got['items'], [['Gym', 20], ['Bakery', 4], ['No day', None]])
        self.assertEqual((got['count'], got['days'], got['groups']), (3, 20, []))

    def test_a_big_group_is_one_line_and_never_buries_the_pitches(self):
        jobs = [lead(f'Job {i}', project='jobs', touched=f'2026-12-{i + 1:02}') for i in range(6)]
        got = run([*jobs, lead('Gym')])
        self.assertEqual(got['items'], [['Gym', 14]])
        self.assertEqual((got['count'], got['groups']), (1, [{'project': 'jobs', 'n': 6, 'days': 23}]))
        self.assertEqual(run(jobs[:5])['count'], 5)  # five still fit as rows

    def test_nothing_waiting(self):
        self.assertEqual(run([]), {'count': 0, 'days': None, 'items': [], 'groups': []})


if __name__ == '__main__':
    unittest.main()

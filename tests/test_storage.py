"""Storage map (hub/storage.py): the hand-measured disk map is read from its one file and only again when it changes."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'hub'))

import storage

MAP = {
    'measured': '2026-01-02',
    'kinds': {'photo': {'label': 'Photos', 'color': 's1'}, 'free': {'label': 'Free'}},
    'disks': [
        {'icon': '🟦', 'name': 'Disk A', 'sub': '2 TB USB', 'gb': 2000, 'warn': 'nearly full',
         'parts': [['photo', 1500, 'Shoots'], ['games', 400], ['free', 100]]},
        {'name': 'Disk B', 'sub': '1 TB', 'gb': 1000, 'parts': [['photo', 200], ['free', 800]]},
    ],
}


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, 'map.json')
        Path(self.file).write_text(json.dumps(MAP), encoding='utf-8')

    def test_view_hands_the_map_over_as_written(self):
        self.assertEqual(storage.Storage(self.file).view(), {'map': {**MAP, 'drifted': 0}})

    def test_labs_rows_name_free_space_and_biggest_kinds(self):
        out = storage.Storage(self.file).items()
        self.assertEqual(out['count'], 2)
        a, b = out['items']
        self.assertEqual(a['title'], 'Disk A')
        self.assertEqual(a['sub'], '2 TB USB · 100 GB free')
        self.assertEqual(a['note'], 'Shoots 1.5 TB, games 400 GB')
        self.assertEqual(a['tone'], 'warn')
        self.assertEqual(b['note'], 'Photos 200 GB')
        self.assertEqual(b['tone'], 'good')
        self.assertIn('2026-01-02', out['note'])

    def live_map(self, machines):
        doc = json.loads(json.dumps(MAP))
        doc['disks'][0]['live'] = {'machine': 'box', 'mount': '/mnt/a'}
        doc['disks'][1]['live'] = {'machine': 'box', 'mount': '/mnt/b'}
        Path(self.file).write_text(json.dumps(doc), encoding='utf-8')
        return storage.Storage(self.file, live=lambda: machines)

    def test_a_live_disk_shows_its_free_space_now_and_says_when_the_map_drifted(self):
        GB = 10 ** 9
        s = self.live_map({'box': {'online': True, 'disks': [
            {'mount': '/mnt/a', 'size': 2000 * GB, 'free': 115 * GB},   # within 20 GB of the map's 100: fine
            {'mount': '/mnt/b', 'size': 1000 * GB, 'free': 105 * GB}]}})  # the map says 800 free: drifted
        a, b = s.view()['map']['disks']
        self.assertEqual(a['now'], {'free': 115, 'size': 2000})
        self.assertNotIn('drift', a)
        self.assertEqual(b['drift'], '105 GB free now; the map says 800 GB')
        self.assertEqual(s.view()['map']['drifted'], 1)
        row = s.items()['items'][1]
        self.assertEqual(row['sub'], '1 TB · 105 GB free now')
        self.assertEqual(row['tone'], 'warn')
        self.assertTrue(row['note'].startswith('105 GB free now; the map says 800 GB'))

    def test_a_live_disk_that_cant_be_read_says_why(self):
        off = self.live_map({'box': {'online': False, 'disks': []}}).view()['map']['disks'][0]
        self.assertEqual((off['now'], off['live_note']), (None, 'box is offline: free space not read now'))
        gone = self.live_map({'box': {'online': True, 'disks': []}}).view()['map']['disks'][1]
        self.assertEqual(gone['live_note'], 'not plugged into box now')
        def broken():
            raise RuntimeError('machines view down')
        self.live_map({})
        self.assertIsNone(storage.Storage(self.file, live=broken).view()['map']['disks'][0]['now'])

    def test_reads_again_only_when_the_file_changes(self):
        s = storage.Storage(self.file)
        s.view()
        with mock.patch('json.load', side_effect=AssertionError('read twice')):
            s.view()
        Path(self.file).write_text(json.dumps({'measured': 'later'}), encoding='utf-8')
        os.utime(self.file, (1, 1))
        self.assertEqual(s.view()['map']['measured'], 'later')

    def test_missing_or_broken_file_says_why(self):
        self.assertIn('missing', storage.Storage(os.path.join(self.dir, 'nope.json')).view()['error'])
        Path(self.file).write_text('{not json', encoding='utf-8')
        self.assertIn('does not read', storage.Storage(self.file).view()['error'])
        Path(self.file).write_text('[1]', encoding='utf-8')
        self.assertIn('not a JSON object', storage.Storage(self.file).view()['error'])

    def test_no_setting_means_no_map(self):
        with mock.patch.dict(storage.CONFIG, {'storage': {'file': ''}}):
            self.assertIsNone(storage.path())
            self.assertIsNone(storage.Storage().view()['map'])

    def test_relative_setting_lives_under_the_brain(self):
        with mock.patch.dict(storage.CONFIG, {'storage': {'file': 'ref/map.json'}}):
            self.assertEqual(storage.path(), os.path.join(storage.brain(), 'ref/map.json'))


if __name__ == '__main__':
    unittest.main()

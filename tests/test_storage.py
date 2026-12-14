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
        self.assertEqual(storage.Storage(self.file).view(), {'map': MAP})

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

    def test_reads_again_only_when_the_file_changes(self):
        s = storage.Storage(self.file)
        s.view()
        with mock.patch('json.load', side_effect=AssertionError('read twice')):
            s.view()
        Path(self.file).write_text(json.dumps({'measured': 'later'}), encoding='utf-8')
        os.utime(self.file, (1, 1))
        self.assertEqual(s.view()['map'], {'measured': 'later'})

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
            self.assertEqual(storage.path(), os.path.join(storage.p('brain'), 'ref/map.json'))


if __name__ == '__main__':
    unittest.main()

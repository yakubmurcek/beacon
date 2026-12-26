"""Backups (hub/backups.py): every row's state from the jobs' own stamps, read through the real probe on this machine."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'hub'))

import backups

NOW = 1_800_000_000.0  # a fixed whole second: every "1 h ago" below is exact on any run
JOURNAL_OK = (f'{NOW - 7200:.0f}.1 box systemd[1]: Starting secrets-check.service - check...\n'
              f'{NOW - 7196:.0f}.2 box secrets[1]:   ! Keys not in the vault yet (ask Claude to add them): /a/.env:A, /a/.env:B\n'
              f'{NOW - 3600:.0f}.1 box systemd[1]: Starting secrets-check.service - check...\n'
              f'{NOW - 3596:.0f}.5 box secrets[2]:   ok: 12 secrets on box, all present\n'
              f'{NOW - 3596:.0f}.6 box systemd[1]: Finished secrets-check.service - check.\n')


def echo(text):
    return [sys.executable, '-c', 'import sys; sys.stdout.write(' + repr(text) + ')']


class BackupsTest(unittest.TestCase):
    def setUp(self):
        # the hub's clock stands at NOW: "30 min ago" stays 30 however long the tests before this one took
        clock = mock.patch('backups.time.time', return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.dir = tempfile.mkdtemp()
        self.report = {'at': NOW - 3600, 'ok': True, 'error': '',
                       'folders': [{'name': 'Pictures', 'bytes': 2_000_000_000, 'files': 10, 'copied_to': 'box'},
                                   {'name': 'Projects', 'bytes': 3_000_000_000, 'files': 99, 'copied_to': 'box'}],
                       'excluded': [], 'repos': {'total': 40, 'no_remote': [], 'unpushed': [], 'uncommitted': []},
                       'uncovered': []}
        self.stamps = {'code_ok': NOW - 3600, 'code_offsite': NOW - 3600, 'code_restore': NOW - 86400 * 3 - 60,
                       'mac_ok': NOW - 3600}
        self.journal = JOURNAL_OK
        self.photos = f'25073|{NOW - 3600:.3f}'
        self.sizes = echo('vault/github\t6000000000\nvault/mac\t5000000000\nvault/photos\t213000000000\n')

    def cfg(self):
        files = {}
        for k, v in self.stamps.items():
            files[k] = self.write(k, f'{v:.0f}\n')
        files['code_repos'] = self.write('repos', 'me/linux-setup\nme/claude-config\nme/game\n')
        if self.report is not None:
            files['mac_report'] = self.write('report', json.dumps(self.report))
        else:
            files['mac_report'] = os.path.join(self.dir, 'missing.json')
        return {'remote': [], 'files': files,
                'commands': {'sizes': self.sizes,
                             'photos': echo(self.photos), 'keys': echo(self.journal)},
                'datasets': {'code': 'vault/github', 'photos': 'vault/photos', 'mac': 'vault/mac'},
                'setup_repos': ['me/linux-setup', 'me/claude-config'], 'places': {'box': 'box', 'offsite': 'cloud'}}

    def write(self, name, text):
        p = os.path.join(self.dir, name)
        Path(p).write_text(text)
        return p

    def read(self):
        with mock.patch.dict('backups.CONFIG', {'backups': self.cfg()}):
            b = backups.Backups()
            return b.items()['items'], b.summary()

    def test_all_fresh_is_green(self):
        items, verdict = self.read()
        self.assertEqual([x['title'] for x in items], ['Mac folders', 'Code', 'Machine setup', 'Keys and passwords', 'Photos'])
        self.assertEqual([x['tone'] for x in items], ['warn', 'good', 'good', 'good', 'good'])
        self.assertEqual((verdict['value'], verdict['tone']), ('1 to check', 'warn'))
        mac = items[0]  # fresh, but its one copy sits at home with the Mac: not safe yet
        self.assertEqual(mac['chips'], ['5.0 GB', 'copied 1 h ago'])
        self.assertEqual(mac['places'], [{'label': 'box', 'kind': 'home'}])
        self.assertEqual((mac['copies'], mac['note']), ('only at home', 'no copy outside the house yet'))
        code = items[1]
        self.assertEqual([p['label'] for p in code['places']], ['GitHub', 'box', 'cloud'])
        self.assertEqual(code['copies'], '3 places, 2 in the cloud')
        self.assertEqual(items[1]['sub'], 'all 3 GitHub repos')
        self.assertIn('restore tested 3 days ago', items[1]['note'])
        self.assertEqual(items[4]['sub'], '25,073 photos and videos')

    def test_app_data_folders_get_plain_names_biggest_first(self):
        self.assertEqual(backups.plain('Library/Group Containers/group.com.apple.VoiceMemos.shared'), 'Voice Memos')
        self.assertEqual(backups.plain('Library/Group Containers/group.com.apple.notes'), 'Notes')
        self.assertEqual(backups.plain('Library/Application Support/Wispr Flow'), 'Wispr Flow')
        self.assertEqual(backups.plain('.codex'), 'Codex sessions')
        self.assertEqual(backups.plain('.local/share/some_tool'), 'Some tool')
        folders = [{'name': n, 'bytes': b} for n, b in (('Desktop', 1), ('.codex', 9), ('Pictures', 50), ('Music', 2),
                                                        ('Movies', 3), ('Documents', 4), ('.gemini', 5))]
        self.assertEqual(backups.folder_names(folders),
                         "Pictures, app settings and AI tools' data, Documents, Movies, Music, Desktop")

    def test_whole_home_report_folds_hidden_folders_and_shows_cloud_only_drives(self):
        self.report.update(scope='whole home folder', unreadable=[], folders=[
            {'name': 'Pictures', 'bytes': 9}, {'name': 'Library', 'bytes': 8}, {'name': '.claude', 'bytes': 7},
            {'name': '.grok', 'bytes': 6}, {'name': '(files in the home folder: settings, shell history, keys)', 'bytes': 5},
            {'name': 'Public', 'bytes': 0}])
        self.report['excluded'] = [
            {'path': '~/Library/Mobile Documents', 'why': 'iCloud Drive', 'kind': 'elsewhere'},
            {'path': '~/Library/Caches', 'why': 'cache', 'kind': 'skip'}]
        items = self.read()[0]
        self.assertEqual(items[0]['sub'],
                         "Whole home folder: Pictures, app data, app settings and AI tools' data, settings and keys")
        drive = items[-1]
        self.assertEqual((drive['title'], drive['tone'], drive['copies']), ('iCloud Drive', 'warn', '1 copy (iCloud only)'))
        self.assertEqual(drive['note'], 'no second copy yet')

    def test_every_folder_is_listed_with_its_own_count_against_the_box(self):
        self.report.update(verified_at=NOW - 1800, folders=[
            {'name': 'Pictures', 'bytes': 9_000, 'files': 13026, 'atlas_files': 13026, 'missing': 0, 'changed': 0},
            {'name': 'Projects', 'bytes': None, 'files': 900, 'atlas_files': 890, 'missing': 10, 'changed': 2},
            {'name': 'Movies', 'bytes': 5_000, 'files': 3, 'atlas_files': 0, 'missing': 3, 'changed': 0},
            {'name': '.codex', 'bytes': 400, 'files': 1, 'atlas_files': 1, 'missing': 0, 'changed': 0},
            {'name': '.grok', 'bytes': 300, 'files': 2, 'atlas_files': 2, 'missing': 0, 'changed': 1},
            {'name': '(files in the home folder: settings, shell history, keys)', 'bytes': 200},
            {'name': 'Drop', 'bytes': 0, 'files': 0, 'atlas_files': 0}])
        self.report['apps'] = [{'name': 'Voice Memos', 'bytes': 100, 'files': 4, 'atlas_files': 4, 'missing': 0}]
        mac = self.read()[0][0]
        got = [(f['name'], f['count'], f['check'], f['tone']) for f in mac['folders']]
        self.assertEqual(got, [
            ('Projects', '900 files', '10 new, not on box yet', 'warn'),
            ('Pictures', '13,026 files', '✓ on box', 'good'),
            ('Movies', '3 files', '✗ not on box', 'bad'),
            ("app settings and AI tools' data", '3 files', '✓ on box · 1 changing', 'live'),
            ('settings and keys', '', 'copied, not counted', 'live')])
        dots = mac['folders'][3]['parts']
        self.assertEqual([d['name'] for d in dots], ['Codex sessions (.codex)', 'Grok (.grok)'])
        self.assertEqual(mac['apps'][0]['check'], '✓ on box')
        self.assertEqual(mac['checked'], 'counted file by file 30 min ago')
        self.assertEqual((mac['tone'], mac['note']), ('bad', 'not on box: Movies'))
        self.assertEqual(mac['sub'], '3 of 5 folders on box file for file')

    def test_unreadable_files_turn_the_mac_row_amber(self):
        self.report['unreadable'] = ['~/a', '~/b']
        mac = self.read()[0][0]
        self.assertEqual((mac['tone'], mac['note']), ('warn', '2 files could not be read last night'))

    def test_places_count_one_roof_as_one(self):
        home, cloud = backups.HOME, backups.CLOUD
        self.assertEqual(backups.copies([('box', home), ('nas', home)]), ('only at home', 'warn'))
        self.assertEqual(backups.copies([('iCloud', cloud)]), ('1 copy (iCloud only)', 'warn'))
        self.assertEqual(backups.copies([('iCloud', cloud), ('box', home)]), ('2 places, 1 in the cloud', 'good'))
        self.assertEqual(backups.copies([]), ('no copy anywhere', 'bad'))

    def test_old_stamp_turns_amber(self):
        self.stamps['code_offsite'] = NOW - 40 * 3600
        items, verdict = self.read()
        code = items[1]
        self.assertEqual(code['tone'], 'warn')
        self.assertEqual(code['note'], 'cloud copy last good 40 h ago')
        self.assertEqual((verdict['value'], verdict['tone']), ('3 to check', 'warn'))  # the Mac, the code and the setup in it

    def test_missing_report_is_amber_and_dates_from_the_stamp(self):
        self.report = None
        mac = self.read()[0][0]
        self.assertEqual(mac['tone'], 'warn')
        self.assertEqual(mac['note'], 'its folder report is not written yet')
        self.assertIn('copied 1 h ago', mac['chips'])

    def test_failed_run_is_red_with_its_reason(self):
        self.report.update(ok=False, error='disk full on box')
        mac = self.read()[0][0]
        self.assertEqual(mac['tone'], 'bad')
        self.assertEqual(mac['note'], 'last copy failed: disk full on box')

    def test_uncovered_and_unpushed_show_as_their_own_rows(self):
        self.report['uncovered'] = [{'path': '~/Games', 'bytes': 12_000_000_000}]
        self.report['repos'].update(no_remote=['scratch'], unpushed=[{'repo': 'site', 'commits': 2}],
                                    uncommitted=[{'repo': 'shop', 'files': 3}], plain_folders=['pdfs'])
        items, verdict = self.read()
        work, games = items[5], items[6]
        self.assertEqual((work['title'], work['tone'], work['sub']),
                         ('Code only on the Mac', 'warn', '1 repo GitHub does not have'))
        self.assertEqual([(f['name'], f['count'], f['check']) for f in work['folders']],
                         [('site', '2 commits', 'only on the Mac')])
        self.report['repos'].update(unpushed=[], bundled=[{'repo': 'app', 'branches': ['dev']}])
        self.assertNotIn('Code only on the Mac', [i['title'] for i in self.read()[0]])  # bundles, loose files: in the Mac copy
        self.assertEqual((games['title'], games['tone'], games['chips']), ('~/Games', 'bad', ['12 GB']))
        self.assertEqual((games['places'], games['copies']), ([], 'no copy anywhere'))
        self.assertEqual((verdict['value'], verdict['tone']), ('1 not covered', 'bad'))

    def test_the_copy_running_old_code_turns_amber(self):
        self.report['code'] = {'branch': 'main', 'behind_main': 0}
        self.assertNotIn('ran', self.read()[0][0]['note'])
        self.report['code'] = {'branch': 'langfuse-keys', 'behind_main': 0}
        mac = self.read()[0][0]
        self.assertEqual((mac['tone'], mac['note']), ('warn', 'the copy ran from branch langfuse-keys, not main'))
        self.report['code'] = {'branch': 'main', 'behind_main': 3}
        self.assertEqual(self.read()[0][0]['note'], 'the copy ran code 3 commits behind GitHub')

    def test_key_problems_come_from_the_last_run_only(self):
        self.assertEqual(self.read()[0][3]['tone'], 'good')
        self.journal = JOURNAL_OK.split(f'{NOW - 3600:.0f}.1')[0]  # the last run is the one with missing keys
        keys = self.read()[0][3]
        self.assertEqual((keys['tone'], keys['note']), ('warn', '2 keys not in the vault yet'))

    def test_old_photo_copy_says_new_ones_are_only_in_icloud(self):
        self.photos = f'25073|{NOW - 6 * 86400:.0f}'
        photos = self.read()[0][4]
        self.assertEqual(photos['tone'], 'warn')
        self.assertIn('newer photos are only in iCloud', photos['note'])

    def test_box_not_answering_is_one_red_row(self):
        down = [sys.executable, '-c', 'raise SystemExit(3)', '--']
        with mock.patch.dict('backups.CONFIG', {'backups': {**self.cfg(), 'remote': down}}):
            b = backups.Backups()
            items, verdict = b.items()['items'], b.summary()
        self.assertEqual([(x['title'], x['tone']) for x in items], [('Backups not readable', 'bad')])
        self.assertEqual(verdict['tone'], 'bad')

    def test_machine_setup_is_as_old_as_its_off_site_copy(self):
        self.stamps['code_offsite'] = NOW - 40 * 3600
        by = {x['title']: x for x in self.read()[0]}
        self.assertEqual(by['Machine setup']['tone'], by['Code']['tone'])
        self.assertNotEqual(by['Machine setup']['tone'], 'good')
        self.assertIn('cloud copy last good', by['Machine setup']['note'])

    def test_view_is_the_verdict_and_the_rows(self):
        with mock.patch.dict('backups.CONFIG', {'backups': self.cfg()}):
            v = backups.Backups().view()
        self.assertEqual(v['verdict']['value'], '1 to check')
        self.assertEqual(len(v['items']), 5)

    def test_a_disk_that_is_not_connected_holds_no_copy(self):
        self.sizes = echo('')  # zfs answers, and lists nothing: the pool is gone, the stamps are still fresh
        items, verdict = self.read()
        by = {x['title']: x for x in items}
        self.assertEqual({k: v['tone'] for k, v in by.items()},
                         {'Mac folders': 'bad', 'Code': 'warn', 'Machine setup': 'warn', 'Keys and passwords': 'warn',
                          'Photos': 'warn'})
        self.assertEqual(by['Mac folders']['copies'], 'no copy anywhere')
        self.assertEqual(by['Mac folders']['note'], 'the disk with the copy on box is not connected')
        self.assertEqual({f['tone'] for f in by['Mac folders']['folders']}, {'bad'})
        self.assertEqual([p['label'] for p in by['Code']['places']], ['GitHub', 'cloud'])
        self.assertEqual(verdict['tone'], 'bad')

    def test_a_list_that_cannot_be_read_blames_no_disk(self):
        self.sizes = [sys.executable, '-c', 'raise SystemExit(1)']
        items, _ = self.read()
        self.assertEqual([x['tone'] for x in items], ['warn', 'good', 'good', 'good', 'good'])

    def test_no_settings_no_card(self):
        with mock.patch.dict('backups.CONFIG', {'backups': {}}):
            self.assertEqual(backups.Backups().summary()['value'], 'Not readable')


if __name__ == '__main__':
    unittest.main()

import os

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))
from studio import Studio  # noqa: E402


class FakeStore:
    def __init__(self, sessions):
        self.sessions = sessions

    def live_now(self):
        return {'machines': [{'machine': 'devbox', 'sessions': self.sessions}]}

    def connect(self):
        raise sqlite3.OperationalError('no such table: tasks')  # what SQLite says on a hub without them


def s(id, project, state='working', idle=5, doing='Editing x'):
    return {'id': id, 'project': project, 'state': state, 'idle_s': idle, 'doing': doing, 'title': 'job ' + id, 'last': 1}


class StudioTest(unittest.TestCase):
    def studio(self, sessions, reply):
        self.asked = []
        def model(prompt):
            self.asked.append(prompt)
            return reply(prompt)
        return Studio(FakeStore(sessions), model=model, background=False)

    def test_sessions_fold_into_projects_and_each_tool_is_its_own_card(self):
        st = self.studio([s('a', 'snow-game'), s('b', 'snow-game', state='waiting', idle=60), s('c', 'ai-brain'),
                          s('d', 'beacon')], lambda p: None)
        view = st.run_once()
        self.assertEqual(sorted(p['key'] for p in view['projects']), ['hq', 'snow-game'])  # ai-brain + beacon: one tools card
        self.assertEqual((view['projects'][-1]['kind'], view['projects'][-1]['helpers']), ('hq', 2))
        self.assertEqual(view['projects'][-1]['what'], 'the tools the AI team works with')
        game = view['projects'][0]
        self.assertEqual((game['working'], game['helpers'], game['busy']), (True, 2, 1))
        self.assertNotIn('Snow Game', [r['name'] for r in view['resting']])

    def test_each_session_shows_as_itself_working_first(self):
        st = self.studio([s('b', 'snow-game', state='waiting', idle=60), s('a', 'snow-game')], lambda p: None)
        game = st.run_once()['projects'][0]
        self.assertEqual([(x['id'], x['title'], x['working']) for x in game['sessions']],
                         [('a', 'job a', True), ('b', 'job b', False)])

    def test_five_words_from_the_working_jobs_asked_once(self):
        def reply(p):
            return {'1': 'Animating the paywall'} if p.startswith('Your manager') else None
        st = self.studio([dict(s('a', 'habit-app'), title='Paywall: animated plan cards and price pop')], reply)
        self.assertEqual(st.run_once()['projects'][0]['doing'], 'Animating the paywall')
        st.run_once()
        self.assertEqual(sum(p.startswith('Your manager') for p in self.asked), 1)  # same jobs: no new call

    def test_an_invented_or_long_line_is_dropped(self):
        for said in ('Recording game dev YouTube videos', 'Making the paywall animated and the prices pop'):
            st = self.studio([dict(s('a', 'habit-app'), title='Paywall: animated plan cards')],
                             lambda p, said=said: {'1': said} if p.startswith('Your manager') else None)
            self.assertIsNone(st.run_once()['projects'][0]['doing'], said)

    def test_working_jobs_speak_for_the_card_else_the_waiting_ones(self):
        def said(p):
            return {'1': 'Building the feature map'} if 'Feature map' in p and 'Old' not in p else {'1': 'Old waiting job'}
        st = self.studio([dict(s('a', 'beacon'), title='Feature map: every job on one page'),
                          dict(s('b', 'beacon', state='waiting', idle=60), title='Old waiting job')], said)
        self.assertEqual(st.run_once()['projects'][0]['doing'], 'Building the feature map')
        st = self.studio([dict(s('b', 'beacon', state='waiting', idle=60), title='Old waiting job')], said)
        self.assertEqual(st.run_once()['projects'][0]['doing'], 'Old waiting job')

    def test_a_flip_keeps_the_last_line_and_waits_before_asking_again(self):
        st = self.studio([dict(s('a', 'beacon'), title='Feature map: every job'), dict(s('b', 'beacon'), title='Storage map')],
                         lambda p: {'1': 'Building the feature map'})
        st.run_once()
        st.store.sessions[1]['state'] = 'waiting'
        st.store.sessions[1]['idle_s'] = 60
        self.assertEqual(st.run_once()['projects'][0]['doing'], 'Building the feature map')
        self.assertEqual(sum(p.startswith('Your manager') for p in self.asked), 1)

    def test_a_project_only_waiting_on_him_says_so_and_old_waits_rest(self):
        st = self.studio([s('a', 'habit-app', state='waiting', idle=600), s('b', 'weddings', state='waiting', idle=7 * 3600)],
                         lambda p: None)
        view = st.run_once()
        self.assertEqual([(p['key'], p['waiting']) for p in view['projects']], [('habit-app', True)])
        self.assertIn('Wedding sites', [r['name'] for r in view['resting']])

    def test_warming_until_the_first_sample(self):
        st = self.studio([s('a', 'habit-app')], lambda p: None)
        self.assertTrue(st.view().get('warming'))
        st.run_once()
        self.assertNotIn('warming', st.view())

    def test_loose_folders_are_classified_once(self):
        def reply(p):
            return {'1': 'coaching'} if p.startswith('Which project') else None
        st = self.studio([s('a', '(home)')], reply)
        self.assertEqual(st.run_once()['projects'][0]['name'], 'Spreadsheet coaching')
        st.run_once()
        self.assertEqual(sum(p.startswith('Which project') for p in self.asked), 1)

    def test_a_session_filed_under_the_tools_shows_their_name(self):
        st = self.studio([s('a', '(home)')], lambda p: {'1': 'hq'} if p.startswith('Which project') else None)
        self.assertEqual(st.run_once()['projects'][0]['name'], st.projects['hq']['name'])

    def test_a_failed_classify_asks_again_instead_of_hiding_the_work(self):
        st = self.studio([s('a', '(home)')], lambda p: None)
        st.run_once()
        self.assertNotIn('a', st.picked)

    def test_a_card_shows_its_own_picture_else_its_emoji(self):
        import tempfile

        import studio
        with tempfile.TemporaryDirectory() as d:
            old = studio.ICON_DIR
            studio.ICON_DIR = d
            try:
                with open(os.path.join(d, 'habit-app.png'), 'wb') as f:
                    f.write(b'png')
                self.assertTrue(studio.icon_of('habit-app')['img'].startswith('/api/team/icon?k=habit-app&v='))
                self.assertEqual(studio.icon_of('snow-game'), {'emoji': '❄️'})  # config.example.json project_icons
                self.assertIsNone(studio.icon_of('weddings'))
                self.assertIsNone(studio.icon_file('../habit-app'))  # never a path outside the folder
            finally:
                studio.ICON_DIR = old


if __name__ == '__main__':
    unittest.main()

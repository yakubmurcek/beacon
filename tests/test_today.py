"""The Today page (hub/today.py): what makes a pillar done, whose hour it was, the tech ceiling, and the sales counter
staying the one in Lighthouse."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_hours import A, C, OnDay, at, corpus
from test_tasks import ROOT  # sets the example settings, never the box's own

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import hours
import today

DAY = '2026-12-14'
ID = '0b0e7c1e-0000-4000-8000-000000000001'


class Board:
    """The scoreboard's API as Lighthouse answers it."""
    def __init__(self):
        self.rows, self.away, self.asked = [], False, []

    def __call__(self, method, query='', body=None):
        self.asked.append((method, query))
        if self.away:
            raise OSError('away')
        if method == 'POST':
            self.rows.insert(0, {'day': DAY, 'at': f'{DAY}T10:00:00Z', **body})
        elif method == 'DELETE':
            self.rows = [r for r in self.rows if f"?id={r['id']}" != query]
        return {'ok': True, 'entries': self.rows}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = OnDay(os.path.join(tmp.name, 'usage.db'))
        db = os.path.join(tmp.name, 'corpus.db')
        corpus(db, [
            # 9:50 to 10:05 in one project, 14:00 to 14:10 in the one that counts for sales, both days apart
            (A, 'user', at(DAY, 9, 40), 'start', '/x/projects/beacon'),
            (A, 'assistant', at(DAY, 9, 50), 'ok', '/x/projects/beacon'),
            (A, 'user', at(DAY, 10, 5), 'next', '/x/projects/beacon'),
            (C, 'user', at(DAY, 13, 50), 'start', '/x/projects/coaching'),
            (C, 'assistant', at(DAY, 14), 'ok', '/x/projects/coaching'),
            (C, 'user', at(DAY, 14, 10), 'next', '/x/projects/coaching')])
        self.board = Board()
        self.today = today.Today(self.store, hours.Hours(self.store, corpus_db=db), self.board)

    def pillar(self, key, view=None):
        return next(p for p in (view or self.today.view())['pillars'] if p['key'] == key)


class Hours(Base):
    def test_a_slice_over_the_full_hour_is_cut_there(self):
        got = hours.per_hour([(at(DAY, 9, 50), at(DAY, 10, 5), {'x': 1})], self.store.tz)
        self.assertEqual({k: round(v['x']) for k, v in got[DAY].items()}, {9: 10, 10: 5})

    def test_time_before_midnight_shows_on_its_own_day_too(self):
        db = os.path.join(os.path.dirname(self.store.path), 'late.db')
        corpus(db, [(A, 'user', at('2026-12-12', 23, 40), 'start', '/x/projects/beacon'),
                    (A, 'assistant', at('2026-12-12', 23, 50), 'ok', '/x/projects/beacon'),
                    (A, 'user', at('2026-12-13', 0, 2), 'next', '/x/projects/beacon')])
        h = hours.Hours(self.store, corpus_db=db)
        own, after = (h.by_hour('2026-12-10', d)['days']['2026-12-12'][23] for d in ('2026-12-12', '2026-12-13'))
        self.assertEqual({p: round(m) for p, m in own.items()}, {'beacon': 12})
        self.assertEqual(own, after)

    def test_the_hours_fill_in_from_his_sessions_under_the_projects_pillar(self):
        rows = {r['hour']: r for r in self.today.view()['hours']}
        self.assertEqual([p['minutes'] for p in rows[10]['projects']], [5])
        self.assertEqual((rows[9]['pillar'], rows[10]['pillar'], rows[14]['pillar']), ('tech', 'tech', 'sales'))

    def test_his_tag_beats_the_project_and_takes_the_whole_hour(self):
        v = self.today.save('hour', {'date': DAY, 'hour': 10, 'pillar': 'sales'})
        row = next(r for r in v['hours'] if r['hour'] == 10)
        self.assertEqual((row['pillar'], row['tag']), ('sales', 'sales'))
        self.assertEqual(self.pillar('sales', v)['minutes'], 60 + 12)  # the tag, and 14:00 with its first message
        v = self.today.save('hour', {'date': DAY, 'hour': 10, 'pillar': 'food'})
        self.assertEqual([r['tag'] for r in v['hours'] if r['hour'] == 10], ['food'])  # one tag an hour
        v = self.today.save('hour', {'date': DAY, 'hour': 10, 'pillar': ''})
        self.assertEqual(next(r for r in v['hours'] if r['hour'] == 10)['pillar'], 'tech')

    def test_an_empty_hour_can_be_filled_and_makes_the_pillar_done(self):
        v = self.today.save('hour', {'date': DAY, 'hour': 7, 'pillar': 'training'})
        self.assertEqual(self.pillar('training', v)['done'][-1], 'hour')

    def test_without_the_sessions_the_page_says_so_and_keeps_his_tags(self):
        gone = today.Today(self.store, hours.Hours(self.store, corpus_db='/no/such.db'), self.board)
        v = gone.save('hour', {'date': DAY, 'hour': 7, 'pillar': 'food'})
        self.assertFalse(v['hours_ok'])
        self.assertEqual([r['hour'] for r in v['hours']], [7])


class Pillars(Base):
    def test_a_tap_is_kept_and_taken_back(self):
        v = self.today.save('mark', {'date': DAY, 'pillar': 'training', 'on': True})
        self.assertEqual(self.pillar('training', v)['done'], [''] * 6 + ['tap'])
        v = self.today.save('mark', {'date': DAY, 'pillar': 'training', 'on': False})
        self.assertEqual(self.pillar('training', v)['done'][-1], '')

    def test_a_past_day_is_its_own_and_shows_in_the_week_after_it(self):
        self.today.save('mark', {'date': '2026-12-12', 'pillar': 'food', 'on': True})
        self.assertEqual(self.pillar('food')['done'], ['', '', '', '', 'tap', '', ''])

    def test_the_capped_pillar_shows_its_share_and_takes_no_tap(self):
        tech = self.pillar('tech')
        self.assertEqual(tech['done'], [''] * 7)
        self.assertEqual(tech['share'], round(100 * 17 / 29))  # 2 + 15 minutes of tech, 2 + 10 of sales
        with self.assertRaises(ValueError):
            self.today.save('mark', {'date': DAY, 'pillar': 'tech', 'on': True})

    def test_nothing_logged_has_no_share(self):
        self.assertIsNone(today.share({}, 'tech'))

    def test_bad_taps_are_refused(self):
        for what, body in (('mark', {'pillar': 'nope', 'on': True}), ('mark', {'pillar': 'food'}),
                           ('mark', {'pillar': 'food', 'on': True, 'date': '2026-12-15'}),
                           ('hour', {'hour': 24, 'pillar': 'food'}),
                           ('hour', {'hour': True, 'pillar': 'food'}), ('note', {'text': 'x' * 501}),
                           ('sales', {'kind': 'invoiced'}),
                           ('sales', {'undo': '../x'}), ('sales', {'kind': 'sent', 'id': '../x'}),
                           ('mark', {'pillar': 'food', 'on': True, 'date': 'soon'})):
            with self.subTest(what=what, body=body), self.assertRaises(ValueError):
                self.today.save(what, body)
        with self.assertRaises(LookupError):
            self.today.save('view', {})


class Diary(Base):
    def test_his_line_is_kept_per_day_and_older_ones_are_listed(self):
        self.today.save('note', {'date': '2026-12-13', 'text': ' Called the gym '})
        v = self.today.save('note', {'date': DAY, 'text': 'Slow start'})
        self.assertEqual((v['note'], v['diary']), ('Slow start', [{'date': '2026-12-13', 'note': 'Called the gym'}]))
        self.assertEqual(self.today.save('note', {'date': DAY, 'text': ''})['note'], '')


class Sales(Base):
    def test_an_act_goes_to_the_scoreboard_and_makes_the_pillar_done(self):
        v = self.today.save('sales', {'kind': 'sent', 'note': 'Eva', 'id': ID})
        self.assertEqual((v['sales']['day']['sent'], self.pillar('sales', v)['done'][-1]), (1, 'count'))
        self.assertIn(('POST', ''), self.board.asked)
        with self.store.connect() as con:
            self.assertEqual(con.execute('SELECT count(*) FROM day_marks').fetchone()[0], 0)  # no second counter
        v = self.today.save('sales', {'undo': ID})
        self.assertEqual(v['sales']['week']['sent'], 0)

    def test_a_silent_counter_shows_as_silent_never_as_zero(self):
        self.board.away = True
        v = self.today.view()
        self.assertIsNone(v['sales'])
        with self.assertRaises(OSError):
            self.today.save('sales', {'kind': 'sent'})

    def test_a_silent_counter_is_left_alone_so_his_other_taps_do_not_wait(self):
        self.board.away = True
        self.today.view()
        asked = len(self.board.asked)
        self.today.save('mark', {'date': DAY, 'pillar': 'food', 'on': True})
        self.assertEqual(len(self.board.asked), asked)
        self.board.away = False
        later = today.time.monotonic() + today.BOARD_REST + 1
        with mock.patch.object(today.time, 'monotonic', return_value=later):
            self.assertIsNotNone(self.today.view()['sales'])

    def test_an_act_sent_without_an_id_gets_one(self):
        self.today.save('sales', {'kind': 'call'})
        self.assertRegex(self.board.rows[0]['id'], today.ID)

    def test_the_call_reaches_the_app_as_its_own_page(self):
        seen = {}

        class App(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.update(path=self.path, origin=self.headers['Origin'], host=self.headers['X-Hub-Host'],
                            body=json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                ok = seen['body']['kind'] == 'sent'
                out = json.dumps({'ok': True} if ok else {'error': 'no such kind'}).encode()
                self.send_response(200 if ok else 400)
                self.send_header('Content-Length', str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(('127.0.0.1', 0), App)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with mock.patch.object(today.apps, 'url', return_value=f'http://127.0.0.1:{srv.server_port}'):
            self.assertEqual(today.board('POST', '', {'kind': 'sent'}), {'ok': True})
            with self.assertRaisesRegex(ValueError, 'no such kind'):
                today.board('POST', '', {'kind': 'x'})
        self.assertEqual((seen['path'], seen['origin']), (today.BOARD, f"http://{seen['host']}"))


class Labs(Base):
    def test_a_row_per_pillar_with_the_ceiling_in_words(self):
        rows = {i['title']: i for i in self.today.labs()['items']}
        self.assertEqual(rows['Tech']['tone'], 'warn')
        self.assertIn('ceiling 10 %', rows['Tech']['sub'])
        self.assertIn('not yet', rows['Food']['sub'])


if __name__ == '__main__':
    unittest.main()

"""The networking scout's page (hub/eventscout.py): runs kept as files, every number counted once, who may read and write."""
import copy
import datetime
import importlib
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

from tests.test_tasks import LiveHub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
eventscout = importlib.import_module('eventscout')
EventScout, calendar_file = eventscout.EventScout, eventscout.calendar_file


def ev(n=1, **more):
    return {'title': f'Meetup {n}', 'url': f'https://example.com/{n}', 'start': f'2030-01-{n:02d}T18:00:00', 'city': 'Brno',
            'price': 'free', 'why': 'Owners', 'clients': 7, 'job': 3, 'access': 'open', 'access_note': '', 'link': 'ok',
            'found_by': ['a'], 'remembered': False, 'series': None, **more}


def agent(name, start, end, steps=()):
    clock = '2029-12-31T06:{:02d}:00Z'.format
    return {'name': name, 'model': 'claude-sonnet-5', 'start': clock(start), 'end': clock(end), 'tokens_out': 100,
            'sites': ['example.com'], 'steps': [{'t': clock(t), 'kind': kind, 'what': what} for t, kind, what in steps]}


RUN = {'at': '2029-12-31T07:20:00', 'pinged': True, 'found': {'a': 2, 'b': 2}, 'missing': [],
       'events': [ev(1), ev(2, found_by=['a', 'b'], access='closed', access_note='Members only'),
                  ev(3, found_by=['b'], link='dead'),
                  ev(4, found_by=[], remembered=True, series=0)],
       'picks': [], 'sent': ['https://example.com/1|2030-01-01T18:00:00'],
       'trace': {'agents': [agent('a', 0, 8, [(1, 'search', 'meetups'), (2, 'open', 'example.com')]),
                            agent('b', 0, 9, [(3, 'read', 'example.com')]), agent('lead', 9, 15)]}}
TOKEN = {'Authorization': 'Bearer tok'}


def run(**more):
    return {**copy.deepcopy(RUN), **more}


class Boxes:
    def __init__(self, jobs):
        self.jobs = jobs

    def view(self):
        return {'machines': [{'machine': 'box', 'jobs': self.jobs}]}


class Runs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, 'eventscout')
        self.es = EventScout(self.folder)

    def test_no_run_yet_is_an_answer(self):
        self.assertEqual(self.es.view(), {'list': {'at': None, 'events': []}, 'marks_ok': True,
                                          'after': [], 'went': 0,
                                          'runs': [], 'run': None, 'job': None, 'late_days': 8, 'map': {}})
        self.assertEqual(self.es.items()['items'], [])

    def test_the_numbers_are_counted_from_the_events(self):
        self.es.save(run())
        n = self.es.view()['runs'][0]
        want = {'events': 4, 'new': 3, 'remembered': 1, 'found': 4, 'only_a': 1, 'only_b': 1, 'both': 1, 'shut': 1, 'sent': 1,
                'picked': 0, 'sites': 1, 'steps': 3, 'seconds': 900, 'tokens': 300, 'trial': False, 'failed': None}
        self.assertEqual({k: n[k] for k in want}, want)
        self.assertEqual(n['links'], {'ok': 3, 'blocked': 0, 'dead': 1, 'unknown': 0})
        self.assertEqual(n['only_a'] + n['only_b'] + n['both'], n['new'])

    def test_the_page_gets_marks_and_seconds(self):
        self.es.save(run())
        r = self.es.view()['run']
        self.assertEqual([e['sent'] for e in r['events_list']], [True, False, False, False])
        self.assertEqual(r['agents'][0]['steps'], [[60.0, 'search', 'meetups'], [120.0, 'open', 'example.com']])
        self.assertEqual((r['agents'][2]['start'], r['agents'][2]['end']), (540.0, 900.0))
        self.assertEqual(r['code'][0], 900.0)
        self.assertGreaterEqual(r['code'][1], r['code'][0])

    def test_the_known_sites_count_apart_from_what_the_scouts_added(self):
        luma, broken = {'name': 'luma.com', 'events': 4, 'problem': ''}, {'name': 'x.cz', 'problem': 'bot check'}
        self.es.save(run(found={'a': 2, 'b': 2, 'c': 5}, sources=[luma, {**broken, 'events': 'n/a'}, {'events': 1}, 7],
                         events=[ev(1, found_by=['c']), ev(2, found_by=['a', 'c']), ev(3, found_by=['a', 'b']), ev(4)],
                         dropped=[{'title': 'Salsa', 'url': 'javascript:alert(1)', 'why': 'a dance class'}, {}],
                         unjudged=[{'title': 'Mixer', 'url': 'https://e.cz'}]))
        view = self.es.view()
        n, r = view['runs'][0], view['run']
        self.assertEqual([n[k] for k in ('known', 'only_a', 'both', 'only_b', 'new', 'found')], [2, 1, 1, 0, 4, 9])
        self.assertEqual(r['sources'], [luma, {**broken, 'events': 0}])
        self.assertEqual(r['dropped'], [{'title': 'Salsa', 'url': '', 'why': 'a dance class'}])
        self.assertEqual(r['unjudged'], [{'title': 'Mixer', 'url': 'https://e.cz', 'why': ''}])

    def test_a_run_from_before_the_known_sites_still_reads(self):
        self.es.save(run())
        view = self.es.view()
        self.assertEqual((view['runs'][0]['known'], view['run']['sources'], view['run']['dropped']), (0, [], []))

    def test_every_try_is_kept_with_its_cost(self):
        tries = [{'name': 'a', 'try': 1, 'seconds': 2100, 'cost': None, 'result': 'took too long'},
                 {'name': 'a', 'try': 2, 'seconds': 600, 'cost': 1.5, 'result': 'ok'},
                 {'name': 'lead', 'try': 1, 'seconds': 90, 'cost': 0.504, 'result': 'ok'}]
        self.es.save(run(tries=[*tries, {'name': 'x'}, 3]))
        r = self.es.view()['run']
        self.assertEqual((r['tries'], r['cost']), (tries, 2.0))
        self.es.save(run())  # a run from before tries were kept says nothing about its cost
        self.assertEqual((self.es.view()['run']['tries'], self.es.view()['run']['cost']), ([], None))

    def test_the_same_run_again_replaces_it(self):
        self.es.save(run())
        self.es.save(run(events=[ev(1)]))
        self.assertEqual([r['events'] for r in self.es.view()['runs']], [1])
        self.assertEqual(os.listdir(self.folder), ['2029-12-31T07-20-00.json'])

    def test_a_failed_run_is_told_and_the_last_list_stays(self):
        self.es.save(run())
        self.es.save(run(at='2030-01-07T07:20:00', events=[], failed='Both scouts ran out of time.'))
        v = self.es.view()
        self.assertEqual(v['runs'][0]['failed'], 'Both scouts ran out of time.')
        self.assertEqual(v['run']['id'], '2029-12-31T07-20-00')
        self.assertEqual(self.es.view('2030-01-07T07-20-00')['run']['events'], 0)
        self.assertRaises(ValueError, self.es.view, '../usage')

    def test_a_broken_file_never_hides_the_others(self):
        self.es.save(run())
        with open(os.path.join(self.folder, '2030-01-07T07-20-00.json'), 'w', encoding='utf-8') as f:
            f.write('{"at":')
        with self.assertLogs('beacon.eventscout', 'WARNING'):
            self.assertEqual(len(self.es.view()['runs']), 1)

    def test_what_is_no_run_is_refused_and_not_kept(self):
        bad = [[], {}, run(at='../../x'), run(at='2029-12-31'), run(events={}), run(events=[ev(1, url='javascript:alert(1)')]),
               run(events=[ev(1, clients=11)]), run(events=[ev(1, job=None)]), run(events=[ev(1, start='soon')]),
               run(events=[ev(1, title='')])]
        for body in bad:
            with self.subTest(str(body)[:60]):
                self.assertRaises(ValueError, self.es.save, body)
        self.assertFalse(os.path.exists(self.folder))

    def test_an_unknown_word_never_breaks_the_page(self):
        broken = {**agent('b', 5, 9), 'start': 'yesterday'}
        self.es.save(run(trace={'agents': [{**agent('a', 0, 8), 'model': '<synthetic>'}]}))
        self.assertEqual(self.es.view()['run']['agents'][0]['model'], '')
        self.es.save(run(events=[ev(1, access='maybe', link='?', series=5, city='')],
                         trace={'agents': [broken, {'name': 'x'}, 3]}))
        r = self.es.view()['run']
        e = r['events_list'][0]
        self.assertEqual((e['access'], e['link'], e['series'], e['city'], r['agents']), ('unknown', 'unknown', None, '?', []))

    def test_the_job_comes_from_its_machine(self):
        job = {'name': 'event-scout', 'status': 'ok', 'last_run': 1, 'next_run': 2}
        self.assertEqual(EventScout(self.folder, Boxes([{'name': 'other'}, job])).job(),
                         {'machine': 'box', 'status': 'ok', 'last_run': 1, 'next_run': 2})
        self.assertIsNone(EventScout(self.folder, Boxes([])).job())

    def test_labs_lists_what_is_still_to_come_best_first(self):
        self.es.save(run(events=[ev(1, clients=9), ev(3, clients=4, access='closed'), ev(5, clients=8),
                                  ev(6, clients=8, series=2)]))
        got = self.es.items(datetime.date(2030, 1, 2))
        self.assertEqual([i['title'] for i in got['items']], ['Meetup 5', 'Meetup 3'])
        self.assertEqual((got['worth'], got['items'][0]['tone'], got['items'][1]['tone']), (1, 'good', ''))
        self.assertIn('write to the organizer first', got['items'][1]['sub'])


CLUB = 'https://www.example.com/club/'


def club(day, **more):
    return ev(day, title=f'Breakfast club, room {day % 2 + 1}', url=CLUB, city='Praha', **more)


class HisMarks(unittest.TestCase):
    NOW = '2029-12-31T12:00'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, 'eventscout')
        self.es = EventScout(self.folder)
        self.es.save(run(events=[club(1), ev(2), club(8, series=0), club(15, series=0), ev(3, clients=9)]))

    def coming(self, now=NOW):
        return {e['start'][8:10]: e for e in self.es.coming(self.es.runs(), now)['list']['events']}

    def mark(self, e, mark, on=True, now=NOW):
        return self.es.mark({'url': e['url'], 'start': e['start'], 'mark': mark, 'on': on}, now)

    def flagged(self, flag, now=NOW):
        return sorted(day for day, e in self.coming(now).items() if e[flag])

    def test_best_first_with_the_dates_of_a_club_under_one_number(self):
        events = self.es.coming(self.es.runs(), self.NOW)['list']['events']
        self.assertEqual([e['start'][8:10] for e in events], ['03', '01', '02', '08', '15'])
        self.assertEqual([e['club'] for e in events], [4, 0, 1, 0, 0])

    def test_going_is_one_date_and_is_read_back_by_a_new_hub(self):
        got = self.mark(club(8), 'going')
        self.assertEqual([e['start'][8:10] for e in got['list']['events'] if e['going']], ['08'])
        self.es = EventScout(self.folder)
        self.assertEqual(self.flagged('going'), ['08'])
        self.mark(club(8), 'going', on=False)
        self.assertEqual(self.flagged('going'), [])

    def test_not_for_me_hides_every_date_and_undo_brings_them_and_going_back(self):
        self.mark(club(8), 'going')
        self.mark(club(1), 'hidden')
        self.assertEqual(self.flagged('hidden'), ['01', '08', '15'])
        self.assertEqual([i['title'] for i in self.es.items(datetime.date(2030, 1, 1))['items']], ['Meetup 3', 'Meetup 2'])
        self.mark(club(15), 'hidden', on=False)  # any of its dates lifts it
        self.assertEqual((self.flagged('hidden'), self.flagged('going')), ([], ['08']))

    def test_a_new_run_keeps_the_marks_and_never_brings_a_hidden_event_back(self):
        self.mark(club(1), 'hidden')
        self.mark(ev(2), 'hidden')
        self.mark(ev(3), 'going')
        later = '2030-01-01T20:00'
        self.es.save(run(at='2030-01-01T07:20:00', events=[
            club(22), club(29, series=0),                                              # only new dates of the club
            ev(2, url='http://other.example.org/x', start='2030-01-02T19:00:00'),       # the same evening under another link
            ev(3, start='2030-01-03T17:30:00'), ev(4)]))                               # its hour was corrected
        self.assertEqual(self.flagged('hidden', later), ['02', '22', '29'])
        self.assertEqual(self.flagged('going', later), ['03'])
        self.assertFalse(self.coming(later)['03']['gone'])
        moved = self.coming(later)['03']
        self.mark(moved, 'going', on=False, now=later)
        self.assertEqual(self.flagged('going', later), [])

    def test_another_event_on_the_same_page_is_not_hidden_with_it(self):
        self.es.save(run(events=[ev(1, url=CLUB, title='Sales training'), ev(2, url=CLUB, title='Robotics evening')]))
        self.mark(ev(1, url=CLUB), 'hidden')
        self.assertEqual(self.flagged('hidden'), ['01'])

    def test_on_a_shared_platform_only_the_same_groups_dates_are_hidden(self):
        mine, other = 'https://www.meetup.com/founders/events/1', 'https://www.meetup.com/sales-club/events/2'
        self.es.save(run(events=[ev(1, url=mine, title='Breakfast'), ev(2, url=other, title='Breakfast'),
                                 ev(3, url=mine + '3', title='Breakfast'),
                                 ev(4, url='https://lu.ma/a1', title='Pitch night'),
                                 ev(5, url='https://lu.ma/b2', title='Pitch night')]))
        self.mark(ev(1, url=mine, title='Breakfast'), 'hidden')
        self.mark(ev(4, url='https://lu.ma/a1', title='Pitch night'), 'hidden')
        self.assertEqual(self.flagged('hidden'), ['01', '03', '04'])

    def test_signed_up_hangs_on_going_and_survives_a_moved_hour(self):
        with self.assertRaisesRegex(ValueError, 'Going first'):
            self.mark(ev(3), 'signed')
        self.mark(ev(3), 'going')
        self.mark(ev(3), 'signed')
        self.assertEqual(self.flagged('signed'), ['03'])
        later = '2030-01-01T20:00'
        moved = ev(3, start='2030-01-03T17:30:00')
        self.es.save(run(at='2030-01-01T07:20:00', events=[moved, ev(4)]))
        self.assertEqual(self.flagged('signed', later), ['03'])
        self.mark(moved, 'signed', on=False, now=later)
        self.assertEqual((self.flagged('signed', later), self.flagged('going', later)), ([], ['03']))
        self.mark(moved, 'signed', now=later)
        self.mark(moved, 'going', on=False, now=later)
        self.mark(moved, 'going', now=later)
        self.assertEqual(self.flagged('signed', later), [])  # he cancelled: going again starts with signing up

    def test_a_form_that_takes_no_one_is_a_closed_door(self):
        shut = {'required': True, 'closed': True}
        self.es.save(run(events=[ev(1, registration=shut), ev(2, registration=shut, access='waitlist'), ev(3)]))
        self.assertEqual([e['access'] for e in self.coming().values()], ['closed', 'waitlist', 'open'])

    def test_new_is_what_no_list_of_an_earlier_week_had(self):
        self.assertEqual(self.flagged('new'), [])  # the first list has nothing to be newer than
        self.es.save(run(at='2030-01-07T07:20:00', events=[
            club(15), club(22, series=0), ev(20), ev(21, url='http://www.example.com/2/', title='Meetup 2'),
            ev(22, title='Meetup 3')]))  # its next date under a link of its own
        now = '2030-01-07T09:00'
        self.assertEqual(self.flagged('new', now), ['20'])  # a new date of a known club is not a new event
        self.es.save(run(at='2030-01-08T07:20:00', events=[ev(20), ev(23)]))  # a second run the next day
        self.assertEqual(self.flagged('new', now), ['20', '23'])

    def test_the_way_there_comes_from_the_settings(self):
        towns = ['Springfield', 'shelbyville (Old Town)', 'Nowhere', 'Capital City 7', 'Springfielder']
        self.es.save(run(events=[ev(i, city=t) for i, t in enumerate(towns, 1)]))
        self.assertEqual({d: e['trip'] for d, e in self.coming().items()}, {'01': 0, '02': 1, '03': None, '04': 3.5, '05': None})

    def test_what_signing_up_takes_is_checked_and_kept_with_the_mark(self):
        full = {'required': True, 'limited': True, 'url': 'https://example.com/form', 'deadline': '2030-01-02', 'closed': False}
        odd = {'required': 'x', 'url': 'javascript:x', 'deadline': 'soon'}
        self.es.save(run(events=[ev(1, registration=full), ev(2, registration=odd), ev(3)]))
        got = self.coming()
        want = {'required': True, 'limited': True, 'url': 'https://example.com/form', 'deadline': '2030-01-02'}
        none = {'required': None, 'limited': False, 'url': '', 'deadline': None}
        self.assertEqual([got[d]['signup'] for d in ('01', '02', '03')], [want, none, none])
        self.mark(ev(1), 'going')
        self.es.save(run(at='2030-01-01T07:20:00', events=[ev(4)]))  # the new list lost it
        self.assertEqual(self.coming('2030-01-01T08:00')['01']['signup'], want)

    def test_a_date_he_goes_to_stays_when_the_new_list_lost_it(self):
        self.mark(ev(3), 'going')
        self.es.save(run(at='2030-01-01T07:20:00', events=[ev(4)]))
        got = self.coming('2030-01-01T20:00')
        self.assertEqual({day: (e['going'], e['gone']) for day, e in got.items()}, {'03': (True, True), '04': (False, False)})
        self.assertEqual(self.flagged('going', '2030-01-04T08:00'), [])  # its day is over

    def test_undo_brings_back_a_date_only_his_mark_kept(self):
        self.mark(ev(3), 'going')
        later = '2030-01-01T20:00'
        self.es.save(run(at='2030-01-01T07:20:00', events=[ev(4)]))
        self.mark(ev(3), 'going', on=False, now=later)
        self.assertEqual(sorted(self.coming(later)), ['04'])
        self.mark(ev(3), 'going', now=later)
        self.assertEqual((self.flagged('going', later), self.flagged('gone', later)), (['03'], ['03']))
        with self.assertRaises(ValueError):
            self.mark(ev(5), 'going', now=later)  # never on the list: still refused

    def test_a_club_with_a_link_per_date_stays_hidden_and_comes_back_whole(self):
        def date(day, **more):
            return ev(day, title='Breakfast club', **more)
        self.es.save(run(events=[date(1), date(8, series=0), ev(3)]))
        self.mark(date(1), 'hidden')
        later = '2030-01-02T12:00'  # the date he tapped is over
        self.assertEqual(self.flagged('hidden', later), ['08'])
        self.mark(date(8), 'hidden', on=False, now=later)
        self.assertEqual(self.flagged('hidden', later), [])
        self.mark(date(8), 'hidden', now=later)
        self.es.save(run(at='2030-01-02T07:20:00', events=[
            date(15), date(22, series=0), date(16, city='Praha'), date(17, url='https://other.example.org/17')]))
        self.assertEqual(self.flagged('hidden', later), ['15', '22'])  # another city or site may be another club

    def test_what_is_over_is_left_out(self):
        self.assertEqual(sorted(self.coming('2030-01-02T18:01')), ['03', '08', '15'])
        self.mark(ev(2), 'going')
        self.assertIn('02', self.coming('2030-01-02T18:01'))  # he may be on his way: the day he goes stays whole
        self.es.save(run(events=[ev(5, start='2030-01-05T00:00:00'), ev(6, start='2030-01-06')]))
        self.assertEqual(sorted(self.coming('2030-01-05T23:00')), ['05', '06'])  # no hour known: until the day is over
        self.assertEqual(sorted(self.coming('2030-01-07T00:00')), [])

    def test_a_club_whose_first_date_is_over_still_shows(self):
        self.assertEqual([i['title'] for i in self.es.items(datetime.date(2030, 1, 4))['items']], ['Breakfast club, room 1'])

    def test_how_it_was_is_asked_once_and_stays_with_the_club(self):
        self.mark(club(1), 'going')
        self.assertRaises(ValueError, self.mark, club(1), 'good', now='2030-01-01T23:00')  # its day is not over
        after = '2030-01-02T09:00'
        self.assertRaises(ValueError, self.mark, ev(9), 'good', now=after)  # he never went there
        view = self.es.coming(self.es.runs(), after)
        self.assertEqual(([e['title'] for e in view['after']], view['went']), (['Breakfast club, room 2'], 0))
        got = self.mark(club(1), 'poor', now=after)
        self.assertEqual((got['after'], got['went']), ([], 1))
        self.assertEqual({e['start'][8:10]: e['been'] for e in got['list']['events']},
                         {'02': None, '03': None, '08': 'poor', '15': 'poor'})
        got = self.mark(club(1), 'good', now=after)  # a new answer replaces the old one
        self.assertEqual((got['went'], self.coming(after)['08']['been']), (1, 'good'))
        later = club(1) | {'start': '2030-01-08T18:00', 'url': 'https://e.org/one-link-a-date'}
        poor = [('good', club(1)), ('poor', later)]
        with mock.patch.object(self.es.marks, 'read', return_value=(
                {**self.es.marks.read()[0], 'good': {}, 'poor': {}} | {k: {'x': e} for k, e in poor}, True)):
            self.assertEqual(self.coming(after)['15']['been'], 'poor')  # the last answer, also from a date with its own link
        got = self.mark(club(1), 'missed', now=after)
        self.assertEqual((got['after'], got['went'], self.coming(after)['08']['been']), ([], 0, None))
        self.assertEqual(len(self.mark(club(1), 'missed', False, now=after)['after']), 1)  # undo asks again
        self.assertEqual(self.es.coming(self.es.runs(), '2030-01-16T09:00')['after'], [])  # not for ever

    def test_the_calendar_file_has_alerts_and_survives_odd_text(self):
        name = 'Žluťoučký kůň; oběd, a ještě něco opravdu dlouhého na konec\nEND:VEVENT'
        raw = self.es_file(title=name, start='2030-01-03T18:00', city='Capital City')
        self.assertTrue(all(len(line) <= 75 for line in raw.split(b'\r\n')))
        lines = raw.decode().replace('\r\n ', '').split('\r\n')
        self.assertIn('SUMMARY:' + name.replace(';', '\\;').replace(',', '\\,').replace('\n', '\\n'), lines)
        self.assertEqual(lines.count('END:VEVENT'), 1)
        self.assertEqual([x for x in lines if x.startswith('TRIGGER')], ['TRIGGER:-P1D', 'TRIGGER:-PT270M'])  # 3.5 h and 1
        start, end = (next(x for x in lines if x.startswith(k)).split(':')[1] for k in ('DTSTART', 'DTEND'))
        self.assertRegex(start, r'^20300103T\d{6}Z$')
        self.assertEqual(int(end[9:11]) - int(start[9:11]), 2)

    def test_without_an_hour_the_calendar_takes_the_whole_day(self):
        for start in ('2030-01-03', '2030-01-03T00:00:00'):
            text = self.es_file(start=start).decode()
            self.assertIn('DTSTART;VALUE=DATE:20300103\r\nDTEND;VALUE=DATE:20300104', text)
            self.assertEqual(re.findall(r'TRIGGER:(\S+)', text), ['-PT15H'])

    def es_file(self, **more):
        return calendar_file({**ev(3), 'note': '', **more})

    def test_a_broken_marks_file_never_breaks_the_page_and_is_kept(self):
        path = os.path.join(self.folder, 'marks.json')
        for text in ('{"going":', '[]', '{"going": {"x": 3}}'):
            with self.subTest(text), self.assertLogs('beacon.eventscout', 'WARNING'):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
                v = self.es.view()
                self.assertEqual((v['marks_ok'], len(v['runs'])), (False, 1))
        with self.assertLogs('beacon.eventscout', 'WARNING'):
            self.assertTrue(self.mark(ev(2), 'going')['marks_ok'])
        self.assertEqual(self.flagged('going'), ['02'])
        aside = [n for n in os.listdir(self.folder) if n.startswith('marks.json.broken-')]
        self.assertEqual(len(aside), 1)

    def test_what_is_no_mark_is_refused(self):
        for body in ([], {}, {**ev(2), 'mark': 'maybe', 'on': True}, {**ev(2), 'mark': 'going', 'on': 1},
                     {**ev(9), 'mark': 'going', 'on': True}, {**ev(2), 'start': ['x'], 'mark': 'going', 'on': True}):
            with self.subTest(str(body)[:60]):
                self.assertRaises(ValueError, self.es.mark, body, self.NOW)
        self.assertFalse(os.path.exists(os.path.join(self.folder, 'marks.json')))


class Routes(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server.Handler.eventscout = EventScout(os.path.join(self.tmp.name, 'eventscout'))
        self.server.Handler.trips = importlib.import_module('trips').Trips(self.tmp.name)

    def test_only_the_token_writes_and_only_he_or_the_token_reads(self):
        self.assertEqual(self.call('/api/eventscout', RUN)[0], 401)
        self.assertEqual(self.call('/api/eventscout', RUN, self.me())[0], 403)
        self.assertEqual(self.call('/api/eventscout', RUN, TOKEN), (200, {'ok': True, 'run': '2029-12-31T07-20-00', 'events': 4}))
        self.assertEqual(self.call('/api/eventscout')[0], 401)
        for who in (TOKEN, self.me()):
            self.assertEqual(self.call('/api/eventscout', headers=who)[1]['run']['events'], 4)

    def test_only_his_login_marks(self):
        self.call('/api/eventscout', RUN, TOKEN)
        body = {'url': 'https://example.com/3', 'start': ev(3)['start'], 'mark': 'going', 'on': True}
        path = '/api/eventscout/mark'
        self.assertEqual(self.call(path, body)[0], 401)
        self.assertEqual(self.call(path, body, TOKEN)[0], 403)
        self.assertFalse(any(e['going'] for e in self.call('/api/eventscout', headers=TOKEN)[1]['list']['events']))
        code, got = self.call(path, body, self.me())
        self.assertEqual((code, [e['url'] for e in got['list']['events'] if e['going']]), (200, ['https://example.com/3']))
        self.assertEqual(self.call(path, {**body, 'mark': 'x'}, self.me())[0], 400)

    def test_the_calendar_file_is_for_his_login_and_a_listed_event(self):
        self.call('/api/eventscout', RUN, TOKEN)
        path = '/api/eventscout/event.ics?url=https%3A%2F%2Fexample.com%2F3&start='
        self.assertEqual(self.call(path + ev(3)['start'])[0], 401)
        code, body = self.call(path + ev(3)['start'], headers=self.me())
        self.assertEqual((code, body[:15]), (200, b'BEGIN:VCALENDAR'))
        self.assertEqual(self.call(path + 'x', headers=self.me())[0], 404)

    def test_bad_input_is_a_400(self):
        for body in ({'at': 'x'}, run(events=[3]), run(trace={'agents': [{**agent('a', 0, 1), 'tokens_out': [1]}]})):
            with self.subTest(json.dumps(body)[:50]):
                self.assertEqual(self.call('/api/eventscout', body, TOKEN)[0], 400)
        self.assertEqual(self.call('/api/eventscout?run=nope', headers=TOKEN)[0], 400)


if __name__ == '__main__':
    unittest.main()

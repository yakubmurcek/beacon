"""The way to an event and back (hub/trips.py): which rides fit, which one is best, what the carriers' answers become."""
import datetime
import importlib
import os
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

from tests.test_tasks import LiveHub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
trips = importlib.import_module('trips')
TOKEN = {'Authorization': 'Bearer tok'}
FAR = 'Capital City'         # config.example.json: rides from both carriers, Shelbyville has none
D1, D2, D3 = '2030-01-10', '2030-01-11', '2030-01-12'


def rj(dep, arr, price, seats=9):
    return {'departureTime': f'{dep}:00.000+01:00', 'arrivalTime': f'{arr}:00.000+01:00', 'priceFrom': price,
            'transfersCount': 0, 'freeSeatsCount': seats, 'bookable': True, 'vehicleTypes': ['TRAIN'],
            'departureStationId': 11, 'arrivalStationId': 22}


def fb(dep, arr, price, status='available', legs=1):
    ends = {'departure': {'date': f'{dep}:00+01:00', 'station_id': 'a'},
            'arrival': {'date': f'{arr}:00+01:00', 'station_id': 'b'}}
    return {**ends, 'status': status, 'price': {'total': price, 'total_with_platform_fee': price + 18}, 'legs': [{}] * legs}


class Carriers:
    """Answers like the two services do and keeps what was asked. Rides by (from home?, day)."""

    def __init__(self, regiojet=None, flixbus=None):
        self.rj, self.fb, self.asked = regiojet or {}, flixbus or {}, []

    def __call__(self, url, headers):
        q = dict(urllib.parse.parse_qsl(url.partition('?')[2]))
        if 'consts/locations' in url:
            return [{'cities': [{'name': 'Springfield', 'stations': [{'id': 11, 'name': 'West'}]},
                                {'name': FAR, 'stations': [{'id': 22, 'name': 'Main'}]}]}]
        if 'routes/search' in url:
            key = (q['fromLocationId'] == '1', q['departureDate'])
            self.asked.append(key)
            return {'routes': self.rj.get(key, [])}
        d, m, y = q['departure_date'].split('.')
        key = (q['from_city_id'] == 'home', f'{y}-{m}-{d}')
        self.asked.append(key)
        if isinstance(self.fb, Exception):
            raise self.fb
        return {'trips': [{'results': {str(i): r for i, r in enumerate(self.fb.get(key, []))}}],
                'stations': {'a': {'name': 'Bus A'}, 'b': {'name': 'Bus B'}}}


class Planner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, 'eventscout')

    def way(self, get, first=f'{D1}T18:00', last=None, town=FAR):
        self.trips = trips.Trips(self.folder, get)
        return self.trips.way(town, first, last or first)

    @staticmethod
    def dep(leg):
        return {k: r['dep'][11:] for k, r in leg.items()} if leg else None

    def test_a_ride_fits_the_event_and_the_three_picks_differ(self):
        there = {(True, D1): [rj(f'{D1}T13:00', f'{D1}T16:20', 400), rj(f'{D1}T14:10', f'{D1}T17:21', 100),
                              rj(f'{D1}T14:00', f'{D1}T17:00', 9, seats=0)]}
        bus = {(True, D1): [fb(f'{D1}T10:00', f'{D1}T16:00', 100, legs=2), fb(f'{D1}T03:00', f'{D1}T14:00', 1),
                            fb(f'{D1}T12:00', f'{D1}T17:00', 1, status='sold_out')]}
        w = self.way(Carriers(there, bus))
        # 17:21 leaves under 40 minutes; the sold out ones and the one at three in the morning are no offer
        self.assertEqual(self.dep(w['there']), {'best': '13:00', 'cheapest': '10:00', 'fastest': '13:00'})
        cheap, best = w['there']['cheapest'], w['there']['best']
        self.assertEqual([cheap[k] for k in ('price', 'changes', 'kind', 'minutes', 'from')], [118, 1, 'bus', 360, 'Bus A'])
        self.assertEqual((best['kind'], best['from'], best['to']), ('train', 'Springfield West', 'Capital City Main'))
        self.assertIn(f'departureDate={D1}', best['link'])
        self.assertIsNone(w['back'])

    def test_a_dawn_ride_is_taken_when_nothing_else_makes_it(self):
        rides = {(True, D1): [rj(f'{D1}T04:00', f'{D1}T07:10', 400), rj(f'{D1}T09:00', f'{D1}T12:10', 100)]}
        self.assertEqual(self.dep(self.way(Carriers(rides), f'{D1}T08:00')['there'])['best'], '04:00')

    def test_a_bus_that_costs_the_night_loses_to_the_train(self):
        rides = {(False, D1): [rj(f'{D1}T20:30', f'{D1}T23:50', 1), rj(f'{D1}T21:49', f'{D2}T00:57', 549)],
                 (False, D2): [rj(f'{D2}T07:40', f'{D2}T10:57', 200)]}
        bus = {(False, D1): [fb(f'{D1}T22:25', f'{D2}T04:20', 100), fb(f'{D2}T03:20', f'{D2}T08:10', 1)]}
        w = self.way(Carriers(rides, bus))
        self.assertEqual(self.dep(w['back']), {'best': '21:49', 'cheapest': '22:25', 'fastest': '21:49'})
        self.assertEqual(self.dep(w['morning'])['best'], '07:40')  # home past midnight: the morning is an offer too
        self.assertEqual(w['stay']['nights'], 1)

    def test_no_ride_home_takes_a_night(self):
        w = self.way(Carriers({(False, D1): [rj(f'{D1}T19:00', f'{D1}T22:00', 100)],
                               (False, D2): [rj(f'{D2}T06:00', f'{D2}T09:00', 50), rj(f'{D2}T08:00', f'{D2}T11:00', 100)]}))
        self.assertIsNone(w['back'])
        self.assertEqual(self.dep(w['morning'])['best'], '08:00')
        self.assertIn(f'checkin={D1}&checkout={D2}', w['stay']['places'][0]['link'])

    def test_two_days_say_what_going_home_between_costs(self):
        get = Carriers({(True, D1): [rj(f'{D1}T13:00', f'{D1}T16:00', 400)],
                        (False, D1): [rj(f'{D1}T21:00', f'{D1}T23:59', 300)],
                        (True, D2): [rj(f'{D2}T12:00', f'{D2}T15:00', 350)],
                        (False, D2): [rj(f'{D2}T21:00', f'{D2}T23:30', 250)]})
        w = self.way(get, last=f'{D2}T17:00')
        self.assertEqual((w['there']['best']['price'], w['back']['best']['price']), (400, 250))
        self.assertEqual(w['between'], {'price': 650, 'minutes': 359})
        self.assertEqual((w['morning'], w['stay']['nights']), (None, 1))
        self.assertEqual(self.way(get, last=f'{D3}T17:00')['stay']['nights'], 2)

    def test_a_day_without_an_hour_is_nine_to_five(self):
        self.assertEqual([f'{x:%dT%H:%M}' for x in trips.hours_of(f'{D1}T00:00:00', D2)], ['10T09:00', '11T17:00'])

    def test_one_silent_carrier_is_named_and_the_other_still_shows(self):
        with self.assertLogs('beacon.trips', 'WARNING'):
            w = self.way(Carriers({(True, D1): [rj(f'{D1}T13:00', f'{D1}T16:20', 400)]}, OSError('down')))
        self.assertEqual((w['missing'], w['there']['best']['price']), (['FlixBus'], 400))
        with self.assertLogs('beacon.trips', 'WARNING'):  # an answer in another shape is the same as none
            w = self.way(lambda url, headers: {'routes': [{'bookable': True, 'freeSeatsCount': 1}], 'trips': [1]})
        self.assertEqual(w['missing'], ['FlixBus', 'RegioJet'])

    def test_answers_are_kept_and_a_day_has_a_cap(self):
        get = Carriers()
        self.way(get)
        n = len(get.asked)
        self.trips.way(FAR, f'{D1}T18:00', f'{D1}T18:00')
        self.assertEqual(len(get.asked), n)
        self.trips.asked = (f'{trips.today()}', trips.DAILY)
        with self.assertLogs('beacon.trips', 'WARNING'):
            self.assertEqual(self.trips.way(FAR, f'{D3}T18:00', f'{D3}T18:00')['missing'], ['FlixBus', 'RegioJet'])
        self.assertEqual(len(get.asked), n)

    def test_a_town_without_open_prices_gets_the_timetable(self):
        get = Carriers()
        w = self.way(get, town='Shelbyville')
        self.assertEqual((get.asked, w['there'], w['missing']), ([], None, []))
        self.assertIn('t=Shelbyville&arr=true', w['links']['there'])

    def test_a_ride_that_left_is_no_offer(self):
        rides = {(True, D1): [rj(f'{D1}T14:00', f'{D1}T16:30', 1), rj(f'{D1}T14:50', f'{D1}T17:10', 90)]}
        self.assertEqual(self.dep(self.way(Carriers(rides))['there'])['best'], '14:00')
        with mock.patch.object(trips, 'now', lambda: datetime.datetime(2030, 1, 10, 14, 5)):
            self.assertEqual(self.dep(self.trips.way(FAR, f'{D1}T18:00', f'{D1}T18:00')['there'])['best'], '14:50')

    def test_a_ride_after_midnight_belongs_to_the_evening(self):
        nights = {(False, D2): [rj(f'{D2}T00:30', f'{D2}T01:50', 100), rj(f'{D2}T08:00', f'{D2}T11:00', 50)]}
        w = self.way(Carriers(nights), f'{D1}T21:00')
        self.assertEqual((self.dep(w['back'])['best'], self.dep(w['morning'])['best']), ('00:30', '08:00'))
        w = self.way(Carriers(nights), f'{D1}T23:00')  # over at one: the morning's ride, after one night there
        self.assertEqual((w['back'], self.dep(w['morning'])['best'], w['stay']['nights']), (None, '08:00', 1))
        self.assertEqual(w['over'], f'{D2}T01:00')

    def test_what_is_no_trip_is_refused(self):
        past = f'{trips.today() - datetime.timedelta(days=2)}T18:00'
        for town, first, last in (('Nowhere', D1, D1), ('Springfield', D1, D1), (FAR, D2, D1), (FAR, 'x', 'x'),
                                  (FAR, past, past), (FAR, D1, '2030-02-10')):
            with self.subTest((town, first, last)):
                self.assertRaises(ValueError, self.way, Carriers(), first, last, town)

    def test_friends_are_kept_per_town(self):
        t = trips.Trips(self.folder, Carriers())
        t.friend({'town': FAR, 'name': ' Sam ', 'on': True})
        self.assertEqual(t.friend({'town': FAR, 'name': 'Sam', 'on': True}), {'friends': ['Sam']})
        self.assertEqual(self.way(Carriers())['friends'], ['Sam'])
        self.assertEqual(t.friend({'town': FAR, 'name': 'Sam', 'on': False}), {'friends': []})
        for bad in ([], {'town': 'Nowhere', 'name': 'x', 'on': True}, {'town': FAR, 'name': ' ', 'on': True},
                    {'town': FAR, 'name': 'x', 'on': 1}):
            self.assertRaises(ValueError, t.friend, bad)

    def test_the_map_names_which_towns_have_rides(self):
        got = trips.Trips(self.folder, Carriers()).towns()
        self.assertEqual({k: v['ways'] for k, v in got['towns'].items()}, {'Springfield': False, 'Shelbyville': False, FAR: True})
        with mock.patch.object(trips, 'TOWNS', {}):
            self.assertEqual(trips.Trips(self.folder, Carriers()).towns()['towns'], {})


class Routes(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server.Handler.trips = trips.Trips(os.path.join(self.tmp.name, 'eventscout'), Carriers())

    def test_his_plans_and_friends_are_his(self):
        path = f'/api/eventscout/way?town=Capital%20City&in={D1}T18:00&out={D1}T18:00'
        self.assertEqual(self.call(path)[0], 401)
        self.assertEqual(self.call(path, headers=self.me())[0], 200)
        self.assertEqual(self.call('/api/eventscout/way?town=x', headers=TOKEN)[0], 400)
        path, body = '/api/eventscout/friend', {'town': FAR, 'name': 'Sam', 'on': True}
        self.assertEqual(self.call(path, body)[0], 401)
        self.assertEqual(self.call(path, body, TOKEN)[0], 403)
        self.assertEqual(self.call(path, body, self.me()), (200, {'friends': ['Sam']}))
        self.assertEqual(self.call(path, {}, self.me())[0], 400)


if __name__ == '__main__':
    unittest.main()

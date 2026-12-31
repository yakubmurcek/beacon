"""The Events page (web/events*.js) in node on a small stand-in for the browser: what it draws
from a list and after his taps."""
import datetime
import json
import subprocess
import unittest
from pathlib import Path

NEXT_TUESDAY = (1 - datetime.datetime.now(datetime.UTC).weekday()) % 7 or 7
WEB = Path(__file__).resolve().parent.parent / 'web'
BROWSER = r"""
const [web, given] = process.argv.slice(1), input = JSON.parse(given);
global.Node = class {};
class El extends Node {
  constructor(tag) { super(); Object.assign(this, { tag, kids: [], attrs: {}, on: {}, dataset: {},
    style: { setProperty() {} }, hidden: false }); }
  append(...k) { this.kids.push(...k); } replaceChildren(...k) { this.kids = k; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; }
  addEventListener(k, f) { this.on[k] = f; } querySelector() { return null; } querySelectorAll() { return [];
    } scrollIntoView() {}
  get classList() { return { toggle() {}, add() {}, remove() {} }; }
  get text() { return this.kids.map((k) => (k instanceof El ? k.text : k)).join(' '); }
  all(want) { return this.kids.filter((k) => k instanceof El).flatMap((k) => [...(want(k) ? [k] : []),
    ...k.all(want)]); }
}
const byId = { view: new El('section'), toast: new El('div'), error: new El('p') }, root = new El('main');
root.append(byId.view);
const kept = input.kept || {};
for (const [k, f] of Object.entries({ getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v;
  }, removeItem: (k) => { delete kept[k]; } }))
  Object.defineProperty(kept, k, { value: f });
global.localStorage = kept;
global.location = { origin: 'http://hub', hash: '', pathname: '/events', search: '', reload() {} };
global.window = { BEACON: { timezone: 'UTC', owner: { names: [] }, machines: [], project_names: {} },
  addEventListener() {} };
const html = new El('html'); html.dataset.own = '';
global.document = { documentElement: html, body: new El('body'), activeElement: null, hidden: false,
  addEventListener() {},
  createElement: (t) => new El(t), createElementNS: (_, t) => new El(t), querySelector: () => null,
    querySelectorAll: () => [],
  getElementById: (id) => byId[id] || root.all((e) => e.attrs.id === id)[0] || null };
global.addEventListener = () => {}; global.requestAnimationFrame = () => 0; global.cancelAnimationFrame = () => {};
global.matchMedia = () => ({ matches: false, addEventListener() {} });
global.MutationObserver = class { observe() {} }; global.ResizeObserver = class { observe() {} disconnect() {} };
  global.setInterval = () => 0;
global.CSS = { escape: (x) => x };
const today = new Date().toISOString().slice(0, 10), sent = [];
const on = (n) => new Date(Date.parse(today) + n * 864e5).toISOString().slice(0, 10);
const events = (input.events || []).map((e, i) => ({ url: `https://e.org/${i}`, title: `Event ${i}`, city: 'Town',
  price: 'free', why: '', note: '',
  clients: 5, job: 1, access: 'open', link: 'ok', club: i, going: false, signed: false, hidden: false, gone: false,
    new: false, trip: null,
  signup: { required: null, limited: false, url: '', deadline: null }, ...e, start: `${on(e.in ?? 3)}T${e.at || '18:00'}` }));
for (const e of events) if (e.last != null) e.signup.deadline = on(e.last);
const over = (input.after || []).map((e) => (
  { url: 'https://e.org/past', title: 'Past', city: 'Town', price: '', start: `${on(-1)}T18:00`, ...e }));
const answer = () => ({ list: { at: Date.now() / 1000, events }, marks_ok: true, runs: [], run: null, job: null,
  late_days: 8, after: over, went: input.went || 0, map: input.map });
const askedWay = [];
global.fetch = async (url, o) => {
  if (String(url).includes('/way?')) { askedWay.push(Object.fromEntries(new URL(url, 'http://hub').searchParams));
    return new Response(JSON.stringify(input.way), { status: 200 }); }
  if (o?.body) { const b = JSON.parse(o.body); sent.push([b.mark, b.on]);
    const e = events.find((x) => x.url === b.url); if (e) e[b.mark] = b.on; else over.splice(0); }
  return new Response(JSON.stringify(answer()), { status: 200 });
};
const rest = () => new Promise((ok) => setTimeout(ok, 20));
const cls = (c) => (e) => (e.attrs.class || '').split(' ').includes(c);
const tap = async (e) => { e.on.click(); await rest(); };
const part = (id) => root.all((e) => e.attrs.id === id)[0];
const key = (k) => root.all((e) => e.attrs['data-k'] === k)[0];
const titles = (e) => e.all((x) => x.tag === 'h3').map((x) => x.text.trim());
const rows = () => part('events').all(cls('ev-what')).map((e) => e.kids[0].text.trim());
const say = (x) => { console.log(JSON.stringify(x)); process.exit(0); };
"""
PAGE = "await import(`file://${web}/events.js`); await rest();\n"


class Node(unittest.TestCase):
    def js(self, js, **given):
        out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', BROWSER + js, str(WEB),
            json.dumps(given)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr[-1500:])
        return json.loads(out.stdout)


class EventsPage(Node):
    def test_what_he_is_after_orders_the_page_and_is_kept(self):
        events = [{'clients': 7, 'job': 1}, {'clients': 1, 'job': 6}, {'clients': 3, 'job': 3}, {'clients': 2,
            'job': 2}]
        got = self.js(PAGE + """const both = rows(); await tap(key('lane:job'));
say([both, rows(), titles(part('worth')),
    JSON.parse(kept[Object.keys(kept).find((k) => k.endsWith('events-view'))]).lane]);""", events=events)
        self.assertEqual(got, [['Event 0', 'Event 1', 'Event 2', 'Event 3'], ['Event 1', 'Event 2', 'Event 3',
            'Event 0'],
                               ['Event 1', 'Event 2', 'Event 3'], 'job'])

    def test_of_two_as_good_the_nearer_one_wins_and_near_filters(self):
        events = [{'trip': 3.5, 'in': 1}, {'trip': None, 'in': 1}, {'trip': 0.5, 'in': 9}, {'trip': 0, 'in': 9}]
        got = self.js(PAGE + """const all = rows(), words = part('events').text; await tap(key('city:~near'));
say([all, rows(), words.includes('3.5 h away'), words.includes('30 min away')]);""", events=events)
        self.assertEqual(got, [['Event 3', 'Event 2', 'Event 0', 'Event 1'], ['Event 3', 'Event 2'], True, True])

    def test_going_moves_it_to_the_plan_with_signing_up_as_the_next_step(self):
        got = self.js(PAGE + """const none = part('plan') === undefined; await tap(key('top:go:0'));
            const before = part('plan').text;
await tap(key(`signed:${events[0].url}${events[0].start}`)); const after = part('plan').text;
say([none, before.includes('In 3 days'), before.includes('I signed up'), after.includes('I signed up'),
    after.includes('Signed up'),
  titles(part('worth')), sent]);""", events=[{}, {}])
        self.assertEqual(got, [True, True, True, False, True, ['Event 1'], [['going', True], ['signed', True]]])

    def test_undo_of_not_going_brings_signed_up_back(self):
        got = self.js(PAGE + """await tap(key(`off:${events[0].url}${events[0].start}`)); events[0].signed = false;
await tap(byId.toast.all((e) => e.tag === 'button')[0]); await rest(); say([sent,
    part('plan').text.includes('Signed up')]);""",
                      events=[{'going': True, 'signed': True}])
        self.assertEqual(got, [[['going', False], ['going', True], ['signed', True]], True])

    def test_the_next_step_fits_the_door(self):
        free = {'required': False, 'limited': False, 'url': '', 'deadline': None}
        doors = [{'signup': free}, {'signup': free, 'access': 'closed'}, {'signup': free, 'access': 'waitlist'}, {},
            {'last': -1}, {'link': 'dead'}]
        got = self.js(PAGE + """say(part('plan').all(cls('ev-act')).map(
  (e) => e.kids.filter((k) => !k.attrs.title)[0].text.trim()));""",
                      events=[{**d, 'going': True, 'in': i + 1} for i, d in enumerate(doors)])
        self.assertEqual(got, ['Just come', 'Write to them', 'Join the waitlist', 'Sign up', 'Write to them',
            'I signed up'])

    def test_the_last_day_to_sign_up_is_on_the_row_until_it_is_over(self):
        got = self.js(PAGE + """say(part('events').all(cls('ev-line'))
.map((e) => [e.text.includes('sign up by'), e.text.includes('sign-up ended')]));""",
                      events=[{'last': 2, 'in': 5}, {'last': -1, 'in': 6}, {'in': 7}])
        self.assertEqual(got, [[True, False], [False, True], [False, False]])

    def test_new_ones_are_marked_and_filtered_and_the_counts_agree(self):
        got = self.js(PAGE + """const all = [rows().length, key('city:all').text]; await tap(key('show:new'));
            say([all, rows()]);""",
                      events=[{}, {'new': True}, {}, {}])
        self.assertEqual([n if isinstance(n, int) else n.split()[-1] for n in got[0]], [4, '4'])
        self.assertEqual(got[1], ['New Event 1'])

    def test_a_full_day_shows_six_marks_and_how_many_more(self):
        got = self.js(PAGE + """const d = (n) => key(`day:${on(n)}`).all(cls('ev-dots'))[0].kids; say([d(3).length,
            d(3).at(-1).text, d(4).length]);""",
                      events=[{'in': 3}] * 9 + [{'in': 4}] * 7)
        self.assertEqual(got, [7, '+3', 7])

    def test_a_club_with_one_date_after_work_stays_and_a_tapped_day_shows_everything(self):
        events = [{'title': 'Club', 'club': 7, 'in': 3, 'at': '09:00'}, {'title': 'Club', 'club': 7, 'in': 4, 'at': '19:00'},
                  {'title': 'Lunch', 'club': 8, 'in': 5, 'at': '12:00'}]
        got = self.js(PAGE + """await tap(key('also:late')); const late = rows().join();
await tap(key('day:' + events[2].start.slice(0, 10))); say([late, rows().join()]);""", events=events)
        self.assertIn('Club', got[0])
        self.assertIn('Lunch', got[1])

    def test_after_work_and_free_narrow_the_list_and_are_kept(self):
        events = [{'price': 'free'}, {'price': '390 Kč'}, {'price': 'zdarma', 'at': '09:00', 'in': NEXT_TUESDAY}]
        got = self.js(PAGE + """await tap(key('also:late')); const late = rows(); await tap(key('also:free'));
say([late, rows(), kept[Object.keys(kept).find((k) => k.endsWith('events-view'))]]);""", events=events)
        self.assertEqual(got[:2], [['Event 0', 'Event 1'], ['Event 0']])
        self.assertTrue(json.loads(got[2])['late'] and json.loads(got[2])['free'])

    def test_a_far_town_names_what_else_is_on_that_day(self):
        far = {'trip': 3.5, 'city': 'Far'}
        for other, trip, shown in ({}, 3.5, True), ({'in': 4}, 3.5, False), ({'clients': 1}, 3.5, False), ({}, 0.5, False):
            got = self.js(PAGE + "say(part('plan').text.includes('Same day there'));",
                          events=[{**far, 'trip': trip, 'going': True}, {**far, 'trip': trip, **other}])
            self.assertEqual(got, shown)

    def test_he_says_how_it_was_once(self):
        got = self.js(PAGE + """const asked = part('after').text.includes('Past');
await tap(part('after').all((e) => e.tag === 'button')[0]); say([asked, sent, part('after') === undefined]);""",
                      events=[{}], after=[{}])
        self.assertEqual(got, [True, [['good', True]], True])

    def test_a_club_that_was_not_worth_it_leaves_the_top(self):
        got = self.js(PAGE + "say([titles(part('worth')), rows().length]);", events=[{'been': 'poor', 'clients': 9}, {}])
        self.assertEqual(got, [['Event 1'], 2])

    def test_a_list_kept_by_the_older_page_still_draws(self):
        got = self.js("""for (const e of events) for (const k of ['signup', 'trip', 'new', 'signed']) delete e[k];
""" + PAGE + "say([rows(), part('plan').text.includes('Sign up')]);", events=[{'going': True}, {}])
        self.assertEqual(got, [['Going Event 0', 'Event 1'], True])


RUN = {'failed': None, 'trial': False, 'missing': [], 'sources': [], 'dropped': [], 'unjudged': [], 'tries': [],
    'agents': [], 'links':
       {'ok': 0, 'dead': 0, 'blocked': 0, 'unknown': 0}, 'found_by': {}, 'events_list': [], 'code': [0, 1],
           'id': 'x', 'at': 0, 'events': 0,
       'new': 0, 'remembered': 0, 'found': 0, 'known': 0, 'only_a': 0, 'only_b': 0, 'both': 0, 'shut': 0,
           'picked': 0, 'sent': 0, 'sites': 0,
       'steps': 0, 'seconds': 0, 'tokens': 0, 'cost': None}


MAP = {'home': 'Home', 'currency': 'CZK', 'hour_worth': 100, 'outline': [[50, 14], [50, 18], [49, 16]],
       'towns': {'Home': {'at': [50, 18], 'ways': False},
                 'Far': {'at': [50, 14], 'ways': True}, 'Near': {'at': [49.8, 17], 'ways': True}}}


def same(dep, arr, price):
    """One ride that is the best, the cheapest and the fastest."""
    r = {'carrier': 'RegioJet', 'kind': 'train', 'dep': dep, 'arr': arr, 'minutes': 200, 'price': price, 'changes': 0,
         'from': 'A', 'to': 'B', 'link': 'https://ride.example/'}
    return {'best': r, 'cheapest': r, 'fastest': r}


WAY = {'there': same('2030-01-01T13:00', '2030-01-01T16:20', 400), 'back': same('2030-01-02T21:00', '2030-01-03T00:20', 300),
       'over': '2030-01-02T19:00', 'at': '2030-01-01T08:05',
       'morning': None, 'between': {'price': 600, 'minutes': 400}, 'friends': [], 'missing': [],
       'links': {'there': 'https://t.example/', 'back': 'https://b.example/'},
       'stay': {'nights': 1, 'booking': 'https://s.example/', 'airbnb': 'https://a.example/',
                'places': [{'name': 'Hostel', 'kind': 'bed', 'price': 300, 'score': 8.6, 'link': 'https://h.example/'}]}}


FAR = {'city': 'Far', 'trip': 3.5}


class TripsOnTheMap(Node):
    def words(self, events, **way):
        return self.js(PAGE + "say(part('trips').text.replace(/\\s+/g, ' '));", map=MAP, way={**WAY, **way}, events=events)

    def test_two_good_days_in_a_row_far_away_are_one_trip_near_ones_are_not(self):
        near = {'city': 'Near', 'trip': 1, 'clients': 6}
        events = [{**FAR, 'in': 2}, {**FAR, 'in': 3, 'clients': 6}, {**FAR, 'in': 4, 'clients': 6},
                  {**near, 'in': 3}, {**near, 'in': 4}]
        got = self.js(PAGE + """const pills = part('trips').all(cls('tr-pills'))[0].kids;
say([pills.map((k) => [k.all((e) => e.tag === 'b')[0].text, k.all(cls('ic')).length]),
     askedWay.map((a) => [a.town, a.in === events[1].start, a.out === events[2].start])]);""",
                      map=MAP, way=WAY, events=events)
        self.assertEqual(got, [[['Far', 1], ['Near', 0], ['Near', 0]], [['Far', True, True]]])  # the bed icon marks the night

    def test_the_days_he_goes_to_are_the_trip(self):
        going = {**FAR, 'going': True, 'clients': 2}
        got = self.js(PAGE + "say(askedWay.map((a) => [a.in === events[0].start, a.out === events[1].start]));", map=MAP, way=WAY,
                      events=[{**going, 'in': 2}, {**going, 'in': 3}, {**FAR, 'in': 4, 'clients': 9}])
        self.assertEqual(got, [[True, True]])

    def test_a_night_there_is_weighed_against_going_home(self):
        two = [{**FAR, 'in': 3}, {**FAR, 'in': 4}]
        got = self.words(two)
        self.assertIn('about 1,000 Kč', got)  # 400 there, 300 back, 300 for the bed
        self.assertIn('Stay the night: a bed is about 300 Kč, going home and back is 600 Kč and 6 h 40 m of travel.', got)
        got = self.words(two, friends=['Sam'])
        self.assertIn('about 700 Kč', got)
        self.assertIn('a bed is free', got)
        got = self.words(two, between={'price': 100, 'minutes': 60})
        self.assertIn('Go home between', got)
        self.assertIn('about 800 Kč 7 h 40 m of travel, going home between included', got)  # no bed in a sum that goes home

    def test_a_late_ride_home_offers_the_morning(self):
        morning, one = same('2030-01-03T07:40', '2030-01-03T11:00', 200), [{**FAR, 'clients': 7}]
        got = self.words(one, between=None, morning=morning)
        self.assertIn('Home at 0:20. Sleeping there and riding at 7:40 is 500 Kč instead of 300 Kč.', got)
        got = self.words(one, between=None, morning=morning, back=None)
        self.assertIn('No ride home found for that evening', got)
        self.assertIn('about 900 Kč', got)
        self.assertNotIn('night', self.words(one, between=None))

    def test_what_the_numbers_rest_on_is_said(self):
        got = self.words([{**FAR, 'clients': 7}])
        self.assertIn('The way home counts with the end at 19:00. Prices from 8:05.', got)
        self.assertIn('Back Wed 21:00', got)  # the ride's own day, also after midnight
        no_price = {**WAY['stay'], 'places': []}
        self.assertIn('without the bed', self.words([{**FAR, 'in': 3}, {**FAR, 'in': 4}], stay=no_price))

    def test_two_events_he_goes_to_on_one_day_are_both_made(self):
        got = self.js(PAGE + "say(askedWay.map((a) => [a.in === events[1].start, a.out === events[0].start]));", map=MAP, way=WAY,
                      events=[{**FAR, 'going': True, 'at': '18:00', 'clients': 8},
                              {**FAR, 'going': True, 'at': '10:00', 'clients': 6}])
        self.assertEqual(got, [[True, True]])

    def test_a_quarter_is_its_town_and_a_longer_name_is_not(self):
        cities = ['Far-North', 'Far, Centre', 'Far 7', 'Farnham']
        got = self.js(PAGE + """const ways = (e) => e.tag === 'button' && e.text.includes('How to get there');
say(document.getElementById('ev-plan').all(ways).length);""",
                      map=MAP, way=WAY, events=[{'city': c, 'going': True, 'in': 2 * i + 2} for i, c in enumerate(cities)])
        self.assertEqual(got, 3)

    def test_no_towns_no_map_and_a_card_opens_its_trip(self):
        self.assertTrue(self.js(PAGE + "say(part('trips') === undefined);", events=[FAR]))
        got = self.js(PAGE + """await tap(part('worth').all((e) => e.tag === 'button' && e.text.includes('How to get there'))[1]);
say([askedWay.map((a) => a.in === events[1].start), part('trips').all(cls('tr-pills'))[0].kids.length]);""",
                      map=MAP, way=WAY, events=[{**FAR, 'clients': 8}, {**FAR, 'in': 9, 'clients': 5}])
        self.assertEqual(got, [[False, True], 2])


class HowItWasMade(Node):
    def how(self, drop=(), **run):
        return self.js("""const { howParts } = await import(`file://${web}/events-how.js`);
const box = new El('div'); box.append(...howParts({ runs: [input.run] }, input.run, false, () => {}));
const sites = box.all((e) => e.attrs.id === 'sites')[0]; say([box.text, sites ? sites.text : null]);""", run={
    k: v for k, v in {**RUN, **run}.items() if k not in drop})

    def test_the_known_sites_name_the_broken_one_first_and_why(self):
        _, sites = self.how(sources=[{'name': 'good.org', 'events': 4, 'problem': ''}, {'name': 'shut.org',
            'events': 0, 'problem': 'bot check'}])
        self.assertIn('1 of 2 read, 1 would not open.', sites)
        self.assertLess(sites.index('shut.org'), sites.index('good.org'))
        self.assertIn('bot check', sites)

    def test_what_was_left_out_shows_also_without_a_site_list(self):
        _, sites = self.how(dropped=[{'title': 'Webinar', 'url': '', 'why': 'online only'}],
            unjudged=[{'title': 'Late one', 'url': '', 'why': ''}])
        self.assertIn('2 events left out', sites)
        self.assertIn('online only', sites)
        self.assertIn('not scored', sites)
        self.assertNotIn('read, every week', sites)
        self.assertIsNone(self.how()[1])

    def test_a_long_list_of_left_out_events_stands_open_and_short(self):
        got = self.js("""const { howParts } = await import(`file://${web}/events-how.js`);
const box = new El('div'); box.append(...howParts({ runs: [input.run] }, input.run, false, () => {}));
const left = () => box.all((e) => e.attrs.class === 'ev-left')[0].all((e) => e.tag === 'li').length, few = left();
const more = box.all((e) => e.attrs.class === 'ev-more')[0]; more.remove = () => {}; more.on.click();
say([box.all((e) => e.tag === 'details').length, few, left(), more.text]);""", run={**RUN, 'dropped': [
            {'title': f'Webinar {i}', 'url': '', 'why': 'online only'} for i in range(9)]})
        self.assertEqual(got, [0, 6, 9, 'Show all 9'])

    def test_a_run_from_an_older_hub_has_no_sites_and_still_draws(self):
        old = {k: None for k in ('sources', 'unjudged', 'dropped', 'tries')}
        text, sites = self.how(**{k: v for k, v in RUN.items() if k not in old}, drop=list(old))
        self.assertIsNone(sites)
        self.assertIn('Past runs', text)

    def test_a_missing_scout_is_told_in_words_that_fit(self):
        self.assertIn('Scout A brought no list. This one is without it.', ' '.join(self.how(missing=['a'])[0].split()))
        self.assertIn('Neither scout brought a list. This one is from the known sites only.',
                      ' '.join(self.how(missing=['a', 'b'])[0].split()))


if __name__ == '__main__':
    unittest.main()

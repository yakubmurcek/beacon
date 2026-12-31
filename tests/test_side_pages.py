"""Meetings, Clients, Usage map and the Beacon map as he sees them (web/*.js run in node, tests/page_in_node.py)."""
import time
import unittest

from page_in_node import draw

NOW = time.time()
DAY = 86400


def recording(title, **more):
    return {'base': title.lower().replace(' ', '-'), 'title': title, 'gist': '', 'people': [], 'solo': False, 'source': 'wispr',
            'minutes': 20, 'at': NOW - 3 * DAY, 'short': False, 'digested': True, 'state': 'open', 'mark': None, 'sessions': [],
            'tasks': [], 'suggested': [], 'wispr_link': None, **more}


class Meetings(unittest.TestCase):
    LIST = (recording('Schůzka s Petrem', people=['Petr'], suggested=[{'text': f'Step {i}', 'made': False} for i in range(5)]),
            recording('Roadmap', state='done'), recording('Pricing', state='done'), recording('Old call', source='memo'),
            recording('Site plan', state='worked', sessions=[{'id': 's1', 'line': 'the plan'}],
                      tasks=[{'id': 4, 'title': 'Draw it', 'status': 'todo'}]))

    def draw(self, js):
        return draw('meetings', {'/api/meetings': {'folder': True, 'corpus': True, 'meetings': self.LIST}}, js)

    def test_the_bar_says_in_words_how_far_they_are(self):
        got = self.draw("say([words('.mt-h1'), view.all('.mt-way')[0].kids.map((e) => [e.attrs.class, e.text]), "
                        "words('.mt-sub')]);")
        self.assertEqual(got, [['1 recording not dealt with yet.'],
                               [['todo', '1 not dealt with'], ['worked', '1 worked on'], ['done', '2 done']],
                               ['1 of 4 talked through with Claude · 1 turned into tasks']])

    def test_a_card_says_it_waits_and_shows_every_suggestion(self):
        got = self.draw("say([words('.mt-wait'), words('.mt-sug-t').length, view.all('details').length]);")
        self.assertEqual(got, [['not dealt with · 3 d ago'], 5, 0])

    def test_a_search_needs_no_accents_and_looks_past_the_filter(self):
        got = self.draw("""const f = view.all('#mt-q')[0];
const type = (t) => { f.value = t; f.on.input(); return [words('.mt-hits'), words('.mt-title'), words('.empty-text')]; };
say([type('schuzka'), type('OLD'), type('zzz')]);""")
        self.assertEqual(got, [[['1 match in all 5 recordings'], ['Schůzka s Petrem'], []],
                               [['1 match in all 5 recordings'], ['Old call'], []], [[], [], ['No recording matches that.']]])

    def test_a_filter_ends_the_search(self):
        got = self.draw("""const f = view.all('#mt-q')[0]; f.value = 'roadmap'; f.on.input();
await tap('.chip', 'All'); say([f.value, words('.mt-title').length]);""")
        self.assertEqual(got, ['', 4])


def past(i, **more):
    return {'id': i, 'at': NOW - i * DAY, 'file': f'list-{i}.xlsx', 'items': 10, 'findings': 0, 'suspected': 0, 'unverifiable': 0,
            'ms': 900, 'state': 'ok', 'error': '', 'archived': False, **more}


def runs(*rows):
    return {'total': len(rows), 'rules': {'active': 1, 'total': 1}, 'list': list(rows)}


def check(part, note, confirmed=True):
    return {'part': part, 'ok': False, 'confirmed': confirmed, 'unread': False, 'value': '6', 'note': note}


class Clients(unittest.TestCase):
    def draw(self, js, **more):
        app = {'id': 'shop', 'name': 'Shop', 'what': 'checks lists', 'url': None, 'project': None, 'machine': None,
               'pipeline': None, 'why': None, 'state': 'attention', 'checked_at': NOW - 60, 'since': NOW - 40 * DAY,
               'steps': [], 'outages': [],
               'uptime': {'pct': 100, 'days': []}, 'checks': [], 'runs': runs(), **more}
        return draw('clients', {'/api/clients': {'now': NOW, 'clients': [app]}}, js)

    def test_it_names_what_needs_a_look_and_goes_there(self):
        got = self.draw("await tap('.cl-why'); say([words('.cl-why'), sent[0].split(' ').includes('cl-upkeep')]);",
                        checks=[check('cert', 'certificate ends in 6 days'), check('disk', 'disk nearly full'),
                                check('backup', 'seen once', False)])
        self.assertEqual(got, [['Certificate ends in 6 days · 1 more'], True])

    def test_the_last_check_that_broke_off_is_named(self):
        got = self.draw("say(words('.cl-why'));", runs=runs(past(1, state='cut')))
        self.assertEqual(got, ['The last check did not finish'])

    def test_nothing_is_named_while_it_works(self):
        self.assertEqual(self.draw("say(words('.cl-why'));", state='up'), [])

    def test_clean_means_nothing_found_and_nothing_left_to_look_at(self):
        got = self.draw("""const tags = words('.cl-tag'), used = words('.cl-tile').find((t) => t.startsWith('Last used'));
await tap('.chip', 'Clean'); say([tags, words('.cl-rt').length, used.includes('Yesterday')]);""",
                        state='up', runs=runs(past(1), past(2, suspected=2), past(3, findings=4)))
        self.assertEqual(got, [['✓ Clean'], 1, True])


def part(pid, seen=0, taps=0, kind='control'):
    return {'id': pid, 'page': 'tasks', 'name': pid, 'what': '', 'kind': kind, 'seen': seen, 'taps': taps, 'ms': 0,
            'rage': 0, 'dead': 0,
            'days_seen': 0, 'days_tapped': 0}


PAGE = {'page': '/tasks', 'views': 4, 'ms': 60000, 'active_days': 2, 'depth': 50, 'quick_backs': 0, 'rage': 0, 'dead': 0}


class UsageMap(unittest.TestCase):
    def draw(self, js, pages=(PAGE,)):
        use = {'days': 14, 'pages': pages, 'parts': [part('a', 5, 2), part('b', 3), part('c'), part('d', 9, kind='card')],
               'search_misses': [], 'unnamed_taps': [], 'unmapped': [],
               'health': {'state': 'ok', 'events_24h': 9, 'devices_24h': {}, 'last_at': NOW, 'since': NOW - DAY}}
        return draw('usage-map', {'/api/ux': use}, js)

    def test_each_page_says_how_much_of_it_he_taps(self):
        self.assertEqual(self.draw("say(words('.split-n'));"), ['1 of 3 tapped · 1 never on screen'])

    def test_pages_he_never_opened_are_named_without_the_opened_one(self):
        words, links, opened = self.draw("""const never = view.all('.never')[0];
say([never.text, never.all('a').map((a) => a.attrs.href), view.all('.pg-name')[0].all('a')[0].attrs.href]);""")
        self.assertIn('Never opened in 14 days', words)
        self.assertNotIn('/tasks', links)
        self.assertIn('/week', links)
        self.assertFalse([p for p in links if p.startswith(('/budget', '/lighthouse'))], 'these do not report their use')
        self.assertEqual(opened, '/tasks')

    def test_an_empty_range_accuses_no_page(self):
        self.assertEqual(self.draw("say(words('.never'));", pages=()), [])

    def test_a_page_he_opened_up_stays_open_over_a_redraw(self):
        got = self.draw("""const d = view.all('details')[0]; d.open = true; d.on.toggle({ currentTarget: d });
await tap('.chip', 'Phone'); say(view.all('details').map((e) => 'open' in e.attrs));""")
        self.assertEqual(got, [True])


class BeaconMap(unittest.TestCase):
    def test_stars_in_trouble_are_named_and_every_colour_is_a_word(self):
        stars = [{'id': i, 'area': 'see', 'title': i.title(), 'what': '', 'state': state, 'flow': None, 'parts': [],
                  'code': [], 'jobs': [], 'used': {'measured': False}} for i, state in
                 (('tasks', 'ok'), ('pings', 'bad'), ('names', 'missing'), ('desk', 'unwatched'))]
        feed = {'id': 'f', 'from': 'tasks', 'title': 'Kept for nobody', 'what': '', 'tables': [], 'state': 'unplugged',
                'views': [], 'agents': [], 'labs': [], 'elsewhere': []}
        answer = {'at': NOW, 'areas': [{'id': 'see', 'label': 'See'}], 'mapped': 0, 'unplugged': 1, 'no_view': 1,
                  'features': stars, 'feeds': [feed]}
        got = draw('beacon-map', {'/api/map': answer}, """say([view.all('.map-look-k').map((e) => e.kids.map((k) => k.text)),
view.all('.map-star').map((e) => e.all('small').map((x) => x.text)), words(".map-stat").at(-1)]);""")
        self.assertEqual(got, [[['A job fails or work is stuck', 'Pings'], ['A job is gone', 'Names']],
                               [[], ['failing or stuck'], ['job is gone'], ['no live check']], '1of 1 data feeds on no page'])


if __name__ == '__main__':
    unittest.main()

"""How he uses Beacon (hub/ux.py, task 2496): only his device's batches are kept, and the view counts them right."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))

from store import Store
from ux import Ux, clean, page_path

NOW = 1_800_000_000.0
MAP = {'pages': {'tasks': {'label': 'Tasks', 'href': '/tasks'}},
       'parts': [{'id': 'tasks.add', 'page': 'tasks', 'label': 'Add task form', 'kind': 'form', 'selector': '#add'},
                 {'id': 'tasks.list', 'page': 'tasks', 'label': 'Task list', 'kind': 'list', 'selector': '#list'},
                 {'id': 'tasks.never', 'page': 'tasks', 'label': 'Never shown', 'kind': 'card', 'selector': '#x'}]}


def ev(k, page='/tasks', at=NOW - 60, **kw):
    return {'t': at * 1000, 'k': k, 'page': page, **kw}


class Clean(unittest.TestCase):
    def test_refuses_what_is_no_batch(self):
        self.assertEqual(clean([], NOW)[1], 'expected a JSON object')
        self.assertIn('device', clean({'events': []}, NOW)[1])
        self.assertIn('at most', clean({'device': 'phone', 'events': [ev('tap')] * 501}, NOW)[1])

    def test_drops_bad_events_keeps_good(self):
        rows, why = clean({'device': 'phone', 'events': [
            ev('tap', part='tasks.add', what='button “Add”'),
            ev('nonsense'), ev('tap', page='tasks'),           # unknown kind, a page that is no path
            ev('tap', at=NOW - 40 * 86400),                    # an old buffer from weeks ago
            {'k': 'tap', 'page': '/tasks', 't': True},         # no time
            'x']}, NOW)
        self.assertIsNone(why)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][4], 'tasks.add')
        self.assertEqual(json.loads(rows[0][7]), {'what': 'button “Add”'})


class View(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(self.tmp.name, 'map.json')
        with open(path, 'w') as f:
            json.dump(MAP, f)
        self.ux = Ux(Store(os.path.join(self.tmp.name, 'u.db')), map_file=path, clock=lambda: NOW)

    def tearDown(self):
        self.tmp.cleanup()

    def test_counts_pages_parts_and_struggles(self):
        self.ux.save({'device': 'phone', 'events': [
            ev('view', **{'from': '/team'}), ev('seen', part='tasks.add', ms=4000, share=0.2),
            ev('seen', part='tasks.list', ms=9000, share=0.6), ev('tap', part='tasks.list', what='a “Fix”'),
            ev('tap', what='div “empty”'), ev('rage', part='tasks.list'), ev('leave', ms=20000, depth=80, gone=True),
            ev('view', page='/team'), ev('leave', page='/team', ms=1200, gone=True),       # a quick back
            ev('search', q='backups', opened=False), ev('search', q='tasks', opened=True)]})
        self.ux.save({'device': 'desktop', 'events': [ev('view'), ev('seen', part='tasks.add', ms=1000)]})
        v = self.ux.view(14, 'phone')
        parts = {p['id']: p for p in v['parts']}
        self.assertEqual((parts['tasks.add']['seen'], parts['tasks.add']['taps']), (1, 0))
        self.assertEqual((parts['tasks.list']['taps'], parts['tasks.list']['rage']), (1, 1))
        self.assertEqual(parts['tasks.never']['seen'], 0)  # mapped but never on screen: listed, not lost
        self.assertEqual((parts['tasks.list']['last_tap'], parts['tasks.never']['last_seen']), (NOW - 60, None))
        self.assertEqual(self.ux.last()['tasks.add'], {'last_tap': None, 'last_seen': NOW - 60})
        pages = {p['page']: p for p in v['pages']}
        self.assertEqual((pages['/tasks']['views'], pages['/tasks']['ms'], pages['/tasks']['depth']), (1, 20000, 80))
        self.assertEqual(pages['/team']['quick_backs'], 1)
        self.assertEqual(pages['/tasks']['rage'], 1)
        self.assertEqual(v['unnamed_taps'], [{'page': '/tasks', 'what': 'div “empty”', 'n': 1}])
        self.assertEqual(v['paths'], [{'from': '/team', 'to': '/tasks', 'n': 1}])
        self.assertEqual(v['search_misses'], [{'q': 'backups', 'n': 1}])
        both = {p['id']: p for p in self.ux.view(14)['parts']}
        self.assertEqual(both['tasks.add']['seen'], 2)  # phone and desktop together when no device is asked
        self.assertEqual(self.ux.health()['devices_24h'], {'phone': 11, 'desktop': 2})

    def test_a_view_hidden_and_shown_again_counts_once(self):
        self.ux.save({'device': 'phone', 'events': [
            ev('view'), ev('seen', part='tasks.add', ms=60000),
            ev('leave', ms=60000, total=60000, gone=False),                 # he switched apps after a minute
            ev('seen', part='tasks.add', ms=2000, again=True),
            ev('leave', ms=2000, total=62000, gone=True),                   # back, then on to another page
            ev('view', page='/team'), ev('leave', page='/team', ms=900, total=900, gone=False),
            ev('gone', page='/team', total=900)]})                          # hidden, then left: a wrong turn
        v = self.ux.view(14)
        pages = {p['page']: p for p in v['pages']}
        self.assertEqual((pages['/tasks']['views'], pages['/tasks']['ms'], pages['/tasks']['quick_backs']), (1, 62000, 0))
        self.assertEqual(pages['/team']['quick_backs'], 1)
        add = next(p for p in v['parts'] if p['id'] == 'tasks.add')
        self.assertEqual((add['seen'], add['seen_s']), (1, 62))

    def test_a_batch_sent_twice_is_kept_once(self):
        batch = {'device': 'phone', 'events': [ev('view', i='a1'), ev('tap', i='a2'), ev('tap')]}
        self.assertEqual(self.ux.save(batch)['stored'], 3)
        self.assertEqual(self.ux.save(batch), {'ok': True, 'stored': 1, 'repeated': 2})  # no id: no way to know

    def test_an_agents_tab_in_his_chrome_is_left_out(self):
        # an agent drove his Chrome to /machines (the hook noted it 2 s before), then tapped around in that tab;
        # he had /machines open in his own tab an hour earlier and /team at the same time
        clock = [NOW - 62]
        self.ux.clock = lambda: clock[0]
        self.assertEqual(self.ux.agent_open({'urls': ['http://beacon/machines/#jobs'], 'machine': 'atlas'})['pages'],
                         ['/machines'])
        clock[0] = NOW
        self.ux.save({'device': 'desktop', 'events': [
            ev('view', page='/machines#/jobs', tab='A'), ev('tap', page='/machines#/jobs', tab='A', part='tasks.add'),
            ev('leave', page='/machines#/jobs', tab='A', ms=30000, total=30000, gone=True),
            ev('view', page='/tasks', at=NOW - 30, tab='A'),                     # still the agent's tab
            ev('view', page='/machines', at=NOW - 3600, tab='H'),                # his own, long before
            ev('leave', page='/machines', at=NOW - 3500, tab='H', ms=5000, total=5000, gone=True),
            ev('view', page='/team', tab='T'), ev('tap', page='/team', tab='T'),  # his, another page meanwhile
            ev('view', page='/team')]})                                           # an old page without tab ids
        v = self.ux.view(14)
        pages = {p['page']: p for p in v['pages']}
        self.assertNotIn('/machines#/jobs', pages)
        self.assertEqual(pages['/machines']['views'], 1)
        self.assertEqual((pages['/team']['views'], pages['/team']['taps']), (2, 1))
        self.assertNotIn('/tasks', pages)
        self.assertNotIn('tasks.add', self.ux.last())                              # the agent's tap is no use of it
        h = self.ux.health()
        self.assertEqual((h['agent_views_24h'], h['events_24h']), (2, 5))
        with self.ux.store.connect() as con:                                       # kept raw all the same
            self.assertEqual(con.execute('SELECT count(*) FROM ux_events').fetchone()[0], 9)

    def test_page_path_names_pages_like_the_collector(self):
        moved = {'/questions': '/decisions'}
        self.assertEqual([page_path(u, moved) for u in ('http://beacon/machines/#x', 'http://beacon', 'beacon/team?v=2',
                                                         'http://beacon/map#agent-tasks', 'http://beacon/questions/')],
                         ['/machines', '/tasks', '/team', '/map', '/decisions'])
        for bad in ({'url': ''}, {'urls': []}, {'urls': ['x'] * 21}, {'urls': 'http://beacon'}, {'urls': [3]}):
            with self.assertRaises(ValueError):
                self.ux.agent_open(bad)

    def test_only_a_tabs_first_view_makes_it_the_agents(self):
        # an agent opens bare http://beacon (the tasks) and /team; meanwhile his own tabs reload /tasks (a deploy)
        # and move to /team: those tabs were open before, so they stay his
        self.ux.save({'device': 'desktop', 'events': [
            ev('view', page='/tasks', at=NOW - 600, tab='H'), ev('view', page='/team', at=NOW - 500, tab='J')]})
        self.ux.clock = lambda: NOW - 62
        self.ux.moved = {'/questions': '/decisions'}
        self.ux.agent_open({'urls': ['http://beacon', 'http://beacon/team', 'http://beacon/questions']})
        self.ux.clock = lambda: NOW
        self.ux.save({'device': 'desktop', 'events': [
            ev('view', page='/tasks', at=NOW - 61, tab='H'), ev('view', page='/team', at=NOW - 60, tab='J'),
            ev('view', page='/tasks', at=NOW - 60, tab='A'), ev('view', page='/decisions', at=NOW - 59, tab='B'),
            ev('view', page='/team', at=NOW + 200 - 62, tab='C')]})  # a fresh tab of his, long after the note
        with self.ux.store.connect() as con:
            self.assertEqual(Ux.agent_tabs(con, 0.0), ['A', 'B'])
        self.assertEqual(self.ux.health()['agent_views_24h'], 2)

    def test_a_note_that_lands_after_the_view_still_flags_the_tab(self):
        # the page's batch reached the hub before the hook's note (both within the window); and an agent tab that
        # first opened 20 days ago stays out of a 14-day view though its later views fall inside it
        self.ux.clock = lambda: NOW
        self.ux.save({'device': 'desktop', 'events': [ev('view', page='/team', at=NOW - 5, tab='L'),
                                                      ev('view', page='/team', at=NOW - 4, tab='M')]})
        self.ux.clock = lambda: NOW - 20 * 86400
        self.ux.agent_open({'urls': ['http://beacon/usage']})
        self.ux.save({'device': 'desktop', 'events': [ev('view', page='/usage', at=NOW - 20 * 86400 + 1, tab='O')]})
        self.ux.clock = lambda: NOW
        self.ux.save({'device': 'desktop', 'events': [ev('view', page='/usage', at=NOW - 60, tab='O'),
                                                      ev('tap', page='/usage', at=NOW - 50, tab='O')]})
        with self.ux.store.connect() as con:
            self.assertEqual(Ux.agent_tabs(con, 0.0), ['O'])
        self.ux.agent_open({'urls': ['http://beacon/team']})
        with self.ux.store.connect() as con:
            self.assertEqual(Ux.agent_tabs(con, 0.0), ['L', 'M', 'O'])  # both opened /team as their first view
        self.assertNotIn('/usage', {p['page'] for p in self.ux.view(14)['pages']})

    def test_labs_lists_least_used_first(self):
        self.ux.save({'device': 'phone', 'events': [ev('seen', part='tasks.add', ms=900)] * 21
                      + [ev('tap', part='tasks.list')]})
        items = self.ux.labs_parts()['items']
        self.assertEqual(items[-1]['title'], 'Task list (tasks)')
        self.assertEqual([i['tone'] for i in items if i['title'].startswith('Add task')], ['warn'])


class Endpoint(unittest.TestCase):
    OWNER, OWNER_IP, SERVER_IP, OTHER_IP = 'owner@example.com', '100.100.1.1', '100.100.2.2', '100.100.3.3'

    def setUp(self):
        from http.server import ThreadingHTTPServer

        import server
        from whois import Caller
        self.server = server
        self.tmp = tempfile.TemporaryDirectory()
        server.Handler.store = Store(os.path.join(self.tmp.name, 'u.db'))
        server.Handler.ux = Ux(server.Handler.store)
        self.saved = (server.TASKS_OWNER, server.TASKS_TOKEN, server.Handler.whois)
        server.TASKS_OWNER, server.TASKS_TOKEN = self.OWNER, 'tok'
        devices = {self.OWNER_IP: Caller(self.OWNER, False), self.SERVER_IP: Caller('tagged-devices', True),
                   self.OTHER_IP: Caller('someone@example.com', False)}
        server.Handler.whois = staticmethod(devices.get)
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.server.TASKS_OWNER, self.server.TASKS_TOKEN, self.server.Handler.whois = self.saved
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request(method, path, body=None if body is None else json.dumps(body), headers=headers or {})
            r = conn.getresponse()
            return r.status, r.read()
        finally:
            conn.close()

    def post(self, ip=None, bearer=None, site='same-origin'):
        headers = {'Content-Type': 'application/json', 'Sec-Fetch-Site': site}
        if ip:
            headers['X-Forwarded-For'] = ip
        if bearer:
            headers['Authorization'] = 'Bearer ' + bearer
        body = {'device': 'phone', 'events': [ev('tap', at=time.time() - 5, part='tasks.add')]}
        return self.request('POST', '/api/ux', body, headers)[0]

    def stored(self):
        with self.server.Handler.store.connect() as con:
            return con.execute('SELECT count(*) FROM ux_events').fetchone()[0]

    def test_only_his_device_counts(self):
        self.assertEqual(self.post(bearer=self.server.TASKS_TOKEN), 204)            # an agent with the token
        self.assertEqual(self.post(ip=self.SERVER_IP), 204)      # a tagged server's headless browser
        self.assertEqual(self.post(ip=self.OTHER_IP), 204)       # someone else on the tailnet
        self.assertEqual(self.post(ip=self.OWNER_IP, site='cross-site'), 204)  # another site's page with his login
        self.assertEqual(self.stored(), 0)
        self.assertEqual(self.post(ip=self.OWNER_IP), 200)
        self.assertEqual(self.stored(), 1)

    def test_agent_notes_come_from_a_writer_or_his_servers(self):
        body, json_h = {'url': 'http://beacon/team'}, {'Content-Type': 'application/json'}
        self.assertEqual(self.request('POST', '/api/ux/agent', body, {**json_h, 'X-Forwarded-For': self.OTHER_IP})[0], 401)
        self.assertEqual(self.request('POST', '/api/ux/agent', body, {**json_h, 'X-Forwarded-For': self.OWNER_IP,
                                                                      'Sec-Fetch-Site': 'cross-site'})[0], 401)
        self.assertEqual(self.request('POST', '/api/ux/agent', body, {**json_h, 'X-Forwarded-For': self.SERVER_IP})[0], 201)
        self.assertEqual(self.request('POST', '/api/ux/agent', body, {**json_h, 'Authorization': 'Bearer tok'})[0], 201)
        self.assertEqual(self.request('POST', '/api/ux/agent', {'url': 3}, {**json_h, 'Authorization': 'Bearer tok'})[0], 400)

    def test_view_needs_him_or_the_token(self):
        self.assertEqual(self.request('GET', '/api/ux')[0], 401)
        code, body = self.request('GET', '/api/ux?days=7', headers={'Authorization': 'Bearer ' + self.server.TASKS_TOKEN})
        self.assertEqual((code, json.loads(body)['days']), (200, 7))


if __name__ == '__main__':
    unittest.main()

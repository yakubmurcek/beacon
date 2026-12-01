import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import json
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))
import talk  # noqa: E402
from labs import Labs  # noqa: E402
from questions import Questions  # noqa: E402
from store import Store  # noqa: E402
from tasks import Tasks  # noqa: E402


class FakeHTTP:
    """Stands in for OpenAI: records each request, answers a transcript or audio bytes."""
    def __init__(self):
        self.reqs = []

    def __call__(self, req, timeout=30):
        self.reqs.append(req)
        if req.full_url.endswith('/audio/transcriptions'):
            return json.dumps({'text': ' Brief me. '}).encode(), 'application/json'
        return b'ID3fake-mp3', 'audio/mpeg'


class TalkTest(unittest.TestCase):
    def setUp(self):
        saved = os.environ.pop('GATE_MODE', None)  # test_questions turns the gate on at import: here it is in shadow
        self.addCleanup(lambda: saved is not None and os.environ.update(GATE_MODE=saved))
        self.dir = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.dir.name, 't.db'), 'Europe/Prague')
        self.tasks = Tasks(self.store)
        self.qs = Questions(self.store, self.tasks)
        self.labs = Labs(self.store, self.tasks, self.qs)
        self.http = FakeHTTP()
        self.talk = talk.Talk(self.store, self.labs, self.qs, self.tasks, opener=self.http)
        os.environ['OPENAI_API_KEY'] = 'test-key'

    def tearDown(self):
        self.dir.cleanup()

    def test_brief_names_what_waits_and_ends_on_a_question(self):
        self.qs.create({'question': 'Which logo for the shop?', 'options': ['Round', 'Square']})
        self.qs.create({'question': 'Ship the update today?', 'options': ['Yes', 'No']})
        t = self.tasks.create({'title': 'New landing page', 'project': 'shop'})
        self.tasks.update(t['id'], {'status': 'done'})
        b = self.talk.brief('phone')
        self.assertTrue(b['say'].endswith('What first?'))
        self.assertIn('finished one task', b['say'])
        self.assertIn('Two decisions wait for you.', b['say'])
        self.assertEqual(len(b['decisions']), 2)
        self.assertEqual(b['cards'][0]['type'], 'say')
        # the next brief starts from this one: nothing new finished since
        self.assertIn('Nothing new finished', self.talk.brief()['say'])

    def test_morning_start_reads_the_night_what_waits_and_what_is_due(self):
        self.assertEqual(self.talk.morning('desk')['say'],
                         'Good morning. Nothing finished overnight. No decisions wait for you. Nothing is due today.')
        for title in ('New landing page for the shop (task 12)', 'Fix the login: a long story about tokens', 'Third'):
            t = self.tasks.create({'title': title, 'project': 'shop'})
            self.tasks.update(t['id'], {'status': 'done'})
        old = self.qs.create({'question': 'Which logo for the shop, the round one or the square one?',
                              'options': ['Round', 'Square']})
        self.qs.create({'question': 'Ship the update today?', 'options': ['Yes', 'No']})
        with self.store.connect() as con:  # the logo card is the older one
            con.execute('UPDATE questions SET created_at = created_at - 3600 WHERE id = ?', (old['id'],))
        self.tasks.create({'title': 'Call the accountant', 'due': self.store.today()})
        self.tasks.create({'title': 'Not yet', 'due': '2999-01-01'})
        self.tasks.create({'title': 'Old one', 'due': '2020-01-01'})
        m = self.talk.morning('desk')
        self.assertEqual(m['say'], 'Good morning. Overnight your agents finished three tasks: Third and '
                                   'Fix the login and more. Two decisions wait for you; the oldest: Which logo for the shop, '
                                   'the round…? Due today: Call the accountant. One task is overdue.')
        self.assertEqual((m['done'], m['waiting'], m['due'], m['overdue']), (3, 2, 1, 1))
        self.assertEqual(talk.short_title('Pricing for the shop: 290 or 390 CZK?'), '290 or 390 CZK?')
        self.assertEqual(talk.short_title('Call the bank at 10:30'), 'Call the bank at 10:30')
        self.assertLess(len(m['say'].split()), 75)  # tiny-voca reads ~2.5 words a second: under 30 s

    def test_a_speaker_brief_reads_outreach_and_asks_nothing(self):
        class Leads:
            def view(self):
                return {'projects': [{'id': 'jobs', 'name': 'Job search'}], 'leads': [
                    {'name': 'Acme', 'project': 'jobs', 'status': 'meeting', 'touched': '2026-11-01'},
                    {'name': 'Bolt', 'project': 'jobs', 'status': 'drafted', 'touched': '2026-11-01',
                     'next': 'Read the draft'},
                    {'name': 'Gone', 'project': 'jobs', 'status': 'drafted', 'touched': '2026-11-01',
                     'next': "Don't send: closed"},
                    {'name': 'Shut', 'project': 'jobs', 'status': 'drafted', 'touched': '2026-11-01', 'ad': 'closed'},
                    {'name': 'Cora', 'project': 'jobs', 'status': 'not contacted', 'touched': '2026-11-30'},
                    {'name': 'Dyn', 'project': 'jobs', 'status': 'not contacted', 'touched': '2026-11-30'},
                    {'name': 'Old', 'project': 'jobs', 'status': 'not contacted', 'touched': '2026-11-02'},
                    # a list rewritten today as a whole: its rows are not new finds
                    {'name': 'Ema', 'project': 'web', 'status': 'not contacted', 'touched': '2026-11-30'}]}
        self.talk.outreach = Leads()
        lines = self.talk.lead_sentences(today='2026-11-30')
        self.assertEqual(lines, ['Waiting on your answer: Acme.', 'One draft is ready to send: Bolt.',
                                 'Job search: two new leads today.'])
        for q in ('One?', 'Two?', 'Three?'):
            self.qs.create({'question': q, 'options': ['Yes', 'No']})
        b = self.talk.brief('desk', speaker=True)
        self.assertFalse(b['say'].endswith('What first?'))
        self.assertEqual(len(b['decisions']), 2)
        self.assertIsNone(self.talk.last_brief())  # the talk page still says what finished since its own last brief
        self.assertIsNotNone(self.talk.last_brief('brief-speaker'))  # the desk box keeps its own mark

    def test_a_slow_lead_list_is_left_out_of_the_brief(self):
        gate = threading.Event()

        class Slow:
            def view(self):
                gate.wait(10)
                return {'projects': [], 'leads': [{'name': 'Late', 'project': 'x', 'status': 'meeting'}]}
        self.talk.outreach = Slow()
        began = time.time()
        with mock.patch.object(talk, 'OUTREACH_WAIT', 0.2):
            self.assertEqual(self.talk.lead_sentences(), [])
        gate.set()
        self.assertLess(time.time() - began, 2)

    def test_a_broken_lead_list_costs_only_its_lines(self):
        class Broken:
            def view(self):
                raise OSError('gone')
        self.talk.outreach = Broken()
        self.assertEqual(self.talk.lead_sentences(), [])
        self.assertTrue(self.talk.brief()['say'].endswith('What first?'))

    def test_the_mirror_hands_an_open_page_only_what_came_after_it(self):
        m = talk.Mirror()
        m.push({'type': 'asked', 'turn': 'a', 'q': 'old'})
        start = m.since(-1)  # a page opens: it starts at the newest, never replays old talks
        self.assertEqual(start, {'seq': 1, 'events': []})
        m.push({'type': 'asked', 'turn': 'b', 'q': 'How many?'})
        got = m.since(start['seq'], wait=0)
        self.assertEqual([e['q'] for e in got['events']], ['How many?'])
        self.assertEqual(m.since(got['seq'], wait=0.01)['events'], [])  # nothing new: an empty answer after the wait
        self.assertEqual(m.since(99, wait=0)['events'], [])  # a seq from before a hub restart starts over
        for i in range(talk.Mirror.KEEP + 5):
            m.push({'type': 'event', 'turn': 'c', 'n': i})
        self.assertEqual(len(m.events), talk.Mirror.KEEP)

    def test_hear_sends_the_clip_and_counts_its_minutes(self):
        text = self.talk.hear(b'\x1a\x45webm', 'audio/webm;codecs=opus', 6, device='desk')
        self.assertEqual(text, 'Brief me.')
        req = self.http.reqs[0]
        self.assertIn(b'gpt-4o-mini-transcribe', req.data)
        self.assertIn(b'filename="turn.webm"', req.data)
        self.assertAlmostEqual(self.talk.minutes_today(), 0.1)

    def test_say_caches_a_line_and_the_cap_stops_new_ones(self):
        audio, ctype = self.talk.say('One sec.')
        self.assertEqual((audio, ctype), (b'ID3fake-mp3', 'audio/mpeg'))
        self.talk.say('One sec.')
        self.assertEqual(len(self.http.reqs), 1)  # the repeat came from the cache
        self.talk.log('hear', talk.DAY_MINUTES * 60)
        with self.assertRaises(talk.CapReached):
            self.talk.say('Something new.')
        with self.assertRaises(talk.CapReached):
            self.talk.hear(b'x', 'audio/webm', 2)

    def test_a_confirmed_act_answers_the_decision(self):
        q = self.qs.create({'question': 'Which logo for the shop?', 'options': ['Round', 'Square']})
        out = self.talk.act({'do': 'answer', 'decision': q['id'], 'answer': 'Round'}, 'phone')
        self.assertTrue(out['ok'])
        self.assertEqual((self.qs.get(q['id'])['status'], self.qs.get(q['id'])['answer']), ('answered', 'Round'))
        with self.assertRaises(talk.VoiceError):
            self.talk.act({'do': 'send', 'decision': q['id'], 'answer': 'x'})
        self.assertEqual(self.talk.stats(1)['days'][self.store.today()]['acts'], 1)

    def test_a_risky_decision_is_never_answered_by_voice(self):
        q = self.qs.create({'question': 'Send the mail to the client?', 'options': ['Yes', 'No'], 'blocking': True})
        self.assertTrue(q['blocking'])
        with self.assertRaises(talk.VoiceError):
            self.talk.act({'do': 'answer', 'decision': q['id'], 'answer': 'Yes'})
        self.assertEqual(self.qs.get(q['id'])['status'], 'open')
        self.assertNotIn('Send the mail', self.labs.open_decisions())

    def test_the_voice_shows_as_one_job_on_ai(self):
        days = [self.store.today()]
        self.assertIsNone(self.talk.aijob(days))
        self.talk.log('session', 0, 'desk')
        self.talk.say('Hello there.')
        item = self.talk.aijob(days)
        self.assertEqual((item['name'], item['runs']), ('Talk to Beacon (voice)', 1))
        self.assertGreater(item['cost'], 0)

    def test_pc_voice_goes_first_and_an_off_pc_is_skipped_for_a_minute(self):
        old = talk.PC_URL
        talk.PC_URL = 'http://pc.example/speak'
        try:
            calls = []

            def opener(req, timeout=30):
                if req.full_url == talk.PC_URL:
                    calls.append(req)
                    if len(calls) == 1:
                        return b'pc-mp3', 'audio/mpeg'
                    raise talk.VoiceError('offline')
                return self.http(req, timeout)
            self.talk.http = opener
            self.assertEqual(self.talk.say('Good morning.')[0], b'pc-mp3')
            self.assertEqual(self.talk.say('Another line.')[0], b'ID3fake-mp3')  # PC off: OpenAI at once
            self.assertEqual(self.talk.say('Third line.')[0], b'ID3fake-mp3')
            self.assertEqual(len(calls), 2)  # the third line did not wait on the dead PC
            with self.store.connect() as con:
                kinds = [r[0] for r in con.execute('SELECT kind FROM talk_usage ORDER BY at')]
            self.assertEqual(kinds.count('say-pc'), 1)
            self.assertNotIn('say-miss', kinds)
        finally:
            talk.PC_URL = old

    def test_own_voice_speaks_first_and_a_miss_falls_back_uncached_and_alarms(self):
        sent = []
        self.talk.send = sent.append
        old = talk.TTS_URL, os.environ.get('TALK_TTS_TOKEN')
        talk.TTS_URL, os.environ['TALK_TTS_TOKEN'] = 'https://voice.example/speak', 'tok'
        try:
            own = []

            def opener(req, timeout=30):
                if req.full_url == talk.TTS_URL:
                    own.append(req)
                    if len(own) > 1:  # below its bar from the second line on
                        raise talk.VoiceError('503: below the bar')
                    return b'own-mp3', 'audio/mpeg'
                return self.http(req, timeout)
            self.talk.http = opener
            self.assertEqual(self.talk.say('Good morning.')[0], b'own-mp3')
            self.assertEqual(own[0].get_header('Authorization'), 'Bearer tok')
            for _ in range(3):
                self.assertEqual(self.talk.say('The backup failed.')[0], b'ID3fake-mp3')  # OpenAI spoke it
            self.assertEqual(len(own), 4)  # never cached: each try asked the own voice again
            with self.store.connect() as con:
                kinds = [r[0] for r in con.execute('SELECT kind FROM talk_usage ORDER BY at')]
            self.assertEqual(kinds.count('say-own'), 1)
            self.assertEqual(kinds.count('say-miss'), 3)
            import time
            time.sleep(0.05)  # the alarm goes out on its own thread
            self.assertEqual(len(sent), 1)
            self.assertIn('own voice', sent[0])
            self.assertIn('missed 3 lines', self.talk.aijob([self.store.today()])['what'])
        finally:
            talk.TTS_URL = old[0]
            if old[1] is None:
                os.environ.pop('TALK_TTS_TOKEN', None)

    def test_a_cold_own_voice_never_holds_a_line_the_quick_voice_says_it_while_it_wakes(self):
        old = talk.TTS_URL, talk.TTS_WARM_URL, os.environ.get('TALK_TTS_TOKEN')
        talk.TTS_URL, talk.TTS_WARM_URL = 'https://voice.example/speak', 'https://voice.example/warm'
        os.environ['TALK_TTS_TOKEN'] = self.id()  # any value: never the box's own vault
        try:
            calls = []

            def opener(req, timeout=30):
                calls.append(req.full_url)
                if req.full_url in (talk.TTS_URL, talk.TTS_WARM_URL):
                    return b'own-mp3', 'audio/mpeg'
                return self.http(req, timeout)
            self.talk.http = opener
            self.assertEqual(self.talk.say('One sec.')[0], b'ID3fake-mp3')  # cold: the quick voice, at once
            import time
            for _ in range(500):  # the wake runs on its own thread
                if self.talk.ready:
                    break
                time.sleep(0.01)
            self.assertNotIn(talk.TTS_URL, calls)
            self.assertIn(talk.TTS_WARM_URL, calls)
            self.assertEqual(self.talk.say('Two decisions wait.')[0], b'own-mp3')  # awake: the own voice
        finally:
            talk.TTS_URL, talk.TTS_WARM_URL = old[:2]
            if old[2] is None:
                os.environ.pop('TALK_TTS_TOKEN', None)

    def test_labs_keeps_an_act_card_only_with_a_decision_and_never_saves_it(self):
        ok = Labs.clean_card({'type': 'act', 'decision': 4, 'answer': 'Round', 'text': 'Answer the logo question: Round.'})
        self.assertEqual((ok['decision'], ok['answer']), (4, 'Round'))
        self.assertIsNone(Labs.clean_card({'type': 'act', 'answer': 'Round', 'text': 'x'}))
        self.assertIsNone(Labs.clean_card({'type': 'act', 'decision': 4, 'text': 'x'}))


if __name__ == '__main__':
    unittest.main()

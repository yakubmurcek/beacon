import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))
sys.path.insert(0, os.path.dirname(__file__))
import talk
import voicedesk as vd
from test_tasks import LiveHub

SESSIONS = [{'id': 'a1', 'name': 'Beacon page polish pass'}, {'id': 'b2', 'name': 'Voice Pi desk: focus blocks'},
            {'id': 'c3', 'name': 'Live X feed for Beacon TV wall'}]
OPTS = ['Merge it', 'Wait for review', 'Drop it']


class CardAnswerTest(unittest.TestCase):
    def kind(self, text, lang='cs'):
        return vd.answer_card(text, OPTS, lang)

    def test_yes_later_and_options_in_czech_with_and_without_diacritics(self):
        for said in ('Ano.', 'ano', 'Jo!', 'jasně', 'Yes', 'OK'):
            self.assertEqual(self.kind(said)['kind'], 'yes', said)
        for said in ('Teď ne.', 'ted ne', 'Později', 'not now', 'Later'):
            self.assertEqual(self.kind(said)['kind'], 'later', said)
        for said, n in (('Dvojka.', 2), ('dvojku', 2), ('možnost tři', 3), ('Option two', 2), ('the second one', 2),
                        ('jednička', 1), ('první', 1), ('2', 2), ('beru tu druhou', 2)):
            out = self.kind(said)
            self.assertEqual((out['kind'], out['option'], out['answer']), ('option', n, OPTS[n - 1]), said)

    def test_an_options_own_label_and_own_words(self):
        self.assertEqual(vd.answer_card('Later', ['Now', 'Later'], 'en')['kind'], 'option')
        self.assertEqual(vd.answer_card('ano', ['Ano', 'Ne'], 'cs')['answer'], 'Ano')
        self.assertEqual(vd.answer_card('i want the second one', OPTS, 'en')['option'], 2)
        self.assertEqual(self.kind('merge it')['answer'], 'Merge it')
        out = self.kind('Počkej, až doběhnou testy.')
        self.assertEqual((out['kind'], out['answer']), ('words', 'Počkej, až doběhnou testy.'))
        self.assertIn('„Počkej, až doběhnou testy.“', out['say'])
        self.assertTrue(out['say'].endswith('Poslat?'))

    def test_a_number_past_the_options_or_nothing_heard_is_unclear(self):
        self.assertEqual(self.kind('pětka')['kind'], 'unclear')
        self.assertIn('3', self.kind('pětka')['say'])
        self.assertEqual(vd.answer_card('dvojka', [], 'en')['kind'], 'unclear')
        self.assertEqual(self.kind('  ')['kind'], 'unclear')
        self.assertIn('3 možnosti', self.kind('pětka')['say'])
        self.assertIn('1 možnost.', vd.answer_card('dvojka', ['Ano'], 'cs')['say'])
        self.assertIn('only 1 option.', vd.answer_card('two', ['Yes'], 'en')['say'])
        # an empty label keeps its place: "dvojka" is the second option he was sent
        out = vd.answer_card('dvojka', [None, 'Five'], 'cs')
        self.assertEqual((out['option'], out['answer']), (2, 'Five'))
        self.assertEqual(vd.answer_card('jednička', [None, 'Five'], 'cs')['kind'], 'unclear')

    def test_english_read_back(self):
        self.assertEqual(vd.answer_card('yes', OPTS, 'en')['say'], "I'll answer yes. Send it?")

    def test_only_a_clear_yes_confirms(self):
        self.assertTrue(vd.confirm('Ano', 'cs')['yes'])
        self.assertTrue(vd.confirm('Yes, send it.', 'en')['yes'])
        for said in ('ne', 'no', '', 'hmm', 'ano ne', 'počkej', 'go', 'right', 'jasně že ne'):
            out = vd.confirm(said, 'cs')
            self.assertFalse(out['yes'], said)
            self.assertEqual(out['say'], 'Dobře, nic neposílám.')


class CommandTest(unittest.TestCase):
    def cmd(self, text, lang='cs'):
        return vd.command(text, SESSIONS, lang)

    def test_steer_resolves_the_session_and_keeps_the_message_as_said(self):
        out = self.cmd('Řekni Beacon page polish: pushni to a otevři PR.')
        self.assertEqual((out['kind'], out['target'], out['message']), ('steer', 'a1', 'pushni to a otevři PR.'))
        self.assertEqual(out['say'], 'Pošlu do Beacon page polish pass: „pushni to a otevři PR.“. Poslat?')
        out = self.cmd('rekni focus blocks, ze uz muze mergnout')  # no diacritics, "že" dropped
        self.assertEqual((out['target'], out['message']), ('b2', 'uz muze mergnout'))
        out = self.cmd('Řekni polish, ať počká na review.')  # "ať" stays: it is the message
        self.assertEqual((out['target'], out['message']), ('a1', 'ať počká na review.'))
        out = vd.command('Tell X feed: skip the retweets', SESSIONS, 'en')
        self.assertEqual((out['target'], out['message']), ('c3', 'skip the retweets'))
        self.assertTrue(out['say'].startswith('To Live X feed for Beacon TV wall: “skip the retweets”'))

    def test_steer_review_cases_czech_endings_whole_names_and_odd_letters(self):
        names = [{'id': 'b', 'name': 'beacon'}, {'id': 'v', 'name': 'beacon-voice'}, {'id': 'l', 'name': 'Lighthouse'},
                 {'id': 'o', 'name': 'bjørn tool'}]
        cases = [('Řekni Beaconu: pushni to', 'b', 'pushni to'), ('řekni lighthousu ať běží', 'l', 'ať běží'),
                 ('Tell beacon: Žádný push', 'b', 'Žádný push'), ('tell beacon voice: wait', 'v', 'wait'),
                 ('tell bjørn: ship it', 'o', 'ship it'), ('message to beacon: hi', 'b', 'hi'),
                 ('tell the lighthouse\u2019s agent, that it can stop', 'l', 'agent, that it can stop')]
        for said, target, msg in cases:
            out = vd.command(said, names, 'en')
            self.assertEqual((out.get('target'), out.get('message')), (target, msg), said)
        for said in ('napiš do Beaconu: pushni to', 'pošli do Beaconu: pushni to', 'vzkaz pro Beacon: pushni to'):
            out = vd.command(said, names, 'cs')
            self.assertEqual((out.get('target'), out.get('message')), ('b', 'pushni to'), said)
        decomposed = __import__('unicodedata').normalize('NFD', 'Teď ne')
        self.assertEqual(vd.answer_card(decomposed, OPTS, 'cs')['kind'], 'later')

    def test_a_steer_verb_with_no_session_can_still_be_dictation(self):
        out = self.cmd('Napiš úkol: koupit mléko')
        self.assertEqual((out['kind'], out['text']), ('task', 'koupit mléko'))
        self.assertIn('nevidím', self.cmd('Pošli to')['say'])
        self.assertNotIn('miss', self.cmd('Pošli to'))

    def test_steer_to_an_unknown_or_ambiguous_session_or_with_no_message_is_unclear(self):
        self.assertIn('nevidím', self.cmd('Řekni Roblocku: pokračuj')['say'])
        both = self.cmd('řekni beacon: pokračuj')  # "beacon" is in two names
        self.assertEqual(both['kind'], 'unclear')
        self.assertIn('Myslíš', both['say'])
        self.assertEqual(self.cmd('řekni polish')['kind'], 'unclear')

    def test_dictation_picks_task_or_note_by_the_opening_phrase(self):
        out = self.cmd('Nový úkol: zavolat účetní kvůli DPH')
        self.assertEqual((out['kind'], out['text']), ('task', 'zavolat účetní kvůli DPH'))
        self.assertEqual(out['say'], 'Nový úkol: „zavolat účetní kvůli DPH“. Uložit?')
        out = self.cmd('poznamka do mozku, Soniox umi cestinu')
        self.assertEqual((out['kind'], out['text']), ('note', 'Soniox umi cestinu'))
        self.assertEqual(vd.command('Add a task fix the LED', (), 'en')['text'], 'fix the LED')
        self.assertEqual(self.cmd('nový úkol')['kind'], 'unclear')

    def test_handoff_and_playtest(self):
        self.assertEqual(self.cmd('Dobrou noc.')['kind'], 'handoff')
        self.assertEqual(vd.command('good night', (), 'en')['kind'], 'handoff')
        self.assertEqual(self.cmd('Hraju.')['kind'], 'playtest')
        self.assertEqual(self.cmd('co je v televizi')['kind'], 'unclear')


class UnderstandTest(unittest.TestCase):
    def test_every_feature_is_off_until_its_switch_is_on(self):
        out = vd.understand({'text': 'ano', 'options': OPTS, 'lang': 'cs'})
        self.assertEqual((out['kind'], out['feature'], out['enabled']), ('yes', 'voice_card', False))
        on = {'steer_agent'}
        out = vd.understand({'text': 'řekni polish: jedeme', 'sessions': SESSIONS}, on.__contains__)
        self.assertEqual((out['feature'], out['enabled']), ('steer_agent', True))
        self.assertEqual(out['say'][:2], 'To')  # no lang: English
        out = vd.understand({'text': 'dobrou noc', 'expect': 'command'}, on.__contains__)
        self.assertEqual((out['feature'], out['enabled']), ('evening_handoff', False))
        self.assertNotIn('feature', vd.understand({'text': 'ano', 'expect': 'confirm'}))

    def test_options_as_card_objects_and_bad_bodies(self):
        out = vd.understand({'text': 'dvojka', 'options': [{'label': 'A'}, {'label': 'B'}], 'lang': 'cs'})
        self.assertEqual(out['answer'], 'B')
        for body in ({'text': 'x', 'expect': 'sing'}, {'text': 'x', 'options': 'A'}, {'text': 'x', 'sessions': 'a'}, []):
            with self.assertRaises(ValueError):
                vd.understand(body)


class PlainFailureTest(unittest.TestCase):
    def test_each_failure_is_one_plain_sentence_never_an_empty_model_answer(self):
        cases = [
            (talk.CapReached('cap'), 'minutes'),
            (talk.VoiceError('no OpenAI key on the hub'), 'no key'),
            (talk.VoiceError('401: {"error": "invalid key"}'), 'refused'),
            (talk.VoiceError('429: slow down'), 'over its limit'),
            (talk.VoiceError('503: upstream'), 'down right now'),
            (talk.VoiceError('<urlopen error timed out>'), "can't reach"),
            (talk.VoiceError('no audio, or too long'), 'heard nothing'),
            (RuntimeError('claude: 401 login expired'), 'Claude login'),
            (talk.VoiceError('that one needs a tap on Decisions'), 'tap on Decisions'),
            (ValueError('lang: en, cs or auto'), 'could not use'),
            (RuntimeError('boom'), 'its log'),
        ]
        for exc, words in cases:
            en, cs = vd.plain_failure(exc), vd.plain_failure(exc, 'cs')
            self.assertIn(words, en, exc)
            self.assertNotEqual(en, cs, exc)
            for line in (en, cs):
                self.assertEqual(line.count('.'), 1, line)
                self.assertNotIn('model', line.lower())


class DeskOverHttpTest(LiveHub, unittest.TestCase):
    """The routes a desk box calls, through a real hub: Czech heard, intents, and a failure it can say."""
    def setUp(self):
        super().setUp()
        self.reqs, self.failing = [], None

        def opener(req, timeout=30):
            self.reqs.append(req)
            if self.failing:
                raise talk.VoiceError(self.failing)
            return json.dumps({'text': 'Teď ne.'}).encode(), 'application/json'
        self.server.Handler.talk = talk.Talk(self.server.Handler.store, opener=opener)
        self.addCleanup(lambda: setattr(self.server.Handler, 'talk', None))
        patch = mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
        patch.start()
        self.addCleanup(patch.stop)

    def agent(self, **extra):
        return {'Authorization': 'Bearer tok', **extra}

    def test_czech_turn_to_intent_and_a_failure_said_plainly(self):
        code, out = self.call('/api/talk/hear', raw=b'clip', headers=self.agent(**{
            'Content-Type': 'audio/wav', 'X-Talk-Lang': 'cs', 'X-Talk-Device': 'desk'}))
        self.assertEqual((code, out), (200, {'text': 'Teď ne.'}))
        self.assertIn(b'\r\n\r\ncs\r\n', self.reqs[-1].data)
        code, out = self.call('/api/talk/intent', {'text': out['text'], 'options': OPTS, 'lang': 'cs'}, self.agent())
        self.assertEqual((code, out['kind'], out['feature'], out['enabled']), (200, 'later', 'voice_card', False))
        self.server.Handler.talk.feature_on = {'voice_card'}.__contains__
        code, out = self.call('/api/talk/intent', {'text': 'dvojka', 'options': OPTS, 'lang': 'cs'}, self.agent())
        self.assertEqual((out['answer'], out['enabled']), ('Wait for review', True))
        self.failing = '401: invalid api key'
        code, out = self.call('/api/talk/hear', raw=b'clip', headers=self.agent(**{
            'Content-Type': 'audio/wav', 'X-Talk-Lang': 'cs'}))
        self.assertEqual(code, 502)
        code, out = self.call('/api/talk/hear', raw=b'clip', headers=self.agent(**{
            'Content-Type': 'audio/wav', 'X-Talk-Lang': 'cs-CZ'}))  # a locale header is Czech, not a 400
        self.assertEqual(code, 502)
        self.assertIn(b'\r\n\r\ncs\r\n', self.reqs[-1].data)
        self.assertEqual(out['say'], 'Služba pro řeč odmítla přihlášení hubu.')
        code, out = self.call('/api/talk/intent', {'text': 'x', 'expect': 'sing'}, self.agent())
        self.assertEqual((code, out['say']), (400, 'The desk sent the hub something it could not use.'))
        class Desk:  # the desk's switch store (task 2205) wins over Talk.feature_on once the hub has one
            enabled = staticmethod({'steer_agent'}.__contains__)
        self.server.Handler.desk = Desk()
        self.addCleanup(lambda: delattr(self.server.Handler, 'desk'))
        code, out = self.call('/api/talk/intent', {'text': 'dvojka', 'options': OPTS}, self.agent())
        self.assertFalse(out['enabled'])
        code, out = self.call('/api/talk/intent', {'text': 'tell polish: go', 'sessions': SESSIONS}, self.agent())
        self.assertTrue(out['enabled'])
        code, _ = self.call('/api/talk/intent', {'text': 'ano'})  # nobody's token: refused before any parsing
        self.assertNotEqual(code, 200)


if __name__ == '__main__':
    unittest.main()

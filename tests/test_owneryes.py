"""One yes from the owner finishes a risky change (task 2764): whose yes counts, what it is tied to, and what the hub keeps.
His phone is played by a real P-256 key signing what a browser signs. The gate's side: tests/test_yesgate.py."""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from typing import ClassVar

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT, LiveHub

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import owneryes

NOW = 1_790_000_000.0


class Phone:
    """A passkey on his phone, for https://hub."""

    def __init__(self, origin='https://hub'):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.private = ec.generate_private_key(ec.SECP256R1())
        public = self.private.public_key().public_bytes(serialization.Encoding.DER,
                                                        serialization.PublicFormat.SubjectPublicKeyInfo)
        rp = origin.split('//')[1].split(':')[0]
        self.key = {'id': owneryes.b64e(hashlib.sha256(public).digest()), 'key': owneryes.b64e(public), 'rp': rp,
                    'origin': origin, 'device': 'iPhone'}

    def yes(self, items, at=NOW, flags=0x05, **client):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        yes = {'items': [{k: i[k] for k in owneryes.ITEM_FIELDS} for i in items], 'at': int(at), 'nonce': os.urandom(8).hex()}
        challenge = owneryes.b64e(hashlib.sha256(owneryes.signed_text(yes)).digest())
        raw = json.dumps({'type': 'webauthn.get', 'origin': self.key['origin'], 'challenge': challenge, **client}).encode()
        auth = hashlib.sha256(self.key['rp'].encode()).digest() + bytes([flags]) + bytes(4)
        signed = self.private.sign(auth + hashlib.sha256(raw).digest(), ec.ECDSA(hashes.SHA256()))
        return {'yes': yes, 'proof': {'id': self.key['id'], 'client': owneryes.b64e(raw), 'auth': owneryes.b64e(auth),
                                      'signature': owneryes.b64e(signed)}}


def item(n=1, **kw):
    return {'url': f'https://github.com/o/app/pull/{n}', 'changes': f'c{n}', 'head': f'sha{n}', 'title': f'Change {n}',
            'says': 'It works', 'pick': 'merge', 'pick_why': 'Safe', 'area': 'Money', 'review': 'Reviewed', **kw}


class WhoseYesCounts(unittest.TestCase):
    def setUp(self):
        self.phone = Phone()

    def why(self, record, keys=None, now=NOW):
        return owneryes.problem(record, keys if keys is not None else [self.phone.key], now)

    def test_his_own_fresh_yes_counts(self):
        self.assertEqual(self.why(self.phone.yes([item(1), item(2)])), '')

    def test_a_yes_made_or_changed_by_anyone_else_does_not(self):
        good = self.phone.yes([item(1)])
        other = Phone()  # an agent's own key, with everything else right
        self.assertIn('not trusted', self.why(other.yes([item(1)])))
        forged = other.yes([item(1)])
        forged['proof']['id'] = self.phone.key['id']
        self.assertIn('signature is wrong', self.why(forged))
        for field, value in (('changes', 'other'), ('url', item(2)['url']), ('head', 'x'), ('says', 'harmless'),
                             ('pick', 'look'), ('pick_why', 'x'), ('area', 'x'), ('review', 'x'), ('title', 'x')):
            moved = copy.deepcopy(good)
            moved['yes']['items'][0][field] = value
            self.assertIn('something else', self.why(moved), field)
        more = copy.deepcopy(good)
        more['yes']['items'].append(item(2))
        self.assertIn('something else', self.why(more))

    def test_a_tap_without_face_or_finger_another_site_or_an_old_yes_does_not(self):
        self.assertIn('nobody proved', self.why(self.phone.yes([item(1)], flags=0x01)))
        self.assertIn('another site', self.why(self.phone.yes([item(1)], origin='https://evil')))
        self.assertIn('not a sign-off', self.why(self.phone.yes([item(1)], type='webauthn.create')))
        self.assertIn('older', self.why(self.phone.yes([item(1)]), now=NOW + 8 * 86400))
        self.assertIn('future', self.why(self.phone.yes([item(1)], at=NOW + 3600)))

    def test_nonsense_is_a_no_and_never_a_crash(self):
        good = self.phone.yes([item(1)])
        yes, proof = good['yes'], good['proof']
        for broken in ({}, {'yes': None, 'proof': None}, {'yes': {}, 'proof': proof},
                       {'yes': yes, 'proof': {**proof, 'auth': ''}},
                       {'yes': yes, 'proof': {**proof, 'client': '!!'}}, {'yes': {**yes, 'at': 'soon'}, 'proof': proof},
                       {'yes': {**yes, 'items': [1]}, 'proof': proof}):
            self.assertTrue(self.why(broken), broken)
        self.assertTrue(self.why(good, keys=[]))


class WhatItIsTiedTo(unittest.TestCase):
    def test_syncing_with_main_keeps_the_content_and_any_other_edit_changes_it(self):
        one = {'filename': 'a.py', 'status': 'modified', 'patch': '@@ -1,3 +1,3 @@\n ctx\n-old\n+new\n ctx', 'sha': '1'}
        moved = {**one, 'patch': '@@ -9,3 +9,3 @@ def f\n other\n-old\n+new\n lines', 'sha': '2'}
        self.assertEqual(owneryes.fingerprint([one]), owneryes.fingerprint([moved]))
        for other in ({'patch': '@@ -1 +1 @@\n-old\n+new2'}, {'filename': 'b.py'}, {'status': 'added'},
                      {'previous_filename': 'z.py'}, {'patch': '@@ -1 +1 @@\n-old\n+new\n+more'}):
            self.assertNotEqual(owneryes.fingerprint([one]), owneryes.fingerprint([{**one, **other}]), other)
        picture = {'filename': 'p.png', 'status': 'modified', 'sha': '1'}
        self.assertNotEqual(owneryes.fingerprint([picture]), owneryes.fingerprint([{**picture, 'sha': '2'}]))

    def test_the_page_hashes_the_very_same_bytes(self):
        node = shutil.which('node') or 'node'
        yes = {'items': [item(1, says='Ž "x" \\ \n\t 🗳️ <b> \u2028'), item(2)], 'at': 1790000000, 'nonce': 'ab'}
        js = 'const m = await import(process.argv[1]); process.stdout.write(m.signedText(JSON.parse(process.argv[2])))'
        r = subprocess.run([node, '--input-type=module', '-e', js, os.path.join(ROOT, 'web', 'yes-text.js'), json.dumps(yes)],
                           capture_output=True, timeout=30, check=False)
        self.assertEqual(r.stdout, owneryes.signed_text(yes), r.stderr.decode())


class OnTheHub(LiveHub, unittest.TestCase):
    AGENT: ClassVar[dict] = {'Authorization': 'Bearer tok'}

    def setUp(self):
        super().setUp()
        self.phone = Phone()
        self.list = owneryes.YesList(os.path.join(self.tmp.name, 'yes.json'), clock=lambda: NOW)
        self.server.Handler.yes = self.list
        self.addCleanup(delattr, self.server.Handler, 'yes')
        self.assertEqual(self.post('list', {'keys': [self.phone.key]}, self.AGENT)[0], 200)
        self.assertEqual(self.post('list', {'repo': 'o/app', 'items': [item(1), item(2)]}, self.AGENT)[0], 200)

    def post(self, act, body, headers=None):
        return self.call(f'/api/yes/{act}', body, headers or self.me())

    def test_an_agent_can_neither_say_yes_nor_make_a_key(self):
        one = {'url': item(1)['url']}
        for act, body in (('say', self.phone.yes([item(1)])), ('no', one), ('back', one), ('key', Phone().key)):
            self.assertEqual(self.post(act, body, self.AGENT)[0], 403, act)
        # an agent on his own computer looks like him to the hub, but has no face or finger to sign with
        self.assertEqual(self.post('say', Phone().yes([item(1)]))[0], 400)
        self.assertEqual(self.list.view()['yeses'], [])
        self.assertEqual(self.post('list', {'repo': 'o/app', 'items': []})[0], 403)  # and the list is the gate's alone
        self.assertEqual(self.call('/api/yes')[0], 401)

    def test_one_yes_for_several_and_taking_one_back(self):
        self.assertEqual(self.post('say', self.phone.yes([item(1), item(2)])), (200, {'ok': True, 'count': 2}))
        self.assertEqual(self.post('back', {'url': item(2)['url']})[0], 200)
        self.assertEqual(self.list.view()['yeses'][0]['back'], [item(2)['url']])

    def test_a_yes_he_took_back_can_not_be_sent_again(self):
        said = self.phone.yes([item(1)])
        self.post('say', said)
        self.post('back', {'url': item(1)['url']})
        self.assertEqual(self.post('say', said)[0], 400)
        self.post('list', {'repo': 'o/app', 'items': []}, self.AGENT)  # also once its change left and came back
        self.post('list', {'repo': 'o/app', 'items': [item(1)]}, self.AGENT)
        self.assertEqual(self.post('say', said)[0], 400)
        self.assertEqual(self.post('say', self.phone.yes([item(1)]))[0], 200)

    def test_nothing_the_page_links_to_can_be_a_script(self):
        bad = 'javascript:alert(1)//https://github.com/o/app/pull/1'
        for body in ({'keys': [{**self.phone.key, 'origin': bad}]}, {'keys': [], 'offer_pr': bad},
                     {'repo': 'o/app', 'items': [item(1, url=bad)]}, {'repo': 'o/app', 'items': [], 'done': [{'url': bad}]}):
            self.assertEqual(self.post('list', body, self.AGENT)[0], 400, body)
        self.assertEqual(self.list.view()['keys'], [self.phone.key])

    def test_a_change_that_moved_since_the_page_opened_is_refused(self):
        got = self.post('say', self.phone.yes([item(1, changes='older')]))
        self.assertEqual(got[0], 400)
        self.assertIn('changed since', got[1]['error'])
        # a pick somebody turned around on the way to his screen
        self.assertEqual(self.post('say', self.phone.yes([item(1, pick='look')]))[0], 400)
        self.assertEqual(self.post('say', self.phone.yes([item(1, head='synced since')]))[0], 200)

    def test_answers_go_when_their_change_leaves_the_list(self):
        self.post('say', self.phone.yes([item(1)]))
        self.post('no', {'url': item(2)['url'], 'note': 'not like this'})
        self.post('list', {'repo': 'o/other', 'items': []}, self.AGENT)
        self.assertEqual((len(self.list.view()['yeses']), len(self.list.view()['nos'])), (1, 1))
        self.post('list', {'repo': 'o/app', 'items': []}, self.AGENT)
        self.assertEqual((self.list.view()['yeses'], self.list.view()['nos']), ([], []))

    def test_a_new_key_only_waits_until_the_gate_trusts_it(self):
        new = Phone()
        code = self.post('key', new.key)[1]['code']
        self.assertEqual(code, owneryes.key_code(new.key['key']))
        self.assertEqual(self.post('say', new.yes([item(1)]))[0], 400)
        self.post('list', {'keys': [self.phone.key], 'offer_pr': 'https://github.com/o/hub/pull/9'}, self.AGENT)
        self.assertEqual(self.list.view()['offer']['pr'], 'https://github.com/o/hub/pull/9')
        self.post('list', {'keys': [], 'offer_pr': '', 'offer_note': 'Merge nothing'}, self.AGENT)  # someone altered it
        self.assertEqual([self.list.view()['offer'][k] for k in ('pr', 'note')], ['', 'Merge nothing'])
        self.post('list', {'keys': [self.phone.key, new.key]}, self.AGENT)
        self.assertIsNone(self.list.view()['offer'])
        self.assertEqual(self.post('say', new.yes([item(1)]))[0], 200)
        self.assertEqual(self.post('key', {**new.key, 'rp': 'other'})[0], 400)


class TheSigningPage(unittest.TestCase):
    def test_every_script_on_it_waits_for_his_yes(self):
        with open(os.path.join(ROOT, '.agent', 'automerge.json'), encoding='utf-8') as f:
            deny = json.load(f)['deny_paths']
        with open(os.path.join(ROOT, 'web', 'questions.html'), encoding='utf-8') as f:
            left = re.findall(r'<script[^>]* src="([\w-]+\.js)"', f.read())
        seen = set()
        while left:
            name = left.pop()
            if name not in seen:
                seen.add(name)
                with open(os.path.join(ROOT, 'web', name), encoding='utf-8') as f:
                    left += re.findall(r"(?:from|import)\s*\(?\s*['\"]\./([\w-]+\.js)['\"]", f.read())
        self.assertIn('yes.js', seen)
        self.assertEqual([n for n in sorted(seen) if not any(re.search(d, f'web/{n}', re.I) for d in deny)], [])


if __name__ == '__main__':
    unittest.main()

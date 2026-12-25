# pyright: strict
"""One yes from the owner finishes a risky change (task 2764, docs/design/2026-12-owner-yes.md).

The merge gate (client/task-agent) lists the finished changes only he may allow; he ticks them on Decisions and
confirms once with his passkey (Face ID, Touch ID or the PC's PIN). What his device signs is the hash of `signed_text`:
each change's PR, the fingerprint of its content, the head he saw and the very words he read. So a yes holds for exactly
that content, and nobody without his face or finger can make one: not an agent with the hub's token, not an agent on his
own computer, not the hub itself. The hub only stores and shows; the gate checks the signature again (`problem`), against
the keys in `.agent/owner-keys.json` on Beacon's main, which only his own merge click changes.

GET  /api/yes        {"repos": {slug: {"items", "done", "paused", "at"}}, "yeses": [...], "nos": [...], "keys", "offer"}
POST /api/yes/list   the gate (token): {"repo", "items", "done", "paused"} replaces a repo's list; {"keys", "offer_pr"}
POST /api/yes/say    his login: {"yes": {"items", "at", "nonce"}, "proof": {the passkey's answer}}
POST /api/yes/no     his login: {"url", "changes", "note"}: not this one, and what to do instead
POST /api/yes/back   his login: {"url"}: takes a yes or a no back while the change has not merged
POST /api/yes/key    his login: {"id", "key", "rp", "origin", "device"}: a new passkey, waiting for his merge to be trusted
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Any, cast

J = dict[str, Any]
GOOD_FOR = 7 * 86400  # a yes older than this asks again: the world around the change moved on
CLOCK_SLACK = 300  # his phone's clock may run ahead of the gate's
MAX_ITEMS = 50
# Everything on his screen that he decides by is signed, so nobody can turn a "Don't" into a "Merge" on the way.
ITEM_FIELDS = ('url', 'changes', 'head', 'title', 'says', 'pick', 'pick_why', 'area', 'review')
SEEN_FIELDS = tuple(k for k in ITEM_FIELDS if k != 'head')  # GitHub's own updates move the head under the open page
PR = re.compile(r'https://github\.com/([\w.-]+/[\w.-]+)/pull/\d+')
KEY_HOME = re.compile(r'(?:https://|http://(?=localhost))([\w.-]+)(?::\d+)?')  # where a passkey is made and used
PRESENT_AND_VERIFIED = 0x01 | 0x04  # WebAuthn flags: someone was there, and proved to be the device's owner


def b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


# ------------------------------------------------------------------ what a yes is tied to

def fingerprint(files: list[J]) -> str:
    """The content of a change: every file's names, status and its added and removed lines in order. Bringing the
    branch up to date moves line numbers and the lines around a change, never the change itself, so those stay out. A
    file without a readable diff counts by its exact content."""
    parts: list[Any] = []
    for f in sorted(files, key=lambda x: str(x.get('filename'))):
        patch = f.get('patch')
        lines = ([x for x in str(patch).split('\n') if x[:1] in ('+', '-', '\\')] if patch is not None
                 else ['blob', f.get('sha')])
        parts.append([f.get('filename'), f.get('previous_filename'), f.get('status'), lines])
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def signed_text(yes: J) -> bytes:
    """The one spelling of a yes that is hashed: web/yes.js writes the same bytes (tests/test_owneryes.py compares)."""
    items = [[str(cast(J, i)[k]) for k in ITEM_FIELDS] for i in cast(list[Any], yes['items'])]
    return json.dumps(['beacon-owner-yes-1', int(yes['at']), str(yes['nonce']), items], ensure_ascii=False,
                      separators=(',', ':')).encode()


def key_code(key: str) -> str:
    """Eight letters that name a passkey, the same on his screen and on the pull request that asks to trust it."""
    code = hashlib.sha256(b64d(key)).hexdigest()[:8].upper()
    return f'{code[:4]}-{code[4:]}'


# ------------------------------------------------------------------ is it really his?

def _signature_ok(key: str, signature: bytes, message: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    try:
        public = serialization.load_der_public_key(b64d(key))
        if not isinstance(public, ec.EllipticCurvePublicKey) or not isinstance(public.curve, ec.SECP256R1):
            return False
        public.verify(signature, message, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        return False
    return True


def _wrong_place(client: J, auth: bytes, yes: J, key: J) -> str:
    """What the browser and the device wrote around the signature: this page, this yes, his face or finger."""
    if client.get('type') != 'webauthn.get' or client.get('crossOrigin') is True:
        return 'not a sign-off'
    if client.get('origin') != key['origin'] or auth[:32] != hashlib.sha256(str(key['rp']).encode()).digest():
        return 'signed on another site'
    if client.get('challenge') != b64e(hashlib.sha256(signed_text(yes)).digest()):
        return 'the signature is for something else'
    if len(auth) < 37 or auth[32] & PRESENT_AND_VERIFIED != PRESENT_AND_VERIFIED:
        return 'nobody proved to be the owner'
    return ''


def problem(record: J, keys: list[J], now: float) -> str:
    """Why this yes does not count ('' = it is his, whole and fresh). Anything missing or odd is a no, never a crash.
    The steps are WebAuthn's own (w3.org/TR/webauthn-3 §7.2), with our hash as the challenge."""
    try:
        yes, proof = cast(J, record['yes']), cast(J, record['proof'])
        key = next((k for k in keys if k['id'] == proof['id']), None)
        if not key:
            return 'signed with a key that is not trusted'
        client_raw, auth, signature = (b64d(str(proof[k])) for k in ('client', 'auth', 'signature'))
        why = _wrong_place(cast(J, json.loads(client_raw)), auth, yes, key)
        if why:
            return why
        if not _signature_ok(str(key['key']), signature, auth + hashlib.sha256(client_raw).digest()):
            return 'the signature is wrong'
        age = now - int(yes['at'])
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        return 'not readable'
    if age < -CLOCK_SLACK:
        return 'dated in the future'
    return 'older than a week' if age > GOOD_FOR else ''


def item_for(record: J, url: str) -> J | None:
    """What this yes says about one PR."""
    items = cast(list[J], cast(J, record.get('yes') or {}).get('items') or [])
    return next((i for i in items if i.get('url') == url), None)


# ------------------------------------------------------------------ the hub's side: keep and show

def _check_links(body: J) -> None:
    """Whatever the page makes a link of is a pull request or a passkey's own https page, never a script."""
    links = [str(cast(J, i).get('url')) for part in ('items', 'done') for i in cast(list[Any], body.get(part) or [])
             if isinstance(i, dict)] + ([str(body['offer_pr'])] if body.get('offer_pr') else [])
    if not all(PR.fullmatch(x) for x in links):
        raise ValueError('every link here is a pull request')
    keys = cast(list[Any], body.get('keys') or [])
    if not all(isinstance(k, dict) and KEY_HOME.fullmatch(str(cast(J, k).get('origin'))) for k in keys):
        raise ValueError('a key belongs to an https page')


class YesList:
    """The list, his answers and his keys in one JSON file next to the hub's database."""

    def __init__(self, path: str, clock: Callable[[], float] = time.time):
        self.path, self.clock = path, clock
        self.lock = threading.Lock()

    def _read(self) -> J:
        try:
            with open(self.path, encoding='utf-8') as f:
                got: Any = json.load(f)
        except FileNotFoundError:
            got = {}
        out = cast(J, got)
        blank: J = {'repos': {}, 'yeses': [], 'nos': [], 'keys': [], 'offer': None, 'used': {}}
        return {**blank, **out}

    def _write(self, data: J) -> None:
        tmp = f'{self.path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def view(self) -> J:
        with self.lock:
            return self._read()

    def _listed(self, data: J, url: str) -> J | None:
        repos = cast('dict[str, J]', data['repos'])
        return next((i for r in repos.values() for i in cast(list[J], r['items']) if i['url'] == url), None)

    def put(self, body: J) -> J:
        """The gate's report: one repo's list, or the keys it trusts. An answer goes once its change left the list."""
        with self.lock:
            data = self._read()
            _check_links(body)
            if isinstance(body.get('keys'), list):
                data['keys'] = body['keys']
                offer = cast('J | None', data['offer'])
                if offer and any(k.get('id') == offer['id'] for k in cast(list[J], body['keys'])):
                    data['offer'] = None
                elif offer and 'offer_pr' in body:
                    offer.update(pr=str(body['offer_pr'] or ''), note=str(body.get('offer_note') or '')[:300])
            if body.get('repo'):
                slug, items = str(body['repo']), body.get('items')
                if not isinstance(items, list) or not all(
                        isinstance(i, dict) and all(isinstance(cast(J, i).get(k), str) for k in ITEM_FIELDS)
                        for i in cast(list[Any], items)):
                    raise ValueError('items: a list of changes, each with ' + ', '.join(ITEM_FIELDS))
                data['repos'][slug] = {'items': items, 'done': body.get('done') or [],
                                       'paused': str(body.get('paused') or ''), 'at': self.clock()}
                here = {str(i['url']) for i in cast(list[J], items)}

                def stays(url: str) -> bool:
                    m = PR.fullmatch(url)
                    return not m or m.group(1).lower() != slug.lower() or url in here
                data['nos'] = [n for n in cast(list[J], data['nos']) if stays(n['url'])]
                data['yeses'] = [y for y in cast(list[J], data['yeses'])
                                 if any(stays(str(i['url'])) for i in cast(list[J], y['yes']['items']))]
            self._write(data)
        return {'ok': True}

    def say(self, body: J) -> J:
        """His signed yes. Checked here too, so his screen says at once when it does not count; the gate checks again."""
        record: J = {'yes': body.get('yes'), 'proof': body.get('proof')}
        with self.lock:
            data = self._read()
            why = problem(record, cast(list[J], data['keys']), self.clock())
            if why:
                raise ValueError(f'this yes does not count: {why}')
            items = cast(list[J], record['yes']['items'])
            if not 0 < len(items) <= MAX_ITEMS:
                raise ValueError(f'tick 1 to {MAX_ITEMS} changes')
            for i in items:
                listed = self._listed(data, str(i['url']))
                if not listed or any(str(i[k]) != listed[k] for k in SEEN_FIELDS):
                    raise ValueError(f'“{i["title"]}” changed since you opened the page: look at it again')
            nonce, used = str(record['yes']['nonce']), cast('dict[str, float]', data['used'])
            if nonce in used:  # sent again by someone who read it here: a yes he took back must stay back
                raise ValueError('this yes was already given: confirm again')
            data['used'] = {n: at for n, at in used.items() if at > self.clock() - GOOD_FOR - CLOCK_SLACK} | {nonce: self.clock()}
            urls = {str(i['url']) for i in items}
            data['nos'] = [n for n in cast(list[J], data['nos']) if n['url'] not in urls]
            data['yeses'].append(record)
            self._write(data)
        return {'ok': True, 'count': len(items)}

    def no(self, body: J) -> J:
        """Not this one. Needs no passkey: it only ever stops a change."""
        with self.lock:
            data = self._read()
            listed = self._listed(data, str(body.get('url')))
            if not listed:
                raise ValueError('that change is not on the list any more')
            self._forget(data, listed['url'])
            data['nos'].append({'url': listed['url'], 'changes': listed['changes'],
                                'note': str(body.get('note') or '').strip()[:1000], 'at': self.clock()})
            self._write(data)
        return {'ok': True}

    def back(self, body: J) -> J:
        with self.lock:
            data = self._read()
            self._forget(data, str(body.get('url')))
            self._write(data)
        return {'ok': True}

    @staticmethod
    def _forget(data: J, url: str) -> None:
        """Takes his answers on this PR back. A yes signed for several is one signature: it stays, with this one marked."""
        data['nos'] = [n for n in cast(list[J], data['nos']) if n['url'] != url]
        for y in cast(list[J], data['yeses']):
            if item_for(y, url):
                y['back'] = sorted({*cast(list[str], y.get('back') or []), url})

    def offer(self, body: J) -> J:
        """A passkey he just made. It counts only once his merge puts it in the repo; until then it is an offer."""
        key = {k: str(body.get(k) or '') for k in ('id', 'key', 'rp', 'origin', 'device')}
        host = KEY_HOME.fullmatch(key['origin'])
        if not re.fullmatch(r'[\w-]{16,1400}', key['id']) or not host or host.group(1) != key['rp']:
            raise ValueError('not a passkey of this page')
        try:
            code = key_code(key['key'])
        except ValueError:
            raise ValueError('not a passkey of this page') from None
        offer: J = {**key, 'device': key['device'][:40], 'code': code, 'at': self.clock()}
        with self.lock:
            data = self._read()
            data['offer'] = offer
            self._write(data)
        return {'ok': True, 'code': code}

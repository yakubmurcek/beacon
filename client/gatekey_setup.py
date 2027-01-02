#!/usr/bin/env python3
# pyright: strict
"""Makes the merge gate's GitHub App in two taps, without its key ever leaving the gate's machine (client/gatekey.py).

  gatekey_setup.py KEYFILE http://HOST:PORT BIND_IP OWNER/REPO [HOURS]

Run on the gate's machine. It serves one page on the owner's own network: a button that opens GitHub with the app filled
in (it may write checks, nothing else; no webhook, private). GitHub sends the owner back here with a code that works
once; this machine trades it for the key, writes the key to KEYFILE (only its user reads it, an existing file is never
replaced), prints the app's number and links to the app's install page. Then it stops, or after HOURS (12).
"""
import hmac
import html
import http.server
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
from typing import Any, cast

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import gatekey

PAGE = """<!doctype html><html lang="en"><meta name="viewport" content="width=device-width"><title>Merge gate</title>
<style>:root{{color-scheme:light dark}}body{{font:18px/1.5 system-ui;max-width:30rem;margin:15vh auto;padding:0 1rem}}
button,a{{font:inherit;display:inline-block;padding:.7rem 1.2rem}}</style><h1>{title}</h1><p>{text}</p>{action}</html>"""
CODE = re.compile(r'[\w-]{1,200}')


def page(title: str, text: str, action: str = '') -> str:
    return PAGE.format(title=html.escape(title), text=html.escape(text), action=action)


class Setup:
    """One app to make: what the page shows and what comes back from GitHub."""

    def __init__(self, keyfile: str, base: str, repo: str) -> None:
        self.keyfile, self.base, self.repo = os.path.expanduser(keyfile), base.rstrip('/'), repo
        self.state, self.number, self.place = secrets.token_urlsafe(24), 0, ''

    def form(self) -> str:
        manifest: dict[str, Any] = {
            'name': f"{self.repo.split('/')[0][:20]}-merge-gate", 'url': f'https://github.com/{self.repo}',
            'public': False, 'redirect_url': f'{self.base}/made', 'default_permissions': {'checks': 'write'},
            'default_events': [], 'hook_attributes': {'url': f'https://github.com/{self.repo}', 'active': False}}
        return (f'<form action="https://github.com/settings/apps/new?state={self.state}" method="post">'
                f'<input type="hidden" name="manifest" value="{html.escape(json.dumps(manifest))}">'
                '<button>Create it on GitHub</button></form>')

    def made(self, query: dict[str, list[str]]) -> str:
        """GitHub sent the owner back: the code becomes the key file. Returns the page to show."""
        code, state = (query.get(k, [''])[0] for k in ('code', 'state'))
        if not hmac.compare_digest(state.encode(), self.state.encode()) or not CODE.fullmatch(code):
            return page('Not from this setup', 'Open the first page again and start there.')
        try:
            # The file first: a code works once, so a place that can't be written must not cost it.
            os.makedirs(os.path.dirname(self.keyfile) or '.', mode=0o700, exist_ok=True)
            with os.fdopen(os.open(self.keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
                try:
                    app = cast(dict[str, Any], gatekey.call('POST', f'/app-manifests/{code}/conversions', ''))
                    number, place, pem = int(app['id']), str(app['html_url']), str(app['pem'])
                    f.write(pem)
                except BaseException:
                    os.unlink(self.keyfile)  # empty: made two lines up
                    raise
        except (OSError, gatekey.KeyProblem, KeyError, TypeError, ValueError) as e:
            return page('That did not work', f'{type(e).__name__}: {e}')
        self.number, self.place = number, place
        return self.done()

    def done(self) -> str:
        return page('Created. One more step', f'Install it: choose "Only select repositories", then {self.repo}.',
                    f'<a href="{html.escape(self.place)}/installations/new">Install it</a>')

    def answer(self, path: str) -> str:
        url = urllib.parse.urlsplit(path)
        if self.number:
            return self.done()
        if url.path == '/made':
            return self.made(urllib.parse.parse_qs(url.query))
        return page('Give the merge gate its own key', 'It may only mark a commit as approved. It cannot read or change '
                    'code.', self.form())


def handler(setup: Setup) -> type[http.server.BaseHTTPRequestHandler]:
    class Page(http.server.BaseHTTPRequestHandler):
        timeout = 5  # a browser's idle spare connection never holds up the next one

        def do_GET(self) -> None:
            body = setup.answer(self.path).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            """Nothing: the path carries the code."""
    return Page


def main(argv: list[str]) -> int:
    base = urllib.parse.urlsplit(argv[1]) if len(argv) in (4, 5) else None
    if not base or not base.port or not gatekey.SLUG.fullmatch(argv[3]):
        print('usage: gatekey_setup.py KEYFILE http://HOST:PORT BIND_IP OWNER/REPO [HOURS]', file=sys.stderr)
        return 2
    setup = Setup(argv[0], argv[1], argv[3])
    if os.path.exists(setup.keyfile):
        print(f'{setup.keyfile} is there already: nothing to make', file=sys.stderr)
        return 1
    end = time.time() + float(argv[4] if len(argv) == 5 else 12) * 3600
    with http.server.HTTPServer((argv[2], base.port), handler(setup)) as server:
        server.timeout = 5
        while time.time() < end and not setup.number:
            server.handle_request()
    print(f'app {setup.number}, key in {setup.keyfile}' if setup.number else 'nobody made the app in time')
    return 0 if setup.number else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

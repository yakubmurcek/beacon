#!/usr/bin/env python3
# pyright: strict
"""The hub, with one made-up device on its tailnet: his. scripts/layout_check.py starts it for the paths he walks
(scripts/paths_check.mjs), since an agent's token may not do what he may: file a task in one line, answer as himself.
Who tailscaled says is calling is the only thing replaced, and only here: hub/whois.py is as it is on the live hub
(tests/test_auth.py asks it itself). Never start it anywhere a real hub or a real tailnet listens.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))

import server
from whois import Caller, Whois

HIS_IP = '100.64.0.99'  # NOSONAR: a made-up address in the tailnet's range


def who(ip: str) -> Caller | None:
    return Caller(server.TASKS_OWNER, False) if ip == HIS_IP else None


def throwaway(db: str, folder: str) -> bool:
    """The database lies directly in a folder layout_check.py made (mkdtemp), links and '..' followed."""
    where = os.path.realpath(folder)
    parent, name = os.path.split(where)
    made = parent == os.path.realpath(tempfile.gettempdir()) and name.startswith('beacon-layout-')
    return bool(db and folder) and made and os.path.dirname(os.path.realpath(db)) == where


if __name__ == '__main__':
    if not throwaway(os.environ.get('USAGE_DB', ''), os.environ.get('LAYOUT_TMP', '')):
        sys.exit('hub_as_him: only on the throwaway database of scripts/layout_check.py')
    server.Handler.whois = Whois(lookup=who)
    server.main()

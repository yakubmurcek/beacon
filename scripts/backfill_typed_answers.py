#!/usr/bin/env python3
# pyright: strict
"""One-off (task 2076): chat answers stored as Claude Code's placeholder get the message he typed instead.

Before the fix, a dialog he answered by typing a message stored "[User did not answer this question …]" as his
answer. This reads each such card's session log on this machine and shows what it would store; --apply stores it
(the hub accepts a correction only over that placeholder). A card not mirrored from a dialog, or whose dialog no
message of his followed, has no words of his to keep: --apply withdraws it, so it never reads "He decided". A card
whose log is not on this machine is listed and left for a run on the machine that has it.

  python3 scripts/backfill_typed_answers.py            # what it would store
  python3 scripts/backfill_typed_answers.py --apply    # store it (TASKS_URL / TASKS_TOKEN as for `tasks`)
"""
import argparse
import importlib.machinery
import importlib.util
import os
import sys
import types
import urllib.parse
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_cli():
    loader = importlib.machinery.SourceFileLoader('tasks_cli', os.path.join(ROOT, 'client', 'tasks'))
    spec = importlib.util.spec_from_loader('tasks_cli', loader)
    if spec is None:
        sys.exit(f'backfill: cannot load {loader.path}')
    cli = importlib.util.module_from_spec(spec)
    loader.exec_module(cli)
    return cli


def withdraw(cli: types.ModuleType, q: dict[str, Any], apply: bool) -> str:
    """A placeholder card with no words of his to recover leaves Decisions: withdrawn, never "He decided"."""
    if not apply:
        return 'would withdraw it'
    try:
        cli.call(f"/api/questions/{q['id']}/withdraw", {'note': 'he gave no answer here (the dialog placeholder)'})
    except SystemExit as e:
        return f'not withdrawn: {e}'
    return 'withdrawn'


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description='Chat answers stored as the placeholder get the message he typed.')
    ap.add_argument('--apply', action='store_true', help='store the typed messages (default: only show them)')
    a = ap.parse_args(argv)
    cli = load_cli()
    rows = cli.call('/api/questions?' + urllib.parse.urlencode({'status': 'answered', 'limit': 5000}))['questions']
    rows = [q for q in rows if (q.get('answer') or '').lstrip().startswith(cli.CHAT_PLACEHOLDER)]
    for q in rows:
        parts = (q.get('source') or '').split(':')
        if len(parts) != 4 or parts[0] != 'chat':
            print(f"?{q['id']}: not mirrored from a dialog, so his words are lost: " + withdraw(cli, q, a.apply))
            continue
        path = cli.session_log(parts[1])
        said = cli.typed_reply(path, parts[2], tail=None) if path else None
        if not said:
            print(f"?{q['id']}: {'its dialog is not in its log yet' if path else 'its session log is not on this machine'}")
            continue
        if said in (cli.TYPED_NONE, cli.TYPED_UNREAD):  # no words of his: nothing to store as his answer
            print(f"?{q['id']}: no message of his followed the dialog: " + withdraw(cli, q, a.apply))
            continue
        print(f"?{q['id']}: {said[:120]!r}")
        if a.apply:
            try:
                cli.call(f"/api/questions/{q['id']}/answer", {'answer': said, 'via': 'chat'})
            except SystemExit as e:  # call() exits on a refusal (answered meanwhile): the rest still run
                print(f"?{q['id']}: not stored: {e}")
    print(f'{len(rows)} placeholder answers' + ('' if a.apply else ' (dry run: --apply stores them)'))


if __name__ == '__main__':
    sys.exit(main())

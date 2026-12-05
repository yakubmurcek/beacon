"""Every helper command the hub, collectors and agent tools start has a time limit (task 2092): one that never
returns (a stuck phone message, a waiting `secrets` prompt, a hung systemctl) must not freeze the agent calling it."""
import ast
import contextlib
import os
import pathlib
import shutil
import signal
import tempfile
import time
import unittest
from unittest import mock

from test_beacon_agent import load_dispatcher

ROOT = pathlib.Path(__file__).resolve().parent.parent
BLOCKING = {'run', 'check_output', 'check_call', 'call'}


def sources():
    """Python files under hub/, collector/ and client/, the client's extension-less scripts included."""
    for d in ('hub', 'collector', 'client'):
        for p in sorted((ROOT / d).rglob('*')):
            if not p.is_file() or '__pycache__' in p.parts:
                continue
            if p.suffix == '.py':
                yield p
            elif not p.suffix:
                with open(p, 'rb') as f:
                    first = f.readline()
                if first.startswith(b'#!') and b'python' in first:
                    yield p


def untimed():
    """`subprocess.run/check_output/check_call/call(...)` with no `timeout=` (or `timeout=None`), as path:line."""
    out = []
    for p in sources():
        for n in ast.walk(ast.parse(p.read_text(), str(p))):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in BLOCKING
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == 'subprocess'
                    and not any(k.arg == 'timeout' and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                                for k in n.keywords)):
                out.append(f'{p.relative_to(ROOT)}:{n.lineno}')
    return out


class GuardTest(unittest.TestCase):
    def test_every_subprocess_call_has_a_timeout(self):
        bad = untimed()
        self.assertEqual(bad, [], 'a helper command with no timeout= can hang its agent forever; give it one '
                                  'sized to the command and handle subprocess.TimeoutExpired like its failure')

    def test_the_guard_sees_the_extensionless_client_scripts(self):
        names = {p.name for p in sources()}
        self.assertTrue({'answer-dispatcher', 'tasks-sweep', 'beacon-agent', 'cards-check'} <= names)


class HungHelperTest(unittest.TestCase):
    """A real helper that never answers (a shell that sleeps, its child holding the pipes) costs a tick seconds."""

    def setUp(self):
        self.d = load_dispatcher()
        self.bin = tempfile.mkdtemp()
        self.state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.addCleanup(shutil.rmtree, self.state, True)
        for name in ('systemctl', 'telegram-alarm'):
            path = os.path.join(self.bin, name)
            with open(path, 'w') as f:
                # no exec: the sleep is a grandchild that keeps the pipes open past the kill; its PID goes to a file
                f.write(f'#!/bin/sh\nsleep 30 &\necho $! >> {self.bin}/pids\nwait\n')
            os.chmod(path, 0o700)
        self.addCleanup(self.reap)
        self.d.SYSTEMCTL_TIMEOUT = self.d.TELL_TIMEOUT = 0.5
        self.d.STATE = self.state
        self.d.BRAKE = os.path.join(self.state, 'brake.json')
        self.d.TELL = os.path.join(self.bin, 'telegram-alarm')
        path = mock.patch.dict(os.environ, {'PATH': self.bin + os.pathsep + os.environ.get('PATH', '')})
        path.start()
        self.addCleanup(path.stop)

    def reap(self):
        try:
            with open(os.path.join(self.bin, 'pids')) as f:
                pids = [int(x) for x in f.read().split()]
        except OSError:
            return
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)

    def test_a_hung_phone_message_returns(self):
        t = time.time()
        self.d.tell('⚠️ something')
        self.assertLess(time.time() - t, 5)

    def test_a_hung_systemctl_does_not_stop_the_tick(self):
        q = {'id': 1, 'answer': 'Go', 'question': 'Go?', 'kind': 'decision', 'answered_at': time.time() - 3600}
        d = self.d
        with mock.patch.object(d.cli, 'call', return_value={'questions': [q]}), \
                mock.patch.object(d.cli, 'other_work', return_value=False), \
                mock.patch.object(d.cli, 'went_on', return_value=False), \
                mock.patch.object(d, 'asker_takes', return_value=False), \
                mock.patch.object(d, 'reap'), mock.patch.object(d, 'watchdog'), \
                mock.patch.object(d, 'start_run', return_value='answer-run-1') as start:
            t = time.time()
            self.assertEqual(d.tick(), 0)
        self.assertLess(time.time() - t, 10)
        start.assert_called_once_with(q)  # the scope and the running list read as empty, the answer still started


if __name__ == '__main__':
    unittest.main()

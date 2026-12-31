#!/usr/bin/env python3
# pyright: strict
"""The whole test suite, on every core: each worker process takes the next piece of a test class until none is left.

`python -m unittest discover -s tests` runs the same tests one after another (6 minutes in CI on 2026-12-24, mostly
waiting on small hubs and stub programs). This finds the tests the same way, so a new file joins by itself, and fails
when fewer ran than it found. The pieces go out biggest class first; a worker that dies is a failure, not a gap. A class
that holds something to a time limit says `run_alone = True`: it runs last, with nothing beside it.

    scripts/run_tests.py                 # all tests
    scripts/run_tests.py --coverage      # and leaves .coverage behind (scripts/check, scripts/scores.py coverage)
    TEST_JOBS=2 scripts/run_tests.py     # fewer workers on a busy box
"""

from __future__ import annotations

import argparse
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
import unittest
from collections.abc import Iterator
from typing import TypedDict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
PIECE = 12  # tests handed out at once: small enough that the biggest class spreads over every worker
SLOWEST = 5


class Piece(TypedDict):
    name: str
    ran: int
    skipped: int
    ok: bool
    seconds: float
    report: str


def each(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from each(t)
        else:
            yield t


def pieces(folder: str = TESTS) -> tuple[list[list[str]], list[list[str]]]:
    """Every test's id, in pieces of one class each, the class with the most tests first; those that run alone apart."""
    loader = unittest.TestLoader()
    suite = loader.discover(folder)
    if loader.errors:  # a file that does not import
        sys.exit("\n".join(map(str, loader.errors)))
    beside: dict[str, list[str]] = {}
    alone: dict[str, list[str]] = {}
    for t in each(suite):
        classes = alone if getattr(t, "run_alone", False) else beside
        classes.setdefault(t.id().rpartition(".")[0], []).append(t.id())

    def cut(classes: dict[str, list[str]]) -> list[list[str]]:
        ordered = sorted(classes.values(), key=len, reverse=True)
        return [ids[i:i + PIECE] for ids in ordered for i in range(0, len(ids), PIECE)]
    return cut(beside), cut(alone)


def work(orders: int, answers: int) -> None:
    """A worker: test ids in on the file descriptor `orders` (one JSON list a line), one Piece a line out on `answers`.
    Not stdin and stdout: tests print, and the programs they start inherit both."""
    with os.fdopen(orders, encoding="utf-8") as todo, os.fdopen(answers, "w", encoding="utf-8") as out:
        for line in todo:
            ids: list[str] = json.loads(line)
            said = io.StringIO()
            start = time.monotonic()
            result = unittest.TextTestRunner(stream=said, verbosity=0).run(unittest.defaultTestLoader.loadTestsFromNames(ids))
            piece = Piece(name=ids[0].rpartition(".")[0], ran=result.testsRun, skipped=len(result.skipped),
                          ok=result.wasSuccessful(), seconds=time.monotonic() - start, report=said.getvalue())
            out.write(json.dumps(piece) + "\n")
            out.flush()


def drive(todo: queue.SimpleQueue[list[str]], done: list[Piece], coverage: bool) -> None:
    """One worker process, fed from the queue until it is empty."""
    orders_in, orders_out = os.pipe()
    read, write = os.pipe()
    measured = ["-m", "coverage", "run", "--parallel-mode"] if coverage else []
    proc = subprocess.Popen([sys.executable, *measured, os.path.abspath(__file__), "--worker", str(orders_in), str(write)],
                            cwd=ROOT, stdin=subprocess.DEVNULL, pass_fds=(orders_in, write))
    os.close(orders_in)
    os.close(write)
    with os.fdopen(read, encoding="utf-8") as answers, os.fdopen(orders_out, "w", encoding="utf-8") as orders:
        while True:
            try:
                ids = todo.get_nowait()
            except queue.Empty:
                break
            try:
                orders.write(json.dumps(ids) + "\n")
                orders.flush()
                answer = answers.readline()
            except BrokenPipeError:
                answer = ""
            if not answer:
                done.append(Piece(name=ids[0].rpartition(".")[0], ran=0, skipped=0, ok=False, seconds=0,
                                  report="the test process died while running one of:\n  " + "\n  ".join(ids)))
                break
            done.append(json.loads(answer))
    if proc.wait():  # after its last answer: its coverage may be missing
        done.append(Piece(name="worker", ran=0, skipped=0, ok=False, seconds=0,
                          report=f"a test process ended with exit code {proc.returncode}"))


def run_all(todo: list[list[str]], jobs: int, coverage: bool) -> list[Piece]:
    orders: queue.SimpleQueue[list[str]] = queue.SimpleQueue()
    for ids in todo:
        orders.put(ids)
    done: list[Piece] = []
    drivers = [threading.Thread(target=drive, args=(orders, done, coverage)) for _ in range(min(jobs, len(todo)))]
    for d in drivers:
        d.start()
    for d in drivers:
        d.join()
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--coverage", action="store_true", help="measure coverage into .coverage")
    parser.add_argument("--worker", type=int, nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    sys.path[:1] = [TESTS, ROOT]  # what `python -m unittest discover -s tests` gives the tests, not this folder
    if args.worker is not None:
        work(*args.worker)
        return 0
    start = time.monotonic()
    beside, alone = pieces()
    if args.coverage:
        subprocess.run([sys.executable, "-m", "coverage", "erase"], cwd=ROOT, check=True)
    jobs = int(os.environ.get("TEST_JOBS") or os.cpu_count() or 1)
    done = run_all(beside, jobs, args.coverage) + run_all(alone, 1, args.coverage)
    if args.coverage and done:
        subprocess.run([sys.executable, "-m", "coverage", "combine", "--quiet"], cwd=ROOT, check=True)

    sys.stdout.flush()
    for p in done:
        if not p["ok"]:
            print(f"\n{p['name']}\n{p['report']}")
    took: dict[str, float] = {}
    for p in done:
        took[p["name"]] = took.get(p["name"], 0) + p["seconds"]
    slowest = sorted(took.items(), key=lambda kv: kv[1], reverse=True)[:SLOWEST]
    print("slowest classes: " + ", ".join(f"{name} {seconds:.0f} s" for name, seconds in slowest))
    wanted, ran = sum(map(len, beside + alone)), sum(p["ran"] for p in done)
    failed = sum(not p["ok"] for p in done)
    print(f"Ran {ran} of {wanted} tests in {time.monotonic() - start:.0f} s on {jobs} workers "
          f"({sum(p['skipped'] for p in done)} skipped)")
    if failed or ran != wanted or not wanted:
        print("FAILED")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Quality ratchet: new code meets the strict lint rules, old code may not get worse.

Runs the strict Python rules (ruff.strict.toml) and the JS rules (biome.json) and counts findings per
rule across the repo, so moving code between files is free (size rules count how far over the limit). The counts are compared with
quality-baseline.json:

- a rule above its baseline (or a rule that had none) fails, naming the files that hold it;
- a count below its baseline is progress, and slack the next finding of that rule hides in: the run fails until
  `--update` writes the lower number and it is committed.

`--update` never raises a number, so the baseline can only move down.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "quality-baseline.json"
# Pinned in requirements-dev.txt / package-lock.json: another version finds other things, and the baseline would drift.
RUFF_VERSION = "0.17.8"
BIOME_VERSION = "2.6.12"
# Biome's GitHub reporter prints one finding per line: ::error title=lint/x/y,file=web/a.js,line=3,...
# Size rules (too complex, too many branches, statements, arguments) say "(34 > 15)": they count the excess,
# so a giant function that grows fails too, not only a new one.
EXCESS = re.compile(r"\((\d+) > (\d+)\)")
BIOME_LINE = re.compile(r"^::(?:error|warning|notice) title=(?P<rule>[^,]+),file=(?P<file>[^,]+),")


Findings = dict[str, Counter[str]]  # rule -> file -> count


def tool(name: str, version: str) -> str:
    """The pinned tool scripts/check installed (.venv, node_modules); another version would count other findings."""
    path = shutil.which(name)
    found = path and subprocess.run([path, "--version"], capture_output=True, text=True, check=False).stdout.split()[-1:]
    if found != [version]:
        sys.exit(f"{name} {version} is not on PATH (found {found or 'none'}): run scripts/check, which installs the pinned tools")
    return path


def ruff_findings() -> Findings:
    out = subprocess.run(
        [tool("ruff", RUFF_VERSION), "check", "--config", "ruff.strict.toml", "--output-format", "json", "--exit-zero",
         "--no-cache", "."],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    found: Findings = {}
    for item in json.loads(out):
        path = Path(item["filename"]).resolve().relative_to(ROOT).as_posix()
        excess = EXCESS.search(item["message"]) if item["code"].startswith(("C901", "PLR09")) else None
        weight = int(excess[1]) - int(excess[2]) if excess else 1
        found.setdefault(item["code"], Counter())[path] += weight
    return found


def biome_findings() -> Findings | None:
    """Biome's findings on web/, or None on a machine without Node (CI always has it)."""
    if not shutil.which("biome"):
        print("warning: no Node here, the JS rules are not checked (CI checks them)")
        return None
    proc = subprocess.run(
        [tool("biome", BIOME_VERSION), "lint", "--reporter=github", "--max-diagnostics=none", "web"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    found: Findings = {}
    for line in proc.stdout.splitlines():
        match = BIOME_LINE.match(line)
        if match:
            found.setdefault(match["rule"], Counter())[match["file"]] += 1
    if proc.returncode not in (0, 1) or (proc.returncode == 1 and not found):
        sys.exit(f"biome failed to run:\n{proc.stderr[-2000:]}")
    return found


def changed_files() -> set[str]:
    """Files this change touches (against CHECK_BASE, default origin/main), so a failure points at them first."""
    base = os.environ.get("CHECK_BASE", "origin/main")
    git = ["git", "-C", str(ROOT)]
    diff = subprocess.run([*git, "diff", "--name-only", base], capture_output=True, text=True, check=False).stdout
    new = subprocess.run([*git, "ls-files", "--others", "--exclude-standard"], capture_output=True, text=True, check=False).stdout
    return set((diff + new).split())


def totals(found: Findings) -> dict[str, int]:
    return {rule: sum(files.values()) for rule, files in sorted(found.items())}


def compare(found: Findings, baseline: dict[str, int], skipped: str = "") -> tuple[list[str], dict[str, int]]:
    """Rules that got worse (naming the changed files that hold them), and the baseline lowered to today's counts.
    Rules starting with `skipped` were not measured on this machine: they keep their baseline."""
    current = totals(found)
    touched = changed_files()
    worse = []
    for rule, n in current.items():
        if n > baseline.get(rule, 0):
            files = found[rule].most_common()
            likely = [(path, k) for path, k in files if path in touched] or files
            where = ", ".join(f"{path} ({k})" for path, k in likely[:5])
            worse.append(f"{rule}: {n}, baseline {baseline.get(rule, 0)}. In: {where}")
    lowered = {rule: n if skipped and rule.startswith(skipped) else min(n, current.get(rule, 0)) for rule, n in baseline.items()}
    return worse, {rule: n for rule, n in lowered.items() if n}


def sections(data: dict) -> dict[str, dict]:
    """The baseline's sections; a file from before scores.py was all lint counts."""
    if "lint" not in data:
        return {"lint": data, "at_least": {}, "at_most": {}}
    return {key: data.get(key, {}) for key in ("lint", "at_least", "at_most")}


def read_baseline(text: str) -> dict[str, dict[str, Any]]:
    """The baseline as JSON, or exit: every value has to be a finite number. NaN is neither above nor below anything,
    so one in the file would turn its check off without a word (task 2828)."""
    data = json.loads(text)
    for section in sections(data).values():
        for key, n in section.items():
            if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n):
                sys.exit(f"{BASELINE.name}: {key} is {n!r}, not a finite number")
    return data


def load_lint() -> dict[str, int]:
    return sections(read_baseline(BASELINE.read_text()))["lint"]


def save_lint(lint: dict[str, int]) -> None:
    data = sections(read_baseline(BASELINE.read_text()))
    data["lint"] = lint
    BASELINE.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def baseline_raised(rev: str) -> bool:
    """Whether quality-baseline.json allows worse numbers than it did at `rev`: more of a lint rule or a type
    error count (`at_most`), less coverage or mutation score (`at_least`), or a score dropped altogether."""
    # NOSONAR(S8705) on the next line: REV from scripts/check or the operator, list argv, no shell
    old = subprocess.run(["git", "-C", str(ROOT), "show", f"{rev}:{BASELINE.name}"],  # NOSONAR
                         capture_output=True, text=True, check=False)
    if old.returncode:
        return False  # no baseline at that commit yet: nothing to compare
    before, now = sections(read_baseline(old.stdout)), sections(read_baseline(BASELINE.read_text()))
    if any(n > before["lint"].get(rule, 0) for rule, n in now["lint"].items()):
        return True
    if any(key not in now["at_most"] or now["at_most"][key] > n for key, n in before["at_most"].items()):
        return True
    return any(key not in now["at_least"] or now["at_least"][key] < n for key, n in before["at_least"].items())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="write lowered counts back (never raises one)")
    parser.add_argument("--init", action="store_true", help="write today's counts as the first baseline")
    parser.add_argument("--raised-since", metavar="REV", help="only report whether the baseline file went up since REV")
    args = parser.parse_args()
    if args.raised_since:
        return 1 if baseline_raised(args.raised_since) else 0

    js = biome_findings()
    found = ruff_findings() | (js or {})
    if js is None and args.init:
        sys.exit("--init needs Node for the JS rules")
    if args.init:
        save_lint(totals(found))
        print(f"baseline written: {sum(totals(found).values())} findings across {len(found)} rules")
        return 0

    baseline = load_lint()
    worse, lowered = compare(found, baseline, skipped="lint/" if js is None else "")
    if worse:
        print("Quality ratchet: this change adds lint findings. Fix the code, don't raise the baseline:")
        print("\n".join(f"  {line}" for line in worse))
        print("Details: ruff check --config ruff.strict.toml <file>  /  biome lint <file> (in .venv/bin, node_modules/.bin)")
        return 1
    gained = sum(baseline.values()) - sum(lowered.values())
    if args.update and gained:
        save_lint(dict(sorted(lowered.items())))
        print(f"baseline lowered by {gained} findings")
    elif gained:
        behind = ", ".join(f"{rule} {n} → {lowered.get(rule, 0)}" for rule, n in baseline.items() if lowered.get(rule, 0) != n)
        print(f"Quality ratchet: {gained} findings fixed, so the baseline is behind and a new finding can hide in the gap "
              f"({behind}). Run PATH=\".venv/bin:node_modules/.bin:$PATH\" python scripts/ratchet.py --update "
              "and commit quality-baseline.json.")
        return 1
    else:
        print(f"ratchet ok ({sum(baseline.values())} known findings, none new)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

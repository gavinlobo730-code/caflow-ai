"""Which test files each part of a split backend check runs, and the proof that the parts together ran every test once.

WHY THE CHECKS ARE SPLIT (5-12-2026, the owner's decision). The two required backend checks each ran on one machine and took about an
hour, and the queue of changes waiting to merge waits on them one at a time. Standard GitHub-hosted machines cost nothing on a public
repository, so each check now runs as PARTS on six machines at once, and the check that main requires (same name as before) is a gate
that turns green only when every part passed and this script has proved, from the parts' own reports, that every test file ran in
exactly one part and no test ran twice.

WHOLE FILES, NEVER HALVES. A part runs whole test files, as `--dist loadfile` already keeps a file on one worker: tests inside one file
may rely on the order they were written in. Which file goes to which part is decided here, deterministically, so every part and the
gate compute the same plan from the same tree.

WHICH FILES. The mock suite is every file `pytest tests/` collects (no pytest configuration narrows collection in this repository:
`test_*.py` and `*_test.py`, at any depth under tests/). The real-Postgres suite is the files the job always named:
`test_migrations_apply.py`, `test_atomic_journal_posting.py` and every `test_*_pg.py`.

BALANCE. Files are handed out longest first to the part with the least work so far. A file's work is its measured seconds where
`test_part_weights.json` holds one, else an estimate from its size; the weights only move the balance, never which tests run.

Usage:
    python3 scripts/ci/suite_parts.py --kind mock --of 6 --part 1          # the files of part 1, one per line
    python3 scripts/ci/suite_parts.py --kind mock --of 6 --verify DIR      # the parts' junit reports under DIR ran every test once
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

API = Path(__file__).resolve().parents[2]
TESTS = API / "tests"
WEIGHTS = Path(__file__).resolve().parent / "test_part_weights.json"
KINDS = ("mock", "pg")
PG_NAMED = ("tests/test_migrations_apply.py", "tests/test_atomic_journal_posting.py")


def files(kind: str, root: Path = API) -> list[str]:
    """The suite's test files, relative to apps/api, sorted."""
    tests = root / "tests"
    if kind == "mock":
        found = {p for p in tests.rglob("test_*.py")} | {p for p in tests.rglob("*_test.py")}
        found = {p for p in found if "__pycache__" not in p.parts}
    elif kind == "pg":
        found = {root / n for n in PG_NAMED if (root / n).exists()} | set(tests.glob("test_*_pg.py"))
    else:
        raise ValueError(f"unknown kind {kind!r}: expected one of {KINDS}")
    return sorted(p.relative_to(root).as_posix() for p in found)


def _weights(kind: str, path: Path = WEIGHTS) -> dict[str, float]:
    if not path.exists():
        return {}
    return {k: float(v) for k, v in json.loads(path.read_text(encoding="utf-8")).get(kind, {}).items()}


def parts(kind: str, n: int, root: Path = API, weights: Optional[dict[str, float]] = None) -> list[list[str]]:
    """The files of each of `n` parts: every file in exactly one part, longest first to the least-loaded part."""
    if n < 1:
        raise ValueError("a suite is split into one part or more")
    known = _weights(kind) if weights is None else weights
    all_files = files(kind, root)
    # A file with no measurement is estimated from its size (about one second per kilobyte is the suite's own average), so a new
    # file is still placed sensibly; the estimate never decides WHETHER a file runs.
    def work(f: str) -> float:
        return known[f] if f in known else max(1.0, (root / f).stat().st_size / 1000.0)
    order = sorted(all_files, key=lambda f: (-work(f), f))
    load = [0.0] * n
    out: list[list[str]] = [[] for _ in range(n)]
    for f in order:
        i = min(range(n), key=lambda k: (load[k], k))
        out[i].append(f)
        load[i] += work(f)
    return [sorted(p) for p in out]


def _testcases(report: Path) -> list[tuple[str, str]]:
    root = ET.parse(report).getroot()
    return [(tc.get("classname", ""), tc.get("name", "")) for tc in root.iter("testcase")]


def _file_of(classname: str) -> str:
    """`tests.test_x.TestY` -> `tests/test_x.py`: the module part of a junit classname, as a path."""
    mod = []
    for piece in classname.split("."):
        mod.append(piece)
        if piece.startswith("test_") or piece.endswith("_test"):
            break
    return "/".join(mod) + ".py"


def verify(kind: str, n: int, reports_dir: Path, root: Path = API) -> list[str]:
    """What is wrong with the parts' reports, as sentences; empty when every file of the suite ran in exactly one part, each part ran
    only its own files, and no test ran twice."""
    problems: list[str] = []
    plan = parts(kind, n, root)
    expected_files = set(files(kind, root))
    seen_ids: dict[tuple[str, str], int] = {}
    file_parts: dict[str, set[int]] = {}
    for k in range(1, n + 1):
        found = sorted(reports_dir.glob(f"*{kind}-part-{k}*/junit.xml")) or sorted(reports_dir.glob(f"*{kind}-part-{k}*.xml"))
        if len(found) != 1:
            problems.append(f"part {k} of {n}: expected one junit report, found {len(found)}")
            continue
        cases = _testcases(found[0])
        if not cases:
            problems.append(f"part {k} of {n}: its report holds no test at all")
        mine = set(plan[k - 1])
        for case in cases:
            # A file skipped as a whole, or one that failed to import, is reported with no class and its module as the test's name.
            f = _file_of(case[0] or case[1])
            file_parts.setdefault(f, set()).add(k)
            if f not in mine:
                problems.append(f"part {k} of {n} ran {f}, which the plan gives to another part")
            if case in seen_ids:
                problems.append(f"{case[0]}::{case[1]} ran twice (parts {seen_ids[case]} and {k})")
            seen_ids[case] = k
    missing = sorted(expected_files - set(file_parts))
    if missing:
        problems.append(f"{len(missing)} test file(s) ran in no part: " + ", ".join(missing[:10]))
    extra = sorted(set(file_parts) - expected_files)
    if extra:
        problems.append(f"{len(extra)} file(s) in the reports are not in the suite: " + ", ".join(extra[:10]))
    return problems


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--kind", choices=KINDS, required=True)
    ap.add_argument("--of", type=int, required=True, help="how many parts the suite is split into")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--part", type=int, help="print the files of this part (1-based)")
    group.add_argument("--verify", type=Path, help="the directory holding the parts' junit reports")
    args = ap.parse_args(argv)
    if args.part is not None:
        if not 1 <= args.part <= args.of:
            print(f"--part must be between 1 and {args.of}", file=sys.stderr)
            return 2
        chosen = parts(args.kind, args.of)[args.part - 1]
        if not chosen:
            print(f"part {args.part} of {args.of} has no file: the suite is smaller than the split", file=sys.stderr)
            return 1
        print("\n".join(chosen))
        return 0
    problems = verify(args.kind, args.of, args.verify)
    if problems:
        print(f"The {args.kind} suite's parts did not run every test exactly once:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    total = sum(len(_testcases(p)) for p in args.verify.rglob("*.xml"))
    print(f"Every one of the {len(files(args.kind))} {args.kind} test files ran in exactly one of {args.of} parts; "
          f"{total} tests, none twice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

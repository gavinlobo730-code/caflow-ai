"""The type checker finds nothing new in domain/ and core/, and what it finds today is a list that only shrinks (POST-A-035).

WHY
    Nothing checked a type in the server. `x: int = None`, a figure in paise passed where a row was expected, a value that may
    be None used as a date: each runs until the branch that meets it, and on a money path that is a refusal or a wrong figure
    in front of a CA. mypy (pinned exactly in requirements-dev.in, configured in pyproject.toml) now reads the two packages
    that hold the statutory rules and the shared core: `domain/` and `core/`.

WHAT IS HELD
    When it was turned on (29-11-2026) it found 510 things in 101 of the 435 files; the other 334 files were clean. Those 510
    are `tests/fixtures/mypy_baseline.txt`, counted per (file, kind of finding), EXACT in both directions: a finding of a new
    kind, or one more of a kind a file already has, fails here; a fixed one fails until its count comes down in the same
    commit. A file that is not on the list must stay clean. Counting per kind rather than per line means moving code does not
    churn the list, and the price is that swapping one finding for another of the same kind in the same file is not seen.

WHAT IS NOT
    `routers/`, `services/` and `repositories/` are not read yet, and the check is mypy's default, not `--strict`: a function
    with no annotations is not looked inside. Both widen as the list shrinks.

THE RUN
    About 11 seconds from cold. mypy is a test dependency, so a missing one is a FAILURE here, never a skip: a check that skips
    whenever its tool is absent is a check that CI can stop running without anybody seeing.
"""
from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).resolve().parent / "fixtures" / "mypy_baseline.txt"
FINDING = re.compile(r"^(?P<file>[\w/.-]+\.py):\d+: error: .*\[(?P<code>[a-z-]+)\]$")


def run_mypy(*targets: str, cwd: Path = API, cache: Path | None = None) -> tuple[int, str]:
    import mypy  # noqa: F401  (a missing tool is a failure, never a skip: see THE RUN)
    args = [sys.executable, "-m", "mypy", "--no-error-summary", "--show-error-codes", "--no-pretty"]
    if cache is not None:
        args += ["--cache-dir", str(cache)]
    proc = subprocess.run(args + list(targets), cwd=cwd, capture_output=True, text=True, timeout=600)
    return proc.returncode, proc.stdout + proc.stderr


def findings(output: str) -> Counter:
    out: Counter = Counter()
    for line in output.splitlines():
        m = FINDING.match(line.strip())
        if m:
            out[(m["file"], m["code"])] += 1
    return out


def baseline() -> Counter:
    out: Counter = Counter()
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            file, code, count = (part.strip() for part in line.split("|"))
            out[(file, code)] = int(count)
    return out


@pytest.fixture(scope="module")
def tree_findings(tmp_path_factory) -> Counter:
    code, output = run_mypy(cache=tmp_path_factory.mktemp("mypy-cache"))
    assert "error:" in output or code == 0, output[-2000:]
    assert not re.search(r"^(mypy: error|.*: error: (Cannot find|Duplicate module))", output, re.M), output[-2000:]
    return findings(output)


def test_the_type_checker_finds_nothing_new_in_domain_and_core(tree_findings):
    have, want = tree_findings, baseline()
    new = {k: have[k] - want.get(k, 0) for k in have if have[k] > want.get(k, 0)}
    fixed = {k: want[k] - have.get(k, 0) for k in want if want[k] > have.get(k, 0)}
    assert not new, ("the type checker finds something new in domain/ or core/ (file, kind): extra count. Fix it rather "
                     f"than list it; run `python -m mypy` in apps/api to see the lines:\n{new}")
    assert not fixed, f"these are fixed: bring their counts down in {BASELINE.name} in the same commit: {fixed}"


def test_the_check_reads_the_whole_of_both_packages(tree_findings):
    """A configuration that stopped reading a package would leave the list green over code nobody checked."""
    files = {f for f, _code in baseline()}
    assert any(f.startswith("domain/") for f in files) and any(f.startswith("core/") for f in files)
    assert sum(tree_findings.values()) >= 300, "far fewer findings than the list holds: is the check still reading both?"


def test_an_int_defaulted_to_none_fails_the_check(tmp_path):
    """The item's own acceptance test: `x: int = None` is refused."""
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "m.py").write_text("def f(x: int = None) -> int:\n    return x\n", encoding="utf-8")
    code, output = run_mypy("pkg", cwd=tmp_path)
    assert code != 0 and findings(output)[("pkg/m.py", "assignment")] == 1, output


def test_the_list_is_sorted_and_names_files_that_exist():
    keys = [k for k in baseline()]
    assert keys == sorted(keys)
    assert all((API / f).is_file() for f, _code in keys)

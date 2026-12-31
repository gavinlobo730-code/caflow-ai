"""THE TWO BACKEND CHECKS RUN IN SIX PARTS EACH, AND THE GATE PROVES EVERY TEST RAN ONCE (5-12-2026, the owner's decision).

WHAT WAS WRONG
    The mock suite and the real-Postgres suite each ran on one machine and took about an hour, and every change waiting to merge waited
    for them one at a time. Standard GitHub-hosted machines cost nothing on a public repository, so each now runs as six parts at once.
    A split is only as safe as its proof that the parts together are the whole suite: a part whose file list came out short would pass
    with tests never run.

THE RULES THESE TESTS HOLD
    * the plan puts every test file of a suite in exactly one part, the same way every time, whole files only;
    * the gate's proof refuses a set of reports with a file run in no part, a file run by a part the plan did not give it, a test run
      twice, a part with no report or an empty one, and a file that is not in the suite; and accepts a complete set;
    * it reads pytest's own junit report, including a file skipped as a whole (reported with no class);
    * the workflow: each required check keeps its name and is the gate, needs its parts, runs whatever they did, fails unless they all
      passed and the proof holds, and splits into as many parts as the matrix has; the production apply still waits for both gates.
"""
from __future__ import annotations

import importlib.machinery
import re
import subprocess
import sys
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
WORKFLOW = API.parents[1] / ".github" / "workflows" / "backend-ci.yml"
sys.path.insert(0, str(API / "scripts" / "ci"))
import suite_parts as tp  # noqa: E402


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind", tp.KINDS)
@pytest.mark.parametrize("n", [1, 2, 6, 7])
def test_every_file_is_in_exactly_one_part_and_the_plan_is_the_same_every_time(kind, n):
    plan = tp.parts(kind, n)
    flat = [f for part in plan for f in part]
    assert sorted(flat) == tp.files(kind) and len(flat) == len(set(flat))
    assert plan == tp.parts(kind, n), "two machines must compute the same plan"
    assert all(plan), "a part with no file"


def test_the_suites_are_the_files_pytest_and_the_job_always_ran():
    mock, pg = tp.files("mock"), tp.files("pg")
    assert len(mock) > 1500 and "tests/test_the_backend_checks_run_in_parts_and_every_test_runs_once.py" in mock
    assert {"tests/test_migrations_apply.py", "tests/test_atomic_journal_posting.py"} <= set(pg)
    assert all(f.endswith("_pg.py") for f in pg if f not in tp.PG_NAMED) and len(pg) > 300
    assert set(pg) <= set(mock), "the mock suite collects every file, the real-Postgres ones included (they skip there)"


def test_a_script_of_this_folder_does_not_have_the_name_of_a_package():
    """Five test files, this one among them, put `scripts/ci` at the front of the import path, for the rest of the run. A script there called `postgrest.py`
    was then what `import postgrest` found, so any of the five collected before the database client was first imported stopped the run (31-12-2026)."""
    folder = API / "scripts" / "ci"
    elsewhere = [p for p in sys.path if p and Path(p).resolve() != folder]
    names = sorted(p.stem for p in folder.glob("*.py"))
    assert "suite_parts" in names and importlib.machinery.PathFinder.find_spec("pytest", elsewhere)
    assert [n for n in names if n in sys.stdlib_module_names or importlib.machinery.PathFinder.find_spec(n, elsewhere)] == []


def test_a_weight_moves_the_balance_and_never_whether_a_file_runs():
    files = tp.files("pg")
    heavy = {files[0]: 10_000.0}
    plan = tp.parts("pg", 6, weights=heavy)
    assert plan[0] == [files[0]], "the heaviest file is placed first, alone in the first part"
    assert sorted(f for p in plan for f in p) == files


# ── the proof ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _report(path: Path, cases: list[tuple[str, str]]) -> None:
    rows = "".join(f'<testcase classname="{c}" name="{n}" time="0.1"/>' for c, n in cases)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{rows}</testsuite></testsuites>')


def _complete(tmp: Path, kind: str = "pg", n: int = 3) -> list[list[str]]:
    plan = tp.parts(kind, n)
    for k, part in enumerate(plan, start=1):
        _report(tmp / f"{kind}-part-{k}" / "junit.xml", [(f[:-3].replace("/", "."), "test_x") for f in part])
    return plan


def test_a_complete_set_of_reports_is_accepted(tmp_path):
    _complete(tmp_path)
    assert tp.verify("pg", 3, tmp_path) == []


def test_a_file_that_ran_in_no_part_is_refused(tmp_path):
    plan = _complete(tmp_path)
    dropped = plan[1][0]
    _report(tmp_path / "pg-part-2" / "junit.xml", [(f[:-3].replace("/", "."), "test_x") for f in plan[1][1:]])
    problems = tp.verify("pg", 3, tmp_path)
    assert any("ran in no part" in p and dropped in p for p in problems), problems


def test_a_file_run_by_the_wrong_part_and_a_test_run_twice_are_refused(tmp_path):
    plan = _complete(tmp_path)
    stray = plan[0][0]
    _report(tmp_path / "pg-part-2" / "junit.xml",
            [(f[:-3].replace("/", "."), "test_x") for f in plan[1]] + [(stray[:-3].replace("/", "."), "test_x")])
    problems = tp.verify("pg", 3, tmp_path)
    assert any("which the plan gives to another part" in p for p in problems)
    assert any("ran twice" in p for p in problems)


def test_a_missing_or_empty_report_and_a_file_not_in_the_suite_are_refused(tmp_path):
    plan = _complete(tmp_path)
    (tmp_path / "pg-part-3" / "junit.xml").unlink()
    _report(tmp_path / "pg-part-2" / "junit.xml", [])
    _report(tmp_path / "pg-part-1" / "junit.xml", [(f[:-3].replace("/", "."), "test_x") for f in plan[0]]
            + [("tests.test_nobody_wrote_this_pg", "test_x")])
    problems = tp.verify("pg", 3, tmp_path)
    assert any("part 3 of 3: expected one junit report, found 0" in p for p in problems)
    assert any("part 2 of 3: its report holds no test" in p for p in problems)
    assert any("not in the suite" in p for p in problems)


def test_pytests_own_report_is_read_including_a_file_skipped_whole(tmp_path):
    """The proof reads what pytest writes: a test of a class is its module's, and a file skipped as a whole is reported with no
    class and its module as the name."""
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_a.py").write_text("class TestK:\n    def test_one(self):\n        pass\n\ndef test_two():\n    pass\n")
    (tests / "test_b.py").write_text("import pytest\npytest.skip('all of it', allow_module_level=True)\n")
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests", "--junitxml=j.xml"],
                         cwd=tmp_path, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    found = {tp._file_of(c or n) for c, n in tp._testcases(tmp_path / "j.xml")}
    assert found == {"tests/test_a.py", "tests/test_b.py"}


def test_the_script_refuses_in_words_and_prints_a_part(tmp_path):
    ok = subprocess.run([sys.executable, str(API / "scripts/ci/suite_parts.py"), "--kind", "pg", "--of", "6", "--part", "1"],
                        capture_output=True, text=True, cwd=API)
    assert ok.returncode == 0 and ok.stdout.strip().splitlines() == tp.parts("pg", 6)[0]
    bad = subprocess.run([sys.executable, str(API / "scripts/ci/suite_parts.py"), "--kind", "pg", "--of", "6", "--verify",
                          str(tmp_path)], capture_output=True, text=True, cwd=API)
    assert bad.returncode == 1 and "did not run every test exactly once" in bad.stderr


# ── the workflow ─────────────────────────────────────────────────────────────────────────────────────────────────────────
# Read as text, as every other rule over the workflows is: the backend's dependencies hold no YAML parser, and one is not added
# for a test. A job is its own lines, from `  <id>:` to the next job; a step is from its `      - ` to the next.
def _job(job_id: str) -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    m = re.search(rf"^  {re.escape(job_id)}:\n", text, re.M)
    assert m, f"no job {job_id}"
    rest = text[m.end():]
    nxt = re.search(r"^  [a-z][a-z0-9-]*:\n", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def _key(job: str, key: str) -> str:
    m = re.search(rf"^    {key}: (.*)$", job, re.M)
    assert m, f"no job-level {key}"
    return m.group(1).strip()


def _steps(job: str) -> dict[str, str]:
    """name -> the step's text, in order; a step's name is its own key, never one inside its `with:` or `env:`."""
    out: dict[str, str] = {}
    for step in re.split(r"^      - ", job.split("\n    steps:\n", 1)[1], flags=re.M)[1:]:
        m = re.search(r"^(?:        )?name: (.+)$", step, re.M)
        out[m.group(1).strip() if m else f"<unnamed {len(out)}>"] = step
    return out


@pytest.mark.parametrize("gate, part, kind, required, also", [
    # The mock gate also waits for the guards that read a web app, the only tests a screen-only change runs (POST-C-015).
    ("test", "test-part", "mock", "pytest — mock mode (Python 3.11)", ", browser-contract"),
    ("migrations", "migrations-part", "pg", "migration apply — real Postgres 16", ""),
])
def test_each_required_check_is_the_gate_over_its_parts(gate, part, kind, required, also):
    g, p = _job(gate), _job(part)
    assert _key(g, "name") == required, "the required check's name must not move"
    # Runs whatever the parts did, unless the run was cancelled (then it is cancelled too, which does not pass either).
    assert _key(g, "needs") == f"[scope, {part}{also}]" and _key(g, "if") == "${{ !cancelled() }}"
    assert _key(p, "needs") == "scope" and re.search(r"^      fail-fast: false$", p, re.M)
    matrix = re.search(r"^        part: \[([0-9, ]+)\]$", p, re.M)
    n = len(matrix.group(1).split(","))
    assert [int(x) for x in matrix.group(1).split(",")] == list(range(1, n + 1)) and n == 6
    assert _key(p, "name") == f"{required.split(' (')[0]}, part ${{{{ matrix.part }}}} of {n}"
    steps = _steps(g)
    scope = steps["The scope job answered"]
    assert "if: needs.scope.result != 'success'" in scope and "exit 1" in scope
    passed = steps["Every part of the suite passed"]
    assert "PARTS: ${{ needs.%s.result }}" % part in passed and '"$PARTS" != "success"' in passed
    proof = steps["Every test file ran in exactly one part, and no test twice"]
    assert f"scripts/ci/suite_parts.py --kind {kind} --of {n} --verify parts" in proof
    run = next(text for name, text in _steps(p).items() if name.startswith("Run "))
    assert f"scripts/ci/suite_parts.py --kind {kind} --of 6 --part \"$PART\"" in run and "--junitxml=junit.xml" in run
    assert "set -euo pipefail" in run, "a failure to plan must stop the part, not run pytest with no file (the whole suite)"
    order = list(steps)
    assert order.index("Every part of the suite passed") < order.index("Every test file ran in exactly one part, and no test twice")


def test_the_mock_gate_combines_six_parts_coverage_and_the_production_apply_waits_for_both_gates():
    combine = _steps(_job("test"))["Combine the parts' coverage"]
    assert '[ "$n" -ne 6 ]' in combine and "coverage combine" in combine and "coverage json -o coverage.json" in combine
    assert _key(_job("deploy-migrations"), "needs") == "[scope, test, migrations]"


def test_the_reader_finds_a_step_by_its_own_name_and_not_by_one_inside_it():
    """Negative control for `_steps`: an artifact's `name:` under `with:` is not the step's name."""
    job = ("    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/upload-artifact@v7\n        with:\n          name: mock-part-1\n"
           "      - if: always()\n        name: Second\n        run: echo\n")
    assert list(_steps(job)) == ["<unnamed 0>", "Second"]


#: Jobs that change production. A limit would stop one half way, and each already waits for the checks below.
CHANGES_PRODUCTION = {"deploy-migrations", "deploy-api"}


@pytest.mark.parametrize("name", ["backend-ci.yml", "frontend-ci.yml", "marketing-ci.yml"])
def test_a_job_a_change_waits_for_gives_up_within_the_hour(name):
    """On 1 January 2027 the machine of one part froze and wrote no log. The other eleven had passed, and the change waited until it was found by hand:
    without a limit GitHub waits six hours. Given up, the part is red and can be run again."""
    text = (WORKFLOW.parent / name).read_text(encoding="utf-8")
    jobs = dict(re.findall(r"^  ([a-z-]+):\n((?:(?:    .*)?\n)+)", text[text.index("\njobs:"):], re.M))
    assert {"backend-ci.yml": 8, "frontend-ci.yml": 2, "marketing-ci.yml": 1}[name] <= len(jobs), sorted(jobs)
    for job, body in jobs.items():
        limit = re.search(r"^    timeout-minutes: (\d+)$", body, re.M)
        assert (limit is None) if job in CHANGES_PRODUCTION else (limit and int(limit[1]) <= 60), f"{name}: {job}"

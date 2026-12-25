"""A workflow job that waits, however indirectly, on a job that may be SKIPPED says for itself when it runs.

WHAT HAPPENED (26-12-2026 IST)
    #1803 made the required `test` job wait for `browser-contract`, which is skipped on every change to the backend. `test` itself kept running
    (`!cancelled()`). The job that applies migrations to production, and the one after it that deploys the API, name no status function, and GitHub
    then adds `success()`, which is false when any job up the whole chain was skipped ("a failure or skip applies to all jobs in the dependency
    chain from the point of failure or skip onwards"). Both were skipped with every check green, so main held code the live server never got.

THE RULE
    A job with a conditional job anywhere above it writes a status function (`!cancelled()`, `always()`, `failure()`) in its own `if`. Having written
    one, it no longer has the implicit `success()`, so a job that WRITES to production also names the result of every job it needs.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOWS = sorted((Path(__file__).resolve().parents[3] / ".github" / "workflows").glob("*.yml"))
_STATUS = re.compile(r"\b(cancelled|always|failure)\(\)")
#: The jobs that change production: a red or skipped check before one of these must stop it.
WRITES_TO_PRODUCTION = {"backend-ci.yml": ("deploy-migrations", "deploy-api")}


def _value(lines: list[str], at: int) -> str:
    """A job key's value: what follows the colon, or the more deeply indented block under it. No YAML reader is in the lock."""
    first = lines[at].split(":", 1)[1].strip()
    if first and first not in (">-", ">", "|", "|-"):
        return first.split(" #")[0].strip()
    block = []
    for line in lines[at + 1:]:
        if line.strip() and not line.startswith("      "):
            break
        block.append(line.strip())
    return " ".join(x for x in block if x and not x.startswith("#"))


def _jobs(path: Path) -> dict:
    """{job: {"needs": [...], "if": "..."}} from a workflow file: a job is a key two spaces in, under `jobs:`; its own keys are four in."""
    text = path.read_text(encoding="utf-8")
    lines = text[re.search(r"^jobs:\s*$", text, re.M).end():].split("\n")
    out: dict = {}
    for i, line in enumerate(lines):
        if re.match(r"^\S", line):
            break
        if (m := re.match(r"^  ([\w-]+):\s*(?:#.*)?$", line)):
            job = out.setdefault(m.group(1), {})
        elif (m := re.match(r"^    (needs|if):", line)):
            value = _value(lines, i)
            job[m.group(1)] = re.findall(r"[\w-]+", value) if m.group(1) == "needs" else value
    return out


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _above(jobs: dict, name: str) -> set[str]:
    seen: set[str] = set()
    todo = _needs(jobs[name])
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += _needs(jobs.get(n) or {})
    return seen


def silent_after_a_skip(jobs: dict) -> list[str]:
    """The jobs GitHub would skip because something above them was, though every job they need succeeded."""
    may_be_skipped = {n for n, j in jobs.items() if "if" in j and not _STATUS.search(str(j["if"]))}
    out = []
    for name, job in jobs.items():
        # A direct need that may be skipped is the author's own choice; one further up is what nobody sees.
        indirect = _above(jobs, name) - set(_needs(job))
        if indirect & may_be_skipped and not _STATUS.search(str(job.get("if") or "")):
            out.append(name)
    return out


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_job_is_skipped_by_a_skip_it_cannot_see(path):
    assert silent_after_a_skip(_jobs(path)) == []


@pytest.mark.parametrize("workflow, names", WRITES_TO_PRODUCTION.items())
def test_a_job_that_writes_to_production_names_the_result_of_everything_it_needs(workflow, names):
    jobs = _jobs(next(p for p in WORKFLOWS if p.name == workflow))
    for name in names:
        condition = " ".join(str(jobs[name]["if"]).split())
        assert "refs/heads/main" in condition and "github.event_name == 'push'" in condition, name
        for need in _needs(jobs[name]):
            assert f"needs.{need}.result == 'success'" in condition, f"{name} runs whatever became of {need}"


def test_the_shape_that_stopped_the_deploys_is_caught():
    before = {
        "scope": {}, "browser-contract": {"needs": "scope", "if": "needs.scope.outputs.api != 'true'"},
        "test": {"needs": ["scope", "browser-contract"], "if": "${{ !cancelled() }}"},
        "deploy-migrations": {"needs": ["scope", "test"], "if": "github.event_name == 'push'"},
        "deploy-api": {"needs": ["deploy-migrations"], "if": "needs.deploy-migrations.result == 'success'"},
    }
    assert silent_after_a_skip(before) == ["deploy-migrations", "deploy-api"]
    assert silent_after_a_skip({**before, "deploy-migrations": {"needs": ["scope", "test"], "if": "${{ !cancelled() && x }}"}}) == ["deploy-api"]


def test_the_reader_sees_the_jobs_their_needs_and_their_conditions():
    assert len(WORKFLOWS) >= 5 and all(_jobs(p) for p in WORKFLOWS)
    jobs = _jobs(next(p for p in WORKFLOWS if p.name == "backend-ci.yml"))
    assert jobs["test"]["needs"] == ["scope", "test-part", "browser-contract"] and "cancelled()" in jobs["test"]["if"]
    assert jobs["deploy-api"]["needs"] == ["deploy-migrations"] and "deploy-migrations.result" in jobs["deploy-api"]["if"]
    assert "outputs.web" in jobs["browser-contract"]["if"]

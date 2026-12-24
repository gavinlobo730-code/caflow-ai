"""A SCHEDULED CHECK THAT FAILS IS SEEN, BECAUSE THE LEDGER SAYS TO ASK (POST-A-755).

The weekly browser drive failed every week from 29 November 2026, and the nightly walk every night from 5 December, and nobody knew: nothing waits
on a scheduled job. `scripts/scheduled_checks.py` says which of them last failed, since when and in which step, and the open-items README, which
every session reads first, says to run it. These hold the two halves: the script asks about EVERY workflow that has a schedule, read from the
workflows and never listed, and the README still sends the reader to it.
"""
import importlib.util
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "scheduled_checks.py"
_spec = importlib.util.spec_from_file_location("scheduled_checks", SCRIPT)
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)

NOW = datetime(2026, 12, 24, tzinfo=timezone.utc)


def _run(days_ago: float, conclusion: str | None, status: str = "completed") -> dict:
    return {"status": status, "conclusion": conclusion, "created_at": (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")}


def test_every_workflow_with_a_cron_is_asked_about():
    with_cron = {p.name for p in (ROOT / ".github" / "workflows").glob("*.y*ml") if re.search(r"^\s*-\s*cron:", p.read_text(encoding="utf-8"), re.M)}
    assert len(with_cron) >= 8, "the scan for scheduled workflows found almost none, so it is reading the wrong place"
    assert set(checks.scheduled()) == with_cron


def test_a_workflow_with_no_schedule_is_not_asked_about(tmp_path):
    (tmp_path / "ci.yml").write_text("name: CI\non:\n  push:\n    branches: [main]\n")
    (tmp_path / "nightly.yml").write_text('name: "Nightly walk"\non:\n  schedule:\n    - cron: "0 1 * * *"\n')
    assert checks.scheduled(tmp_path) == {"nightly.yml": "Nightly walk"}


def test_a_failure_is_counted_back_to_the_last_run_that_passed():
    state, last, failed = checks.standing([_run(1, "failure"), _run(2, "timed_out"), _run(3, "success"), _run(4, "failure")], NOW)
    assert (state, failed) == ("failing", 2)
    assert last["conclusion"] == "failure"


def test_one_that_passed_last_is_passing_whatever_came_before():
    assert checks.standing([_run(1, "success"), _run(2, "failure")], NOW)[0] == "passing"


def test_a_run_still_going_or_cancelled_is_not_an_answer():
    state, last, failed = checks.standing([_run(0, None, "in_progress"), _run(1, "cancelled"), _run(2, "failure"), _run(3, "success")], NOW)
    assert (state, failed) == ("failing", 1)
    assert last["conclusion"] == "failure"


def test_a_schedule_that_has_stopped_running_is_not_called_passing():
    assert checks.standing([_run(10, "success")], NOW)[0] == "stopped"
    assert checks.standing([], NOW) == ("never ran", None, 0)


def test_the_ledger_tells_the_reader_to_ask():
    how_to = (ROOT / "docs" / "open-items" / "README.md").read_text(encoding="utf-8").split("## How to use it", 1)[1].split("\n## ", 1)[0]
    assert "python3 scripts/scheduled_checks.py" in how_to

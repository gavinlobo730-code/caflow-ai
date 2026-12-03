"""A missed 06:00 IST daily run is caught up from outside the process (POST-B-048).

The daily run fires from a timer inside the API, so a process that was up and missed it (a restart at 06:00, a dropped wake-up)
caught nothing up until its next boot. `.github/workflows/catch-up-the-daily-run.yml` asks the API three times a day to run what
today's run still owes, through the token-guarded route that already existed (`routers/scheduler_trigger.py`). What is held here:
    * it runs at 08:00, 12:00 and 16:00 IST (cron is UTC) and can be run by hand;
    * it calls the existing route, with the token in the custom header the route reads, from the secret, and never prints it;
    * it talks to the same API origin as the wake-up workflow, and fails (which is what reaches the owner) only when the API did
      not answer or refused the token; with no token set it wakes the instance and says it did no more.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WORKFLOW = REPO / ".github" / "workflows" / "catch-up-the-daily-run.yml"
WAKE = REPO / ".github" / "workflows" / "wake-before-scheduler.yml"
TRIGGER = REPO / "apps" / "api" / "routers" / "scheduler_trigger.py"


def _on_block() -> str:
    """The workflow's `on:` block, read as text: the backend's lock carries no YAML parser, and this file's shape is fixed."""
    text = WORKFLOW.read_text(encoding="utf-8")
    m = re.search(r"^on:\n(.*?)^\S", text, re.S | re.M)
    assert m, "the workflow has no top-level on: block"
    return m.group(1)


def test_it_runs_at_eight_noon_and_four_ist_and_by_hand():
    on = _on_block()
    assert re.findall(r'^\s+- cron: "([^"]+)"', on, re.M) == ["30 2 * * *", "30 6 * * *", "30 10 * * *"]
    assert re.search(r"^  workflow_dispatch:", on, re.M)
    assert "paths" not in on, "a path filter on a scheduled workflow is meaningless and on a required check is a trap"


def test_it_calls_the_route_that_already_exists_with_the_header_that_route_reads():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "/api/internal/scheduler/run-pending" in text
    assert '@router.post("/run-pending")' in TRIGGER.read_text(encoding="utf-8")
    assert 'X-Scheduler-Token: $TOKEN' in text and "X-Scheduler-Token" in TRIGGER.read_text(encoding="utf-8")
    assert "TOKEN: ${{ secrets.SCHEDULER_TRIGGER_TOKEN }}" in text


def test_the_token_is_never_printed():
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        if re.search(r"\becho\b", line):
            assert "$TOKEN" not in line, line


def test_it_talks_to_the_same_api_as_the_wake_up():
    origin = re.compile(r"API:\s*(https://\S+)")
    assert origin.search(WORKFLOW.read_text(encoding="utf-8")).group(1) == origin.search(WAKE.read_text(encoding="utf-8")).group(1)


def test_it_fails_only_when_the_api_did_not_answer_or_refused_and_says_when_it_only_woke():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("exit 1") == 2
    assert "woken only (no token set)" in text

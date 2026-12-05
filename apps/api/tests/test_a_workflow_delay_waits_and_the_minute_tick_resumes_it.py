"""A WORKFLOW'S DELAY STEP WAITS, AND THE MINUTE TICK TAKES THE RUN UP WHEN ITS MOMENT HAS PASSED (POST-A-204, second slice).

WHAT WAS WRONG
    The delay step logged "delay_skipped" and carried straight on, so a workflow saved as "remind the client, wait two days, then
    escalate" escalated in the same second, while the Workflows screen let a person build exactly that.

THE RULES THESE TESTS HOLD
    * a run stops AT a delay step, says it is waiting and until when, and keeps what its earlier steps made;
    * the per-minute tick leaves it alone before that moment and, after it, goes on from the step after the delay through the same
      loop a fresh run uses, to completion; a delay that is the last step completes the run;
    * a run is claimed before it is resumed, so it is resumed once, however many ticks see it;
    * a delay that is not a number of hours above zero and at most a year is refused in words, at the save and at the run;
    * a waiting run is in flight (its template's steps are not replaced under it), and a run whose workflow is gone fails in words;
    * the tick resumes waiting runs first, and a failure there does not stop the schedules firing.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

_USER = {"auth_user_id": "u-partner", "id": "u-partner", "firm_id": "firm-1", "email": "partner@test.example", "role": "Partner"}
FIRM = _USER["firm_id"]


@pytest.fixture
def client():
    from main import app
    from core.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: _USER
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def _clients_belong_to_the_firm(monkeypatch):
    from repositories import client_repository
    monkeypatch.setattr(client_repository.client_repo, "find_by_id", lambda cid, fid=None: {"id": cid, "firm_id": FIRM})


@pytest.fixture(autouse=True)
def _no_sleeping_between_retries(monkeypatch):
    monkeypatch.setattr("domain.workflow_engine_v2.time.sleep", lambda _s: None)


@pytest.fixture(autouse=True)
def isolated_stores():
    from repositories import workflow_repository as wr
    from repositories.task_repository import MOCK_TASKS, TASK_INDEX
    stores = (wr.MOCK_TEMPLATES, wr.MOCK_STEPS, wr.MOCK_INSTANCES, wr.MOCK_ACTION_LOGS, wr.MOCK_EXECUTIONS, wr.MOCK_FAILURES,
              wr.MOCK_APPROVALS, wr.MOCK_SCHEDULES, MOCK_TASKS)
    snapshots = [list(s) for s in stores]
    index_snapshot = dict(TASK_INDEX)
    for s in stores:
        s.clear()
    TASK_INDEX.clear()
    yield
    for s, snap in zip(stores, snapshots, strict=True):
        s.clear()
        s.extend(snap)
    TASK_INDEX.clear()
    TASK_INDEX.update(index_snapshot)


@pytest.fixture
def repo():
    from repositories.workflow_repository import workflow_repo
    return workflow_repo


@pytest.fixture
def engine():
    from domain.workflow_engine_v2 import workflow_engine
    return workflow_engine


def task_step(title: str) -> dict:
    return {"step_order": 99, "step_type": "action", "name": title, "config": {"action_type": "create_task", "params": {"title": title}}}


def delay_step(hours=2) -> dict:
    return {"step_order": 99, "step_type": "delay", "name": "Wait", "config": {"delay_hours": hours}}


def make_template(client, steps) -> dict:
    r = client.post("/api/workflows/templates", json={"name": "Remind then escalate", "category": "compliance",
                                                      "trigger_type": "client_created", "trigger_config": {}, "conditions": {},
                                                      "steps": steps, "is_active": True})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def press(client, template) -> dict:
    r = client.post(f"/api/workflows/templates/{template['id']}/trigger", json={"client_id": "c-001"})
    assert r.status_code == 200, r.text
    [run] = r.json()["data"]["instances"]
    return run


def titles() -> list[str]:
    from repositories.task_repository import MOCK_TASKS
    return [t["title"] for t in MOCK_TASKS]


def _waiting(client, repo, steps):
    tpl = make_template(client, steps)
    started = datetime.now(timezone.utc)
    run = press(client, tpl)
    inst = repo.get_instance(FIRM, run["instance_id"])
    return tpl, inst, started


def test_a_delay_stops_the_run_and_says_until_when(client, repo):
    _tpl, inst, started = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    assert inst["status"] == "waiting_delay" and titles() == ["Remind"]
    resume_at = datetime.fromisoformat(inst["context_data"]["_resume_at"])
    assert timedelta(hours=2) <= resume_at - started < timedelta(hours=2, minutes=1)
    assert inst["context_data"].get("task_id"), "what the earlier step made is kept for the rest of the run"
    logs = repo.list_action_logs(inst["id"])
    assert [entry["status"] for entry in logs] == ["success", "paused"]
    assert not [e for e in repo.list_executions(FIRM, inst["id"]) if e.get("event_type") == "delay_skipped"]


def test_the_tick_leaves_a_run_alone_before_its_moment(client, repo, engine):
    _tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    early = datetime.fromisoformat(inst["context_data"]["_resume_at"]) - timedelta(minutes=1)
    assert engine.resume_due_delays(repo.list_waiting_delays(), now=early) == []
    assert repo.get_instance(FIRM, inst["id"])["status"] == "waiting_delay" and titles() == ["Remind"]


def test_after_its_moment_the_run_goes_on_from_the_step_after_the_delay_and_completes(client, repo, engine):
    _tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    resume_at = inst["context_data"]["_resume_at"]
    later = datetime.fromisoformat(resume_at) + timedelta(minutes=1)
    out = engine.resume_due_delays(repo.list_waiting_delays(), now=later)
    assert [o["status"] for o in out] == ["completed"]
    done = repo.get_instance(FIRM, inst["id"])
    assert done["status"] == "completed" and titles() == ["Remind", "Escalate"]
    assert "_resume_at" not in (done.get("context_data") or {})
    logs = repo.list_action_logs(inst["id"])
    assert [entry["status"] for entry in logs] == ["success", "success", "success"]
    assert logs[1]["result_data"] == {"waited_until": resume_at}


def test_a_run_is_resumed_once_however_many_ticks_see_it(client, repo, engine):
    _tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    later = datetime.fromisoformat(inst["context_data"]["_resume_at"]) + timedelta(minutes=1)
    assert len(engine.resume_due_delays(repo.list_waiting_delays(), now=later)) == 1
    assert engine.resume_due_delays(repo.list_waiting_delays(), now=later) == []
    assert titles() == ["Remind", "Escalate"]


def test_a_second_runner_that_finds_the_run_already_claimed_does_nothing(client, repo, engine, monkeypatch):
    _tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    monkeypatch.setattr(repo, "claim_instance", lambda *a, **k: None)      # another instance took it first
    later = datetime.fromisoformat(inst["context_data"]["_resume_at"]) + timedelta(minutes=1)
    assert engine.resume_due_delays(repo.list_waiting_delays(), now=later) == [] and titles() == ["Remind"]


def test_a_delay_that_is_the_last_step_completes_the_run_when_it_is_over(client, repo, engine):
    _tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(1)])
    assert inst["status"] == "waiting_delay"
    later = datetime.fromisoformat(inst["context_data"]["_resume_at"]) + timedelta(minutes=1)
    engine.resume_due_delays(repo.list_waiting_delays(), now=later)
    assert repo.get_instance(FIRM, inst["id"])["status"] == "completed"


@pytest.mark.parametrize("hours", [0, -2, 24 * 366 + 1])
def test_a_delay_out_of_bounds_is_refused_when_the_workflow_is_saved(client, hours):
    r = client.post("/api/workflows/templates", json={"name": "W", "category": "compliance", "trigger_type": "client_created",
                                                      "trigger_config": {}, "conditions": {}, "is_active": True,
                                                      "steps": [delay_step(hours)]})
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("raw", ["two", None, 0, -1, True, 24 * 366 + 1])
def test_a_delay_that_is_not_hours_above_zero_is_refused_in_words_at_the_run(raw):
    from domain.workflow_engine_v2 import WorkflowStepValidationError, _resume_moment
    with pytest.raises(WorkflowStepValidationError) as e:
        _resume_moment({"delay_hours": raw}, datetime.now(timezone.utc))
    assert "a number of hours above zero and at most a year" in str(e.value)


def test_a_waiting_run_is_in_flight_so_its_steps_are_not_replaced_under_it(client, repo):
    from repositories.workflow_repository import IN_FLIGHT_STATUSES
    assert "waiting_delay" in IN_FLIGHT_STATUSES
    tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    r = client.patch(f"/api/workflows/templates/{tpl['id']}", json={"steps": [task_step("Something else")]})
    assert r.status_code == 409, r.text


def test_a_run_whose_workflow_is_gone_fails_in_words(client, repo, engine):
    from repositories import workflow_repository as wr
    tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    wr.MOCK_TEMPLATES[:] = [t for t in wr.MOCK_TEMPLATES if t["id"] != tpl["id"]]
    later = datetime.fromisoformat(inst["context_data"]["_resume_at"]) + timedelta(minutes=1)
    engine.resume_due_delays(repo.list_waiting_delays(), now=later)
    gone = repo.get_instance(FIRM, inst["id"])
    assert gone["status"] == "failed" and "no longer exists" in gone["error_message"]


def test_the_tick_resumes_waiting_runs_first_and_a_failure_there_does_not_stop_the_schedules(monkeypatch):
    import jobs.scheduler as sched
    from domain.workflow_engine_v2 import workflow_engine
    from repositories.workflow_repository import workflow_repo
    seen = []

    def broken(waiting, now=None):
        seen.append("resume")
        raise RuntimeError("database away")
    monkeypatch.setattr(workflow_engine, "resume_due_delays", broken)
    monkeypatch.setattr(workflow_repo, "list_schedules_due", lambda now_iso: seen.append("schedules") or [])
    sched.run_due_schedules()
    assert seen == ["resume", "schedules"]


def test_a_waiting_run_whose_moment_cannot_be_read_is_stopped_in_words_not_left_waiting(client, repo, engine):
    """The delay step writes the moment itself, so an unreadable one is a damaged row; every tick skipping it would leave the run
    waiting for ever with nothing said."""
    _tpl, inst, _ = _waiting(client, repo, [task_step("Remind"), delay_step(2), task_step("Escalate")])
    stored = repo.get_instance(FIRM, inst["id"])
    stored["context_data"] = {**stored["context_data"], "_resume_at": "not a moment"}
    out = engine.resume_due_delays(repo.list_waiting_delays())
    assert out == [{"status": "failed", "instance_id": inst["id"]}]
    gone = repo.get_instance(FIRM, inst["id"])
    assert gone["status"] == "failed" and "cannot be read" in gone["error_message"] and titles() == ["Remind"]

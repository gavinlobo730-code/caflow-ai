"""POST-A-200 (slice 1): the workflow builder offers only what runs, and the six CA starter workflows install paused, once.

THE RULE. A workflow the screen lets a Partner save must do what its steps say. So the triggers the builder offers are the ones
something fires (derived here from every `fire_trigger` call in the code, plus a person pressing Run), and the step kinds are
ones the engine carries out. A trigger that gains a firing site must be added to the list, and one that loses its firing site fails here.

THE STARTERS were six definitions only the mock data read. They install paused (nothing starts that a firm did not switch on),
once per firm however often the button is pressed, each step a task with its own words; five start from the deadline of their
own return, and their tasks fall due on that deadline. An archived workflow is hidden, paused and never started, and every run
of it stays on record.
"""
from __future__ import annotations

import ast
import pathlib

import pytest
from fastapi.testclient import TestClient

from services import workflow_starters as starters
from tests import stores as tables

API = pathlib.Path(__file__).resolve().parents[1]
ITS_CLIENTS = {"firm-1": ["c-1"]}
_USER = {"auth_user_id": "u-partner", "id": "u-partner", "firm_id": "firm-1", "email": "partner@test.example",
         "role": "Partner"}


def _fired_trigger_names() -> set[str]:
    """Every trigger name passed to `fire_trigger` as a literal anywhere in the backend except the tests."""
    names: set[str] = set()
    for path in API.rglob("*.py"):
        if "tests" in path.parts or ".venv" in path.parts or "node_modules" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "fire_trigger"):
                continue
            arg = None
            if len(node.args) >= 2:
                arg = node.args[1]
            for kw in node.keywords:
                if kw.arg == "trigger_type":
                    arg = kw.value
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                names.add(arg.value)
    return names


def test_the_builder_offers_exactly_the_triggers_something_fires():
    fired = _fired_trigger_names()
    assert fired, "no fire_trigger call was found: the scan is blind"
    assert set(starters.LIVE_TRIGGERS) - {"manual"} == fired, (
        "a trigger with a firing site is offered by the builder, and one the builder offers has a firing site")


def test_every_trigger_the_builder_offers_can_be_saved_and_no_other_can():
    from domain.workflow import vocabulary
    for trigger in starters.LIVE_TRIGGERS:
        days = {"every": "month", "day": 5, "hour": 9, "clients": "all"} if trigger == "scheduled" else {}
        assert vocabulary.problem_with(trigger, days, []) is None
    assert "never run" in vocabulary.problem_with("gst_due", {}, [])


def test_every_step_kind_the_builder_offers_is_one_the_engine_carries_out():
    """Two are the engine's own methods, the ones that reach the client and the ones the AI does are registered by the services that carry them out, and the rest are step
    types."""
    from domain.workflow import outside, vocabulary
    from services import workflow_actions, workflow_ai_steps  # noqa: F401
    src = (API / "services" / "workflow_engine_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    compared: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id in ("action_type", "step_type"):
            for comp in node.comparators:
                if isinstance(comp, ast.Constant) and isinstance(comp.value, str):
                    compared.add(comp.value)
    own = set(vocabulary.ACTIONS) & compared
    assert own | set(outside.ACTIONS) | set(outside.PREPARES) == set(vocabulary.ACTIONS) and not own & set(outside.ACTIONS)
    assert set(outside.PREPARES) == set(outside.CARRIES), "an AI step whose approval would do nothing"
    assert {k for k, _ in starters.STEP_KINDS} - set(vocabulary.ACTIONS) == {"approval", "delay", "check"} and {"approval", "delay"} <= compared
    assert set(outside.CHECKS) == set(vocabulary.CHECKS)


def test_there_are_six_starters_each_paused_and_each_deadline_one_names_a_return_the_calendar_holds():
    from services import compliance_obligation_service as cos
    assert len(starters.STARTERS) == 6 and len(starters.STARTER_KEYS) == 6
    for starter in starters.STARTERS:
        row = starters.template_row(starter)
        assert row["is_active"] is False and row["starter_key"] == starter.key
        assert row["trigger_type"] in starters.LIVE_TRIGGERS
        if starter.obligation_type:
            assert starter.obligation_type in cos.RETURN_OBLIGATION_TYPES
            assert row["trigger_config"] == {"days_before": starters.STARTER_DAYS_BEFORE}
            assert row["conditions"]["rules"][0]["value"] == starter.obligation_type
        steps = starters.steps(starter)
        assert steps and all(s["config"]["action_type"] == "create_task" for s in steps)


def test_a_deadline_workflow_can_be_limited_to_exactly_the_returns_the_calendar_holds():
    from services import compliance_obligation_service as cos
    assert set(starters.DEADLINE_KINDS) == set(cos.RETURN_OBLIGATION_TYPES)
    assert all(label.strip() for label in starters.DEADLINE_KINDS.values())


def test_no_starter_step_carries_an_unchecked_citation_or_a_code_marker():
    for starter in starters.STARTERS:
        for step in starters.steps(starter):
            words = step["config"]["params"]["description"]
            assert "Ref:" not in words and "CA REVIEW REQUIRED" not in words, words
            assert "₹" not in words and " days" not in words, words


# ── The engine: a starter's task is due on the deadline that started it ───────

def test_a_task_is_due_on_the_deadline_only_when_its_step_says_so():
    from services.workflow_engine_v2 import WorkflowEngineV2 as E
    run = {"trigger_data": {"due_date": "2026-12-20"}}
    assert E._task_due_date({"due_on_the_deadline": True}, run, {}) == "2026-12-20"
    assert E._task_due_date({}, run, {}) is None
    assert E._task_due_date({"due_date": "2026-12-01", "due_on_the_deadline": True}, run, {}) == "2026-12-01"
    assert E._task_due_date({"due_on_the_deadline": True}, {"trigger_data": {"due_date": "soon"}}, {}) is None


# ── The routes ────────────────────────────────────────────────────────────────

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
def _clean_workflow_state(monkeypatch):
    from repositories import client_repository
    monkeypatch.setattr(client_repository.client_repo, "find_by_id",
                        lambda cid, firm_id=None, **_k: {"id": cid, "firm_id": _USER["firm_id"]})
    stores = (tables.WORKFLOW_TEMPLATES, tables.WORKFLOW_STEPS, tables.WORKFLOW_INSTANCES)
    snapshots = [list(s) for s in stores]
    for s in stores:
        s.clear()
    yield
    for s, snap in zip(stores, snapshots, strict=True):
        s.clear()
        s.extend(snap)


def _options(client) -> dict:
    r = client.get("/api/workflows/builder-options")
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_the_options_are_the_live_triggers_the_steps_and_the_six_starters(client, monkeypatch):
    from services import workflow_ai_steps
    monkeypatch.setattr(workflow_ai_steps, "may_read_clients", lambda firm_id: True)      # a firm whose AI reads its clients is offered every step
    data = _options(client)
    assert [t["key"] for t in data["triggers"]] == list(starters.LIVE_TRIGGERS)
    assert [k["key"] for k in data["step_kinds"]] == [k for k, _ in starters.STEP_KINDS]
    assert len(data["starters"]) == 6 and not any(s["installed"] for s in data["starters"])
    assert [k["key"] for k in data["deadline_kinds"]] == list(starters.DEADLINE_KINDS)


def test_installing_puts_six_paused_starters_with_their_steps_once(client):
    r = client.post("/api/workflows/starters/install")
    assert r.status_code == 200 and r.json()["data"]["installed"] == 6
    again = client.post("/api/workflows/starters/install")
    assert again.json()["data"]["installed"] == 0
    listed = client.get("/api/workflows/templates").json()["data"]["templates"]
    mine = [t for t in listed if t.get("starter_key")]
    assert len(mine) == 6 and not any(t["is_active"] for t in mine)
    one = client.get(f"/api/workflows/templates/{mine[0]['id']}").json()["data"]
    assert one["steps"] and all(s["config"]["action_type"] == "create_task" for s in one["steps"])
    assert all(s["installed"] and s["template_id"] for s in _options(client)["starters"])


def test_an_archived_workflow_is_hidden_paused_and_never_started_and_comes_back_paused(client):
    created = client.post("/api/workflows/templates", json={
        "name": "Chase the bank statement", "trigger_type": "manual", "is_active": True,
        "steps": [{"step_order": 0, "step_type": "action", "name": "Ask",
                   "config": {"action_type": "create_task", "params": {"title": "Ask for the statement"}}}]})
    assert created.status_code == 200, created.text
    tid = created.json()["data"]["id"]

    archived = client.post(f"/api/workflows/templates/{tid}/archive")
    assert archived.status_code == 200 and archived.json()["data"]["is_active"] is False
    assert tid not in {t["id"] for t in client.get("/api/workflows/templates").json()["data"]["templates"]}
    assert tid in {t["id"] for t in client.get("/api/workflows/templates?include_archived=true").json()["data"]["templates"]}
    assert client.post(f"/api/workflows/templates/{tid}/toggle").status_code == 409
    answered = client.post(f"/api/workflows/templates/{tid}/trigger", json={"client_id": "c-1"})
    assert answered.status_code == 200, answered.text
    run = answered.json()["data"]
    assert run["instances_started"] == 0 and run["instances"][0]["reason"] == "archived"

    restored = client.post(f"/api/workflows/templates/{tid}/restore")
    assert restored.status_code == 200 and restored.json()["data"]["archived_at"] is None
    assert restored.json()["data"]["is_active"] is False
    assert tid in {t["id"] for t in client.get("/api/workflows/templates").json()["data"]["templates"]}


def test_a_workflow_with_a_run_in_progress_is_not_archived_under_it(client, monkeypatch):
    created = client.post("/api/workflows/templates", json={"name": "Wait", "trigger_type": "manual", "steps": []})
    tid = created.json()["data"]["id"]
    from repositories import workflow_repository as wr
    monkeypatch.setattr(wr.workflow_repo, "count_instances", lambda firm_id, template_id, statuses=None: 1)
    r = client.post(f"/api/workflows/templates/{tid}/archive")
    assert r.status_code == 409 and "in progress" in r.text


def test_a_deadline_or_upload_workflow_can_be_saved(client):
    for trigger in ("compliance_deadline", "document_uploaded"):
        r = client.post("/api/workflows/templates", json={"name": f"On {trigger}", "trigger_type": trigger,
                                                          "trigger_config": {"days_before": 5}, "steps": []})
        assert r.status_code == 200, r.text


def test_a_copy_is_paused_is_no_starter_and_carries_what_the_workflow_says(client):
    client.post("/api/workflows/starters/install")
    original = next(t for t in client.get("/api/workflows/templates").json()["data"]["templates"] if t["trigger_type"] == "compliance_deadline")
    original = client.get(f"/api/workflows/templates/{original['id']}").json()["data"]
    made = client.post(f"/api/workflows/templates/{original['id']}/duplicate")
    assert made.status_code == 200, made.text
    copy = client.get(f"/api/workflows/templates/{made.json()['data']['id']}").json()["data"]
    assert copy["name"] == f"Copy of {original['name']}" and copy["is_active"] is False and not copy.get("starter_key")
    assert (copy["trigger_type"], copy["trigger_config"], copy["conditions"]) == (original["trigger_type"], original["trigger_config"], original["conditions"])
    assert [(s["name"], s["config"]) for s in copy["steps"]] == [(s["name"], s["config"]) for s in original["steps"]]
    assert copy["execution_count"] == 0 and not {s["id"] for s in copy["steps"]} & {s["id"] for s in original["steps"]}
    assert client.post("/api/workflows/templates/nothing/duplicate").status_code == 404
    # The firm may still install every starter: a copy did not take one's place.
    assert client.post("/api/workflows/starters/install").json()["data"]["installed"] == 0


def test_a_copys_steps_are_wired_to_the_copies_and_a_branch_keeps_both_its_ways():
    from domain.workflow import step_links
    ids = iter(["n1", "n2", "n3"])
    stored = [
        {"id": "c", "step_order": 2, "step_type": "action", "name": "No", "config": {}, "next_step_id": None},
        {"id": "a", "step_order": 0, "step_type": "branch", "name": "Large?", "config": {"x": 1}, "true_branch_step_id": "b", "false_branch_step_id": "c"},
        {"id": "b", "step_order": 1, "step_type": "action", "name": "Yes", "config": {}, "next_step_id": "gone"}]
    out = step_links.prepare(step_links.copied(stored, lambda: next(ids)))
    assert [(s["id"], s["name"], s["next_step_id"], s["true_branch_step_id"], s["false_branch_step_id"]) for s in out] == [
        ("n1", "Large?", None, "n2", "n3"), ("n2", "Yes", None, None, None), ("n3", "No", None, None, None)]


def test_a_new_firm_starts_with_the_starters_paused_and_a_failure_does_not_stop_the_sign_up(monkeypatch):
    """`create_firm` calls the one installer; a sign-up whose starters fail is still a sign-up."""
    from routers import onboarding
    tree = ast.parse(pathlib.Path(onboarding.__file__).read_text(encoding="utf-8"))
    create = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "create_firm")
    guarded = [t for t in ast.walk(create) if isinstance(t, ast.Try) and "workflow_starters.install" in ast.unparse(t)]
    assert len(guarded) == 1 and guarded[0].handlers, "the starters are not installed at sign-up, or a failure there would stop it"
    tables.WORKFLOW_TEMPLATES.hold([])
    tables.WORKFLOW_STEPS.hold([])
    installed = starters.install("firm-new", "u-1")
    assert len(installed) == 6 and not any(t["is_active"] for t in installed) and starters.install("firm-new", "u-1") == []

"""A workflow starts from five more events, writes to the client, checks a live fact and runs on chosen days for chosen clients (POST-A-204, slice 4).

WHAT WAS WRONG
    The model accepted twenty trigger names nothing fired and any step kind at all, so a workflow could be saved, shown as switched on and never start, or run and
    record its work as "skipped". A branch could not say where to go and ended the run. A schedule named no client, so its first task failed.

WHAT IS HELD
    * a save takes only what runs, and refuses the rest in a sentence;
    * a check goes on where it is true and to a later step, or the end, where it is not, as things stand when the run reaches it;
    * a document request and an e-mail go through the doors a person uses, and a client nobody could be told is said, never counted as done;
    * a step that reaches the client asks for the permission the same act asks by hand; days for clients one does not work on are refused;
    * each event starts a workflow once; a day's occurrence starts each chosen client once, and one failure stops no other.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from domain.workflow import outside, step_links, vocabulary
from services.workflow_engine_v2 import workflow_engine as engine
from repositories import client_repository, workflow_repository as wr
from services import practice_mail_service, workflow_actions, workflow_events, workflow_schedule_service as schedules
from tests import stores as tables

FIRM = "firm-1"
PARTNER = {"auth_user_id": "u-partner", "id": "u-partner", "firm_id": FIRM, "email": "p@test.example", "role": "Partner"}
CLIENTS = {c: {"id": c, "firm_id": FIRM, "client_name": n, "gstin": g} for c, n, g in (("c-1", "Asha Mills", "27AAPFU0939F1ZV"), ("c-2", "Bright Foods", None))}
MONTHLY = {"every": "month", "day": 5, "hour": 9, "clients": "all"}


def act(kind, **params):
    return {"step_type": "action", "name": kind, "config": {"action_type": kind, "params": params}}


def task(title):
    return act("create_task", title=title)


def check(asks, otherwise=None):
    return {"step_type": "condition", "name": "Check", "config": {"check": asks, "otherwise": otherwise}}


@pytest.fixture(autouse=True)
def world(monkeypatch):
    stores = (tables.WORKFLOW_TEMPLATES, tables.WORKFLOW_STEPS, tables.WORKFLOW_INSTANCES, tables.WORKFLOW_ACTION_LOGS, tables.WORKFLOW_EXECUTIONS, tables.WORKFLOW_FAILURES, tables.WORKFLOW_SCHEDULES, tables.TASKS_ROWS,
              tables.DOCUMENT_REQUESTS)
    kept, index = [list(s) for s in stores], dict(tables.TASKS)
    for s in stores:
        s.clear()
    tables.TASKS.clear()
    monkeypatch.setattr(client_repository.client_repo, "find_by_id", lambda cid, fid=None: CLIENTS.get(cid))
    monkeypatch.setattr(client_repository.client_repo, "find_all", lambda firm_id=None, **_k: list(CLIENTS.values()))
    monkeypatch.setattr("services.workflow_engine_v2.time.sleep", lambda _s: None)
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: False)
    yield SimpleNamespace(tasks=tables.TASKS_ROWS, requests=tables.DOCUMENT_REQUESTS)
    for s, was in zip(stores, kept, strict=True):
        s[:] = was
    tables.TASKS.clear()
    tables.TASKS.update(index)


@pytest.fixture
def http():
    from core.auth import get_current_user
    from main import app
    who = {"user": PARTNER}
    app.dependency_overrides[get_current_user] = lambda: who["user"]
    try:
        yield SimpleNamespace(api=TestClient(app), who=who)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def saved(steps, trigger="manual", config=None, active=True):
    return wr.workflow_repo.create_template(FIRM, {"name": "W", "category": "general", "trigger_type": trigger, "trigger_config": config or {}, "conditions": {},
                                                   "is_active": active, "steps": steps})


def titles(world):
    return [t["title"] for t in world.tasks]


# ---- what a save takes -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("trigger, config, steps, says", [
    ("health_score_below_threshold", {}, [], "never run"),
    ("manual", {}, [act("archive_client")], "not carried out (archive_client)"),
    ("manual", {}, [{"step_type": "branch", "name": "B", "config": {}}], "Use a check"),
    ("manual", {}, [check("anything")], "choose what to check"),
    ("manual", {}, [check("deadline_is_open")], "a deadline starts"),
    ("manual", {}, [task("a"), check("client_has_gst", 0), task("b")], "only to a later step"),
    ("manual", {}, [check("client_has_gst", 5)], "only to a later step"),
    ("manual", {}, [act("email_client", subject="Hello", message=" ")], "a subject and a message"),
    ("manual", {}, [act("email_client", subject="Hello", message="Due on {due date}")], "{due date}"),
    ("manual", {}, [act("email_client", subject="Hello", message="Dear {name}")], "{name}"),
    ("manual", {}, [act("request_document", title="")], "which document"),
    ("manual", {}, [act("request_document", title="PAN", due_in_days=-1)], "whole number"),
    ("scheduled", {}, [], "every month"),
    ("scheduled", {**MONTHLY, "day": 31}, [], "do not come in every month"),
    ("scheduled", {**MONTHLY, "every": "week"}, [], "day of the week"),
    ("scheduled", {**MONTHLY, "hour": 24}, [], "hour"),
    ("scheduled", {**MONTHLY, "clients": []}, [], "Choose the clients"),
])
def test_what_would_not_run_is_refused_in_words(trigger, config, steps, says):
    assert says in vocabulary.problem_with(trigger, config, steps)


def test_what_runs_is_taken():
    steps = [act("email_client", subject="{return}", message="Dear {client}, it is due on {due date}."), check("deadline_is_open", 3), task("Chase"),
             act("request_document", title="Bank statement", due_in_days=3)]
    assert vocabulary.problem_with("compliance_deadline", {}, steps) is None
    assert vocabulary.problem_with("scheduled", MONTHLY, [task("a")]) is None


@pytest.mark.parametrize("config, cron", [(MONTHLY, "0 9 5 * *"), ({**MONTHLY, "every": "week", "weekday": "mon"}, "0 9 * * mon"), ({**MONTHLY, "every": "day"}, "0 9 * * *")])
def test_the_days_are_a_cron(config, cron):
    assert vocabulary.cron_of(config) == cron


# ---- a check ---------------------------------------------------------------------------------------------------------------------------------

def test_a_check_is_linked_to_the_next_step_and_to_the_later_one_it_names():
    rows = step_links.prepare([check("client_has_gst", 2), task("yes"), task("either way")])
    assert (rows[0]["next_step_id"], rows[0]["true_branch_step_id"], rows[0]["false_branch_step_id"]) == (None, rows[1]["id"], rows[2]["id"])
    assert rows[1]["next_step_id"] == rows[2]["id"]
    assert step_links.prepare([check("client_has_gst"), task("yes")])[0]["false_branch_step_id"] is None


@pytest.mark.parametrize("client_id, done", [("c-1", ["GST work", "Books"]), ("c-2", ["Books"])])
def test_a_run_goes_on_where_it_is_true_and_to_the_step_named_where_it_is_not(world, client_id, done):
    t = saved([check("client_has_gst", 2), task("GST work"), task("Books")])
    [out] = engine.start_manually(FIRM, t["id"], {"client_id": client_id}, client_id=client_id)
    assert out["status"] == "completed" and titles(world) == done


def test_where_it_is_not_true_and_no_step_is_named_the_run_ends_and_is_complete(world):
    t = saved([check("client_has_gst"), task("GST work")])
    [out] = engine.start_manually(FIRM, t["id"], {"client_id": "c-2"}, client_id="c-2")
    assert out["status"] == "completed" and titles(world) == []


def test_a_check_nothing_can_answer_stops_the_run(monkeypatch):
    t = saved([check("client_has_gst"), task("GST work")])
    monkeypatch.delitem(outside.CHECKS, "client_has_gst")
    [out] = engine.start_manually(FIRM, t["id"], {"client_id": "c-1"}, client_id="c-1")
    assert out["status"] == "failed" and "cannot be answered" in out["error"]


class _Table:
    def __init__(self, rows): self.rows = rows
    def table(self, _n): return self
    def __getattr__(self, _n): return lambda *_a, **_k: self
    def execute(self): return SimpleNamespace(data=self.rows)


@pytest.mark.parametrize("rows, still_open", [([{"status": "In Progress"}], True), ([{"status": "Filed"}], False), ([{"status": "Not Required"}], False), ([], False)])
def test_a_deadline_is_open_as_it_stands_when_it_is_asked(monkeypatch, rows, still_open):
    for name in ("service_db", "service_db_or_none"):
        monkeypatch.setattr(workflow_actions.db_provider, name, lambda: _Table(rows))
    assert outside.CHECKS["deadline_is_open"](FIRM, "c-1", {"instance": {"trigger_data": {"obligation_id": "o1"}}, "context": {}}) is still_open


# ---- the steps that reach the client -------------------------------------------------------------------------------------------------------

def test_a_document_is_asked_for_and_what_still_has_not_come_is_known(world):
    t = saved([act("request_document", title="Bank statement", due_in_days=3), check("document_is_awaited"), task("Chase the client")])
    [out] = engine.start_manually(FIRM, t["id"], {"client_id": "c-1"}, client_id="c-1")
    assert out["status"] == "completed" and titles(world) == ["Chase the client"]
    [asked] = world.requests
    assert (asked["title"], asked["client_id"], asked["status"]) == ("Bank statement", "c-1", "pending") and asked["due_date"]
    log = next(x for x in tables.WORKFLOW_ACTION_LOGS if x["step_name"] == "request_document")
    assert log["status"] == "success" and "switched off" in log["result_data"]["not_told_because"]
    asked["status"] = "fulfilled"
    assert outside.CHECKS["document_is_awaited"](FIRM, "c-1", {"instance": {}, "context": {"document_request_ids": [asked["id"]]}}) is False


def _mail_on(monkeypatch, contacts):
    from services import email_service, portal_notice_service
    sent: list = []
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: True)
    monkeypatch.setattr(portal_notice_service, "_active_contacts", lambda _f, _c: contacts)
    monkeypatch.setattr(email_service, "_send", lambda to, subject, html, **k: sent.append((to, subject, html)) or True)
    return sent


def test_the_client_is_mailed_the_firms_words_with_what_the_run_knows(monkeypatch):
    sent = _mail_on(monkeypatch, [{"email": "owner@asha.example", "name": "Asha"}])
    t = saved([act("email_client", subject="{return} is due", message="Dear {client},\nplease send <the bills> by {due date}.")], trigger="compliance_deadline")
    [out] = engine.fire_trigger(FIRM, "compliance_deadline", {"obligation_id": "o1", "obligation_type": "GSTR3B", "period_label": "Nov 2026", "due_date": "2026-12-20"}, "c-1")
    assert out["status"] == "completed" and t["id"]
    [(to, subject, html)] = sent
    assert to == "owner@asha.example" and subject.endswith("Nov 2026 is due") and "{" not in subject + html
    assert "Asha Mills" in html and "&lt;the bills&gt;" in html and "20 Dec 2026" in html


@pytest.mark.parametrize("mail_on, why", [(False, "switched off"), (True, "no active portal contact")])
def test_a_mail_nobody_got_is_recorded_as_not_sent(monkeypatch, mail_on, why):
    if mail_on:
        _mail_on(monkeypatch, [])
    t = saved([act("email_client", subject="Hello", message="Good news")])
    engine.start_manually(FIRM, t["id"], {"client_id": "c-1"}, client_id="c-1")
    [log] = [x for x in tables.WORKFLOW_ACTION_LOGS if x["step_name"] == "email_client"]
    assert log["status"] == "skipped" and why in log["result_data"]["not_mailed_because"] and "request" not in log["result_data"]["not_mailed_because"]


# ---- who may save it -----------------------------------------------------------------------------------------------------------------------

def _body(steps, trigger="manual", config=None, active=False):
    return {"name": "W", "category": "general", "trigger_type": trigger, "trigger_config": config or {}, "steps": [{"step_order": i, **s} for i, s in enumerate(steps)], "is_active": active}


def test_a_step_that_writes_to_the_client_asks_for_more_than_a_task(http, monkeypatch):
    from routers import workflow_builder as builder
    mail = act("email_client", subject="Hello", message="Good news")
    template = http.api.post("/api/workflows/templates", json=_body([mail])).json()["data"]
    monkeypatch.setattr(builder, "can_user", lambda _u, resource, _a: resource != "firm")
    refused = http.api.post("/api/workflows/templates", json=_body([mail]))
    assert refused.status_code == 403 and "writes to the client by itself" in refused.text
    assert http.api.post(f"/api/workflows/templates/{template['id']}/toggle").status_code == 403
    assert http.api.post("/api/workflows/templates", json=_body([task("a")])).status_code == 200
    kinds = [k["key"] for k in http.api.get("/api/workflows/builder-options").json()["data"]["step_kinds"]]
    assert "email_client" not in kinds and "request_document" in kinds


def test_days_are_for_clients_the_person_works_on(http, monkeypatch):
    from routers import workflow_builder as builder
    monkeypatch.setattr(builder, "effective_client_ids", lambda _u: {"c-1"})
    for chosen, status in (("all", 403), (["c-1", "c-2"], 403), (["c-1"], 200)):
        r = http.api.post("/api/workflows/templates", json=_body([task("a")], "scheduled", {**MONTHLY, "clients": chosen}))
        assert r.status_code == status, r.text


def test_the_schedule_follows_the_workflow(http):
    made = http.api.post("/api/workflows/templates", json=_body([task("a")], "scheduled", MONTHLY, True)).json()["data"]
    [row] = tables.WORKFLOW_SCHEDULES
    assert (row["template_id"], row["cron_expression"]) == (made["id"], "0 9 5 * *") and row["next_run_at"]
    http.api.patch(f"/api/workflows/templates/{made['id']}", json={"trigger_config": {**MONTHLY, "day": 7}})
    assert [s["cron_expression"] for s in tables.WORKFLOW_SCHEDULES] == ["0 9 7 * *"]
    http.api.patch(f"/api/workflows/templates/{made['id']}", json={"trigger_type": "manual"})
    assert tables.WORKFLOW_SCHEDULES == []


# ---- the days, and the events -------------------------------------------------------------------------------------------------------------

def _due(template, at="2026-12-05T03:30:00+00:00"):
    return {"id": "s-1", "firm_id": FIRM, "template_id": template["id"], "name": "W", "next_run_at": at}


def test_an_occurrence_starts_each_client_once_and_the_next_one_again(world):
    t = saved([task("Month end")], "scheduled", MONTHLY)
    assert schedules.fire(_due(t), engine) == 2 and [x["client_id"] for x in world.tasks] == ["c-1", "c-2"]
    schedules.fire(_due(t), engine)
    assert len(world.tasks) == 2
    schedules.fire(_due(t, "2027-01-05T03:30:00+00:00"), engine)
    assert len(world.tasks) == 4


def test_only_the_clients_chosen_that_are_still_the_firms_and_a_paused_one_runs_for_none(world):
    t = saved([task("Month end")], "scheduled", {**MONTHLY, "clients": ["c-2", "gone", "another-firms"]})
    schedules.fire(_due(t), engine)
    assert [x["client_id"] for x in world.tasks] == ["c-2"]
    assert schedules.fire(_due(saved([task("x")], "scheduled", MONTHLY, active=False)), engine) == 0


def test_one_client_that_cannot_be_started_stops_no_other():
    asked = []

    class _Engine:
        def fire_trigger(self, **k):
            asked.append(k["client_id"])
            if k["client_id"] == "c-1":
                raise RuntimeError("down")
            return [{"status": "completed"}]
    assert schedules.fire(_due(saved([task("a")], "scheduled", MONTHLY)), _Engine()) == 1 and asked == ["c-1", "c-2"]


@pytest.mark.parametrize("trigger, happens", [
    ("client_created", lambda: workflow_events.client_created(FIRM, "c-1")),
    ("engagement_signed", lambda: workflow_events.engagement_signed(FIRM, {"id": "e1", "client_id": "c-1"})),
    ("client_sent_document", lambda: workflow_events.client_sent_document(FIRM, "c-1", {"id": "r1", "title": "PAN"}, {"id": "d1"})),
    ("client_health_fell", lambda: workflow_events.client_health_fell(FIRM, "c-1", "Good", "At Risk")),
])
def test_each_event_starts_the_workflow_that_waits_for_it_once(world, trigger, happens):
    saved([task("Do it")], trigger)
    saved([task("Paused")], trigger, active=False)
    happens()
    happens()
    assert titles(world) == ["Do it"]


@pytest.mark.parametrize("before, after, fell", [
    ("Healthy", "At Risk", True), ("Good", "Critical", True), ("At Risk", "Critical", True),
    ("Critical", "At Risk", False), ("At Risk", "At Risk", False), ("Critical", "Critical", False), ("Healthy", "Needs Attention", False), (None, "Critical", False)])
def test_a_fall_is_from_a_better_band_and_a_first_score_is_not_one(world, before, after, fell):
    saved([task("Look")], "client_health_fell")
    workflow_events.client_health_fell(FIRM, "c-1", before, after)
    assert bool(world.tasks) is fell


def test_a_leads_letter_starts_nothing_and_a_workflow_that_cannot_start_undoes_nothing(world, monkeypatch):
    saved([task("Do it")], "engagement_signed")
    assert workflow_events.engagement_signed(FIRM, {"id": "e1", "client_id": None}) == []

    def down(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(engine, "fire_trigger", down)
    assert workflow_events.client_created(FIRM, "c-1") == [] and titles(world) == []

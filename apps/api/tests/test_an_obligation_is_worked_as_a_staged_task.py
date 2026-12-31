"""POST-A-206 (second slice): an obligation is worked as ONE task whose checklist holds its stages, and the last stage sends it for review.

  * the stages are work steps, by obligation type, with a general list for any other; no hours, no figure, no section, and filing
    is always on the portal and recorded here;
  * working an obligation makes its task (due on the obligation's date, assigned to its preparer, naming the obligation) with the
    stages as checklist items, and a second press finds the same open task instead of making another;
  * ticking the last stage moves the obligation to Ready For Review through the one door that moves an obligation, only for a
    person who may move obligations, and a refusal of the lifecycle is said in words; a task that works no obligation moves nothing;
  * My Work shows an obligation the person is working as their own task once, as the task, and counts it.
"""
from __future__ import annotations

import pytest

from domain.practice import obligation_stages as stages
from services import obligation_work_service as work
from tests import stores

FIRM = "firm-1"
USER = {"id": "u-asha", "auth_user_id": "a-asha", "firm_id": FIRM, "email": "asha@f.test", "full_name": "Asha Rao", "role": "Manager"}
RECORD = {"id": "ob-1", "firm_id": FIRM, "client_id": "c-1", "obligation_type": "GSTR3B", "compliance_type": "GST",
          "period_label": "GSTR-3B Nov 2026", "due_date": "2026-12-20", "preparer_id": "u-asha", "status": "In Progress"}


# ── The stages ────────────────────────────────────────────────────────────────

def test_each_type_has_its_stages_and_any_other_the_general_ones():
    assert stages.stages_for("GSTR3B")[1].startswith("Reconcile the input tax credit")
    assert stages.stages_for("gstr1") == stages.STAGES["GSTR1"]
    assert stages.stages_for("PMT06") == stages.GENERAL
    for steps in list(stages.STAGES.values()) + [stages.GENERAL]:
        assert steps[-1].endswith("record it here") or steps[-1].endswith("record the filing here")
        assert not any(ch.isdigit() for step in steps for ch in step if step != "Prepare GSTR-1" and "GSTR" not in step)
        assert all("section" not in step.lower() and "₹" not in step and " days" not in step for step in steps)


def test_a_checklist_is_done_only_when_every_stage_is_ticked():
    assert stages.all_done({"done": 5, "total": 5}) is True
    assert stages.all_done({"done": 4, "total": 5}) is False
    assert stages.all_done({"done": 0, "total": 0}) is False


# ── Working an obligation ─────────────────────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from repositories import task_repository as tr
    from repositories import task_extras_repository as ter
    events: list[dict] = []
    saved = list(stores.TASKS_ROWS)
    stores.TASKS_ROWS.clear()

    def log_event(**k):
        row = {"id": f"e{len(events):03d}", "event_type": k["event_type"], "new_value": k.get("new_value"),
               "actor_id": k.get("actor_id"), "actor_name": k.get("actor_name"), "created_at": f"2026-12-12T10:{len(events):02d}:00Z",
               "task_id": k["task_id"], "firm_id": k["firm_id"]}
        events.append(row)
        return row

    monkeypatch.setattr(ter.task_extras_repo, "log_event", log_event)
    monkeypatch.setattr(ter.task_extras_repo, "get_events", lambda task_id, *, firm_id, event_types: [
        e for e in events if e["task_id"] == task_id and e["firm_id"] == firm_id and e["event_type"] in event_types])
    yield tr, events
    stores.TASKS_ROWS[:] = saved


def test_working_an_obligation_makes_its_task_with_the_stages_and_a_second_press_finds_it(world):
    tr, events = world
    first = work.work(USER, RECORD)
    task = first["task"]
    assert first["created"] is True
    assert (task["compliance_record_id"], task["due_date"], task["assignee_id"], task["source"]) == ("ob-1", "2026-12-20", "u-asha", "GST")
    assert [i["title"] for i in first["checklist"]["items"]] == list(stages.STAGES["GSTR3B"])
    assert (first["checklist"]["done"], first["checklist"]["total"]) == (0, 5)
    second = work.work(USER, RECORD)
    assert second["created"] is False and second["task"]["id"] == task["id"]
    assert len([t for t in stores.TASKS_ROWS if t.get("compliance_record_id") == "ob-1"]) == 1


def test_a_finished_task_frees_the_obligation_for_a_new_one(world):
    tr, _events = world
    first = work.work(USER, RECORD)["task"]
    next(r for r in stores.TASKS_ROWS if r["id"] == first["id"])["status"] = "completed"
    again = work.work(USER, RECORD)
    assert again["created"] is True and again["task"]["id"] != first["id"]


# ── The last stage ────────────────────────────────────────────────────────────

def test_the_last_stage_sends_the_obligation_for_review_for_a_person_who_may_move_it(monkeypatch):
    moved: list[tuple] = []
    from services import compliance_obligation_service as obligations
    import core.permissions as perms
    monkeypatch.setattr(obligations, "transition", lambda firm, rid, status, actor=None, **k: moved.append((firm, rid, status)))
    monkeypatch.setattr(perms, "can_user", lambda user, res, act: True)
    task = {"id": "T", "compliance_record_id": "ob-1"}
    assert work.after_tick(USER, task, {"done": 4, "total": 5}, True) is None
    out = work.after_tick(USER, task, {"done": 5, "total": 5}, True)
    assert out["moved"] is True and moved == [(FIRM, "ob-1", "Ready For Review")]
    assert work.after_tick(USER, task, {"done": 5, "total": 5}, False) is None
    assert work.after_tick(USER, {"id": "T"}, {"done": 5, "total": 5}, True) is None


def test_a_person_who_may_not_move_obligations_is_told_and_the_lifecycle_refusal_is_said(monkeypatch):
    from services import compliance_obligation_service as obligations
    from core.exceptions import ValidationError
    import core.permissions as perms
    task = {"id": "T", "compliance_record_id": "ob-1"}
    monkeypatch.setattr(perms, "can_user", lambda user, res, act: False)
    out = work.after_tick(USER, task, {"done": 5, "total": 5}, True)
    assert out["moved"] is False and "Deadlines" in out["note"]

    def refuse(*a, **k):
        raise ValidationError("status", "An obligation that is Filed cannot move to Ready For Review.")
    monkeypatch.setattr(perms, "can_user", lambda user, res, act: True)
    monkeypatch.setattr(obligations, "transition", refuse)
    out = work.after_tick(USER, task, {"done": 5, "total": 5}, True)
    assert out["moved"] is False and "cannot move" in out["note"]


def test_the_tick_route_answers_what_became_of_the_obligation(monkeypatch):
    import routers.task_extras as tx
    events: list[dict] = []
    task = {"id": "T1", "firm_id": FIRM, "client_id": "c-1", "title": "GSTR-3B Nov 2026", "compliance_record_id": "ob-1"}

    class _Tasks:
        def find_by_id(self, tid, firm_id=None, **_k):
            return dict(task) if tid == "T1" else None

    class _Extras:
        def log_event(self, **k):
            events.append({"id": f"e{len(events):03d}", "event_type": k["event_type"], "new_value": k.get("new_value"),
                           "actor_id": k.get("actor_id"), "actor_name": k.get("actor_name"),
                           "created_at": f"2026-12-12T10:{len(events):02d}:00Z", "task_id": k["task_id"], "firm_id": k["firm_id"]})

        def get_events(self, task_id, *, firm_id, event_types):
            return [e for e in events if e["event_type"] in event_types]

    monkeypatch.setattr(tx, "task_repo", _Tasks())
    monkeypatch.setattr(tx, "task_extras_repo", _Extras())
    monkeypatch.setattr(tx, "assert_client_access", lambda user, cid, **k: None)
    monkeypatch.setattr(work, "after_tick", lambda user, t, checklist, done: {"moved": True, "note": "sent"} if checklist["done"] == 1 else None)
    item = tx.add_checklist_item("T1", tx.ChecklistItemIn(title="Prepare"), USER)["data"]["items"][0]
    out = tx.tick_checklist_item("T1", item["item_id"], tx.ChecklistTickIn(done=True), USER)["data"]
    assert out["obligation"] == {"moved": True, "note": "sent"}


# ── My Work ───────────────────────────────────────────────────────────────────

def test_an_obligation_worked_as_the_persons_own_task_is_shown_once_as_the_task(monkeypatch):
    from services import compliance_obligation_service as obligations
    from repositories.compliance_records_repository import compliance_records_repo
    rows = [dict(RECORD), {**RECORD, "id": "ob-2", "period_label": "GSTR-1 Nov 2026"}, {**RECORD, "id": "ob-3"}]
    monkeypatch.setattr(compliance_records_repo, "find_all", lambda **k: rows)
    monkeypatch.setattr(obligations, "_dashboard_names", lambda firm, clients, staff: ({}, {}))
    import services.internal_client_service as ics
    monkeypatch.setattr(ics, "get_internal_client_id", lambda firm: None)
    monkeypatch.setattr(work, "linked_open_tasks", lambda firm, ids: {
        "ob-1": {"id": "T1", "assignee_id": "u-asha"}, "ob-3": {"id": "T3", "assignee_id": "u-ravi"}})
    out = obligations.my_obligations(FIRM, "u-asha")
    ids = [o["id"] for o in out["obligations"]]
    assert ids == ["ob-2", "ob-3"] and out["shown_as_your_tasks"] == 1
    assert {o["id"]: o["worked_as_task_id"] for o in out["obligations"]} == {"ob-2": None, "ob-3": "T3"}

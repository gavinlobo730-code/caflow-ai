"""POST-A-206 (third slice, migration 927): a firm writes its own stages for a kind of obligation, and may have the task that works one made by itself.

  * a kind's stages are the firm's own for it, else the product's for it, else the firm's general list, else the product's general one;
  * a list with an empty stage, two the same, one too long or too many is refused in words, and clearing both parts forgets the firm's choice;
  * the nightly step makes the task only where the firm asked, only inside the days it asked for, once for an obligation ever, and only for a
    preparer who can open the client, who is told as if a person had assigned it;
  * changing the lists is a firm setting (`settings` `write`, a Partner's to start with); reading them is every member's who reads the calendar.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from core.permissions import can_user
from domain.practice import obligation_stages as stages
from jobs import obligation_task_job as job
from services import obligation_stage_lists_service as lists
from services import obligation_work_service as work
from tests.e2e_harness import FakeDB
from tests.test_an_obligation_is_worked_as_a_staged_task import RECORD, USER, world  # noqa: F401 - the shared fixture
from tests import stores

FIRM = "firm-1"
PARTNER = {"id": "u-p", "auth_user_id": "a-p", "firm_id": FIRM, "role": "Partner", "email": "p@f.test"}
OWN = {"GSTR3B": {"stages": ["Ask the client", "File it and record it"], "make_task_days_before": 7}, "GENERAL": {"stages": ["Do it"], "make_task_days_before": None}}


# ── whose words ──────────────────────────────────────────────────────────────

def test_the_firms_words_come_first_then_the_products_then_the_general_lists():
    assert stages.stages_for("GSTR3B", OWN) == ("Ask the client", "File it and record it")
    assert stages.stages_for("GSTR1", OWN) == stages.STAGES["GSTR1"], "the product's list for a kind outranks the firm's general one"
    assert stages.stages_for("PMT06", OWN) == ("Do it",)
    assert stages.stages_for("PMT06", {}) == stages.GENERAL
    assert stages.stages_for("GSTR3B", {"GSTR3B": {"stages": None, "make_task_days_before": 3}}) == stages.STAGES["GSTR3B"]


def test_the_days_are_the_kinds_where_the_firm_said_anything_about_it_and_its_general_choice_where_not():
    own = {"GENERAL": {"stages": None, "make_task_days_before": 5}, "ITR": {"stages": ["x"], "make_task_days_before": None}}
    assert stages.days_before("GSTR1", own) == 5
    assert stages.days_before("ITR", own) is None, "the firm changed this kind and chose no task by itself"
    assert stages.days_before("GSTR1", {}) is None


@pytest.mark.parametrize("wanted, says", [
    ([], "needs some words"), (["Collect", "  "], "needs some words"), (["Collect", "collect "], "say the same thing"),
    (["x" * 121], "120 characters"), ([f"Stage {i}" for i in range(21)], "20 stages")])
def test_a_list_that_cannot_be_worked_is_refused_in_words(wanted, says):
    kept, problem = stages.clean_stages(wanted)
    assert kept is None and says in problem


# ── keeping them ─────────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    for name in ("service_db", "service_db_or_none"):
        monkeypatch.setattr(lists.db_provider, name, lambda: fake)
    monkeypatch.setattr(lists, "log_event", lambda *a, **k: fake.seed("audit", {"id": k["new_data"] and str(len(fake.rows("audit"))), **k["new_data"], "old": k["old_data"]}))
    return fake


def _kind(answer, key):
    return next(k for k in answer["kinds"] if k["obligation_type"] == key)


def test_a_partner_writes_a_kinds_stages_and_takes_them_away_again(db):
    before = lists.listing(FIRM)
    assert before["kinds"][0]["obligation_type"] == "GENERAL" and _kind(before, "GSTR3B")["own_stages"] is False
    saved = lists.save(PARTNER, "gstr3b", ["  Ask  the client ", "File it"], 7)
    assert (saved["stages"], saved["own_stages"], saved["make_task_days_before"]) == (["Ask the client", "File it"], True, 7)
    assert saved["stages_without_own"] == list(stages.STAGES["GSTR3B"]), "what taking them away gives back"
    lists.save(PARTNER, "GSTR3B", ["Only this"], None)
    assert len(db.rows("obligation_stage_lists")) == 1 and lists.read(FIRM)["GSTR3B"] == {"stages": ["Only this"], "make_task_days_before": None}
    gone = lists.save(PARTNER, "GSTR3B", None, None)
    assert gone["own_stages"] is False and db.rows("obligation_stage_lists") == []
    assert [r["old"] and r["old"]["stages"] for r in db.rows("audit")] == [None, ["Ask the client", "File it"], ["Only this"]]


def test_the_general_days_are_shown_on_a_kind_that_follows_them(db):
    lists.save(PARTNER, "GENERAL", None, 5)
    shown = lists.listing(FIRM)
    assert (_kind(shown, "GSTR1")["make_task_days_before"], _kind(shown, "GSTR1")["days_from_general"]) == (5, True)
    assert _kind(shown, "GENERAL")["days_from_general"] is False


@pytest.mark.parametrize("key, wanted, days, status", [("NOTAKIND", ["x"], None, 404), ("GSTR1", ["x", "x"], None, 422), ("GSTR1", None, 0, 422), ("GSTR1", None, 91, 422)])
def test_what_cannot_be_kept_is_refused_and_nothing_is_written(db, key, wanted, days, status):
    with pytest.raises(HTTPException) as e:
        lists.save(PARTNER, key, wanted, days)
    assert e.value.status_code == status and db.rows("obligation_stage_lists") == []


def test_another_firms_words_are_never_read(db):
    lists.save(PARTNER, "GSTR3B", ["Ours"], None)
    lists.save({**PARTNER, "firm_id": "firm-2"}, "GSTR3B", ["Theirs"], None)
    assert lists.read(FIRM)["GSTR3B"]["stages"] == ["Ours"]


def test_changing_them_is_a_firm_setting_and_reading_them_is_not():
    import inspect
    from routers import compliance_ops as ops
    assert 'rbac("settings", "write")' in inspect.getsource(ops.save_obligation_stages) and can_user(PARTNER, "settings", "write") and not can_user(USER, "settings", "write")
    assert 'rbac("compliance", "read")' in inspect.getsource(ops.list_obligation_stages)


def test_a_task_is_made_with_the_firms_own_stages(world, monkeypatch):                                                       # noqa: F811
    monkeypatch.setattr(lists, "read", lambda firm_id: OWN)
    made = work.work(USER, RECORD)
    assert [i["title"] for i in made["checklist"]["items"]] == ["Ask the client", "File it and record it"]


# ── the task made by itself ──────────────────────────────────────────────────

TODAY = date(2026, 12, 13)


@pytest.fixture
def night(world, db, monkeypatch):                                                                                          # noqa: F811
    from core.brand import PRODUCT_NAME
    from repositories.user_repository import user_repo
    from services import compliance_obligation_service as cos
    from services import internal_client_service as internal
    from services.notification_service import NotificationService
    told: list = []
    for name in ("service_db", "service_db_or_none"):
        monkeypatch.setattr(job.db_provider, name, lambda: db)
    monkeypatch.setattr(cos, "_people_who_can_open", lambda firm_id, client_id, named, cache=None: {n for n in named if n != "u-stranger"})
    monkeypatch.setattr(internal, "is_internal_client", lambda client_id, firm_id: client_id == "c-practice")
    monkeypatch.setattr(user_repo, "find_by_id", lambda i, firm_id=None: {"id": i, "firm_id": firm_id})
    monkeypatch.setattr(NotificationService, "notify_task_assigned", staticmethod(lambda task, person, by: told.append((task["title"], person["id"], by["full_name"]))))

    class Night:
        name = PRODUCT_NAME

        def obligation(self, oid, due="2026-12-20", kind="GSTR3B", preparer="u-asha", **over):
            db.seed("compliance_records", {**RECORD, "id": oid, "due_date": due, "obligation_type": kind, "preparer_id": preparer, "assigned_to": None, "deleted_at": None, **over})

        def run(self):
            return job.run_for_firm(FIRM, today=TODAY)
    n = Night()
    n.told, n.tasks, n.db = told, stores.TASKS_ROWS, db
    return n


def test_the_task_is_made_inside_the_days_asked_for_and_the_preparer_is_told(night):
    lists.save(PARTNER, "GSTR3B", ["Ask", "File"], 7)
    night.obligation("due-in-7")
    night.obligation("due-in-8", due="2026-12-21")
    night.obligation("late", due="2026-12-12")
    night.obligation("another-kind", kind="GSTR1", due="2026-12-14")
    night.obligation("done", status="Filed")
    out = night.run()
    assert (out["obligations"], out["made"]) == (1, 1)
    (task,) = night.tasks
    assert (task["compliance_record_id"], task["assignee_id"], task["due_date"], task["firm_id"]) == ("due-in-7", "u-asha", "2026-12-20", FIRM)
    assert night.told == [("GSTR-3B Nov 2026", "u-asha", night.name)]


def test_an_obligation_that_ever_had_a_task_is_left_alone(night):
    lists.save(PARTNER, "GSTR3B", None, 7)
    night.obligation("finished")
    night.obligation("deleted", client_id="c-2")
    night.db.seed("tasks", {"id": "t1", "firm_id": FIRM, "compliance_record_id": "finished", "status": "completed", "deleted_at": None})
    night.db.seed("tasks", {"id": "t2", "firm_id": FIRM, "compliance_record_id": "deleted", "status": "todo", "deleted_at": "2026-12-12T00:00:00Z"})
    out = night.run()
    assert (out["already_worked"], out["made"]) == (2, 0) and night.tasks == [] and night.told == []


def test_nobody_named_and_somebody_who_cannot_open_the_client_are_counted_and_nothing_is_made(night):
    lists.save(PARTNER, "GENERAL", None, 30)
    night.obligation("unnamed", preparer=None)
    night.obligation("stranger", preparer="u-stranger")
    night.obligation("the-practices-own", client_id="c-practice")
    out = night.run()
    assert (out["obligations"], out["made"], out["no_preparer"], out["preparer_cannot_open_the_client"]) == (2, 0, 1, 1) and night.tasks == []


def test_a_firm_that_asked_for_nothing_is_read_no_further(night, monkeypatch):
    lists.save(PARTNER, "GSTR3B", ["Only words"], None)
    night.obligation("due-in-7")
    monkeypatch.setattr(job, "fetch_all", lambda *a, **k: pytest.fail("the calendar was read for a firm that asked for no task"))
    assert night.run()["made"] == 0


def test_the_night_runs_it_as_a_job_of_its_own():
    from jobs import scheduler
    assert "obligation_tasks" in scheduler.KNOWN_JOBS

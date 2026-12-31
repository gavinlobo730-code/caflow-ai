"""A scheduled report's schedule is made, switched on or off and deleted through the API, judged by the rules the daily run and the
Send use (PRE-B-002, the last part: `services/scheduled_report_schedule_service.py`, `routers/scheduled_reports.py`).

THE RULES UNDER TEST
    * A new schedule is refused, with words that say what to correct and nothing written, when its client is not the firm's, is the
      practice's own record or is archived; when its report is not one the server makes, its frequency is not one of the three or
      its day does not occur in every month; and when any recipient is not someone the report may go to today, or none is chosen.
    * A schedule that is made is switched on and stores the addresses the rule accepted, normalised, never the text as typed.
    * A schedule is switched off whatever it holds; it is switched ON only where the daily run would prepare it, and the refusal says
      why and changes nothing.
    * A schedule that has prepared a report is kept and the refusal says to switch it off; one that has prepared nothing is deleted.
    * The list narrows to the clients the caller reaches (a schedule with no client is a firm row), newest first, and each schedule
      the daily run will not prepare says why in the rule's words.
    * A schedule of a client the caller does not reach is answered with the words of one that does not exist; a new schedule for a
      client the caller does not reach is refused before anything is read.
    * Every write goes through the client the route hands in for writing, which the route builds as the privileged client labelled
      with the person, so the table's own audit trigger records who wrote.
"""
from __future__ import annotations

import ast
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException

from domain.reporting import report_schedule as rs
from services import scheduled_report_schedule_service as X
from tests._schema_checked_db import SchemaCheckedDB

API = Path(__file__).resolve().parents[1]
FIRM, OTHER_FIRM = "firm-1", "firm-2"
# Fixed ids: an id made at import time would name the parametrised tests differently in each parallel worker.
CLIENT, OTHER_CLIENT, INTERNAL, ARCHIVED = ("00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2",
                                            "00000000-0000-4000-8000-0000000000c3", "00000000-0000-4000-8000-0000000000c4")
ITS_CLIENTS = {FIRM: [CLIENT]}
ITS_MEMBERS = {FIRM: ["user-1"]}
ACTOR = {"id": "user-1", "auth_user_id": "auth-1", "email": "manager@firm.in", "firm_id": FIRM, "role": "Manager"}


def _client(cid, name, **over) -> dict:
    return {"id": cid, "firm_id": FIRM, "client_name": name, "legal_name": f"{name} LLP", "email": None, "is_internal": False,
            "is_deleted": False, "is_archived": False, "deleted_at": None, "archived_at": None, **over}


def _staff(email, **over) -> dict:
    return {"id": f"u-{email}", "firm_id": FIRM, "full_name": email.split("@")[0], "email": email, "is_active": True,
            "status": "active", "deleted_at": None, **over}


def _schedule(sid, client_id=CLIENT, **over) -> dict:
    return {"id": sid, "firm_id": FIRM, "client_id": client_id, "report_type": "trial_balance", "frequency": "monthly",
            "recipients": ["ca@firm.in"], "day_of_month": 5, "is_active": False, "created_at": "2026-11-01T05:00:00+00:00",
            "counting_since": "2026-11-01T05:00:00+00:00", **over}


def _db(schedules=(), runs=()) -> SchemaCheckedDB:
    return SchemaCheckedDB({
        "scheduled_reports": [dict(s) for s in schedules],
        "scheduled_report_runs": [dict(r) for r in runs],
        "users": [_staff("ca@firm.in"), _staff("gone@firm.in", is_active=False), {**_staff("x@other.in"), "firm_id": OTHER_FIRM}],
        "client_portal_users": [{"id": "c-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Owner", "email": "owner@client.in",
                                 "status": "active"}],
        "clients": [_client(CLIENT, "Sharma"), _client(OTHER_CLIENT, "Mehta", email="books@mehta.in"),
                    _client(INTERNAL, "Our practice", is_internal=True), _client(ARCHIVED, "Old", is_archived=True),
                    {**_client(str(uuid4()), "Elsewhere"), "firm_id": OTHER_FIRM}],
    })


def _create(db, **over):
    args = {"client_id": CLIENT, "report_type": "trial_balance", "frequency": "monthly", "day_of_month": 5,
            "recipients": ["CA@Firm.in ", "owner@client.in"], **over}
    return X.create_schedule(db, db, FIRM, **args)


def _refused(fn, status) -> str:
    with pytest.raises(X.ScheduleRefused) as e:
        fn()
    assert e.value.status_code == status, e.value.sentence
    return e.value.sentence


# ═══ Making one ══════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_schedule_that_is_made_is_switched_on_and_keeps_the_addresses_the_rule_accepted():
    db = _db()
    made = _create(db)
    stored = db.rows["scheduled_reports"]
    assert len(stored) == 1 and stored[0]["firm_id"] == FIRM and stored[0]["is_active"] is True
    assert stored[0]["recipients"] == ["ca@firm.in", "owner@client.in"], "stored as the rule normalised them"
    assert made["client_name"] == "Sharma" and made["report_label"] == rs.kind_of("trial_balance").label
    assert made["problem"] is None and made["is_active"] is True and made["id"] == stored[0]["id"]


@pytest.mark.parametrize("over, words", [
    ({"recipients": []}, "No recipient is chosen"),
    ({"recipients": ["stranger@else.in"]}, "stranger@else.in is not someone this report may go to"),
    ({"recipients": ["gone@firm.in"]}, "not active"),
    ({"recipients": ["ca@firm.in", "x@other.in"]}, "x@other.in is not someone this report may go to"),
    ({"recipients": ["a@firm.in, b@firm.in"]}, "is not an email address"),
    ({"report_type": "gst_summary"}, "cannot be scheduled"),
    ({"report_type": "gstr1"}, "is not a report a schedule can run"),
    ({"frequency": "weekly"}, "is not a frequency a schedule can have"),
    ({"day_of_month": 30}, "Day 30 cannot be used"),
    ({"day_of_month": 0}, "Day 0 cannot be used"),
])
def test_a_new_schedule_any_of_whose_parts_the_rule_refuses_is_refused_in_its_words_and_nothing_is_written(over, words):
    db = _db()
    assert words in _refused(lambda: _create(db, **over), 422)
    assert db.rows["scheduled_reports"] == []


@pytest.mark.parametrize("client_id, status, words", [
    (INTERNAL, 422, "the practice's own record"),
    (ARCHIVED, 422, "archived"),
    ("not-in-this-firm", 404, "not in this firm's records"),
], ids=["internal", "archived", "not-in-this-firm"])
def test_a_new_schedule_for_a_client_the_run_would_not_prepare_is_refused(client_id, status, words):
    db = _db()
    assert words in _refused(lambda: _create(db, client_id=client_id), status)
    assert db.rows["scheduled_reports"] == []


def test_every_problem_of_the_schedule_is_named_at_once():
    sentence = _refused(lambda: _create(_db(), frequency="weekly", day_of_month=31), 422)
    assert "weekly" in sentence and "Day 31" in sentence


# ═══ Switching ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_schedule_is_switched_off_whatever_it_holds():
    db = _db([_schedule("s-1", report_type="gst_summary", is_active=True)])
    out = X.set_active(db, db, FIRM, X.get_schedule(db, FIRM, "s-1"), on=False)
    assert out["is_active"] is False and db.rows["scheduled_reports"][0]["is_active"] is False


@pytest.mark.parametrize("over, words", [
    ({"report_type": "gst_summary"}, "cannot be scheduled"),
    ({"client_id": None}, "names no client"),
    ({"client_id": ARCHIVED}, "archived"),
    ({"client_id": INTERNAL}, "the practice's own record"),
    ({"day_of_month": 31}, "Day 31 cannot be used"),
])
def test_a_schedule_the_run_would_not_prepare_is_not_switched_on_and_says_why(over, words):
    db = _db([_schedule("s-1", **over)])
    sentence = _refused(lambda: X.set_active(db, db, FIRM, X.get_schedule(db, FIRM, "s-1"), on=True), 409)
    assert sentence.startswith("This schedule cannot be switched on.") and words in sentence
    assert db.rows["scheduled_reports"][0]["is_active"] is False


def test_a_schedule_the_run_would_prepare_is_switched_on():
    db = _db([_schedule("s-1")])
    out = X.set_active(db, db, FIRM, X.get_schedule(db, FIRM, "s-1"), on=True)
    assert out["is_active"] is True and out["problem"] is None and db.rows["scheduled_reports"][0]["is_active"] is True


def test_a_schedule_of_another_firm_is_not_found():
    db = _db([{**_schedule("s-1"), "firm_id": OTHER_FIRM}])
    assert _refused(lambda: X.get_schedule(db, FIRM, "s-1"), 404) == X.NOT_FOUND


# ═══ Deleting ════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_schedule_that_has_prepared_a_report_is_kept_and_says_to_switch_it_off():
    db = _db([_schedule("s-1")], runs=[{"id": "r-1", "firm_id": FIRM, "schedule_id": "s-1"}])
    assert _refused(lambda: X.delete_schedule(db, db, FIRM, X.get_schedule(db, FIRM, "s-1")), 409) == X.KEPT_WITH_ITS_REPORTS
    assert [s["id"] for s in db.rows["scheduled_reports"]] == ["s-1"]


def test_a_delete_the_database_refuses_by_the_runs_key_says_the_same():
    class _Refusing:
        def table(self, name):
            raise RuntimeError('update or delete on table "scheduled_reports" violates foreign key constraint (23503)')

    db = _db([_schedule("s-1")])
    assert _refused(lambda: X.delete_schedule(db, _Refusing(), FIRM, X.get_schedule(db, FIRM, "s-1")), 409) == \
        X.KEPT_WITH_ITS_REPORTS


def test_a_schedule_that_has_prepared_nothing_is_deleted():
    db = _db([_schedule("s-1"), _schedule("s-2")], runs=[{"id": "r-1", "firm_id": FIRM, "schedule_id": "s-2"}])
    assert X.delete_schedule(db, db, FIRM, X.get_schedule(db, FIRM, "s-1")) == {"id": "s-1", "deleted": True}
    assert [s["id"] for s in db.rows["scheduled_reports"]] == ["s-2"]


# ═══ Listing ═════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_the_list_narrows_to_the_callers_clients_keeps_a_firm_row_and_says_why_one_is_not_prepared():
    db = _db([_schedule("old", report_type="gst_summary", created_at="2026-10-01T00:00:00+00:00"),
              _schedule("mine", created_at="2026-11-20T00:00:00+00:00"),
              _schedule("theirs", client_id=OTHER_CLIENT, created_at="2026-11-25T00:00:00+00:00"),
              _schedule("firm-row", client_id=None, created_at="2026-09-01T00:00:00+00:00"),
              {**_schedule("elsewhere"), "firm_id": OTHER_FIRM}])
    scoped = X.list_schedules(db, FIRM, allowed_client_ids={CLIENT})["schedules"]
    assert [s["id"] for s in scoped] == ["mine", "old", "firm-row"], "newest first, another client's left out"
    by_id = {s["id"]: s for s in scoped}
    assert by_id["mine"]["problem"] is None and by_id["mine"]["client_name"] == "Sharma"
    assert by_id["old"]["problem_code"] == "report_unavailable" and "cannot be scheduled" in by_id["old"]["problem"]
    assert by_id["firm-row"]["problem_code"] == "no_client" and by_id["firm-row"]["client_name"] is None
    everyone = X.list_schedules(db, FIRM, allowed_client_ids=None)["schedules"]
    assert [s["id"] for s in everyone] == ["theirs", "mine", "old", "firm-row"]
    assert X.list_schedules(db, FIRM, allowed_client_ids=set())["schedules"] == [s for s in scoped if s["id"] == "firm-row"]


def test_a_listed_schedule_for_a_client_the_run_would_not_prepare_says_so():
    db = _db([_schedule("s-1", client_id=ARCHIVED)])
    [row] = X.list_schedules(db, FIRM, allowed_client_ids=None)["schedules"]
    assert row["problem_code"] == "client_archived"


# ═══ The routes ══════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture()
def route(monkeypatch):
    import routers.scheduled_reports as route
    return route


def test_a_schedule_in_a_client_the_caller_does_not_reach_reads_as_one_that_does_not_exist(route, monkeypatch):
    import core.authz as authz
    real = str(uuid4())
    db = _db([_schedule(real)])
    monkeypatch.setattr(route.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(authz, "can_access_client", lambda user, client_id: client_id != CLIENT)
    answers = []
    for sid in (real, str(uuid4())):
        calls = (lambda s=sid: route.switch_schedule(s, route.ScheduleSwitchIn(is_active=False), current_user=ACTOR),
                 lambda s=sid: route.delete_schedule(s, current_user=ACTOR))
        for call in calls:
            with pytest.raises(HTTPException) as e:
                call()
            answers.append((e.value.status_code, e.value.detail))
    assert set(answers) == {(404, X.NOT_FOUND)}
    assert db.rows["scheduled_reports"][0]["is_active"] is False and len(db.rows["scheduled_reports"]) == 1


def test_a_new_schedule_for_a_client_the_caller_does_not_reach_is_refused_before_anything_is_read(route, monkeypatch):
    import core.authz as authz
    monkeypatch.setattr(route.db_provider, "service_db", lambda: pytest.fail("the database was read"))
    monkeypatch.setattr(authz, "can_access_client", lambda user, client_id: False)
    body = route.ScheduleIn(client_id=CLIENT, report_type="trial_balance", frequency="monthly", day_of_month=5,
                            recipients=["ca@firm.in"])
    with pytest.raises(HTTPException) as e:
        route.create_schedule(body, current_user=ACTOR)
    assert e.value.status_code == 404


def test_the_routes_make_switch_and_delete_through_the_api(route, monkeypatch):
    import core.authz as authz
    db = _db()
    monkeypatch.setattr(route.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(route.db_provider, "privileged_for", lambda d: db)
    monkeypatch.setattr(authz, "can_access_client", lambda user, client_id: True)
    body = route.ScheduleIn(client_id=CLIENT, report_type="cash_flow", frequency="quarterly", day_of_month=10,
                            recipients=["ca@firm.in"])
    made = route.create_schedule(body, current_user=ACTOR)["data"]
    sid = made["id"]
    assert route.list_schedules(current_user=ACTOR)["data"]["schedules"][0]["id"] == sid
    assert route.switch_schedule(sid, route.ScheduleSwitchIn(is_active=False), current_user=ACTOR)["data"]["is_active"] is False
    with pytest.raises(HTTPException) as e:
        route.create_schedule(route.ScheduleIn(**{**body.model_dump(), "recipients": ["stranger@else.in"]}),
                              current_user=ACTOR)
    assert e.value.status_code == 422 and "stranger@else.in" in e.value.detail
    assert route.delete_schedule(sid, current_user=ACTOR)["data"] == {"id": sid, "deleted": True}
    assert db.rows["scheduled_reports"] == []


# ═══ Who is recorded ═════════════════════════════════════════════════════════════════════════════════════════════════

def _writes(tree: ast.AST) -> list[tuple[str, str]]:
    """(the name the chain starts from, the verb) for every `<name>.table(...).<insert|update|delete|upsert>(...)`."""
    out = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("insert", "update", "delete", "upsert")):
            base = node.func.value
            if isinstance(base, ast.Call) and isinstance(base.func, ast.Attribute) and base.func.attr == "table":
                root = base.func.value
                out.append((root.id if isinstance(root, ast.Name) else ast.unparse(root), node.func.attr))
    return out


def test_every_write_of_the_service_goes_through_the_client_handed_in_for_writing():
    writes = _writes(ast.parse((API / "services/scheduled_report_schedule_service.py").read_text(encoding="utf-8")))
    assert sorted(v for _, v in writes) == ["delete", "insert", "update"]
    assert {root for root, _ in writes} == {"write_db"}


def test_the_routes_hand_the_service_the_privileged_client_labelled_with_the_person():
    tree = ast.parse((API / "routers/scheduled_reports.py").read_text(encoding="utf-8"))
    for name, fn in (("create_schedule", "create_schedule"), ("switch_schedule", "set_active"),
                     ("delete_schedule", "delete_schedule")):
        route_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        call = next(n for n in ast.walk(route_fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == fn and getattr(n.func.value, "id", "") == "schedules")
        assert ast.unparse(call.args[1]) == "db_provider.privileged_for(db_provider.service_db())", name

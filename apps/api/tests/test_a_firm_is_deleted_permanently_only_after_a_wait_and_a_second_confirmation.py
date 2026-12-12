"""A firm is deleted permanently only after it was asked for, waited 24 hours, and was confirmed again (POST-B-350:
`services/platform_purge_request_service.py`, `routers/platform.py`).

THE RULES UNDER TEST (the owner's decisions of 30 November and 3 December 2026)
    * A request needs the firm's own name typed, checked by the server: another name, or the right name in another case, is refused
      and nothing is written. Spaces around the name do not matter. One request waits for a firm at a time.
    * A request waits 24 hours; before then a confirmation is refused and says, in IST, when it may be made.
    * A confirmation needs the name typed again; once a second platform administrator exists, the administrator who asked may not
      confirm, and with one administrator that one may.
    * A first confirmation SCHEDULES the delete thirty minutes on (POST-A-701): nothing is prepared or started, the request may still
      be cancelled, and the router is told (it mails the firm's people and sets a timer). Once the thirty minutes are up, `begin` CLAIMS
      the request (`running`), prepares the delete once (the router reads the sign-ins and marks the people) and starts it once
      (POST-A-700); a preparation that fails gives the request back, waiting, and the failure goes to the caller. Most tests below
      confirm and then begin at once (`_confirm`), the timer's work done by hand; the window's own tests confirm alone.
    * A delete that ends records `wiped` with what was removed. One that stops before removing anything goes back to waiting and
      says so; one that stops part-way is `failed`, says how far it got, and is carried on by confirming again with the name typed,
      with no second wait and no second preparation. A running delete with no step for two minutes may be carried on the same way;
      one still running may not be confirmed or cancelled.
    * A cancel records who and when; a cancelled or carried-out request cannot be cancelled or confirmed.
    * Only the confirmation route and the timer it sets set the steps going, and the immediate delete route is gone.
"""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services import platform_purge_request_service as X
from tests._schema_checked_db import SchemaCheckedDB

API = Path(__file__).resolve().parents[1]
FIRM = {"id": "79200000-0000-0000-0000-000000000001", "name": "Acme & Co"}
ASKER = {"auth_user_id": "adm-1", "email": "owner@platform.in"}
OTHER = {"auth_user_id": "adm-2", "email": "second@platform.in"}
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)


def _db(admins=("adm-1",)) -> SchemaCheckedDB:
    return SchemaCheckedDB({"platform_purge_requests": [], "platform_admins": [{"auth_user_id": a} for a in admins]})


def _ask(db, now=NOW, name="Acme & Co", who=ASKER) -> dict:
    made = X.request(db, FIRM, admin=who, typed_name=name, now=now)
    db.rows["platform_purge_requests"][-1]["id"] = "req-1"
    return made


def _refused(fn, status) -> str:
    with pytest.raises(X.PurgeRefused) as e:
        fn()
    assert e.value.status_code == status, e.value.sentence
    return e.value.sentence


class _Purge:
    """The router's two halves, recorded: `prepare` marks the people, `start` sets the steps going."""

    def __init__(self, fail=False):
        self.prepared, self.started, self.scheduled_rows, self.fail = [], [], [], fail

    def scheduled(self, row):
        self.scheduled_rows.append(row["id"])

    def prepare(self, row):
        self.prepared.append(row["target_firm_id"])
        if self.fail:
            raise RuntimeError("the people could not be marked")
        return ["person-1"]

    def start(self, row, marked, resume):
        self.started.append((row["target_firm_id"], marked, resume))

    @property
    def calls(self):
        return self.started


def _confirm_only(db, purge, *, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=24)) -> dict:
    return X.confirm(db, "req-1", admin=admin, typed_name=name, now=now, prepare=purge.prepare, start=purge.start,
                     scheduled=purge.scheduled)


def _confirm(db, purge, *, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=24)) -> dict:
    """Confirm, and when that schedules the delete, begin it thirty minutes on: the router's timer, done by hand."""
    out = _confirm_only(db, purge, admin=admin, name=name, now=now)
    if out.get("scheduled"):
        return X.begin(db, "req-1", now=now + X.ERASE_WINDOW, prepare=purge.prepare, start=purge.start)
    return out


# ═══ Asking ═══════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_request_waits_a_day_and_deletes_nothing():
    db = _db()
    made = _ask(db, name="  Acme & Co ")
    [row] = db.rows["platform_purge_requests"]
    assert row["status"] == "waiting" and row["requested_by_auth_id"] == "adm-1" and row["target_firm_id"] == FIRM["id"]
    assert datetime.fromisoformat(row["wipe_after"]) - datetime.fromisoformat(row["requested_at"]) == timedelta(hours=24)
    assert made["can_confirm_now"] is False and made["wipe_after_words"] == "4 December 2026, 14:30 IST"


@pytest.mark.parametrize("typed", ["Acme and Co", "acme & co", "", "Acme"])
def test_a_request_with_any_other_name_is_refused_and_writes_nothing(typed):
    db = _db()
    assert _refused(lambda: _ask(db, name=typed), 422) == X.NAME_MISMATCH
    assert db.rows["platform_purge_requests"] == []


def test_one_request_waits_for_a_firm_at_a_time():
    db = _db()
    _ask(db)
    assert _refused(lambda: _ask(db), 409) == X.ONE_WAITING
    assert len(db.rows["platform_purge_requests"]) == 1


# ═══ Confirming ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_confirmation_inside_the_wait_is_refused_and_says_when_in_ist():
    db, purge = _db(), _Purge()
    _ask(db)
    sentence = _refused(lambda: _confirm(db, purge, now=NOW + timedelta(hours=23, minutes=59)), 409)
    assert "4 December 2026, 14:30 IST" in sentence and "Nothing has been deleted" in sentence
    assert purge.calls == [] and db.rows["platform_purge_requests"][0]["status"] == "waiting"


def test_after_the_wait_the_name_is_asked_again():
    db, purge = _db(), _Purge()
    _ask(db)
    assert _refused(lambda: _confirm(db, purge, admin=ASKER, name="Acme", now=NOW + timedelta(hours=24)), 422) == X.NAME_MISMATCH
    assert purge.calls == []


def test_with_two_administrators_the_one_who_asked_may_not_confirm_and_the_other_may():
    db, purge = _db(admins=("adm-1", "adm-2")), _Purge()
    _ask(db)
    later = NOW + timedelta(hours=25)
    assert _refused(lambda: _confirm(db, purge, admin=ASKER, name="Acme & Co", now=later), 403) == X.SAME_ADMIN
    assert purge.calls == []
    out = _confirm(db, purge, admin=OTHER, name="Acme & Co", now=later)
    assert purge.prepared == [FIRM["id"]] and purge.started == [(FIRM["id"], ["person-1"], False)]
    assert out["status"] == "running" and out["started"] is True and out["under_way"] is True
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "running" and row["confirmed_by_auth_id"] == "adm-2"
    X.finished(db, "req-1", outcome={"clients_deleted": 3, "users_deleted": 2})
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "wiped" and row["outcome"]["clients_deleted"] == 3


def test_with_one_administrator_that_one_confirms_after_the_wait():
    db, purge = _db(), _Purge()
    _ask(db)
    out = _confirm(db, purge, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=24))
    assert out["status"] == "running" and purge.started == [(FIRM["id"], ["person-1"], False)]


def test_a_preparation_that_fails_gives_the_request_back_and_the_failure_goes_to_the_caller():
    db, purge = _db(), _Purge(fail=True)
    _ask(db)
    with pytest.raises(RuntimeError):
        _confirm(db, purge, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=24))
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "waiting" and row["confirmed_at"] is None and row["confirmed_by_auth_id"] is None
    assert purge.started == [], "the steps were set going although the people could not be marked"


# ═══ Running, stopping and carrying on (POST-A-700) ═══════════════════════════════════════════════════════════════════

def _running(db, purge, now=NOW + timedelta(hours=24)) -> None:
    _ask(db)
    _confirm(db, purge, now=now)


def test_a_running_delete_is_neither_confirmed_again_nor_cancelled():
    db, purge = _db(), _Purge()
    _running(db, purge)
    assert _refused(lambda: _confirm(db, purge, now=NOW + timedelta(hours=24, minutes=1)), 409) == X.UNDER_WAY
    _refused(lambda: X.cancel(db, "req-1", admin=ASKER, now=NOW + timedelta(hours=24, minutes=1)), 409)
    assert len(purge.started) == 1


def test_a_delete_that_stopped_before_removing_anything_goes_back_to_waiting_and_says_so():
    db, purge = _db(), _Purge()
    _running(db, purge)
    said = X.stopped(db, "req-1", deleted_any=False, progress={"steps_done": 3, "steps_total": 400})
    row = db.rows["platform_purge_requests"][0]
    assert said == X.NOTHING_DELETED and row["status"] == "waiting" and row["failure"] == X.NOTHING_DELETED
    assert row["confirmed_at"] is None
    listed = X.list_requests(db, now=NOW + timedelta(hours=25))["open"][0]
    assert listed["can_confirm_now"] is True and X.NOTHING_DELETED in listed["state_words"]
    _confirm(db, purge, now=NOW + timedelta(hours=25))   # confirmed again: prepared and started afresh
    assert [r for _, _, r in purge.started] == [False, False] and len(purge.prepared) == 2
    assert db.rows["platform_purge_requests"][0]["failure"] is None


def test_a_delete_that_stopped_part_way_says_how_far_and_is_carried_on_with_the_name_typed():
    db, purge = _db(admins=("adm-1", "adm-2")), _Purge()
    _ask(db)
    _confirm(db, purge, admin=OTHER)
    said = X.stopped(db, "req-1", deleted_any=True, progress={"steps_done": 120, "steps_total": 400, "rows_deleted": 123456})
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "failed" and row["failure"] == said
    assert "120 of 400 steps" in said and "1,23,456 rows" in said and "Carry on with the delete" in said
    listed = X.list_requests(db, now=NOW + timedelta(hours=24, minutes=5))["open"][0]
    assert listed["can_carry_on"] is True and listed["can_confirm_now"] is False and listed["state_words"] == said
    assert _refused(lambda: _confirm(db, purge, admin=ASKER, name="Acme", now=NOW + timedelta(hours=24, minutes=5)), 422) == \
        X.NAME_MISMATCH
    out = _confirm(db, purge, admin=ASKER, now=NOW + timedelta(hours=24, minutes=5))    # the asker may carry it on
    assert out["status"] == "running" and purge.started[-1] == (FIRM["id"], None, True) and len(purge.prepared) == 1
    row = db.rows["platform_purge_requests"][0]
    assert row["confirmed_by_auth_id"] == "adm-2", "carrying on does not rewrite who confirmed the delete"


def test_a_running_delete_with_no_step_for_two_minutes_may_be_carried_on():
    db, purge = _db(), _Purge()
    _running(db, purge)
    db.rows["platform_purge_requests"][0]["progress"] = {"steps_done": 50, "steps_total": 400}
    # The delete began thirty minutes after the confirmation (the window), so its clock starts at 24 hours and 30 minutes.
    fresh = X.list_requests(db, now=NOW + timedelta(hours=24, minutes=31))["open"][0]
    assert fresh["under_way"] is True and fresh["can_carry_on"] is False and fresh["state_words"] == "Deleting: 50 of 400 steps done."
    stale = X.list_requests(db, now=NOW + timedelta(hours=24, minutes=33))["open"][0]
    assert stale["under_way"] is False and stale["can_carry_on"] is True and "no step for over two minutes" in stale["state_words"]
    out = _confirm(db, purge, now=NOW + timedelta(hours=24, minutes=33))
    assert out["status"] == "running" and purge.started[-1][2] is True


def test_a_carried_out_request_cannot_be_confirmed_or_cancelled_again():
    db, purge = _db(), _Purge()
    _ask(db)
    _confirm(db, purge, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=24))
    X.finished(db, "req-1", outcome={})
    _refused(lambda: _confirm(db, purge, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=25)), 409)
    _refused(lambda: X.cancel(db, "req-1", admin=ASKER, now=NOW + timedelta(hours=25)), 409)
    assert len(purge.started) == 1, "the delete was started once"


# ═══ Cancelling and listing ═══════════════════════════════════════════════════════════════════════════════════════════

def test_a_cancel_records_who_and_when_and_a_cancelled_request_is_not_confirmed():
    db, purge = _db(), _Purge()
    _ask(db)
    out = X.cancel(db, "req-1", admin=OTHER, now=NOW + timedelta(hours=1))
    row = db.rows["platform_purge_requests"][0]
    assert out["status"] == "cancelled" and row["cancelled_by_auth_id"] == "adm-2" and row["cancelled_at"]
    _refused(lambda: _confirm(db, purge, admin=ASKER, name="Acme & Co", now=NOW + timedelta(hours=25)), 409)
    assert purge.calls == []
    _ask(db)                                             # a cancelled request does not block the next one


def test_the_list_says_which_may_be_confirmed_now():
    db = _db()
    _ask(db)
    early = X.list_requests(db, now=NOW + timedelta(hours=1))
    late = X.list_requests(db, now=NOW + timedelta(hours=24))
    assert [r["can_confirm_now"] for r in early["open"]] == [False]
    assert [r["can_confirm_now"] for r in late["open"]] == [True]
    assert X.get(db, "req-1")["firm_name"] == "Acme & Co"
    _refused(lambda: X.get(db, "nope"), 404)


def test_the_wait_is_the_one_migration_792_holds():
    sql = (API / "migrations" / "792_a_firm_is_deleted_permanently_only_after_a_wait_and_a_second_confirmation.sql").read_text()
    assert "wipe_after >= requested_at + interval '24 hours'" in sql and X.WAIT == timedelta(hours=24)


# ═══ The routes ══════════════════════════════════════════════════════════════════════════════════════════════════════

def _callers(name: str) -> set[str]:
    tree = ast.parse((API / "routers" / "platform.py").read_text(encoding="utf-8"))
    return {fn.name for fn in tree.body if isinstance(fn, ast.FunctionDef)
            and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == name for c in ast.walk(fn))}


def test_only_the_confirmation_route_sets_the_steps_going_and_the_immediate_delete_is_gone():
    import routers.platform as plat
    paths = {(sorted(r.methods)[0], r.path) for r in plat.router.routes}
    assert ("DELETE", "/api/platform/firms/{firm_id}/permanent") not in paths
    # The confirmation route (a carry-on after a stop) and the timer that begins a confirmed delete once its thirty minutes are up.
    assert _callers("_carry_out") == {"confirm_purge_request", "_wait_then_begin"}
    assert _callers("_purge_steps") == {"_purge", "_carry_out"}
    assert _callers("_purge") == set(), "no route deletes a firm in place"
    src = (API / "routers" / "platform.py").read_text(encoding="utf-8")
    assert '"platform_purge_firm_step"' in src and '"platform_purge_firm"' not in src, "the one-call purge is no longer called"


def test_the_three_writing_routes_ask_for_a_fresh_code_and_the_list_for_the_second_factor():
    tree = ast.parse((API / "routers" / "platform.py").read_text(encoding="utf-8"))
    deps = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        for d in fn.args.defaults + fn.args.kw_defaults:
            if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "Depends" and d.args:
                deps[fn.name] = getattr(d.args[0], "id", "")
    assert deps["request_purge"] == deps["cancel_purge_request"] == deps["confirm_purge_request"] == "require_platform_admin_mfa"
    assert deps["list_purge_requests"] == "require_platform_admin"


# ═══ The thirty minutes after a confirmation (POST-A-701) ═════════════════════════════════════════════════════════════════

def test_a_first_confirmation_schedules_the_delete_thirty_minutes_on_and_prepares_nothing():
    db, purge = _db(), _Purge()
    _ask(db)
    out = _confirm_only(db, purge, now=NOW + timedelta(hours=24))
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "scheduled" and row["confirmed_by_auth_id"] == "adm-1"
    assert datetime.fromisoformat(row["erase_after"]) - datetime.fromisoformat(row["confirmed_at"]) == timedelta(minutes=30)
    assert purge.scheduled_rows == ["req-1"] and purge.prepared == [] and purge.started == [], "nothing begins inside the window"
    assert out["scheduled"] is True and out["can_cancel"] is True and out["can_begin_now"] is False
    assert out["erase_after_words"] == "4 December 2026, 15:00 IST" and "unless it is cancelled" in out["state_words"]


def test_a_scheduled_delete_can_be_cancelled_in_its_thirty_minutes_and_the_confirmation_stays_on_the_record():
    db, purge = _db(), _Purge()
    _ask(db)
    _confirm_only(db, purge, now=NOW + timedelta(hours=24))
    out = X.cancel(db, "req-1", admin=OTHER, now=NOW + timedelta(hours=24, minutes=10))
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "cancelled" and row["cancelled_by_auth_id"] == "adm-2" and row["confirmed_by_auth_id"] == "adm-1"
    assert out["state_words"] == "Cancelled."
    assert _refused(lambda: X.begin(db, "req-1", now=NOW + timedelta(hours=25), prepare=purge.prepare, start=purge.start), 409)
    assert purge.started == [] and purge.prepared == [], "a cancelled delete never begins"


def test_a_scheduled_delete_does_not_begin_early_and_a_confirmation_inside_the_window_says_when_it_will():
    db, purge = _db(), _Purge()
    _ask(db)
    _confirm_only(db, purge, now=NOW + timedelta(hours=24))
    assert _refused(lambda: X.begin(db, "req-1", now=NOW + timedelta(hours=24, minutes=29), prepare=purge.prepare,
                                    start=purge.start), 409)
    sentence = _refused(lambda: _confirm_only(db, purge, now=NOW + timedelta(hours=24, minutes=5)), 409)
    assert "4 December 2026, 15:00 IST" in sentence and "can still be cancelled" in sentence
    assert purge.started == []


def test_once_due_the_timer_begins_it_and_a_confirmation_after_a_restart_begins_it_with_the_name_typed():
    db, purge = _db(), _Purge()
    _ask(db)
    _confirm_only(db, purge, now=NOW + timedelta(hours=24))
    late = NOW + timedelta(hours=24, minutes=45)
    listed = X.list_requests(db, now=late)["open"][0]
    assert listed["can_begin_now"] is True and "not begun yet" in listed["state_words"]
    assert _refused(lambda: _confirm_only(db, purge, name="Acme", now=late), 422) == X.NAME_MISMATCH
    out = _confirm_only(db, purge, now=late)
    assert out["status"] == "running" and purge.prepared == [FIRM["id"]] and purge.started == [(FIRM["id"], ["person-1"], False)]


def test_a_preparation_that_fails_at_the_begin_gives_the_request_back_unconfirmed():
    db, purge = _db(), _Purge(fail=True)
    _ask(db)
    _confirm_only(db, purge, now=NOW + timedelta(hours=24))
    with pytest.raises(RuntimeError):
        X.begin(db, "req-1", now=NOW + timedelta(hours=24, minutes=30), prepare=purge.prepare, start=purge.start)
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "waiting" and row["confirmed_at"] is None and row["erase_after"] is None and row["sign_ins"] is None
    assert purge.started == []

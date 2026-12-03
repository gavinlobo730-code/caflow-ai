"""A firm is deleted permanently only after it was asked for, waited 24 hours, and was confirmed again (POST-B-350:
`services/platform_purge_request_service.py`, `routers/platform.py`).

THE RULES UNDER TEST (the owner's decisions of 30 November and 3 December 2026)
    * A request needs the firm's own name typed, checked by the server: another name, or the right name in another case, is refused
      and nothing is written. Spaces around the name do not matter. One request waits for a firm at a time.
    * A request waits 24 hours; before then a confirmation is refused and says, in IST, when it may be made.
    * A confirmation needs the name typed again; once a second platform administrator exists, the administrator who asked may not
      confirm, and with one administrator that one may.
    * A confirmation calls the purge exactly once with the firm, and only then is the request marked carried out, with what was
      removed. A purge that fails leaves the request waiting (the purge is one transaction, so the firm is whole) and the failure goes
      to the caller.
    * A cancel records who and when; a cancelled or carried-out request cannot be cancelled or confirmed.
    * Nothing outside the confirmation route calls the purge, and the immediate delete route is gone.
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
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, firm_id):
        self.calls.append(firm_id)
        if self.fail:
            raise RuntimeError("the purge function failed")
        return {"firm_id": firm_id, "clients_deleted": 3, "users_deleted": 2}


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
    sentence = _refused(lambda: X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=NOW + timedelta(hours=23, minutes=59),
                                          purge=purge), 409)
    assert "4 December 2026, 14:30 IST" in sentence and "Nothing has been deleted" in sentence
    assert purge.calls == [] and db.rows["platform_purge_requests"][0]["status"] == "waiting"


def test_after_the_wait_the_name_is_asked_again():
    db, purge = _db(), _Purge()
    _ask(db)
    assert _refused(lambda: X.confirm(db, "req-1", admin=ASKER, typed_name="Acme", now=NOW + timedelta(hours=24),
                                      purge=purge), 422) == X.NAME_MISMATCH
    assert purge.calls == []


def test_with_two_administrators_the_one_who_asked_may_not_confirm_and_the_other_may():
    db, purge = _db(admins=("adm-1", "adm-2")), _Purge()
    _ask(db)
    later = NOW + timedelta(hours=25)
    assert _refused(lambda: X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=later, purge=purge), 403) == X.SAME_ADMIN
    assert purge.calls == []
    out = X.confirm(db, "req-1", admin=OTHER, typed_name="Acme & Co", now=later, purge=purge)
    assert purge.calls == [FIRM["id"]] and out["status"] == "wiped" and out["removed"]["users_deleted"] == 2
    row = db.rows["platform_purge_requests"][0]
    assert row["status"] == "wiped" and row["confirmed_by_auth_id"] == "adm-2" and row["outcome"]["clients_deleted"] == 3


def test_with_one_administrator_that_one_confirms_after_the_wait():
    db, purge = _db(), _Purge()
    _ask(db)
    out = X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=NOW + timedelta(hours=24), purge=purge)
    assert out["status"] == "wiped" and purge.calls == [FIRM["id"]]


def test_a_purge_that_fails_leaves_the_request_waiting_and_the_failure_goes_to_the_caller():
    db, purge = _db(), _Purge(fail=True)
    _ask(db)
    with pytest.raises(RuntimeError):
        X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=NOW + timedelta(hours=24), purge=purge)
    assert db.rows["platform_purge_requests"][0]["status"] == "waiting"


def test_a_carried_out_request_cannot_be_confirmed_or_cancelled_again():
    db, purge = _db(), _Purge()
    _ask(db)
    X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=NOW + timedelta(hours=24), purge=purge)
    _refused(lambda: X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=NOW + timedelta(hours=25), purge=purge), 409)
    _refused(lambda: X.cancel(db, "req-1", admin=ASKER, now=NOW + timedelta(hours=25)), 409)
    assert purge.calls == [FIRM["id"]], "the purge ran once"


# ═══ Cancelling and listing ═══════════════════════════════════════════════════════════════════════════════════════════

def test_a_cancel_records_who_and_when_and_a_cancelled_request_is_not_confirmed():
    db, purge = _db(), _Purge()
    _ask(db)
    out = X.cancel(db, "req-1", admin=OTHER, now=NOW + timedelta(hours=1))
    row = db.rows["platform_purge_requests"][0]
    assert out["status"] == "cancelled" and row["cancelled_by_auth_id"] == "adm-2" and row["cancelled_at"]
    _refused(lambda: X.confirm(db, "req-1", admin=ASKER, typed_name="Acme & Co", now=NOW + timedelta(hours=25), purge=purge), 409)
    assert purge.calls == []
    _ask(db)                                             # a cancelled request does not block the next one


def test_the_list_says_which_may_be_confirmed_now():
    db = _db()
    _ask(db)
    early = X.list_requests(db, now=NOW + timedelta(hours=1))
    late = X.list_requests(db, now=NOW + timedelta(hours=24))
    assert [r["can_confirm_now"] for r in early["waiting"]] == [False]
    assert [r["can_confirm_now"] for r in late["waiting"]] == [True]
    assert X.get(db, "req-1")["firm_name"] == "Acme & Co"
    _refused(lambda: X.get(db, "nope"), 404)


def test_the_wait_is_the_one_migration_792_holds():
    sql = (API / "migrations" / "792_a_firm_is_deleted_permanently_only_after_a_wait_and_a_second_confirmation.sql").read_text()
    assert "wipe_after >= requested_at + interval '24 hours'" in sql and X.WAIT == timedelta(hours=24)


# ═══ The routes ══════════════════════════════════════════════════════════════════════════════════════════════════════

def test_only_the_confirmation_route_calls_the_purge_and_the_immediate_delete_is_gone():
    import routers.platform as plat
    paths = {(sorted(r.methods)[0], r.path) for r in plat.router.routes}
    assert ("DELETE", "/api/platform/firms/{firm_id}/permanent") not in paths
    callers = set()
    tree = ast.parse((API / "routers" / "platform.py").read_text(encoding="utf-8"))
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        if any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_purge" for c in ast.walk(fn)):
            callers.add(fn.name)
    assert callers == {"confirm_purge_request"}


def test_the_three_writing_routes_ask_for_a_fresh_code_and_the_list_for_the_second_factor():
    tree = ast.parse((API / "routers" / "platform.py").read_text(encoding="utf-8"))
    deps = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        for d in fn.args.defaults + fn.args.kw_defaults:
            if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "Depends" and d.args:
                deps[fn.name] = getattr(d.args[0], "id", "")
    assert deps["request_purge"] == deps["cancel_purge_request"] == deps["confirm_purge_request"] == "require_platform_admin_mfa"
    assert deps["list_purge_requests"] == "require_platform_admin"

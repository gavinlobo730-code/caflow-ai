"""A forgotten year-lock PIN is reset by whoever may lock a year, with a fresh authenticator code and a typed reason (POST-B-335).

WHAT WAS WRONG
    Migration 480 moved the PIN into `firm_lock_pins` as a hash nobody signed in can read, so the old way out of a forgotten PIN (a
    Partner clearing `firms.lock_pin` from the browser) is refused by design, and no route changed or cleared it: a firm that forgot
    its PIN could lock and unlock no year. The owner decided on 29-11-2026: any Partner may reset it after entering their
    authenticator code and typing a reason; the reset is its own audit event and the other Partners are told; the PIN is never shown.

WHAT THIS HOLDS
    * The route asks the permission that locks a year (accounting approve) and an authenticator code entered in the last five
      minutes, refusing a stale one with the sentence the browser recognises, and a session with no second factor in words.
    * The reset removes the stored hash and nothing else: locked years stay locked, the next lock sets a new PIN as the first one did,
      and no response or record carries the PIN or anything made from it.
    * A reason of a few words is required; a firm with no PIN is told there is nothing to reset.
    * One audit event, `year_lock_pin_reset`, carrying the reason; one in-product notice to every OTHER active Partner of the firm,
      and none to the person who reset it, to a Manager or to another firm's Partner.
"""
from __future__ import annotations

import inspect
import time

import pytest
from fastapi import HTTPException

from core import auth_time
from core.auth import require_a_fresh_authenticator_code
from domain.firm import lock_pin
from routers import accounting as acct
from services import year_lock_service as yls
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, OTHER_FIRM = "FIRM-RESET", "FIRM-ELSEWHERE"
PIN = "Tr0ub4dor&3"
ACTOR_AUTH, ACTOR_USER = "auth-partner-1", "user-partner-1"
REASON = "Nobody who set it is with the firm any more"


def _setup(monkeypatch, *, pin=PIN, locked=("2024-25",)):
    monkeypatch.setattr(lock_pin, "ITERATIONS", 1_000)
    db = FakeDB()
    wire_e2e(monkeypatch, db, [yls])
    events: list[dict] = []
    monkeypatch.setattr(yls, "log_event", lambda *a, **k: events.append({"args": a, **k}))
    db.seed("firms", {"id": FIRM, "locked_financial_years": list(locked), "lock_pin": None})
    if pin is not None:
        db.seed("firm_lock_pins", {"firm_id": FIRM, "pin_hash": lock_pin.hash_pin(pin)})
    for uid, firm, role, active in ((ACTOR_USER, FIRM, "Partner", True), ("user-partner-2", FIRM, "Partner", True),
                                    ("user-partner-3", FIRM, "Partner", True), ("user-partner-gone", FIRM, "Partner", False),
                                    ("user-manager", FIRM, "Manager", True), ("user-elsewhere", OTHER_FIRM, "Partner", True)):
        db.seed("users", {"id": uid, "firm_id": firm, "role": role, "is_active": active})
    return db, events


def _reset(db, reason=REASON):
    return yls.reset_pin(db, FIRM, reason, actor_id=ACTOR_AUTH, actor_user_id=ACTOR_USER,
                         actor_email="p1@firm.test", actor_name="Partner One")


def test_the_reset_removes_the_hash_and_unlocks_nothing(monkeypatch):
    db, _ = _setup(monkeypatch)
    out = _reset(db)
    assert out == {"pin_set": False, "partners_told": 2}
    assert db.rows("firm_lock_pins") == []
    assert db.rows("firms")[0]["locked_financial_years"] == ["2024-25"], "clearing the PIN unlocks nothing"
    assert yls.get_state(db, FIRM)["pin_set"] is False


def test_the_next_lock_sets_a_new_pin_as_the_first_one_did(monkeypatch):
    db, _ = _setup(monkeypatch)
    _reset(db)
    state = yls.set_lock(db, FIRM, "2025-26", True, pin="N3w-pin!", actor_id=ACTOR_AUTH, actor_email="p1@firm.test")
    assert state["pin_set"] is True and "2025-26" in state["locked_financial_years"]
    assert lock_pin.verify("N3w-pin!", db.rows("firm_lock_pins")[0]["pin_hash"]).ok
    assert not lock_pin.verify(PIN, db.rows("firm_lock_pins")[0]["pin_hash"]).ok


def test_the_reset_is_its_own_audit_event_with_the_reason_and_never_the_pin(monkeypatch):
    db, events = _setup(monkeypatch)
    _reset(db)
    (event,) = events
    assert event["args"][3] == "year_lock_pin_reset" and event["actor_id"] == ACTOR_AUTH
    assert event["new_data"] == {"reason": REASON}
    assert PIN not in repr(event)


def test_every_other_active_partner_of_the_firm_is_told_and_nobody_else(monkeypatch):
    db, _ = _setup(monkeypatch)
    _reset(db)
    told = sorted(n["user_id"] for n in db.rows("notifications"))
    assert told == ["user-partner-2", "user-partner-3"]
    for n in db.rows("notifications"):
        assert n["firm_id"] == FIRM and n["type"] == "status_changed" and n["metadata"] == {"kind": "year_lock_pin_reset"}
        assert "Partner One" in n["body"] and REASON in n["body"] and PIN not in n["body"]


@pytest.mark.parametrize("reason", ["", "   ", "forgot"])
def test_a_reason_of_a_few_words_is_required(monkeypatch, reason):
    db, events = _setup(monkeypatch)
    with pytest.raises(HTTPException) as e:
        _reset(db, reason)
    assert e.value.status_code == 422
    assert len(db.rows("firm_lock_pins")) == 1 and events == []


def test_a_firm_with_no_pin_is_told_there_is_nothing_to_reset(monkeypatch):
    db, events = _setup(monkeypatch, pin=None)
    with pytest.raises(HTTPException) as e:
        _reset(db)
    assert e.value.status_code == 409 and "nothing to reset" in e.value.detail
    assert events == [] and db.rows("notifications") == []


# ── the door ────────────────────────────────────────────────────────────────────

def test_the_route_asks_the_permission_that_locks_a_year_and_a_fresh_code():
    sig = inspect.signature(acct.reset_year_lock_pin)
    dep = sig.parameters["current_user"].default.dependency
    assert dep.__name__ == "rbac_accounting_approve"
    assert inspect.signature(acct.set_year_lock).parameters["current_user"].default.dependency.__name__ == dep.__name__, \
        "who may reset is who may lock"
    assert "require_a_fresh_authenticator_code(current_user)" in inspect.getsource(acct.reset_year_lock_pin)


def test_a_stale_code_is_refused_with_the_sentence_the_browser_recognises():
    stale = {"aal": "aal2", "last_authenticator_code_at": time.time() - 3600}
    with pytest.raises(HTTPException) as e:
        require_a_fresh_authenticator_code(stale)
    assert e.value.status_code == 403 and e.value.detail == auth_time.FRESH_CODE_SENTENCE
    require_a_fresh_authenticator_code({"aal": "aal2", "last_authenticator_code_at": time.time() - 30})


def test_a_session_with_no_second_factor_is_told_to_set_one_up():
    with pytest.raises(HTTPException) as e:
        require_a_fresh_authenticator_code({"aal": "aal1", "last_authenticator_code_at": None})
    assert e.value.status_code == 403 and "Settings → Security" in e.value.detail

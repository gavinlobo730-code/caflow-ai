"""A door that read payroll under the caller's own sign-in, held to the same rule (migration 485).

Migration 485 shows payroll rows to a person only when they hold `payroll:read`, and shows everyone else NOTHING and no
error. A door that reads payroll for such a person must refuse or say it could not look; it must never report an
empty answer as a true one.

  * THE FILING WALK-THROUGHS were the second door here: the PF and ESI ones read payroll. They were retired on
    17-12-2026 (POST-A-476), and the rule they were held to (a walk-through is offered and built only for a person the
    per-person grid lets read its module) is held for the GST and income-tax walk-throughs in
    test_filing_demo_framework.py.
  * THE BANK-ACCOUNT DELETE CHECK. It asks whether a payroll run was paid from the account. Read through the caller's
    sign-in, an Executive would get an empty answer and the account would be offered for deletion although it paid
    payroll. The one fact is read through the service client, scoped to the firm.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services.banking import bank_account_desk
from tests import seams
from core.auth import get_current_user
from main import app
from tests.e2e_harness import FakeDB

FIRM = "FIRM-A"
CLIENT = "CLI"
client = TestClient(app)


def _as(role: str, overrides=None):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": f"{role}-1", "role": role, "firm_id": FIRM, "permission_overrides": overrides or {}}


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)


# ── the bank-account delete check ────────────────────────────────────────────

def _bank_db() -> FakeDB:
    """What the CALLER's sign-in sees: the bank account, and no payroll rows (row security filtered them)."""
    db = FakeDB()
    db.seed("bank_accounts", {"id": "A1", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": None})
    return db


def _service_db_with_a_run() -> FakeDB:
    db = FakeDB()
    db.seed("payroll_runs", {"id": "PR1", "firm_id": FIRM, "client_id": CLIENT, "paid_from_account_id": "A1"})
    db.seed("payroll_runs", {"id": "PR2", "firm_id": "FIRM-B", "client_id": "X", "paid_from_account_id": "A1"})
    return db


def test_an_account_that_paid_payroll_is_blocked_even_when_the_caller_cannot_see_the_run(monkeypatch):
    seams.put(monkeypatch, "banking", "_service_db", lambda: _service_db_with_a_run())
    blockers, _latest = bank_account_desk._delete_blockers(_bank_db(), FIRM, CLIENT, [{"id": "A1", "coa_account_id": None}])
    assert any("payroll" in reason for reason in blockers["A1"]), blockers


def test_the_negative_control_the_callers_own_sign_in_alone_says_deletable(monkeypatch):
    """Without the service read the probe sees nothing and the account is offered for deletion: the defect."""
    seams.put(monkeypatch, "banking", "_service_db", lambda: None)
    blockers, _latest = bank_account_desk._delete_blockers(_bank_db(), FIRM, CLIENT, [{"id": "A1", "coa_account_id": None}])
    assert blockers["A1"] == []


def test_another_firms_run_is_not_a_blocker(monkeypatch):
    other = FakeDB()
    other.seed("payroll_runs", {"id": "PR9", "firm_id": "FIRM-B", "client_id": "X", "paid_from_account_id": "A1"})
    seams.put(monkeypatch, "banking", "_service_db", lambda: other)
    blockers, _latest = bank_account_desk._delete_blockers(_bank_db(), FIRM, CLIENT, [{"id": "A1", "coa_account_id": None}])
    assert not any("payroll" in reason for reason in blockers["A1"]), blockers

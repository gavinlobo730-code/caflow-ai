"""A salary-TDS statement is built from payroll, so it needs `payroll:read` (migration 485, POST-B-004).

THE FAULT THIS ANSWERS
    Form 24Q lists every employee with their PAN, the salary paid and the tax withheld, built from the payroll
    runs. `POST /api/tds/24q/from-books` took `tds:compute` (Executive and above) and read those runs with the
    CALLER's own sign-in. Migration 485 makes the database show payroll rows only to a person who holds
    `payroll:read` (Manager and above, or a per-person grant), so an Executive who may compute TDS but not read
    payroll would not have been refused: they would have been handed a statement built from NO rows, with the
    reconciliation line saying no tax had been withheld. An empty answer worded as a true one. The route now needs
    both permissions. (The 24Q filing walk-through, which could compute the same figures and was told whether the
    caller may read payroll, was retired on 17-12-2026 with the other TDS walk-throughs, POST-A-476.)

WHAT IS ASSERTED
    * an Executive is refused (403, naming payroll) and the build is never started;
    * a Manager is let through and the build runs;
    * the permission is the PER-PERSON one: an Executive granted `payroll:read` is let through, a Manager refused
      it is not (the grid the database also asks).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import routers.tds as rt
from core.auth import get_current_user
from main import app
from services import tds_return_service

ITS_CLIENTS = {"FIRM-A": ["CLI"]}
ITS_MEMBERS = {"FIRM-A": ["Partner-1", "Manager-1", "Executive-1", "Reviewer-1"]}

FIRM = "FIRM-A"
CLIENT = "CLI"
BODY = {"client_id": CLIENT, "financial_year": "2025-26", "quarter": "Q2"}


@pytest.fixture
def built(monkeypatch):
    """The 24Q build replaced by a recorder, and everything the route does before it by a stand-in: what is under
    test is the permission the route asks, not the engine."""
    calls: list[tuple] = []
    monkeypatch.setattr(tds_return_service, "tds_24q_from_books",
                        lambda *a, **k: calls.append(a) or {"total_tds_deducted_paise": 123})
    monkeypatch.setattr(rt, "_deductor_for",
                        lambda *a, **k: SimpleNamespace(tan="T", name="N", pan="P", address="A"))
    monkeypatch.setattr(rt, "assert_client_access", lambda *a, **k: None)
    return calls


def _as(role: str, overrides=None):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": f"{role}-1", "role": role, "firm_id": FIRM, "permission_overrides": overrides or {}}


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)


client = TestClient(app)


def test_an_executive_is_refused_and_the_build_never_starts(built):
    _as("Executive")
    r = client.post("/api/tds/24q/from-books", json=BODY)
    assert r.status_code == 403 and "payroll" in r.json()["detail"]
    assert built == []


def test_a_manager_is_let_through_and_the_build_runs(built):
    _as("Manager")
    r = client.post("/api/tds/24q/from-books", json=BODY)
    assert r.status_code == 200 and r.json()["data"]["total_tds_deducted_paise"] == 123
    assert len(built) == 1


def test_the_permission_is_the_per_person_one(built):
    _as("Executive", {"payroll:read": True})
    assert client.post("/api/tds/24q/from-books", json=BODY).status_code == 200
    _as("Manager", {"payroll:read": False})
    assert client.post("/api/tds/24q/from-books", json=BODY).status_code == 403
    assert len(built) == 1

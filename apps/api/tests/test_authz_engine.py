"""
Module 9.0 / M2 — central authorization engine tests.

Covers all five roles × allowed/denied × assignment scope. The engine is
mock-permissive in dev (no DB), so these tests force the enforced path by
disabling mock mode and stubbing the assignment lookup.
"""
import pytest
from fastapi import HTTPException

import core.authz as authz

ITS_CLIENTS = {"F1": ["anything"]}
ITS_MEMBERS = {"F1": ["u-e"]}


PARTNER = {"id": "u-p", "firm_id": "F1", "role": "Partner"}
MANAGER = {"id": "u-m", "firm_id": "F1", "role": "Manager"}
EXECUTIVE = {"id": "u-e", "firm_id": "F1", "role": "Executive"}
REVIEWER = {"id": "u-r", "firm_id": "F1", "role": "Reviewer"}
CLIENT = {"id": "u-c", "firm_id": "F1", "role": "Client"}


@pytest.fixture
def enforced(monkeypatch):
    """Force the real (non-mock) enforcement path with a fixed assignment set.
    Executive u-e is assigned to {C1}; everyone else has no assignments.
    C1/C2/C9 all belong to firm F1 (every fixture user's firm); C-OTHER
    belongs to a different firm, F2, for cross-firm regression tests."""

    def fake_assigned(user):
        return {"C1"} if user.get("id") == "u-e" else set()
    monkeypatch.setattr(authz, "assigned_client_ids", fake_assigned)

    def fake_client_belongs_to_firm(client_id, firm_id):
        if client_id == "C-OTHER":
            return firm_id == "F2"
        return firm_id == "F1"
    monkeypatch.setattr(authz, "_client_belongs_to_firm", fake_client_belongs_to_firm)


# ── Role tier ────────────────────────────────────────────────────────────────

def test_firmwide_roles():
    # M3 / Option B: only the Partner is firm-wide; Managers are assigned-book.
    assert authz.is_firmwide(PARTNER) is True
    assert authz.is_firmwide(MANAGER) is False
    assert authz.is_firmwide(EXECUTIVE) is False
    assert authz.is_firmwide(REVIEWER) is False
    assert authz.is_firmwide(CLIENT) is False


# ── effective_client_ids ──────────────────────────────────────────────────────

def test_effective_ids_firmwide_is_none(enforced):
    # Only Partner is firm-wide (Option B).
    assert authz.effective_client_ids(PARTNER) is None


def test_effective_ids_assignment_scoped(enforced):
    assert authz.effective_client_ids(EXECUTIVE) == {"C1"}
    assert authz.effective_client_ids(REVIEWER) == set()
    assert authz.effective_client_ids(MANAGER) == set()  # M3: assigned-book, none here


# ── can_access_client ──────────────────────────────────────────────────────────

def test_partner_accesses_any_client(enforced):
    assert authz.can_access_client(PARTNER, "C9") is True


def test_manager_is_assignment_scoped(enforced):
    # M3 / Option B: a manager with no assignment cannot access an arbitrary client.
    assert authz.can_access_client(MANAGER, "C9") is False


def test_executive_only_assigned(enforced):
    assert authz.can_access_client(EXECUTIVE, "C1") is True
    assert authz.can_access_client(EXECUTIVE, "C2") is False


def test_reviewer_and_client_denied_unassigned(enforced):
    assert authz.can_access_client(REVIEWER, "C1") is False
    assert authz.can_access_client(CLIENT, "C1") is False


def test_no_client_scope_is_allowed(enforced):
    # Firm-level resource (no client_id) is not gated by assignment.
    assert authz.can_access_client(EXECUTIVE, None) is True


# ── F1 fix regression lock: firm-wide roles are still firm-BOUND ─────────────

def test_partner_cannot_access_another_firms_client(enforced):
    # is_firmwide() alone used to be sufficient -- a Partner in F1 must NOT
    # pass for a client that belongs to a different firm (F2).
    assert authz.can_access_client(PARTNER, "C-OTHER") is False


def test_manager_cannot_access_another_firms_client(enforced):
    assert authz.can_access_client(MANAGER, "C-OTHER") is False


def test_assert_client_access_raises_404_for_partner_cross_firm(enforced):
    with pytest.raises(HTTPException) as ei:
        authz.assert_client_access(PARTNER, "C-OTHER")
    assert ei.value.status_code == 404


def test_assert_client_access_raises_404(enforced):
    authz.assert_client_access(EXECUTIVE, "C1")  # no raise
    with pytest.raises(HTTPException) as ei:
        authz.assert_client_access(EXECUTIVE, "C2")
    assert ei.value.status_code == 404


def test_a_member_with_no_assignment_sees_no_client():
    """There is no mode in which the question is not asked (POST-A-043)."""
    assert authz.can_access_client(EXECUTIVE, "nobodys") is False
    assert authz.effective_client_ids({**EXECUTIVE, "id": "somebody-new"}) == set()


def test_filter_by_client(enforced):
    rows = [{"client_id": "C1"}, {"client_id": "C2"}, {"client_id": None}]
    # Executive sees only C1 rows + firm-level (client_id None) rows.
    out = authz.filter_by_client(EXECUTIVE, rows)
    assert {r.get("client_id") for r in out} == {"C1", None}
    # Partner sees everything.
    assert authz.filter_by_client(PARTNER, rows) == rows

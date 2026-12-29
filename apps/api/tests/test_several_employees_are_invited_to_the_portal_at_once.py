"""Several of a client's employees are invited to the payslip portal at once (POST-B-153). Each person's outcome is their own, and the link goes to nobody but them."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from routers import payroll_portal_invites as doors
from services import employee_portal_service, portal_invites_service as service
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT = "F1", "C1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "A", "is_internal": False})
    db.seed("client_payroll_settings", {"id": "s1", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    soon, past = ((datetime.now(timezone.utc) + timedelta(days=d)).isoformat() for d in (3, -3))
    for i, name, over in (("e1", "Asha", {"email": "asha@x.test"}), ("e2", "Bala", {}), ("e3", "Chitra", {"email": "c@x.test", "auth_user_id": "a3"}),
                          ("e4", "Dev", {"email": "same@x.test"}), ("e5", "Esha", {"email": "Same@x.test "}), ("e6", "Farid", {"email": "f@x.test", "status": "resigned"}),
                          ("e7", "Gita", {"email": "g@x.test", "portal_invite_token_hash": "mailed:x", "portal_invite_expires_at": soon, "portal_invited_at": "2026-12-20T00:00:00Z"}),
                          ("e8", "Hari", {"email": "h@x.test", "portal_invite_token_hash": "mailed:y", "portal_invite_expires_at": past, "portal_invited_at": "2026-12-01T00:00:00Z"})):
        db.seed("payroll_employees", {"id": i, "name": name, "firm_id": FIRM, "client_id": CLIENT, "status": "active", **over})
    wire_e2e(monkeypatch, db, [doors])
    monkeypatch.setattr(doors, "_db", lambda: db)
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: None)
    for module in (service, employee_portal_service):
        monkeypatch.setattr(module, "privileged_for", lambda d: d)
    monkeypatch.setattr(employee_portal_service, "_USE_MOCK", False)
    db.mailed = []
    monkeypatch.setattr(employee_portal_service, "_send_invite_email", lambda email, name, token: db.mailed.append((email, token)) or email != "h@x.test")
    return db


def _send(*ids):
    return {p["employee_id"]: p for p in doors.send_portal_invites(doors.PortalInvitesIn(client_id=CLIENT, employee_ids=list(ids)), current_user=USER)["data"]["people"]}


def test_the_list_says_where_each_person_stands_and_never_carries_the_link(world):
    answer = doors.list_portal_invites(CLIENT, current_user=USER)["data"]
    people = {p["name"]: p for p in answer["people"]}
    assert list(people) == ["Asha", "Bala", "Chitra", "Dev", "Esha", "Gita", "Hari"], "active employees alone, by name"
    assert {n: (p["state"], p["can_invite"]) for n, p in people.items()} == {
        "Asha": ("not_invited", True), "Bala": ("not_invited", False), "Chitra": ("has_access", False), "Dev": ("not_invited", False), "Esha": ("not_invited", False),
        "Gita": ("invited", True), "Hari": ("lapsed", True)}
    assert people["Bala"]["why_not"] == service.NO_ADDRESS and people["Dev"]["why_not"] == people["Esha"]["why_not"] == service.SHARED
    assert "mailed:" not in json.dumps(answer) and "auth_user_id" not in people["Chitra"]


def test_each_person_has_an_outcome_of_their_own(world):
    said = _send("e1", "e2", "e3", "e4", "e8", "e1")
    assert [e for e, _ in world.mailed] == ["asha@x.test", "h@x.test"], "one mail each, and none to somebody who cannot be invited"
    assert (said["e1"]["sent"], said["e1"]["problem"]) == (True, None)
    assert said["e8"]["sent"] is False and said["e8"]["problem"] == employee_portal_service.MAIL_NOT_SENT
    assert (said["e2"]["problem"], said["e3"]["problem"], said["e4"]["problem"]) == (service.NO_ADDRESS, "This employee already has portal access.", service.SHARED)
    token = world.mailed[0][1]
    assert token not in json.dumps(said) and world.rows("payroll_employees")[0]["portal_invite_token_hash"] == employee_portal_service.stored_form(token)


def test_one_failure_does_not_stop_the_rest(world, monkeypatch):
    real = employee_portal_service.invite_employee
    monkeypatch.setattr(employee_portal_service, "invite_employee", lambda firm, who, *a, **k: 1 / 0 if who == "e1" else real(firm, who, *a, **k))
    monkeypatch.setattr(service, "capture_soft_failure", lambda *a, **k: None)
    said = _send("e1", "e7")
    assert said["e1"]["problem"] == service.FAILED and said["e7"]["sent"] is True


@pytest.mark.parametrize("who", ["e6", "nobody"])
def test_somebody_who_is_not_an_active_employee_of_the_client_stops_the_request_before_any_mail(world, who):
    with pytest.raises(HTTPException) as e:
        _send("e1", who)
    assert e.value.status_code == 404 and world.mailed == []


def test_a_request_is_bounded():
    with pytest.raises(ValueError):
        doors.PortalInvitesIn(client_id=CLIENT, employee_ids=[str(i) for i in range(service.MOST_AT_ONCE + 1)])

"""A client's own-statement TDS is kept, dated on the calendar and recorded as filed (POST-A-592). The service and the routes over a double of the database.

The rules are `test_a_tax_paid_with_its_own_statement_is_worked_out_from_the_section.py`; the tables and the function are the `_pg` test's.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.challan_statements as door
from mock_data import MOCK_COMPLIANCE_RECORDS
from models.challan_statement import ChallanStatementFiledIn, ChallanStatementIn
from repositories.compliance_records_repository import compliance_records_repo
from services import challan_statement_service as service
from services import compliance_obligation_service as obligations
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "a1", "email": "ca@f.test", "role": "Partner"}
LAKH = 1_00_000 * 100


@pytest.fixture(autouse=True)
def world(monkeypatch):
    MOCK_COMPLIANCE_RECORDS.clear()
    import services.audit_service as au
    import services.timeline_service as ts
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(obligations, "_apply_extensions", lambda *_: None)
    db = FakeDB()
    for cid, name, kind in ((CLIENT, "Meera Shah", "Individual"), (OTHER, "Beta", "Private Limited")):
        db.seed("clients", {"id": cid, "firm_id": FIRM, "client_name": name, "legal_name": name, "entity_type": kind, "pan": "ABCPS1234L", "city": "Pune", "mobile": "98"})
    monkeypatch.setattr(service, "privileged_for", lambda d: d)
    monkeypatch.setattr(service, "ist_today", lambda: date(2026, 12, 29))
    kept = []
    monkeypatch.setattr(door, "_USE_MOCK", False)
    monkeypatch.setattr(door, "_db", lambda: db)
    monkeypatch.setattr(door, "assert_client_access", lambda *_a, **_k: None)
    monkeypatch.setattr(door, "log_event", lambda *a, **k: kept.append((a[3], k.get("old_data"), k.get("new_data"))))
    db.kept = kept
    yield db
    MOCK_COMPLIANCE_RECORDS.clear()


def flat(on="2026-12-05", price=80, **more):
    return ChallanStatementIn(statement={"kind": "property", "event_on": on, "deducted_on": on, "facts": {"consideration_paise": price * LAKH, "stamp_value_paise": price * LAKH},
                                         "payees": [{"name": "Asha Rao", "pan_state": "valid", "pan": "ABCPR1234K", "paid_paise": price * LAKH}], **more})


def add(body=None, client=CLIENT):
    return door.add_challan_statement(client, body or flat(), current_user=PARTNER)["data"]


def due():
    return [r for r in MOCK_COMPLIANCE_RECORDS if r["obligation_type"] == service.OBLIGATION_TYPE and not r.get("deleted_at")]


FILED = ChallanStatementFiledIn(acknowledgement_no="AK12345", filed_on="2026-12-20", paid_on="2026-12-20", bsr_code="0510308", challan_serial="00042")


def record(sid, body=FILED):
    return door.record_challan_statement_filed(CLIENT, sid, body, current_user=PARTNER)["data"]


def test_a_statement_is_kept_and_worked_out_on_every_read(world):
    made = add()
    assert made["prepared"]["tax_paise"] == 80_000 * 100 and made["status"] == "draft"
    listed = door.read_challan_statements(CLIENT, current_user=PARTNER)["data"]
    assert [s["id"] for s in listed["statements"]] == [made["id"]] and listed["payer"]["name"] == "Meera Shah"
    assert door.read_challan_statements(OTHER, current_user=PARTNER)["data"]["statements"] == []
    assert [k[0] for k in world.kept] == ["create"]


def test_the_month_goes_on_the_calendar_once_with_its_day(world):
    add()
    add()
    assert [(r["period_start"], r["due_date"], r["status"]) for r in due()] == [("2026-12-01", "2027-01-30", "Not Started")]


def test_nothing_to_deduct_puts_nothing_on_the_calendar(world):
    add(flat(price=40))
    assert due() == []


def test_a_draft_moved_to_another_month_takes_its_day_with_it(world):
    made = add()
    door.change_challan_statement(CLIENT, made["id"], flat(on="2026-11-05"), current_user=PARTNER)
    assert [r["period_start"] for r in due()] == ["2026-11-01"]


def test_a_draft_taken_out_takes_its_untouched_day_off_again(world):
    made = add()
    door.remove_challan_statement(CLIENT, made["id"], current_user=PARTNER)
    assert due() == [] and door.read_challan_statements(CLIENT, current_user=PARTNER)["data"]["statements"] == []


def test_an_obligation_somebody_is_working_on_is_never_taken_off(world):
    made = add()
    compliance_records_repo.update(due()[0]["id"], {"status": "In Progress"}, firm_id=FIRM, client_id=CLIENT)
    door.remove_challan_statement(CLIENT, made["id"], current_user=PARTNER)
    assert len(due()) == 1


def test_a_filed_statement_keeps_its_figures_and_closes_the_month_when_it_is_the_last(world):
    first, second = add(), add()
    said = record(first["id"])["calendar"]
    assert not said["closed"] and "1 more statement" in said["message"]
    out = record(second["id"])
    assert out["calendar"]["closed"] and due()[0]["status"] == "Filed" and str(due()[0]["filed_date"])[:10] == "2026-12-20"
    row = next(r for r in world.rows("tds_challan_statements") if r["id"] == first["id"])
    row["facts"] = {"consideration_paise": 1, "stamp_value_paise": 1}
    assert service.one_challan_statement(world, FIRM, CLIENT, first["id"])["prepared"]["tax_paise"] == 80_000 * 100


def test_a_filed_statement_is_not_changed_or_taken_out_until_it_is_reopened(world):
    made = add()
    record(made["id"])
    for act in (lambda: door.change_challan_statement(CLIENT, made["id"], flat(), current_user=PARTNER), lambda: door.remove_challan_statement(CLIENT, made["id"], current_user=PARTNER),
                lambda: record(made["id"])):
        with pytest.raises(HTTPException) as refused:
            act()
        assert refused.value.status_code == 409 and "Reopen it first" in refused.value.detail
    again = door.reopen_challan_statement(CLIENT, made["id"], current_user=PARTNER)["data"]
    assert again["status"] == "draft" and again["acknowledgement_no"] is None
    assert due()[0]["status"] == "Filed"


@pytest.mark.parametrize("change, words", [
    ({"deducted_on": None}, "Type the day the tax was deducted"),
    ({"facts": {"consideration_paise": 40 * LAKH, "stamp_value_paise": 40 * LAKH}}, "No tax was to be deducted"),
    ({"facts": {}}, "still to be said"),
])
def test_what_is_not_ready_is_not_recorded_as_filed(world, change, words):
    made = add(flat(**change))
    with pytest.raises(HTTPException) as refused:
        record(made["id"])
    assert refused.value.status_code == 422 and words in refused.value.detail


def test_a_day_before_the_deduction_is_refused(world):
    made = add(flat(on="2026-12-22"))
    with pytest.raises(HTTPException) as refused:
        record(made["id"])
    assert "before that day" in refused.value.detail


def test_without_compliance_access_the_month_is_left_open_and_said(world, monkeypatch):
    monkeypatch.setattr(door, "can_user", lambda *_: False)
    said = record(add()["id"])["calendar"]
    assert not said["closed"] and "does not include Compliance" in said["message"] and due()[0]["status"] == "Not Started"


def test_another_clients_statement_is_not_found(world):
    made = add()
    with pytest.raises(HTTPException) as refused:
        service.one_challan_statement(world, FIRM, OTHER, made["id"])
    assert refused.value.status_code == 404


def test_the_log_keeps_what_was_typed_and_not_the_form(world):
    add()
    assert "boxes" not in world.kept[0][2] and world.kept[0][2]["facts"]


def test_no_route_of_another_router_answers_for_these_addresses():
    from main import app
    from fastapi.testclient import TestClient
    paths = [r.path for r in app.routes if str(getattr(r, "path", "")).startswith("/api/tds/challan-statements")]
    assert len(paths) == 6
    # The development sign-in is of another firm, so this router answers that it has no such client.
    assert TestClient(app).get(f"/api/tds/challan-statements/{CLIENT}").json()["detail"] == "Client not found"

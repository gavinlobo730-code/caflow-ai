"""What a payment is, stated by the CA, on the supplier's record or on a deduction typed on the TDS screen (POST-B-133).

From 01-04-2026 every row of Form 138, 140 and 144 carries a payment code, and under five sections the section alone does not settle it.
The doors are held here: what each accepts, what it refuses in words, how a statement is taken back, and that the answer the typed form
shows is the one the statement will print. The codes themselves are held in test_a_2025_act_deductee_row_carries_its_payment_code.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.vendors as ve
from domain.tds import payment_kind
from models.parties import VendorIn, VendorUpdateIn
from tests.test_a_typed_deduction_that_names_its_supplier_shares_the_suppliers_year import (  # noqa: F401  (app_db is the fixture)
    CLIENT, PARTNER, SUPPLIER, _post, _supplier, app_db)
from tests import stores

ITS_CLIENTS = {"F1": ["C1"]}
ITS_MEMBERS = {"F1": ["u2"]}


CALLER = {"firm_id": "F1", "id": "u1", "auth_user_id": "a1", "email": "ca@f1.test", "role": "Partner"}


def _new(**over):
    return VendorIn(**{"client_id": "C1", "name": "S", "state_code": "27", "residential_status": "resident", "tds_applicable": True, "tds_section": "194J(b)", **over})


# ── on the supplier ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_supplier_under_194j_b_records_what_it_is_paid_for():
    assert _new(tds_payment_kind=" Royalty ").tds_payment_kind == "royalty"
    assert _new().tds_payment_kind is None, "nothing said is nothing recorded"


@pytest.mark.parametrize("over, says", [({"tds_section": "194C", "tds_payment_kind": "royalty"}, "recorded only under section 194J(B)"),
                                        ({"tds_payment_kind": "in_money"}, "not one of the kinds"), ({"tds_payment_kind": "gift"}, "not one of the kinds")])
def test_another_section_or_another_kind_is_refused_in_words(over, says):
    with pytest.raises(ValidationError) as e:
        _new(**over)
    assert says in str(e.value)


@pytest.fixture
def stored(monkeypatch):
    monkeypatch.setattr(ve, "can_access_client", lambda u, c: True)
    monkeypatch.setattr(ve, "assert_client_access", lambda u, c: None)
    row = {"id": "v1", "firm_id": "F1", "client_id": "C1", "name": "S", "residential_status": "resident", "tds_applicable": True, "tds_section": "194J(B)", "tds_payment_kind": "royalty",
           "interest_threshold_class": None}
    stores.VENDORS.hold([row])
    return row


def test_an_edit_that_moves_the_section_is_refused_while_the_kind_stands_and_passes_with_it_taken_off(stored):
    with pytest.raises(HTTPException) as e:
        ve.update_vendor("v1", VendorUpdateIn(tds_section="194C"), CALLER)
    assert e.value.status_code == 422 and "Take it off" in e.value.detail
    ve.update_vendor("v1", VendorUpdateIn(tds_section="194C", tds_payment_kind=None), CALLER)
    now = stores.VENDORS[0]
    assert (now["tds_section"], now["tds_payment_kind"]) == ("194C", None)


def test_not_stated_clears_the_kind_and_the_limit_class_and_writes_no_answer_nobody_gave(stored):
    ve.update_vendor("v1", VendorUpdateIn(tds_payment_kind=None), CALLER)
    assert stores.VENDORS[0]["tds_payment_kind"] is None
    stores.VENDORS[0].update(tds_section="194A", interest_threshold_class="bank_deposit")
    ve.update_vendor("v1", VendorUpdateIn(interest_threshold_class=None), CALLER)
    assert stores.VENDORS[0]["interest_threshold_class"] is None, "cleared, not turned into the statement that the payer is not a bank"


# ── on a typed deduction ───────────────────────────────────────────────────────────────────────────────────────────

def _code(app, **over):
    r = _post(app, path="/api/tds-workspace/deductions/preview", **over)
    assert r.status_code == 200, r.json()
    return r.json()["data"]["explain"]["payment_code"]


def test_the_form_is_told_the_code_or_why_there_is_none_before_it_is_saved(app_db):  # noqa: F811
    app, _db = app_db
    said = _code(app, section="194R", payment_kind="in_kind")
    assert (said["code"], said["gap"]) == ("1034", None)
    unsaid = _code(app, section="194R")
    assert unsaid["code"] is None and unsaid["gap"]
    before_the_act = _code(app, section="194R", payment_kind="in_kind", transaction_date="2026-02-10")
    assert before_the_act == {"code": None, "gap": None}


def test_what_is_typed_outranks_what_the_supplier_is_recorded_as(app_db):  # noqa: F811
    app, db = app_db
    _supplier(db, section="194J(B)", tds_payment_kind="royalty")
    assert _code(app, section="194J(B)", vendor_id=SUPPLIER)["code"] is None, "a royalty other than a film's has no code in the list"
    assert _code(app, section="194J(B)", vendor_id=SUPPLIER, payment_kind="professional_fee")["code"] == "1027"


def test_interest_typed_as_a_bank_deposit_takes_that_limit_and_that_code(app_db):  # noqa: F811
    """One answer gives both (s.194A(3)(i)): Rs 40,000 is over the ordinary limit and under a deposit's."""
    app, _db = app_db
    body = dict(section="194A", payment_amount_paise=40_000_00)
    plain = _post(app, path="/api/tds-workspace/deductions/preview", **body).json()["data"]
    deposit = _post(app, path="/api/tds-workspace/deductions/preview", payment_kind="bank_deposit", **body).json()["data"]
    assert plain["tds_paise"] > 0 and deposit["tds_paise"] == 0
    assert deposit["explain"]["payment_code"]["code"] == "1021"


def test_the_kind_is_stored_with_the_row_and_an_empty_one_takes_it_back(app_db):  # noqa: F811
    from core.auth import get_current_user
    from fastapi.testclient import TestClient
    app, db = app_db
    made = _post(app, section="194R", payment_kind="in_kind").json()["data"]
    row = lambda: next(r for r in db.rows("tds_deductions") if r["id"] == made["id"])  # noqa: E731
    assert row()["payment_kind"] == "in_kind"
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    patch = lambda body: TestClient(app, raise_server_exceptions=False).patch(f"/api/tds-workspace/deductions/{made['id']}", json=body)  # noqa: E731
    assert patch({"notes": "x"}).status_code == 200 and row()["payment_kind"] == "in_kind", "an edit that says nothing about it keeps it"
    assert patch({"section": "194H"}).status_code == 200 and row()["payment_kind"] is None, "another section does not inherit it"
    assert patch({"section": "194R", "payment_kind": "in_money"}).status_code == 200 and row()["payment_kind"] == "in_money"
    assert patch({"payment_kind": ""}).status_code == 200 and row()["payment_kind"] is None


def test_a_kind_the_section_does_not_have_is_refused(app_db):  # noqa: F811
    app, db = app_db
    r = _post(app, section="194H", payment_kind="royalty")
    assert r.status_code == 422 and "does not ask what the payment is" in r.json()["detail"]
    r = _post(app, section="194R", payment_kind="royalty")
    assert r.status_code == 422 and "not one of the kinds" in r.json()["detail"]
    assert db.rows("tds_deductions") == [] and CLIENT


# ── what the screens are served ────────────────────────────────────────────────────────────────────────────────────

def test_the_screens_are_served_the_choices_and_the_supplier_only_its_own():
    import routers.tds as tds
    served = {s["section"]: s for s in tds.list_tds_sections(fy="2026-27", user=CALLER)["data"]["sections"]}
    assert {s for s, row in served.items() if row["payment_kinds"]} == set(payment_kind.KINDS)
    assert [s for s, row in served.items() if row["supplier_payment_kinds"]] == ["194J(B)"]
    assert all(c["label"] and "code" not in c for row in served.values() for c in row["payment_kinds"])

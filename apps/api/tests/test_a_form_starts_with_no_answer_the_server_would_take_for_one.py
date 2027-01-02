"""POST-A-998, part 11: what a form or a document used to start with is asked for, and a server that was given nothing puts nothing in its place.

Each of these was filled in: a document's line was goods, a kind of vehicle was an ordinary one, a fee's GST was 18%, a client with a GSTIN filed monthly as a
regular registration and nobody was told the record did not say so.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.gst import goods_or_services as gs
from services import compliance_obligation_service as calendar


def _line(**over):
    return {"is_service": None, "hsn_sac": None, **over}


def test_a_line_is_what_was_said_then_what_its_code_says_and_otherwise_it_is_asked():
    lines = [_line(is_service=True), _line(is_service=False, hsn_sac="998221"), _line(hsn_sac="998221"), _line(hsn_sac="7214")]
    assert gs.each_line_said(lines) == [True, False, True, False]
    with pytest.raises(ValueError, match="^Line 2 does not say whether it is goods or a service"):
        gs.each_line_said([_line(hsn_sac="7214"), _line()])
    with pytest.raises(ValueError, match="^Lines 1 and 3 do not say whether they are goods or services"):
        gs.each_line_said([_line(), _line(hsn_sac="7214"), _line()])


def test_a_delivery_challan_moves_goods_so_its_lines_are_not_asked():
    """CGST Rule 55: a challan is issued for the transportation of goods."""
    assert gs.each_line_said([_line(), _line(hsn_sac="7214")], goods_only=True) == [False, False]


@pytest.mark.parametrize("client, missing", [
    ({"gstin": "27AAPFU0939F1ZV"}, "what type of GST registration it has or whether it files monthly or quarterly"),
    ({"gstin": "27AAPFU0939F1ZV", "gst_registration_type": "regular"}, "whether it files monthly or quarterly"),
    ({"gstin": "27AAPFU0939F1ZV", "gst_filing_frequency": "quarterly"}, "what type of GST registration it has"),
])
def test_the_calendar_says_which_gst_facts_its_dates_rest_on(monkeypatch, client, missing):
    monkeypatch.setattr(calendar.client_repo, "find_by_id", lambda cid, firm_id=None: client)
    said = calendar.gst_return_profile("c", None, "2026-27")[2]
    assert said and f"does not say {missing}." in said and "which come first" in said
    assert calendar.gst_profile_for("c")[0] == client.get("gst_filing_frequency", "monthly"), "the earliest dates are still drawn meanwhile"


@pytest.mark.parametrize("client", [
    {"gstin": "27AAPFU0939F1ZV", "gst_registration_type": "regular", "gst_filing_frequency": "monthly"},
    {"gstin": None}, {"gstin": "  "}, {},
])
def test_a_client_who_said_or_who_has_no_gstin_is_told_nothing(monkeypatch, client):
    monkeypatch.setattr(calendar.client_repo, "find_by_id", lambda cid, firm_id=None: client)
    assert calendar.gst_return_profile("c", None, "2026-27")[2] is None


def test_a_composition_dealer_is_not_asked_how_often_it_files(monkeypatch):
    """FORM CMP-08 is quarterly for every one of them (Rule 62), so there is nothing to ask."""
    monkeypatch.setattr(calendar.client_repo, "find_by_id", lambda cid, firm_id=None: {"gstin": "27AAPFU0939F1ZV", "gst_registration_type": "composition"})
    assert calendar.gst_return_profile("c", None, "2026-27") == ("composition", None, None)


def test_a_price_that_includes_gst_is_not_worked_back_at_a_rate_nobody_gave():
    from domain.sales import inclusive_price as ip
    with pytest.raises(ip.CannotWorkBack) as refused:
        ip.work_back_imported_lines({"lines": [{"rate_paise": 118_000, "quantity": 1}]}, label="Bill B-1")
    assert str(refused.value).startswith("Bill B-1, line 1: Give the line's GST rate")


def test_a_fee_schedule_with_no_gst_rate_drafts_no_invoice(monkeypatch):
    from services import billing_service as billing
    monkeypatch.setattr(billing, "get_internal_client_id", lambda firm: "internal")
    monkeypatch.setattr(billing, "_find_generated", lambda *a: None)
    monkeypatch.setattr(billing.practice_sac, "sac_problem", lambda code: None)
    monkeypatch.setattr(billing, "ensure_customer_link", lambda *a: pytest.fail("the customer was linked before the rate was asked for"))
    with pytest.raises(HTTPException) as refused:
        billing.generate_for_schedule("f", {"id": "s", "client_id": "c", "service_id": "x", "amount_paise": 1, "sac_code": "998221", "gst_rate": None}, None, {})
    assert refused.value.status_code == 409 and "has no GST rate" in refused.value.detail


def test_onboarding_takes_the_kind_of_client_from_its_record(monkeypatch):
    from routers import lifecycle
    monkeypatch.setattr(lifecycle, "assert_client_access", lambda *a: None)
    monkeypatch.setattr(lifecycle, "_db", lambda: None)
    monkeypatch.setattr(lifecycle.client_repo, "find_by_id", lambda cid, firm_id=None: {"id": cid, "entity_type": None})
    with pytest.raises(HTTPException) as refused:
        lifecycle.start_onboarding_checklist(lifecycle.ChecklistStartIn(client_id="c"), {"firm_id": "f", "id": "u", "role": "Partner"})
    assert refused.value.status_code == 409 and "what kind of client" in refused.value.detail

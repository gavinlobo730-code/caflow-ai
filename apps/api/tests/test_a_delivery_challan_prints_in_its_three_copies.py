"""A delivery challan prints in the three marked copies the goods travel on (POST-A-922).

WHAT WAS MISSING
    CGST Rule 55(1) lets the consigner issue a challan in lieu of an invoice when goods are removed, and Rule 55(2) prepares it in triplicate, each copy marked. The screen
    listed the nine particulars and the three legends, and nothing printed them for the vehicle.

WHAT THIS HOLDS
    Three pages, each with one legend in the rule's words and every particular of clause (1); tax only where the movement is a supply; the client as consigner and never the
    practice; and a draft or a cancelled challan refused in words.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from pypdf import PdfReader

from domain.gst import delivery_challan as rule
from routers import sales_cycle
from services import challan_pdf_service as challans, sales_cycle_service as svc
from tests.e2e_harness import FakeDB
from tests.test_sales_invoice_pdf_supplier import _pdf_text

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT = "F-1", "C-1"


def _db(**over):
    d = FakeDB()
    d.seed("firms", {"id": FIRM, "name": "Sharma & Associates"})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "legal_name": "Sunrise Traders LLP", "gstin": "27CCCCC7777C1Z1", "address_line1": "Plot 14, MIDC", "city": "Pune", "state": "Maharashtra", "pincode": "411019"})
    d.seed("delivery_challans", {
        "id": "D-1", "firm_id": FIRM, "client_id": CLIENT, "document_no": "DC/25-26/2", "document_date": "2025-06-10", "reason": rule.REASON_JOB_WORK, "status": "issued", "goods_kind": "inputs",
        "consignee_name": "Fine Platers", "consignee_gstin": "29BBBBB8888B1Z9", "consignee_address": "Peenya, Bengaluru", "vehicle_no": "MH12AB1234", "transporter_name": "Quick Roadways",
        "transporter_id": None, "place_of_supply": "29", "is_inter_state": True, "taxable_paise": 80_000_00, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0,
        "total_paise": 80_000_00, "received_back_on": None, "extended_to": None, "sales_invoice_id": None, **over})
    d.seed("delivery_challan_lines", {
        "id": "L-1", "firm_id": FIRM, "client_id": CLIENT, "challan_id": "D-1", "line_order": 0, "description": "Brass fittings", "hsn_sac": "7412", "quantity": "200.000", "unit": "NOS",
        "quantity_is_provisional": over.get("reason") == rule.REASON_LIQUID_GAS, "rate_paise": 400_00, "gst_rate_percent": "18.00", "taxable_amount_paise": 80_000_00, "cgst_paise": 0, "sgst_paise": 0,
        "igst_paise": over.get("igst_paise", 0), "line_cess_paise": 0})
    return d


def _printed(d):
    consigner = svc.consigner_of(d, FIRM, CLIENT)
    body, name = challans.challan_pdf(svc.challan_particulars(d, FIRM, "D-1", consigner=consigner), consigner)
    return body, name, [re.sub(r"\s+", " ", p.extract_text()) for p in PdfReader(io.BytesIO(body)).pages]


def test_the_three_legends_and_the_triplicate_are_the_rules_own():
    rules = re.sub(r"\s+", " ", (SOURCES / "gst-notifications" / "cgst-rules-consolidated-to-2022-12-26-part-1.txt").read_text(encoding="utf-8"))
    assert "The delivery challan shall be prepared in triplicate, in case of supply of goods" in rules
    for _copy, legend in rule.COPIES:
        assert f"being marked as {legend}" in rules


def test_each_copy_carries_its_own_legend_and_every_particular():
    body, name, pages = _printed(_db())
    assert len(pages) == 3 and name == "delivery-challan-DC-25-26-2.pdf"
    legends = [legend for _c, legend in rule.COPIES]
    for i, text in enumerate(pages):
        assert [w for w in legends if w in text] == [legends[i]]
        for words in ("DELIVERY CHALLAN", "Rule 55", "Challan No: DC/25-26/2", "Challan Date: 10 Jun 2025", "Sunrise Traders LLP", "27CCCCC7777C1Z1", "Plot 14, MIDC", "Consignee:", "Fine Platers",
                      "29BBBBB8888B1Z9", "Peenya, Bengaluru", "Brass fittings", "7412", "200", "80,000.00", "Karnataka", "MH12AB1234", "Quick Roadways", "Authorised Signatory", "Page 1 of 1"):
            assert words in text, words
    assert "Sharma" not in _pdf_text(body) and "TAX INVOICE" not in _pdf_text(body)


def test_a_movement_that_is_no_supply_states_no_tax_and_no_rate():
    """The rate typed on a job-work line is kept for FORM GST ITC-04 and charges nothing, so it is not on the paper."""
    page = _printed(_db())[2][0]
    assert "not a supply to the consignee" in page and "18%" not in page and "IGST" not in page


def test_a_supply_whose_invoice_follows_states_its_rate_and_tax():
    page = _printed(_db(reason=rule.REASON_INVOICE_TO_FOLLOW, igst_paise=14_400_00, total_paise=94_400_00))[2][0]
    assert "18%" in page and "14,400.00" in page and "94,400.00" in page and "not a supply" not in page


def test_an_unknown_quantity_is_called_provisional():
    assert "Brass fittings (provisional quantity)" in _printed(_db(reason=rule.REASON_LIQUID_GAS))[2][0]


def test_what_the_challan_does_not_hold_is_named_on_it():
    page = _printed(_db(consignee_address=None))[2][0]
    assert "Not recorded" in page and "55(1)(iii)" in page


@pytest.mark.parametrize("status", [rule.STATUS_DRAFT, rule.STATUS_CANCELLED])
def test_goods_move_on_an_issued_challan_only(status):
    with pytest.raises(HTTPException) as refused:
        _printed(_db(status=status))
    assert (refused.value.status_code, refused.value.detail) == (422, challans.NOT_ISSUED[status])
    assert len(_printed(_db(status=rule.STATUS_RECEIVED_BACK))[2]) == 3


def test_the_route_asks_whose_client_and_whose_challan_it_is(monkeypatch):
    asked = []
    d = _db()
    monkeypatch.setattr(sales_cycle, "_mock", lambda: False)
    monkeypatch.setattr(sales_cycle, "_db", lambda: d)
    monkeypatch.setattr(sales_cycle, "assert_client_access", lambda user, client: asked.append(client))
    out = sales_cycle.download_challan_pdf("D-1", client_id=CLIENT, current_user={"firm_id": FIRM})
    assert asked == [CLIENT] and out.media_type == "application/pdf" and out.body[:4] == b"%PDF"
    with pytest.raises(HTTPException) as other:
        sales_cycle.download_challan_pdf("D-1", client_id="ANOTHER", current_user={"firm_id": FIRM})
    assert other.value.status_code == 404

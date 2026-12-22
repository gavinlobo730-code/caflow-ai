"""
Goods that leave on a Rule 55 delivery challan are asked Rule 138, and the e-way bill record names the challan (POST-A-439).

Rule 138(1)(ii) reaches a movement "for reasons other than supply"; its third proviso reaches goods sent by a principal to a job worker in
another State whatever they are worth. A challan that is not a supply charges no tax, which is not the same as exempt goods.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

import core.supabase_client as sc
import routers.eway_bill as router
from domain.gst import eway
from tests.e2e_harness import FakeDB

ROOT = Path(__file__).resolve().parents[3]
RULES = "\n".join(p.read_text() for p in sorted((ROOT / "docs/compliance/sources/gst-notifications").glob("cgst-rules-consolidated-*.txt")))
FIRM, CLIENT = "FIRM-1", "CLI-1"


def _line(value_rupees, *, hsn="8471", rate=0, **kw):
    return {"hsn_sac": hsn, "taxable_amount_paise": value_rupees * 100, "gst_rate_percent": rate, "is_service": False, **kw}


def _ask(*lines, supply=False, job=False, inter=False):
    return eway.assess_challan(list(lines), is_a_supply=supply, is_job_work=job, is_inter_state=inter)


def test_the_stored_rule_says_what_the_module_applies():
    text = re.sub(r"\s+", " ", RULES)
    assert "for reasons other than supply" in text
    assert re.search(r"goods are sent by a principal located in one State or Union territory to a job worker located in any other State", text)


@pytest.mark.parametrize("rupees,verdict", [(50_000, "not_required"), (50_001, "required")])
def test_a_movement_that_is_not_a_supply_is_measured_on_what_the_challan_declares(rupees, verdict):
    out = _ask(_line(rupees))
    assert (out.verdict, out.consignment_value_paise) == (verdict, rupees * 100)


def test_no_tax_on_the_challan_is_not_read_as_exempt_goods():
    out = _ask(_line(80_000))
    assert out.verdict == "required" and out.excluded_exempt_paise == 0
    assert eway.EXEMPT_GOODS_NOT_SAID in out.gaps and "exempt" not in out.reason


def test_job_work_in_another_state_needs_one_whatever_the_goods_are_worth():
    assert _ask(_line(500), job=True, inter=True).reason == eway.JOB_WORK_INTER_STATE
    assert _ask(_line(500), job=True, inter=False).verdict == "not_required"
    assert _ask(_line(0), job=True, inter=True).verdict == "required"


def test_a_challan_with_no_value_is_undetermined_and_never_small():
    out = _ask(_line(0))
    assert out.verdict == "undetermined" and "declares no value" in out.reason


def test_a_supply_on_a_challan_is_asked_the_invoices_question():
    out = _ask(_line(48_000, rate=18, igst_paise=8_640_00), supply=True, inter=True)
    assert out.verdict == "required" and out.consignment_value_paise == 56_640_00 and "invoice" not in out.reason
    assert _ask(_line(80_000, rate=0), supply=True).verdict != "required"


def test_services_do_not_move_and_a_provisional_quantity_is_said():
    assert _ask(_line(90_000, is_service=True)).verdict == "not_required"
    assert any("provisional" in g for g in _ask(_line(90_000, quantity_is_provisional=True)).gaps)


# ── The record ───────────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    x = FakeDB()
    x.seed("delivery_challans", {"id": "C1", "firm_id": FIRM, "client_id": CLIENT, "document_no": "DC/001", "status": "issued", "taxable_paise": 80_000_00})
    x.seed("delivery_challans", {"id": "C2", "firm_id": FIRM, "client_id": CLIENT, "document_no": "DC/002", "status": "cancelled", "taxable_paise": 1})
    x.seed("delivery_challans", {"id": "C9", "firm_id": FIRM, "client_id": "CLI-2", "document_no": "DC/001", "status": "issued", "taxable_paise": 80_000_00})
    monkeypatch.setattr(sc, "get_supabase", lambda: x)
    return x


def _request(**kw):
    base = {"client_id": CLIENT, "invoice_number": "DC/001", "dispatch_from": "Pune", "ship_to": "Surat", "goods_description": "Castings",
            "taxable_value_paise": 80_000_00, "delivery_challan_id": "C1"}
    return router.CreateEWayBillRequest(**{**base, **kw})


def _refusal(**kw) -> tuple[int, str]:
    with pytest.raises(HTTPException) as e:
        router._challan_the_bill_is_for(_request(**kw), FIRM)
    return e.value.status_code, str(e.value.detail)


def test_a_record_takes_its_number_and_value_from_the_challan(db):
    router._challan_the_bill_is_for(_request(), FIRM)
    assert _refusal(invoice_number="DC/999")[0] == 422 and "DC/001" in _refusal(invoice_number="DC/999")[1]
    assert _refusal(taxable_value_paise=1)[0] == 422


def test_a_challan_of_another_client_a_cancelled_one_and_two_documents_are_refused(db):
    assert _refusal(delivery_challan_id="C9")[0] == 404
    assert "cancelled" in _refusal(delivery_challan_id="C2", invoice_number="DC/002", taxable_value_paise=1)[1]
    assert _refusal(sales_invoice_id="I1")[0] == 422

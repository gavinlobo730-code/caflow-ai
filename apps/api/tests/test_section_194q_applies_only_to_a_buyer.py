"""Section 194Q applies only to a buyer, whose turnover in the preceding year exceeded ten crore rupees (POST-A-612).

Read 18-12-2026 (IST): the Explanation to s.194Q(1) of the 1961 Act and s.402(6), Table Sl. No. 1 of the 2025 Act, both stored.
The turnover is the CA's statement (migration 853); a year with none recorded is not nil, and the section is then applied as the
supplier is marked, said on the bill.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.tds.buyer_test import BUYER_LIMIT_PAISE, buyer_reading, preceding_year
from routers import tds_workspace as TW
from services import buyer_turnover_service as svc
from services import vendor_tds
from tests import stores

ITS_CLIENTS = {"F1": ["C1"]}

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
CR = 1_00_00_000_00  # one crore rupees in paise


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_buyer_test_is_in_both_stored_acts():
    assert ('"buyer" means a person whose total sales, gross receipts or turnover from the business carried on by him exceed ten '
            "crore rupees during the financial year immediately preceding the financial year in which the purchase of goods is carried "
            "out") in _flat("ita-1961-pages-0701-0800.txt")
    act25 = _flat("income-tax-act-2025.txt")
    assert "(6) “buyer” for the purposes of provisions in column B of the Table" in act25
    assert "exceed ten crore rupees during the tax year immediately preceding the tax year in which the purchase of goods is carried out" in act25
    assert BUYER_LIMIT_PAISE == 10 * CR


@pytest.mark.parametrize("turnover, is_buyer", [(None, None), (10 * CR, False), (10 * CR + 1, True), (0, False)])
def test_exceed_is_strictly_more_than_ten_crore(turnover, is_buyer):
    assert buyer_reading("2026-27", turnover).is_buyer is is_buyer


def test_the_preceding_year_and_the_law_by_year():
    assert preceding_year("2026-27") == "2025-26"
    assert "s.402(6)" in buyer_reading("2026-27", None).sentence
    assert "Explanation to s.194Q(1)" in buyer_reading("2025-26", None).sentence


VENDOR = {"id": "V1", "pan": "AAAPB1234C", "tds_section": "194Q", "client_id": "C1"}


def _withhold(amount_paise, on="2025-08-10"):
    return vendor_tds.resolve_resident_tds(VENDOR, "194Q", amount_paise, on, "F", stores.CURRENT, client_id="C1")


@pytest.fixture(autouse=True)
def _clean():
    stores.CLIENT_BUSINESS_TURNOVER.clear()
    yield
    stores.CLIENT_BUSINESS_TURNOVER.clear()


def test_no_turnover_recorded_applies_the_section_and_says_the_test_is_open():
    r = _withhold(60_00_000_00)
    assert r.applies and r.tds_paise > 0
    assert "which is not recorded, so section 194Q is applied as the supplier is marked" in r.why


def test_a_recorded_turnover_at_or_under_ten_crore_withholds_nothing():
    svc.save("F", "C1", "2024-25", 10 * CR, None, None)
    r = _withhold(60_00_000_00)
    assert not r.applies and r.tds_paise == 0
    assert "is not a buyer" in r.why and "2024-25" in r.why


def test_a_recorded_turnover_above_ten_crore_charges_and_says_why():
    svc.save("F", "C1", "2024-25", 12 * CR, None, None)
    r = _withhold(60_00_000_00)
    assert r.applies and r.tds_paise > 0 and "is a buyer" in r.why


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(TW.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "F1", "role": "Partner", "email": "p@f1.test",
                                                          "auth_user_id": "a1"}
    return TestClient(app)


def test_the_turnover_is_recorded_and_read_back_with_its_reading(client):
    r = client.put("/api/tds-workspace/buyer-turnover", json={"client_id": "C1", "financial_year": "2025-26",
                                                              "turnover_paise": 11 * CR})
    assert r.json()["success"], r.text
    got = client.get("/api/tds-workspace/buyer-turnover", params={"client_id": "C1", "financial_year": "2026-27"}).json()["data"]
    assert got["is_buyer"] is True and got["preceding_year"] == "2025-26" and got["years"][0]["financial_year"] == "2025-26"
    none = client.get("/api/tds-workspace/buyer-turnover", params={"client_id": "C1", "financial_year": "2028-29"}).json()["data"]
    assert none["is_buyer"] is None and none["turnover_paise"] is None


def test_a_negative_turnover_is_refused(client):
    r = client.put("/api/tds-workspace/buyer-turnover", json={"client_id": "C1", "financial_year": "2025-26", "turnover_paise": -1})
    assert r.status_code == 422


# ── The independent review of 18-12-2026 (IST) ──────────────────────────────────────────────────────────────────────────────────

def test_a_bill_the_buyer_test_stops_still_absorbs_the_advance(monkeypatch):
    """An advance of ₹60 lakh was paid and counted in the year; the ₹60 lakh bill that follows withholds nothing for a client that
    is not a buyer, and must still absorb the advance. Before the fix it absorbed nothing, so once the turnover was corrected upward
    the next bill was charged on the advance AND the bill."""
    svc.save("F", "C1", "2024-25", 8 * CR, None, None)
    agg = vendor_tds.Aggregate(base_paise=60_00_000_00, unadjusted_advance_paise=60_00_000_00)
    monkeypatch.setattr(vendor_tds, "aggregate_so_far", lambda *a, **k: agg)
    r = vendor_tds.resolve_resident_tds(VENDOR, "194Q", 60_00_000_00, "2025-08-10", "F", stores.CURRENT, client_id="C1",
                                        adjust_against_advances=True)
    assert r.tds_paise == 0 and not r.applies
    assert r.advance_adjusted_paise == 60_00_000_00
    assert "already charged as an advance" in r.why


def test_a_194q_deduction_typed_with_no_supplier_asks_the_buyer_test(client):
    """The test is a fact about the CLIENT: a deduction typed on the TDS screen with no supplier named withholds nothing for a
    client recorded under the limit, as a bill or a named supplier would; before the fix this door charged 0.1%."""
    svc.save("F1", "C1", "2024-25", 8 * CR, None, None)
    body = {"client_id": "C1", "deductee_name": "A goods supplier", "deductee_pan": "AAAPB1234C", "section": "194Q",
            "payment_amount_paise": 60_00_000_00, "transaction_date": "2025-08-10"}
    r = client.post("/api/tds-workspace/deductions/preview", json=body)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["tds_paise"] == 0
    assert "is not a buyer" in (data["explain"].get("why") or "")
    stores.CLIENT_BUSINESS_TURNOVER.clear()
    charged = client.post("/api/tds-workspace/deductions/preview", json=body).json()["data"]
    assert charged["tds_paise"] > 0 and "which is not recorded" in (charged["explain"].get("why") or "")

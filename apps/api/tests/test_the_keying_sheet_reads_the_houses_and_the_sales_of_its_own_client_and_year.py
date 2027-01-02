"""POST-B-128, the reading half: whose worksheet, whose register and which year the return's rows come from."""
from __future__ import annotations

import pytest

from services import income_tax_worksheet_service as worksheets
from services import itr_schedule_rows_service as rows
from tests.e2e_harness import FakeDB
from tests import stores

FIRM, CLIENT, OTHER = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"
FILING = {"client_id": CLIENT, "financial_year": "2025-26", "assessment_year": "2026-27", "itr_form": "ITR-2"}


def _gain(gain_id: str, name: str, **over) -> dict:
    return {"id": gain_id, "firm_id": FIRM, "client_id": CLIENT, "asset_description": name, "asset_type": "gold", "purchase_date": "2015-05-01",
            "sale_date": "2025-06-02", "purchase_cost_paise": 1_00_000_00, "improvement_cost_paise": 0, "sale_value_paise": 2_50_000_00, "gain_type": "LTCG",
            "transferred_asset_nature": None, "is_listed_security": None, "fmv_31_01_2018_paise": None, "is_zero_coupon_bond": None,
            "assessee_type": None, "improvements": None, "transfer_expense_paise": 0, **over}


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(rows, "itr_profile_for", lambda client_id, firm_id=None: ("Individual", False))
    monkeypatch.setattr(rows.cgx.cos, "itr_profile_for", lambda client_id, firm_id=None: ("Individual", False))
    yield stores.serve(FakeDB(), monkeypatch)


def _sheet(db, computation=None, **filing) -> dict[str, dict]:
    return {s["title"]: s for s in rows.for_filing(db, firm_id=FIRM, filing={**FILING, **filing}, computation=computation or {})}


def _titles(schedule: dict) -> list[str]:
    return [b["title"] for b in schedule["blocks"]]


def test_only_the_years_sales_of_the_filings_own_client_are_on_it(db):
    db.seed("capital_gains", _gain("a", "This year"))
    db.seed("capital_gains", _gain("b", "First day", sale_date="2025-04-01"))
    db.seed("capital_gains", _gain("c", "Last day", sale_date="2026-03-31"))
    db.seed("capital_gains", _gain("d", "Day before", sale_date="2025-03-31"))
    db.seed("capital_gains", _gain("e", "Day after", sale_date="2026-04-01"))
    db.seed("capital_gains", _gain("f", "Another client's", client_id=OTHER))
    db.seed("capital_gains", _gain("g", "Another firm's", firm_id=OTHER))
    (block,) = _sheet(db)["Capital gains"]["blocks"]
    assert block["says"][0] == "3 sales added together: First day, This year, Last day."


def test_a_claim_the_working_allowed_is_taken_off_and_one_it_refused_is_not(db):
    db.seed("capital_gains", _gain("a", "Plot", asset_type="property", transferred_asset_nature="land_or_building", sale_value_paise=1_00_00_000_00))
    for claim, day in (("in-time", "2025-09-01"), ("too-late", "2026-06-01")):
        db.seed("capital_gain_reinvestments", {
            "id": claim, "firm_id": FIRM, "capital_gain_id": "a", "section": "54EC", "new_asset_description": claim, "acquisition_kind": None,
            "acquisition_date": day, "cost_paise": 10_00_000_00, "cgas_deposit_paise": 0, "cgas_deposit_date": None, "other_residential_houses_owned": None,
            "agricultural_use_two_years": None, "new_asset_transferred_on": None, "notes": None, "created_at": f"{day}T00:00:00+00:00"})
    got = _sheet(db)["Capital gains"]
    assert [t for t in _titles(got) if "deduction" in t] == ["Plot: deduction under section 54EC, in-time"]
    plot = next(b for b in got["blocks"] if b["title"].startswith("Plot: land"))
    assert next(x["amount_rupees"] for x in plot["boxes"] if x["label"] == "Total deduction") == 10_00_000


def test_a_register_row_that_cannot_be_read_is_named_and_the_rest_are_still_there(db):
    db.seed("capital_gains", _gain("a", "Good"))
    db.seed("capital_gains", _gain("b", "Broken", purchase_date=None))
    got = _sheet(db)["Capital gains"]
    assert "Good" in got["blocks"][0]["says"][0] and got["says"][-1].startswith("Not on this sheet, because the register's row could not be read: Broken.")


def test_the_houses_are_the_worksheets_and_the_regime_is_the_computations(db):
    worksheets.save(firm_id=FIRM, client_id=CLIENT, fy="2025-26", kind="house_property", use_new_regime=True, user_id="u",
                    payload={"properties": [{"key": "1", "name": "Home", "use": "self_occupied", "interest_paise": 1_50_000_00, "completion_fy": "2015-16"}]})
    interest = {}
    for regime in ("new", "old"):
        (home, _) = _sheet(db, {"regime": regime})["House property"]["blocks"]
        interest[regime] = next(x["amount_rupees"] for x in home["boxes"] if x["label"].startswith("Interest"))
    assert interest["new"] == 0 and interest["old"] > 0
    assert _sheet(db, client_id=OTHER) == {} and _sheet(db, financial_year="2024-25", assessment_year="2025-26") == {}


def test_a_worksheet_the_rules_refuse_answers_in_its_own_words(db):
    db.seed("income_tax_worksheets", {"id": "w", "firm_id": FIRM, "client_id": CLIENT, "financial_year": "2025-26", "worksheet_kind": "house_property", "payload_json": {"properties": [
        {"key": str(i), "name": f"Home {i}", "use": "self_occupied"} for i in range(3)]}})
    (only,) = _sheet(db)["House property"]["says"]
    assert only.startswith("The house property worksheet could not be worked: ")


def test_a_client_with_neither_gets_no_schedule(db):
    assert _sheet(db) == {}


def test_the_sheet_reads_every_answer_the_register_keeps(db):
    """Who sold, the year of each improvement (migration 1021) and what selling cost (1024). The select left the first two out, so the sheet asked again for
    answers already given and the sale was on no sheet."""
    db.seed("capital_gains", _gain("a", "Plot", asset_type="property", purchase_date="2010-06-01", sale_value_paise=90_00_000_00, assessee_type="resident_individual_huf",
                                   improvement_cost_paise=5_00_000_00, improvements=[{"cost_paise": 5_00_000_00, "financial_year": "2012-13"}],
                                   transfer_expense_paise=50_000_00))
    gains = _sheet(db)["Capital gains"]
    assert not any("is not on this sheet" in s for s in gains["says"])
    plot = next(b for b in gains["blocks"] if b["title"].startswith("Plot: land"))
    assert next(x["amount_rupees"] for x in plot["boxes"] if x["label"] == "Expenditure on the transfer") == 50_000


def test_a_sale_whose_selling_cost_nobody_has_said_is_named_and_left_off(db):
    db.seed("capital_gains", _gain("a", "Ring", transfer_expense_paise=None))
    says = " ".join(_sheet(db)["Capital gains"]["says"])
    assert "Ring is not on this sheet until this is recorded on the register: What did selling it cost" in says

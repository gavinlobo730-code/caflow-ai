"""The robot CA's Form 3CD register, its second year's blocks, and the return it puts right (POST-A-648).

THE RULES UNDER TEST
    * the year's register is answered once, before the AGM: every clause the product leaves to the CA has an answer, no omitted clause has
      one, and it is saved for review, never as finalised;
    * whether an audit is required is the product's answer: where it is not, nothing goes on the tracker; where it is, it is opened there;
    * a block of the second year opens at the first year's closing written-down value, under the name the product keeps it by, and an
      incomplete first year stops the robot in words;
    * a bridge the product says is incomplete stops the robot;
    * a year whose advance tax deadlines are all settled is still a year whose tax was paid;
    * a return that no longer says what the books say is revised once, before the fee begins, and only where no more tax is owed.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.income_tax import form_3cd
from scripts.robot_ca import company as co
from scripts.robot_ca.assets import Assets
from scripts.robot_ca.books import Books
from scripts.robot_ca.payroll import Payroll
from scripts.robot_ca.tax import Tax
from scripts.robot_ca.tax_audit import OMITTED, Facts, answers
from scripts.robot_ca.year_end import YearEnd, schedule
from tests.test_every_request_the_robot_ca_sends_is_one_its_door_accepts import _Product

FY = "2025-26"
CLIENT = "00000000-0000-4000-8000-000000000001"


def _robot(product=None, until=date(2026, 12, 24)):
    product = product or _Product()
    books, payroll = Books(product, say=lambda *_: None), Payroll(product, say=lambda *_: None)
    assets, tax = Assets(product, books, say=lambda *_: None), Tax(product, payroll, say=lambda *_: None)
    assets.register = {a.name: {"id": f"fa-{a.key}"} for a in co.ASSETS}
    said: list[str] = []
    ye = YearEnd(product, books, assets, tax, say=said.append)
    ye.setup(CLIENT, until)
    return product, ye, said


def _facts(fy=FY, **k):
    return Facts(**{"fy": fy, "audit_basis": "No audit is required.", "tax_charged_paise": 2_62_426_85, "interest_paise": 97_972_00,
                    "loan_most_owed_paise": 20_88_000_00, **k})


# ── the register ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fy", [FY, "2026-27"])
def test_every_clause_the_product_leaves_to_the_ca_has_an_answer_and_no_omitted_one_does(fy):
    given = answers(_facts(fy))
    left_to_the_ca = {c.code for c in form_3cd.CLAUSES if not c.derivable} - set(OMITTED)
    assert left_to_the_ca - set(given) == set()
    assert not set(given) & set(OMITTED)
    assert set(given) <= {c.code for c in form_3cd.CLAUSES}
    assert all(isinstance(v, str) and v.strip() for v in given.values())


def test_the_omitted_clauses_are_the_ones_the_register_says_are_omitted():
    assert {c.code for c in form_3cd.CLAUSES if c.heading.startswith("[Omitted")} == set(OMITTED)


def test_the_first_years_facts_are_said_in_the_first_year_only():
    first, second = answers(_facts()), answers(_facts("2026-27"))
    assert "01 Oct 2025 to 31 Mar 2026" in first["6"] and "01 Apr 2026 to 31 Mar 2027" in second["6"]
    assert first["7"] == "2026-27" and second["7"] == "2027-28"
    assert first["42"].startswith("Yes: Form 61A") and "31 May 2026" in first["42"] and "₹25,00,000" in first["42"]
    assert second["42"] == "No." and "lent" in first["31"] and "No loan or deposit was taken" in second["31"]


def test_the_figures_in_the_answers_are_the_products():
    given = answers(_facts())
    assert "₹2,62,426.85" in given["21"] and "₹97,972" in given["23"] and "₹20,88,000" in given["31"]
    assert "Income tax of" not in answers(_facts(tax_charged_paise=0))["21"], "a year that charged none says so by silence"


def test_the_register_is_saved_for_review_on_its_day_and_left_alone_after():
    product, ye, _ = _robot()
    for fy_day in (schedule(FY)["3cd"], schedule(FY)["3cd"]):
        ye.day(fy_day)
    saved = [b for m, p, b in product.writes if m == "PUT" and p.startswith("/api/income-tax/form-3cd?")]
    assert len(saved) == 1 and saved[0]["status"] == "review", "the register was saved twice, or as finalised"
    assert not product.unmatched and not product.invalid, (product.unmatched, product.invalid)
    assert not [p for m, p, b in product.writes if p == "/api/income-tax/tax-audits"], "no audit is required, so none is opened"
    assert "do not exceed" in saved[0]["clauses"]["8"], "clause 8 is the product's own sentence"
    marks = [b for m, p, b in product.writes if p == "/api/income-tax/form-3cd/clause-40/ledger"]
    assert [b["part"] for b in marks] == ["wages"], "the wages of making goods, and no other ledger"


def test_an_audit_the_product_says_is_required_is_opened_and_not_called_finished(monkeypatch):
    product, ye, _ = _robot()
    plain = product.get
    monkeypatch.setattr(product, "get", lambda path, params=None: {"required": True, "basis": "Required.", "form_type": "3CA-3CD"}
                        if path == "/api/income-tax/tax-audit/applicability" else plain(path, params))
    ye.day(schedule(FY)["3cd"])
    (opened,) = [b for m, p, b in product.writes if p == "/api/income-tax/tax-audits"]
    assert opened["status"] == "in_progress" and opened["turnover_paise"] == 62_78_250_00 and opened["form_type"] == "3CA-3CD"
    assert not product.unmatched and not product.invalid, (product.unmatched, product.invalid)


# ── section 32 ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_company_says_it_makes_goods_and_claims_no_additional_depreciation_once():
    product, ye, _ = _robot()
    ye._additional_depreciation()
    assert [b["section_32_1_iia_business"] for m, p, b in product.writes if p == "/api/income-tax/section-32/business"] == [True]
    said = {p.rsplit("/", 1)[1]: b["additional_depreciation_eligible"] for m, p, b in product.writes if "additional_depreciation_eligible" in b}
    assert said == {"fa-cutter": False, "fa-laptop": False}


def test_a_second_years_block_opens_at_what_the_first_left_under_the_products_own_name():
    product, ye, _ = _robot()
    product.section_32[FY] = {"is_complete": True, "blocks": [
        {"block_key": "Machinery and plant (general), 15%", "rate_percent": 15, "closing_wdv_paise": 8_78_750_00},
        {"block_key": "Computers including computer software, 40%", "rate_percent": 40, "closing_wdv_paise": 60_000_00}]}
    ye.blocks("2026-27")
    opened = {b["block_key"]: (b["rate_percent"], b["opening_wdv_paise"]) for m, p, b in product.writes
              if p == "/api/income-tax/section-32/blocks" and b["financial_year"] == "2026-27"}
    assert opened == {"Machinery and plant (general), 15%": (15, 8_78_750_00), "Computers including computer software, 40%": (40, 60_000_00)}
    assert not product.invalid, product.invalid


@pytest.mark.parametrize("working", [{}, {"is_complete": False, "statutory_gaps": ["1 asset is in no block."], "blocks": [{}]},
                                     {"is_complete": True, "blocks": []}])
def test_a_first_year_that_is_not_complete_opens_no_second_year(working):
    product, ye, _ = _robot()
    product.section_32[FY] = working
    with pytest.raises(SystemExit, match="section 32 working for 2025-26 is not complete"):
        ye.blocks("2026-27")
    assert not [b for m, p, b in product.writes if b.get("financial_year") == "2026-27"]


# ── the bridge and the tax paid ───────────────────────────────────────────────────────────────────────────────────────────

def test_an_incomplete_bridge_stops_the_robot_with_the_products_own_reason(monkeypatch):
    product, ye, _ = _robot()
    monkeypatch.setattr(product, "post", lambda path, body=None, **_: {
        "taxable_income_paise": 7_80_273_64, "is_complete": False, "missing": ["depreciation_under_section_32"], "reasons": ["Not complete."]})
    with pytest.raises(SystemExit, match="incomplete.*depreciation_under_section_32; Not complete"):
        ye.tax_for(FY)


def test_a_settled_years_advance_tax_is_still_counted_and_still_on_the_bank(monkeypatch):
    """October 2026 on the live company: every FY 2025-26 instalment was settled, so the robot remembered none of them and paid the year's
    whole tax again."""
    product, ye, _ = _robot()
    product.advance_tax[FY] = [{"installment_number": 3, "paid_amount_paise": 2_31_084_00, "paid_date": "2025-12-15", "challan_number": "97337"}]
    monkeypatch.setattr(product, "get", lambda path, params=None, plain=product.get: {"obligations": []}
                        if path == "/api/compliance/obligations" else plain(path, params))
    ye.tax.client = CLIENT
    ye.tax.read_deadlines(date(2026, 10, 12))
    assert ye._paid(FY) == 2_31_084_00
    assert [(on, paise) for on, _, paise in ye.tax.lines(date(2026, 10, 12))] == [(date(2025, 12, 15), -2_31_084_00)]
    ye.self_assessment(FY, date(2026, 10, 12))
    (challan,) = [b for m, p, b in product.writes if p == "/api/income-tax/self-assessment"]
    assert challan["tax_paise"] == 3_00_000_00 - 2_31_084_00


# ── the return put right ──────────────────────────────────────────────────────────────────────────────────────────────────

def _with_a_return_on_record(declared: int, *, paid=4_00_000_00, revised=None):
    product = _Product()
    product.audit_answers[FY] = {"1": co.COMPANY_NAME}
    filings = [{"id": "itr-1", "financial_year": FY, "return_type": "original", "status": "filed", "computation_snapshot_id": "snap-1"}]
    filings += revised or []
    plain = product.get

    def get(path, params=None):
        if path == "/api/itr/filings":
            return filings
        if path == "/api/itr/snapshots":
            return [{"id": "snap-1", "business_income_paise": declared}]
        return plain(path, params)
    product.get = get
    product, ye, said = _robot(product)
    ye.tax.paid = {FY: [{"installment_number": 3, "paid_amount_paise": paid, "paid_date": "2025-12-15"}]}
    return product, ye, said


def _made(product):
    return [b for m, p, b in product.writes if p == "/api/itr/filings"]


def test_a_return_that_no_longer_says_what_the_books_say_is_revised():
    product, ye, said = _with_a_return_on_record(7_80_273_64)
    ye.look_back(date(2026, 12, 24))
    (made,) = _made(product)
    assert made["return_type"] == "revised" and made["original_filing_id"] == "itr-1" and made["assessment_year"] == "2026-27"
    assert [b["filed_date"] for m, p, b in product.writes if p == "/api/filing-demo/itr/record"] == ["2026-12-24"]
    assert ye.done["revised_returns"] == 1 and "declared ₹7,80,273.64 and the books now give ₹12,00,000" in said[-1]
    assert not product.unmatched and not product.invalid, (product.unmatched, product.invalid)


@pytest.mark.parametrize("case, kwargs, day", [
    ("the return is right", {"declared": 12_00_000_00}, date(2026, 12, 24)),
    ("more tax is owed first", {"declared": 7_80_273_64, "paid": 1_00_000_00}, date(2026, 12, 24)),
    ("the fee has begun", {"declared": 7_80_273_64}, date(2027, 1, 1)),
    ("it was revised once", {"declared": 7_80_273_64, "revised": [
        {"id": "itr-2", "financial_year": FY, "return_type": "revised", "status": "filed", "computation_snapshot_id": "snap-1"}]}, date(2026, 12, 24)),
])
def test_a_return_is_left_alone_when(case, kwargs, day):
    product, ye, _ = _with_a_return_on_record(kwargs.pop("declared"), **kwargs)
    ye.look_back(day)
    assert _made(product) == [] and ye.done["revised_returns"] == 0, case


def test_a_revision_a_night_stopped_in_is_taken_up_and_not_made_again():
    product, ye, _ = _with_a_return_on_record(7_80_273_64, revised=[
        {"id": "itr-2", "financial_year": FY, "return_type": "revised", "status": "review", "computation_snapshot_id": "snap-2"}])
    ye.look_back(date(2026, 12, 24))
    assert _made(product) == []
    assert [b["new_status"] for m, p, b in product.writes if p == "/api/itr/filings/itr-2/transition"] == ["partner_review", "ready_for_filing"]
    assert [b["ref"] for m, p, b in product.writes if p == "/api/filing-demo/itr/record"] == [{"filing_id": "itr-2"}]


def test_a_register_whose_day_went_by_with_nothing_saved_is_answered_at_the_end_of_the_night():
    product, ye, _ = _robot()
    ye.look_back(date(2026, 12, 24))
    assert set(product.audit_answers) == {FY}
    assert not [p for m, p, b in product.writes if p.startswith("/api/itr/")], "a company with no return on record has none to revise"


def test_the_robots_night_ends_by_looking_back():
    import inspect

    from scripts.robot_ca import __main__ as night
    assert "year_end.look_back(last)" in inspect.getsource(night.run_the_night)

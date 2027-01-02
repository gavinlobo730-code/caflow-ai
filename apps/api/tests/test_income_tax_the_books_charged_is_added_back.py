"""The bridge from the books' profit to taxable income starts from the profit BEFORE income tax (POST-A-890).

WHAT WAS WRONG. The bridge opened on the Profit & Loss's net profit, which is struck after the year's own tax, and nothing added that tax back or
said it had not been. So from the day a year-end tax provision was posted, the taxable income the screen gave was lower by the whole provision,
under a sentence saying every adjustment the product knows of has a figure. The robot CA's first year showed it: the provision was worked on
Rs 10,42,700.49, and once it was posted the same request answered Rs 7,80,273.64, which is what its return of income for FY 2025-26 was
prepared on.

THE LAW, READ IN THE STORED TEXTS. The 1961 Act, section 40(a)(ii), and the 2025 Act, section 35(a): tax on the income is no deduction, and
neither is the surcharge or cess on it.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.income_tax import book_to_tax_bridge as bridge
from routers import income_tax as it
from models import income_tax_requests
from tests import seams
from services import book_to_tax_service as b2t

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
USER = {"firm_id": "F1", "id": "u1", "auth_user_id": "a1", "email": "ca@f.test", "role": "Partner"}

#: The robot company's own year, in paise: what its Profit & Loss held before and after its provision.
BEFORE_TAX, PROVISION = 10_42_700_49, 2_62_426_85


def _ledger(monkeypatch, *, net: int, tax_lines=(), where="operating_expenses"):
    """The Profit & Loss the reporting service would answer, and nothing else of the books."""
    pl = {"net_profit_paise": net, "cost_of_sales": {"lines": []}, "operating_expenses": {"lines": [
        # Neither is tax on income, and a match on the word "tax" would take both.
        {"account_name": "Professional Tax", "schedule_iii_caption": "Employee benefits expense", "amount_paise": 2_500_00},
        {"account_name": "Property Tax", "schedule_iii_caption": "Other expenses", "amount_paise": 9_000_00}]}}
    pl[where]["lines"] += [{"account_name": name, "schedule_iii_caption": "Tax expense", "amount_paise": paise} for name, paise in tax_lines]
    reads = []

    class Reporting:
        def profit_loss(self, *a, **k):
            reads.append(a)
            return pl
    monkeypatch.setattr("services.reporting_engine.scoped_reporting_service", lambda user: Reporting())
    monkeypatch.setattr(b2t, "section_43bh_disallowance", lambda *a: b2t.DerivedInput(0, "none", True))
    monkeypatch.setattr(b2t, "gratuity_provided", lambda *a: b2t.DerivedInput(0, "none", True))
    monkeypatch.setattr(b2t, "fixed_assets_in_the_profit", lambda *a: dict.fromkeys(b2t._ON_ASSETS, b2t.DerivedInput(0, "none", True)))
    monkeypatch.setattr(b2t, "depreciation_per_books", lambda *a: b2t.DerivedInput(0, "none", True))
    seams.put(monkeypatch, "income_tax", "assert_client_access", lambda *a, **k: None)
    seams.put(monkeypatch, "income_tax", "_db", lambda: object())
    monkeypatch.setattr("services.section_32_service.section_32_service.assemble", lambda *a, **k: {"allowance_is_complete": True, "allowance_paise": 0})
    return reads


def _bridge(fy="2025-26", **supplied):
    return it.book_to_tax_bridge(req=income_tax_requests.BookToTaxBridgeRequest(client_id="C1", fy=fy, **supplied), current_user=USER)["data"]


def _tax_line(answer):
    return next((line for line in answer["lines"] if line["label"] == "Income tax charged in the accounts"), None)


def test_a_posted_provision_does_not_lower_taxable_income(monkeypatch):
    _ledger(monkeypatch, net=BEFORE_TAX)
    before = _bridge()
    reads = _ledger(monkeypatch, net=BEFORE_TAX - PROVISION, tax_lines=[("Current Tax", PROVISION)])
    after = _bridge()
    assert before["taxable_income_paise"] == after["taxable_income_paise"] == BEFORE_TAX
    assert after["book_profit_paise"] == 7_80_273_64, "the bridge still opens on the figure the client has read"
    line = _tax_line(after)
    assert (line["amount_paise"], line["direction"], line["reference"]) == (PROVISION, "add", "IT Act 1961, §40(a)(ii)")
    assert after["foots"] and after["is_complete"]
    assert after["lines"][0] == line, "profit before tax comes first: every other adjustment is to it"
    assert _tax_line(before) is None, "a year with no tax charged prints no line of nothing"
    assert len(reads) == 1, "the profit and its tax are one read of the Profit & Loss"


def test_only_the_tax_expense_caption_is_taken_wherever_the_statement_puts_it(monkeypatch):
    _ledger(monkeypatch, net=100, tax_lines=[("Current Tax", 30), ("Deferred Tax", 5)], where="cost_of_sales")
    assert _tax_line(_bridge())["amount_paise"] == 35


def test_a_tax_credit_is_taken_off(monkeypatch):
    """Deferred tax reversing can leave the year's tax expense negative: the profit was raised by it."""
    _ledger(monkeypatch, net=1_000_00, tax_lines=[("Deferred Tax", -200_00)])
    answer = _bridge()
    assert answer["taxable_income_paise"] == 800_00 and answer["foots"]
    assert _tax_line(answer)["direction"] == "deduct"


def test_a_profit_somebody_typed_is_not_added_to_and_the_answer_says_so(monkeypatch):
    reads = _ledger(monkeypatch, net=7_80_273_64, tax_lines=[("Current Tax", PROVISION)])
    answer = _bridge(book_profit_paise=BEFORE_TAX)
    assert answer["taxable_income_paise"] == BEFORE_TAX and _tax_line(answer) is None and reads == []
    assert b2t.TAX_NOT_ADDED_BACK in answer["reasons"]
    assert b2t.TAX_NOT_ADDED_BACK not in _bridge()["reasons"]


def test_an_unread_ledger_leaves_the_bridge_incomplete(monkeypatch):
    _ledger(monkeypatch, net=1)

    def gone(user):
        raise RuntimeError("the ledger did not answer")
    monkeypatch.setattr("services.reporting_engine.scoped_reporting_service", gone)
    answer = _bridge()
    assert answer["is_complete"] is False and b2t.TAX_UNREAD.source in answer["reasons"]


@pytest.mark.parametrize("fy, said", [("2025-26", bridge.TAX_ON_INCOME_1961), ("2026-27", bridge.TAX_ON_INCOME_2025)])
def test_the_line_names_the_act_of_its_own_year(monkeypatch, fy, said):
    _ledger(monkeypatch, net=1, tax_lines=[("Current Tax", 1)])
    assert _tax_line(_bridge(fy))["reference"] == said


def test_both_acts_say_so():
    def words(name):
        return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))
    old = words("ita-1961-pages-0101-0200.txt")
    assert "(ii) any sum paid on account of any rate or tax levied on the profits or gains of any business or profession" in old
    assert "the term \"tax\" shall include and shall be deemed to have always included any surcharge or cess, by whatever name called, on such tax" in old
    new = words("income-tax-act-2025.txt")
    assert "(a) any amount on account of–– (i) tax paid on income;" in new and "and shall include any surcharge or cess on such tax, by whatever name called" in new

"""An LLP's two yearly filings (POST-A-614): Form 8 is the year-end statements in the form's own lines, Form 11 is the partners' record, and neither guesses.

Held to the forms as substituted in 2022 and to MCA's own kits, both stored. The services run over a double of the database with the year-end statements handed in; the
two tables and what they refuse are `test_956_..._pg.py`.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from domain import compliance_engine as ce
from domain.mca import llp_filing, llp_form_8, llp_form_11
from services import llp_annual_service as service
from tests.e2e_harness import FakeDB

FIRM, LLP, COMPANY, FY = "F1", "C-LLP", "C-CO", "2025-26"
LAKH = 1_00_000 * 100


def acct(aid, line, paise, **more):
    return {"account_id": aid, "schedule_line": line, "balance_paise": paise, "opening_paise": 0, "fy_debit_paise": 0, "fy_credit_paise": 0, **more}


#: Assets 95 lakh. Partners' accounts 25 lakh and the year's profit of 5 lakh, 65 lakh owed.
NOW = [
    acct("capital", "share_capital", 25 * LAKH), acct("term-loan", "long_term_borrowings", 20 * LAKH), acct("overdraft", "short_term_borrowings", 5 * LAKH),
    acct("creditors", "trade_payables", 30 * LAKH), acct("gst", "other_current_liabilities", 6 * LAKH), acct("tax-due", "short_term_provisions", 2 * LAKH),
    acct("warranty", "long_term_provisions", 2 * LAKH),
    acct("plant", "tangible_assets", 40 * LAKH), acct("plant-dep", "tangible_assets", -10 * LAKH), acct("software", "intangible_assets", 5 * LAKH),
    acct("stock", "inventories", 15 * LAKH), acct("debtors", "trade_receivables", 30 * LAKH), acct("bank", "cash_and_bank", 10 * LAKH), acct("deposit", "other_non_current_assets", 5 * LAKH),
    acct("sales", "revenue_from_operations", 90 * LAKH), acct("interest-in", "other_income", 1 * LAKH),
    acct("purchases", "purchases_of_stock_in_trade", 60 * LAKH), acct("stock-change", "changes_in_inventories", -3 * LAKH),
    acct("wages", "employee_benefit_expense", 12 * LAKH), acct("partners-pay", "employee_benefit_expense", 4 * LAKH), acct("bank-interest", "finance_costs", 2 * LAKH),
    acct("dep", "depreciation_and_amortisation", 3 * LAKH), acct("electricity", "other_expenses", 2 * LAKH), acct("audit", "other_expenses", 1 * LAKH),
    acct("sundry", "other_expenses", 3 * LAKH), acct("income-tax", "current_tax", 2 * LAKH),
]
CHART = [("capital", "Partners' Capital", None, None), ("term-loan", "HDFC Term Loan", None, None), ("overdraft", "Bank Overdraft", None, None), ("creditors", "Trade Payables", None, None),
         ("gst", "GST Payable", None, None), ("tax-due", "Provision for Income Tax", None, None), ("warranty", "Provision for Warranty", None, None), ("plant", "Plant & Machinery", None, None),
         ("plant-dep", "Accumulated Depreciation", None, None), ("software", "Software", None, None), ("stock", "Inventory", None, None), ("debtors", "Trade Receivables", None, None),
         ("bank", "HDFC Bank", None, None), ("deposit", "Security Deposits", None, None), ("sales", "Sales", None, None), ("interest-in", "Interest Received", None, None),
         ("purchases", "Purchases", None, None), ("stock-change", "Change in Stock", None, None), ("wages", "Salaries", None, None), ("partners-pay", "Partners' Remuneration", None, None),
         ("bank-interest", "Bank Interest", None, None), ("dep", "Depreciation", None, None), ("electricity", "Electricity", None, "power_and_fuel"), ("audit", "Audit Fees", None, "audit_fee"),
         ("sundry", "Sundry Expenses", None, None), ("income-tax", "Income Tax", None, None)]


def statements(accounts, assets, profit):
    sales = sum(a["balance_paise"] for a in accounts if a["schedule_line"] == "revenue_from_operations")
    return {"accounts": accounts, "profit_loss": {"income": {"revenue_from_operations": sales}},
            "balance_sheet": {"total_equity_and_liabilities_paise": assets, "total_assets_paise": assets, "profit_for_the_year_paise": profit}}


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": LLP, "firm_id": FIRM, "client_name": "Alpha LLP", "legal_name": "Alpha Traders LLP", "entity_type": "LLP", "pan": "AAAFA1234A"})
    db.seed("clients", {"id": COMPANY, "firm_id": FIRM, "client_name": "Beta", "legal_name": "Beta Private Limited", "entity_type": "Private Limited", "pan": None})
    for aid, name, key, head in CHART:
        db.seed("chart_of_accounts", {"id": aid, "firm_id": FIRM, "client_id": LLP, "account_name": name, "system_account_key": key, "itr_head": head})
    books = {FY: statements(NOW, 95 * LAKH, 5 * LAKH), "2024-25": statements([], 0, 0), "2026-27": statements([], 0, 0)}
    monkeypatch.setattr(service, "generate_financial_statements", lambda _db, _c, _f, start, _e, **_k: books[f"{start[:4]}-{int(start[2:4]) + 1:02d}"])
    monkeypatch.setattr(service, "privileged_for", lambda d: d)
    monkeypatch.setattr(service, "ist_today", lambda: date(2026, 5, 1))
    return db


def partner(pid, name, **more):
    return {"id": pid, "firm_id": FIRM, "client_id": LLP, "kind": "individual", "body_type": None, "name": name, "designated": True, "identifier_kind": "DPIN", "identifier": f"0000{pid}",
            "appointed_on": "2020-04-01", "ceased_on": None, "obligation_paise": 10 * LAKH, "received_paise": 8 * LAKH, "resident_in_india": True, "removed_at": None, **more}


def _seed(db, *rows):
    for r in rows:
        db.seed("llp_partners", r)


# ── Form 8 ───────────────────────────────────────────────────────────────────

def _lines(form):
    return {ln["key"]: ln["now_paise"] for ln in form["lines"]}


def test_every_rupee_of_the_statements_is_on_a_line_of_the_form_or_waits_by_name(world):
    _seed(world, partner("1", "Asha"), partner("2", "Bela"))
    form = service.form_8(world, FIRM, LLP, FY)
    got = _lines(form)
    assert (got["gross_fixed_assets"], got["depreciation_to_date"]) == (45 * LAKH, -10 * LAKH), "software is among the fixed assets, and the depreciation is taken off apart"
    assert (got["trade_payables"], got["short_term_borrowings"], got["other_liabilities"], got["other_assets"]) == (30 * LAKH, 5 * LAKH, 6 * LAKH, 5 * LAKH)
    assert (got["contribution_received"], got["reserves_and_surplus"]) == (16 * LAKH, 14 * LAKH), "the partners' accounts and the profit are thirty lakh, sixteen of it contribution"
    assert (got["power_and_fuel"], got["auditors"], got["other_expenses"], got["change_in_stock"]) == (2 * LAKH, 1 * LAKH, 3 * LAKH, 3 * LAKH)
    assert got["provision_for_taxation"] == 2 * LAKH
    waiting = {a["name"]: a["asks"] for a in form["accounts"] if a["line"] is None}
    assert set(waiting) == {"HDFC Term Loan", "Provision for Warranty"} and "secured" in waiting["HDFC Term Loan"]
    sides = {ln["key"]: ln["side"] for ln in form["lines"]}
    held = sum(a["paise"] for a in form["accounts"] if a["line"] is None)
    assert sum(v for k, v in got.items() if sides[k] == "liability") + held == sum(v for k, v in got.items() if sides[k] == "asset") == 95 * LAKH
    assert sum(v for k, v in got.items() if sides[k] == "income") - sum(v for k, v in got.items() if sides[k] == "expense") == 5 * LAKH
    assert form["totals"][0]["profit_before_tax_paise"] == 7 * LAKH and form["first_statement"] is True


def test_the_line_a_ca_chose_is_kept_and_still_holds_the_year_after(world):
    _seed(world, partner("1", "Asha"), partner("2", "Bela"))
    service.keep_answers(world, FIRM, LLP, "form_8", "2024-25", {"account_lines": {"term-loan": "secured_loans", "warranty": "provision_for_contingencies"}}, None)
    got = _lines(service.form_8(world, FIRM, LLP, FY))
    assert (got["secured_loans"], got["provision_for_contingencies"]) == (20 * LAKH, 2 * LAKH)
    service.keep_answers(world, FIRM, LLP, "form_8", FY, {"account_lines": {"term-loan": "unsecured_loans"}}, None)
    got = _lines(service.form_8(world, FIRM, LLP, FY))
    assert (got["secured_loans"], got["unsecured_loans"]) == (0, 20 * LAKH)


def test_an_account_cannot_be_put_where_it_would_unbalance_the_form(world):
    loan, sales, capital = acct("l", "long_term_borrowings", 1), acct("s", "revenue_from_operations", 1), acct("c", "share_capital", 1)
    assert llp_form_8.may_be(loan, "secured_loans") and not llp_form_8.may_be(loan, "inventories") and not llp_form_8.may_be(loan, "reserves_and_surplus")
    assert llp_form_8.choices_for(sales) == [] and llp_form_8.choices_for(capital) == []
    assert llp_form_8.line_for(loan, "inventories") == (None, False, llp_form_8.ASKED["long_term_borrowings"])
    with pytest.raises(ValueError):
        llp_form_8.column(NOW, chosen={}, total_liabilities_paise=95 * LAKH, total_assets_paise=96 * LAKH, profit_after_tax_paise=5 * LAKH, contribution_received_paise=None)


def test_what_the_books_cannot_say_is_asked_and_never_filled(world):
    _seed(world, partner("1", "Asha", received_paise=None), partner("2", "Bela"))
    form = service.form_8(world, FIRM, LLP, FY)
    assert _lines(form)["contribution_received"] == 0 and form["contribution"]["received_paise"] is None
    said = " ".join(form["gaps"])
    for words in ("HDFC Term Loan, Provision for Warranty", "contribution received", "turnover divides", "went to the partners' accounts", "contingent liability", "able to pay its debts", "every charge"):
        assert words in said, words
    assert form["appropriation"][0] is None


def test_a_contribution_the_books_do_not_hold_is_named(world):
    _seed(world, partner("1", "Asha", received_paise=20 * LAKH, obligation_paise=30 * LAKH), partner("2", "Bela", received_paise=5 * LAKH))
    held = lambda: [g for g in service.form_8(world, FIRM, LLP, FY)["gaps"] if "the books hold" in g]                    # noqa: E731
    assert held() == [], "twenty-five lakh received and twenty-five lakh in the partners' accounts before the year's profit"
    service.keep_answers(world, FIRM, LLP, "form_11", FY, {"partner_figures": {"2": {"received_paise": 6 * LAKH}}}, None)
    assert len(held()) == 1 and "₹26,00,000.00 was received" in held()[0] and "the books hold ₹25,00,000.00" in held()[0]


def test_the_turnover_by_kind_has_to_come_to_the_turnover(world):
    _seed(world, partner("1", "Asha"), partner("2", "Bela"))
    service.keep_answers(world, FIRM, LLP, "form_8", FY, {"turnover": {"domestic_traded": 70 * LAKH, "export_traded": 10 * LAKH}, "to_partners_paise": 5 * LAKH}, None)
    form = service.form_8(world, FIRM, LLP, FY)
    assert any("comes to ₹80,00,000.00 and the books' turnover is ₹90,00,000.00" in g for g in form["gaps"])
    assert form["appropriation"][0] == {"to_partners_paise": 5 * LAKH, "to_reserves_paise": 0}


@pytest.mark.parametrize("turnover, contribution, needed", [(39, 20, False), (41, 26, True), (41, 20, None), (39, 26, None), (None, 20, None)])
def test_where_the_rule_and_the_guide_differ_on_the_audit_neither_is_chosen(turnover, contribution, needed):
    got = llp_filing.audit(None if turnover is None else turnover * LAKH, contribution * LAKH)
    assert got["needed"] is needed and "24(8)" in got["rule"]


# ── Form 11 ──────────────────────────────────────────────────────────────────

def test_a_partner_who_left_in_the_year_is_on_the_return_and_not_in_the_count(world):
    _seed(world, partner("1", "Asha"), partner("2", "Bela"), partner("3", "Chand", ceased_on="2025-09-30", designated=False), partner("4", "Dev", ceased_on="2025-03-31"),
          partner("5", "Esha", appointed_on="2026-04-10"), partner("6", "Last day", ceased_on="2026-03-31", designated=False),
          partner("7", "Omega Private Limited", kind="body_corporate", body_type="company", identifier_kind="CIN", designated=False, resident_in_india=None))
    form = service.form_11(world, FIRM, LLP, FY)
    assert [p["name"] for p in form["partners"]] == ["Asha", "Bela", "Chand", "Last day", "Omega Private Limited"]
    assert (form["partner_count"], form["designated_count"], form["obligation_paise"], form["received_paise"]) == (3, 2, 30 * LAKH, 24 * LAKH)
    rows = {r["key"]: (r["partners"], r["designated_resident"], r["designated_others"], r["total"]) for r in form["summary"]}
    assert rows["individual"] == (0, 2, 0, 2) and rows["company"] == (1, 0, 0, 1)


def test_the_years_own_figure_stands_in_place_of_todays(world):
    _seed(world, partner("1", "Asha"), partner("2", "Bela"))
    service.keep_answers(world, FIRM, LLP, "form_11", FY, {"partner_figures": {"1": {"received_paise": 3 * LAKH}}}, None)
    assert service.form_11(world, FIRM, LLP, FY)["received_paise"] == 11 * LAKH
    assert service.form_8(world, FIRM, LLP, FY)["contribution"]["received_paise"] == 11 * LAKH, "MCA asks for the same figure on both forms, so there is one"


def test_what_is_missing_is_named_and_a_part_is_never_the_whole(world):
    _seed(world, partner("1", "Asha", obligation_paise=None, resident_in_india=None, identifier=None, identifier_kind=None, appointed_on=None))
    form = service.form_11(world, FIRM, LLP, FY)
    said = " ".join(form["gaps"])
    assert form["obligation_paise"] is None and form["certified_by"]["who"] == "designated_partner", "ninety lakh of turnover is within five crore whatever the contribution"
    for words in ("agreed to contribute is not recorded for Asha", "resident in India (120 days", "No identification number is recorded for Asha", "day of appointment is not recorded for Asha",
                  "has 1 designated partner. Section 7(1)"):
        assert words in said, words
    assert llp_form_11.build([], start=date(2025, 4, 1), end=date(2026, 3, 31), turnover_paise=0, answers={})["gaps"] == ["No partner is recorded for this year. Add the partners first."]


def test_who_certifies_follows_the_rule_as_it_is_written():
    crore = 100 * LAKH
    who = lambda turnover, agreed: llp_form_11.certified_by(turnover, agreed)["who"]           # noqa: E731
    assert who(5 * crore, 9 * crore) == "designated_partner" and who(6 * crore, 50 * LAKH) == "designated_partner" and who(6 * crore, 51 * LAKH) == "company_secretary"
    assert who(None, 51 * LAKH) is None and who(6 * crore, None) is None


# ── the dates and the money ──────────────────────────────────────────────────

def test_the_two_days_and_the_fee_tables_are_the_kits():
    assert ce.llp_form_11_due_date(2026) == date(2026, 5, 30) and ce.llp_form_8_due_date(2026) == date(2026, 10, 30)
    assert [llp_filing.normal_fee_paise(x * LAKH) for x in (1, 5, 10, 25, 100, 101)] == [50_00, 100_00, 150_00, 200_00, 400_00, 600_00]
    late = llp_filing.late_fee_paise
    assert [late("form_8", 200_00, d, True) for d in (0, 1, 15, 16, 31, 61, 91, 181)] == [0, 200_00, 200_00, 400_00, 800_00, 1200_00, 2000_00, 3000_00]
    assert [late("form_8", 200_00, d, False) for d in (15, 16, 31, 61, 91, 181)] == [200_00, 800_00, 1600_00, 2400_00, 4000_00, 6000_00]
    assert late("form_8", 200_00, 370, True) == 3000_00 + 10 * 10_00 and late("form_8", 200_00, 370, False) == 6000_00 + 10 * 20_00
    assert late("form_11", 200_00, 370, True) == 5000_00 and late("form_11", 200_00, 370, False) == 10_000_00


def test_a_fee_that_turns_on_what_nobody_recorded_is_not_a_figure():
    cost = llp_filing.cost("form_11", FY, date(2026, 6, 20), contribution_paise=20 * LAKH, small=None)
    assert cost["days_late"] == 21 and cost["total_paise"] is None and "₹400 for a small LLP and ₹800 for any other" in cost["why"]
    assert llp_filing.cost("form_11", FY, date(2026, 6, 20), contribution_paise=None, small=True)["normal_fee_paise"] is None
    assert llp_filing.cost("form_11", FY, date(2026, 6, 5), contribution_paise=20 * LAKH, small=None)["total_paise"] == 400_00, "up to fifteen days the two are one"
    assert llp_filing.penalty("form_8", 0) is None and llp_filing.penalty("form_8", 700)["partner_paise"] == 50_000_00


# ── who and what ─────────────────────────────────────────────────────────────

def test_only_a_client_that_is_an_llp_has_them(world):
    with pytest.raises(HTTPException) as e:
        service.form_8(world, FIRM, COMPANY, FY)
    assert e.value.status_code == 422 and "recorded as Private Limited" in e.value.detail
    with pytest.raises(HTTPException) as e:
        service.form_11(world, "OTHER-FIRM", LLP, FY)
    assert e.value.status_code == 404


def test_an_llp_is_given_its_own_two_dates_and_not_a_companys():
    from services.compliance_obligation_service import obligations_for_service
    kinds = lambda entity: {o["obligation_type"]: str(o["due_date"])[:10] for o in obligations_for_service("ROC annual filing", FY, entity_type=entity)}      # noqa: E731
    assert kinds("LLP") == {"LLP_FORM_11": "2026-05-30", "LLP_FORM_8": "2026-10-30"}
    assert set(kinds("Private Limited")) == {"MCA_AOC4", "MCA_MGT7"} == set(kinds(None))
    assert kinds("Partnership") == {} == kinds("Proprietorship")


def test_the_same_number_is_not_recorded_for_two_partners(world):
    _seed(world, partner("1", "Asha"))
    with pytest.raises(HTTPException) as e:
        service.add_partner(world, FIRM, LLP, {"kind": "individual", "name": "Again", "identifier": "00001", "identifier_kind": "DPIN"}, None)
    assert e.value.status_code == 409 and "Asha is already recorded" in e.value.detail
    service.remove_partner(world, FIRM, LLP, "1", None)
    assert service.llp_partners(world, FIRM, LLP) == [] and service.add_partner(world, FIRM, LLP, {"kind": "individual", "name": "Again", "identifier": "00001", "identifier_kind": "DPIN"}, None)["name"] == "Again"


@pytest.mark.parametrize("values, words", [
    ({"kind": "body_corporate", "name": "X"}, "what kind of body corporate"), ({"kind": "individual", "name": "X", "body_type": "llp"}, "has no kind of body"),
    ({"kind": "individual", "name": "X", "identifier": "1"}, "say what kind of number"), ({"kind": "individual", "name": "X", "identifier": "1", "identifier_kind": "CIN"}, "does not belong"),
    ({"kind": "individual", "name": "X", "appointed_on": "2026-02-01", "ceased_on": "2026-01-01"}, "cannot be before"),
    ({"kind": "individual", "name": "X", "identifier": "ABCDE1234", "identifier_kind": "PAN"}, "PAN")])
def test_a_partner_that_cannot_be_is_refused_in_words(values, words):
    from pydantic import ValidationError

    from models.llp import LlpPartnerIn
    with pytest.raises(ValidationError) as e:
        LlpPartnerIn(**values)
    assert words in str(e.value)

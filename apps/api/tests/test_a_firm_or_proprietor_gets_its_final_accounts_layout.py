"""POST-B-173: a partnership firm, an LLP and a proprietorship get their final accounts in the practice layout, and the layout
rearranges the Schedule III statements without changing a figure.

The rules held here: which entity types take it (and that a company does not); which expense lines are the trading
account's; which expense accounts a firm moves below the net profit (by name, and only a partner's remuneration or interest on
capital); that the profit always equals the statements' own; that the s.13(c) warning fires only when interest exceeds the
profit; that a closing journal the statements report is carried as a warning; that the route refuses a company in words.
"""
from __future__ import annotations

import pytest

from domain.reporting import non_corporate as nc
from domain.reporting.year_end_lines import PL_EXCEPTIONAL_LINES, PL_EXPENSE_LINES, PL_INCOME_LINES, PL_TAX_LINES


def acct(aid, line, paise, *, opening=0, dr=0, cr=0):
    return {"account_id": aid, "schedule_line": line, "balance_paise": paise, "opening_paise": opening,
            "fy_debit_paise": dr, "fy_credit_paise": cr}


ACCOUNTS = [
    acct("sales", "revenue_from_operations", 50_00_000_00),
    acct("purch", "purchases_of_stock_in_trade", 30_00_000_00),
    acct("stock", "changes_in_inventories", -2_00_000_00),
    acct("int-in", "other_income", 50_000_00),
    acct("rent", "other_expenses", 4_80_000_00),
    acct("wages", "employee_benefit_expense", 6_00_000_00),
    acct("bank-int", "finance_costs", 40_000_00),
    acct("int-cap", "finance_costs", 1_20_000_00),
    acct("remun", "other_expenses", 3_00_000_00),
    acct("tax", "current_tax", 1_00_000_00),
    acct("cap-a", "share_capital", 10_00_000_00, opening=8_00_000_00, cr=2_00_000_00),
    acct("draw-a", "reserves_and_surplus", -1_50_000_00, dr=1_50_000_00),
    acct("cash", "cash_and_bank", 3_00_000_00),
]
NAMES = {
    "sales": "Sales", "purch": "Purchases", "stock": "Change in stock", "int-in": "Interest received", "rent": "Rent",
    "wages": "Salaries and Wages", "bank-int": "Interest on Bank Loan", "int-cap": "Interest on Partners' Capital",
    "remun": "Partners' Remuneration", "tax": "Income Tax", "cap-a": "A. Mehta Capital Account", "draw-a": "A. Mehta Drawings",
    "cash": "Cash in hand",
}


def statements_profit(accounts):
    """The statements' own profit after tax, the way _statement computes it: income less expenses less tax, by line."""
    income = sum(a["balance_paise"] for a in accounts if a["schedule_line"] in PL_INCOME_LINES)
    expense = sum(a["balance_paise"] for a in accounts if a["schedule_line"] in PL_EXPENSE_LINES + PL_EXCEPTIONAL_LINES)
    tax = sum(a["balance_paise"] for a in accounts if a["schedule_line"] in PL_TAX_LINES)
    return income - expense - tax


def build(kind, accounts=ACCOUNTS, names=NAMES, **kw):
    return nc.build_layout(kind, accounts, names, profit_after_tax_paise=statements_profit(accounts),
                           surplus_brought_forward_paise=0, **kw)


def test_only_a_firm_an_llp_or_a_proprietorship_takes_the_layout():
    assert nc.layout_kind("Partnership") == "partnership"
    assert nc.layout_kind("LLP") == "llp"
    assert nc.layout_kind("Proprietorship") == "proprietorship"
    for other in ("Private Limited", "Public Limited", "Trust", "Society", "Individual", "", None, "partnership"):
        assert nc.layout_kind(other) is None, other


def test_every_profit_and_loss_line_is_on_exactly_one_side():
    """The layout's lines cover the statements' lines exactly, so nothing falls out of the profit and nothing is counted twice."""
    placed = (list(nc.TRADING_CREDIT_LINES) + list(nc.PL_CREDIT_LINES) + list(nc.TRADING_DEBIT_LINES)
              + list(nc.PL_DEBIT_LINES) + list(nc.EXCEPTIONAL_LINES) + list(nc.TAX_LINES))
    assert sorted(placed) == sorted(PL_INCOME_LINES + PL_EXPENSE_LINES + PL_EXCEPTIONAL_LINES + PL_TAX_LINES)
    assert len(placed) == len(set(placed))


def test_an_exceptional_item_is_drawn_last_before_the_tax_and_only_where_there_is_one():
    """POST-C-151. Left out, the layout would not reach the statements' profit and would refuse the whole year."""
    assert "exceptional_items" not in {r["line"] for r in build("proprietorship")["profit_and_loss"]["debit"]}
    out = build("partnership", accounts=[*ACCOUNTS, {"account_id": "fire", "schedule_line": "exceptional_items", "balance_paise": 7_000_00}],
                names={**NAMES, "fire": "Loss by fire"})
    assert out["profit_and_loss"]["debit"][-1] == {"line": "exceptional_items", "label": "Exceptional items", "paise": 7_000_00}
    assert out["profit_for_the_year_paise"] == statements_profit(ACCOUNTS) - 7_000_00


def test_the_trading_account_is_sales_less_the_cost_of_what_was_sold():
    out = build("partnership")
    t = out["trading"]
    assert [r["line"] for r in t["credit"]] == ["revenue_from_operations"]
    assert t["gross_profit_paise"] == 50_00_000_00 - (30_00_000_00 - 2_00_000_00)


def test_a_firm_moves_remuneration_and_interest_on_capital_below_the_net_profit_and_keeps_the_profit():
    out = build("partnership")
    pl, ap = out["profit_and_loss"], out["appropriation"]
    finance = next(r for r in pl["debit"] if r["line"] == "finance_costs")
    other = next(r for r in pl["debit"] if r["line"] == "other_expenses")
    assert finance["paise"] == 40_000_00          # the bank interest stays; interest on capital moved
    assert other["paise"] == 4_80_000_00          # rent stays; remuneration moved
    assert [t["account_id"] for t in ap["interest_on_capital"]] == ["int-cap"]
    assert [t["account_id"] for t in ap["remuneration"]] == ["remun"]
    assert ap["balance_paise"] == statements_profit(ACCOUNTS) == out["profit_for_the_year_paise"]
    assert pl["net_profit_paise"] == ap["balance_paise"] + 1_20_000_00 + 3_00_000_00


def test_a_proprietorship_moves_nothing_and_has_no_appropriation():
    out = build("proprietorship")
    assert out["appropriation"] is None
    assert out["profit_and_loss"]["net_profit_paise"] == statements_profit(ACCOUNTS)
    other = next(r for r in out["profit_and_loss"]["debit"] if r["line"] == "other_expenses")
    assert other["paise"] == 4_80_000_00 + 3_00_000_00


@pytest.mark.parametrize("name,kind", [
    ("Interest on Partners' Capital", "interest_on_capital"),
    ("Interest on Capital", "interest_on_capital"),
    ("INTEREST ON CAPITAL - PARTNERS", "interest_on_capital"),
    ("Partners' Remuneration", "remuneration"),
    ("Salary to Partners", "remuneration"),
    ("Remuneration to partner", "remuneration"),
    ("Salaries and Wages", None),
    ("Interest on Bank Loan", None),
    ("Director's Remuneration", None),
    ("Capital gains", None),
])
def test_an_appropriation_is_read_from_the_accounts_name_and_a_plain_expense_is_not(name, kind):
    assert nc.appropriation_kind(name) == kind


def test_each_owners_account_shows_its_opening_movements_and_closing():
    out = build("partnership")
    rows = {r["account_id"]: r for r in out["owner_accounts"]}
    assert set(rows) == {"cap-a", "draw-a"}
    a = rows["cap-a"]
    assert (a["opening_paise"], a["credits_paise"], a["debits_paise"], a["closing_paise"]) == (
        8_00_000_00, 2_00_000_00, 0, 10_00_000_00)
    assert a["kind"] == "capital" and rows["draw-a"]["kind"] == "drawings"


def test_interest_on_capital_beyond_the_profit_is_warned_and_not_capped():
    accounts = [acct("sales", "revenue_from_operations", 10_00_000_00), acct("rent", "other_expenses", 9_00_000_00),
                acct("int-cap", "finance_costs", 2_00_000_00)]
    out = nc.build_layout("partnership", accounts, {"sales": "Sales", "rent": "Rent", "int-cap": "Interest on Capital"},
                          profit_after_tax_paise=statements_profit(accounts), surplus_brought_forward_paise=0)
    assert out["appropriation"]["interest_on_capital_paise"] == 2_00_000_00
    assert any("13(c)" in w for w in out["warnings"])
    assert not any("13(c)" in w for w in build("partnership")["warnings"])


def test_a_closing_journal_the_statements_report_is_said():
    out = build("llp", closing_entry_dates=["2027-03-31"])
    assert any("31 Mar 2027" in w for w in out["warnings"])
    assert any("Form 8" in n for n in out["notes"])


def test_a_layout_that_would_change_the_profit_is_refused():
    with pytest.raises(ValueError):
        nc.build_layout("partnership", ACCOUNTS, NAMES, profit_after_tax_paise=statements_profit(ACCOUNTS) + 1,
                        surplus_brought_forward_paise=0)


def test_it_says_it_is_a_practice_layout_and_what_it_does_not_do():
    notes = " ".join(build("partnership")["notes"])
    assert "practice layout" in notes and "CA checks it" in notes
    assert "not divided between the partners" in notes and "40(b)" in notes


@pytest.fixture
def partner():
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from main import app
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "u-1", "user_id": "u-1", "firm_id": "f-1", "role": "Partner", "email": "p@example.com"}
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)


def test_the_route_serves_the_layout_in_mock_mode(partner):
    r = partner.get("/api/accounting/final-accounts", params={"fy": "2026-27", "client_id": "c-1"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert (data["kind"], data["financial_year"], data["from"], data["to"]) == ("partnership", "2026-27", "2026-04-01", "2027-03-31")
    assert data["appropriation"]["balance_paise"] == data["profit_for_the_year_paise"]


def test_the_route_refuses_what_is_not_a_year_or_names_no_client(partner):
    assert partner.get("/api/accounting/final-accounts", params={"fy": "2026-28", "client_id": "c-1"}).status_code == 422
    assert partner.get("/api/accounting/final-accounts", params={"client_id": "c-1"}).status_code == 422
    assert partner.get("/api/accounting/final-accounts", params={"fy": "2026-27"}).status_code == 422


def test_a_company_is_refused_in_words(monkeypatch):
    from fastapi import HTTPException
    from services import non_corporate_layout_service as svc

    class _Res:
        data = {"entity_type": "Private Limited"}

    class _Q:
        def __getattr__(self, _name):
            return lambda *a, **k: self

        def execute(self):
            return _Res()

    class _DB:
        def table(self, _name):
            return _Q()

    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: _DB())
    with pytest.raises(HTTPException) as e:
        svc.layout("firm-1", "client-1", "2026-27")
    assert e.value.status_code == 422 and "Schedule III" in e.value.detail


def test_the_screen_offers_the_report_to_exactly_the_types_the_server_lays_out():
    """The browser decides only whether to OFFER the report (lib/entityObligations.takesFirmLayout); held here, from the side
    that owns the vocabulary, so a type added to one and not the other fails instead of offering a report the server refuses or
    hiding one it serves."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "lib" / "entityObligations.ts").read_text()
    m = re.search(r"const FIRM_LAYOUT_ENTITY = new Set\(\[([^\]]*)\]\)", src)
    assert m, "lib/entityObligations.ts no longer declares FIRM_LAYOUT_ENTITY"
    browser = set(re.findall(r'"([^"]+)"', m.group(1)))
    assert browser == {k.lower() for k in nc.KIND_OF_ENTITY}

"""Form 3CD clauses 33 and 40 are derived from the modules the product already has, and a figure it cannot derive is a named gap
(POST-A-069).

* Clause 33 (Chapter VI-A / Chapter III deductions, section-wise) reads the CA's own entries on the computation workspace
  (`tax_deduction_claims`), grouped by the section each names. A year with no claim recorded answers nothing (it is not "none
  claimed"), and the answer says so.
* Clause 40 (turnover, gross-profit, net-profit and stock-in-trade ratios, this year and the preceding year) composes two Profit &
  Loss calls (the real `builders.profit_loss`, so the figures tie to it to the paisa) and the stock ledger's closing value. A year with
  no ledger entry is named and never shown as nil. The material ratio and the marks it is taken on are tested in
  test_form_3cd_clause_40_is_taken_as_the_guidance_note_takes_it.
"""
from __future__ import annotations

import pytest

from tests import stores

from domain.income_tax import form_3cd as f3cd
from domain.reporting import builders
from domain.reporting.model import Account, ProjectedLine
from services import clause_40_service as c40svc
from services import form_3cd_service as svc

FIRM, CLIENT = "firm-1", "client-1"
ITS_CLIENTS = {FIRM: [CLIENT]}
USER = {"firm_id": FIRM, "id": "u1", "role": "Partner"}


# ── clause 33 ────────────────────────────────────────────────────────────────

def _claims(monkeypatch, rows):
    import domain.income_tax.computation_workspace as ws
    monkeypatch.setattr(ws, "list_deduction_claims", lambda f, c, fy: rows)


def test_clause_33_groups_the_cas_own_claims_by_section_and_adds_up(monkeypatch):
    _claims(monkeypatch, [
        {"section": "80C", "claimed_amount_paise": 1_50_000_00, "allowed_amount_paise": 1_50_000_00, "status": "approved"},
        {"section": "80D", "claimed_amount_paise": 30_000_00, "allowed_amount_paise": 25_000_00, "status": "pending"},
        {"section": "80D", "claimed_amount_paise": 10_000_00, "allowed_amount_paise": 10_000_00, "status": "pending"},
        {"section": "10AA", "claimed_amount_paise": 5_00_000_00, "allowed_amount_paise": 5_00_000_00, "status": "approved"},
    ])
    value, note = svc._clause_33(None, FIRM, CLIENT, "2025-26")
    by = {r["section"]: r for r in value["by_section"]}
    assert by["80D"] == {"section": "80D", "claims": 2, "claimed_paise": 40_000_00, "allowed_paise": 35_000_00, "pending_claims": 2}
    assert by["10AA"]["claimed_paise"] == 5_00_000_00, "a Chapter III section appears under the name the CA typed"
    assert value["total_claimed_paise"] == 1_50_000_00 + 40_000_00 + 5_00_000_00
    assert value["total_allowed_paise"] == 1_50_000_00 + 35_000_00 + 5_00_000_00 and value["pending_claims"] == 2
    assert "tax_deduction_claims" in note


def test_clause_33_with_no_claim_recorded_answers_nothing_and_says_it_is_not_none_claimed(monkeypatch):
    _claims(monkeypatch, [])
    value, note = svc._clause_33(None, FIRM, CLIENT, "2025-26")
    assert value is None and "not the same as none claimed" in note


def test_clause_33_unreadable_claims_are_named_not_nil(monkeypatch):
    import domain.income_tax.computation_workspace as ws

    def boom(*a):
        raise RuntimeError("down")
    monkeypatch.setattr(ws, "list_deduction_claims", boom)
    value, note = svc._clause_33(None, FIRM, CLIENT, "2025-26")
    assert value is None and "could not be read" in note


# ── clause 40 ────────────────────────────────────────────────────────────────

ACCOUNTS = {
    "sales": Account("sales", "4000", "Sales", "Revenue", "Sales"),
    "interest": Account("interest", "4100", "Interest income", "Revenue", "Interest Income"),
    "cogs": Account("cogs", "5000", "Cost of goods sold", "Expense", "Cost of Goods Sold", system_key="cogs"),
    "rent": Account("rent", "6000", "Rent", "Expense", "Rent"),
}


def _pl(sales, interest, cogs, rent, start, end):
    lines = [ProjectedLine("sales", 0, sales), ProjectedLine("interest", 0, interest),
             ProjectedLine("cogs", cogs, 0), ProjectedLine("rent", rent, 0)]
    return builders.profit_loss([ln for ln in lines if ln.debit_paise or ln.credit_paise], ACCOUNTS, start, end, "accrual")


class _Reporting:
    def __init__(self, by_start):
        self.by_start = by_start

    def profit_loss(self, firm, client, start, end, basis="accrual"):
        return self.by_start[start]


@pytest.fixture
def books(monkeypatch):
    import routers.accounting as acc
    from services import stock_position_service
    state = {
        "2025-04-01": _pl(10_00_000_00, 50_000_00, 6_00_000_00, 1_00_000_00, "2025-04-01", "2026-03-31"),
        "2024-04-01": _pl(8_00_000_00, 0, 5_00_000_00, 80_000_00, "2024-04-01", "2025-03-31"),
    }
    monkeypatch.setattr(acc, "_reporting_service", lambda user: _Reporting(state))
    monkeypatch.setattr(c40svc, "production_totals", lambda *a: {})
    monkeypatch.setattr(stock_position_service, "position",
                        lambda db, f, c, as_of, item_id=None: {"items": [{"service_catalogue_id": "i1",
                                                                          "value_paise": 2_00_000_00 if as_of == "2026-03-31" else 1_00_000_00}]})
    return state


def test_clause_40_ties_to_the_profit_and_loss_to_the_paisa_for_both_years(books):
    value, note = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    this, prior = value["this_year"], value["preceding_year"]
    assert this["financial_year"] == "2025-26" and prior["financial_year"] == "2024-25"
    # Turnover is 'Revenue from operations' only (the interest is other income); gross profit is turnover less cost of sales.
    assert this["turnover_paise"] == 10_00_000_00 and this["gross_profit_paise"] == 4_00_000_00
    assert this["net_profit_before_tax_paise"] == books["2025-04-01"]["net_profit_paise"] == 10_50_000_00 - 6_00_000_00 - 1_00_000_00
    assert this["stock_in_trade_paise"] == 2_00_000_00
    assert this["gross_profit_to_turnover_bps"] == 4000 and this["net_profit_to_turnover_bps"] == 3500
    assert this["stock_to_turnover_bps"] == 2000
    assert prior["turnover_paise"] == 8_00_000_00 and prior["gross_profit_to_turnover_bps"] == 3750
    assert prior["net_profit_to_turnover_bps"] == (8_00_000_00 - 5_00_000_00 - 80_000_00) * 10_000 // 8_00_000_00
    assert "Revenue from operations" in note


def test_clause_40_with_no_business_recorded_says_so_and_gives_no_material_ratio(books):
    value, _ = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    assert any("What this client's business is has not been recorded" in g for g in value["gaps"])
    assert "material_to_goods_produced_bps" not in value["this_year"]


def test_clause_40_a_year_with_no_ledger_entry_is_named_and_not_shown_as_nil(books):
    del books["2024-04-01"]
    books["2024-04-01"] = builders.profit_loss([], ACCOUNTS, "2024-04-01", "2025-03-31", "accrual")
    value, _ = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    assert value["preceding_year"] is None
    assert any("2024-25" in g and "no income or expense entry" in g for g in value["gaps"])


def test_clause_40_for_a_year_with_no_entry_answers_nothing(books):
    books["2025-04-01"] = builders.profit_loss([], ACCOUNTS, "2025-04-01", "2026-03-31", "accrual")
    value, note = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    assert value is None and "no income or expense entry" in note


def test_clause_40_with_no_turnover_has_no_ratio_not_a_zero_ratio(books):
    books["2025-04-01"] = _pl(0, 50_000_00, 0, 1_00_000_00, "2025-04-01", "2026-03-31")
    value, _ = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    this = value["this_year"]
    assert this["turnover_paise"] == 0 and this["gross_profit_to_turnover_bps"] is None and this["stock_to_turnover_bps"] is None
    assert any("no ratio to turnover" in g for g in this["gaps"])


def test_clause_40_with_no_item_in_the_stock_ledger_names_the_stock_and_shows_no_figure(books, monkeypatch):
    # A client whose stock is held only as an Inventories balance in the ledger (a trial-balance import, a closing-stock journal)
    # has no row in the stock ledger: the position is empty, and an empty position is not a closing stock of nil.
    from services import stock_position_service
    monkeypatch.setattr(stock_position_service, "position",
                        lambda db, f, c, as_of, item_id=None: {"items": [], "total_value_paise": 0, "total_items": 0})
    value, _ = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    for year in (value["this_year"], value["preceding_year"]):
        assert year["stock_in_trade_paise"] is None and year["stock_to_turnover_bps"] is None
        assert any("No item is kept in the stock ledger" in g for g in year["gaps"]), year["gaps"]
    assert value["this_year"]["gross_profit_to_turnover_bps"] == 4000, "the other ratios are unaffected"


def test_clause_40_an_item_that_nets_to_nil_is_a_closing_stock_of_nil(books, monkeypatch):
    from services import stock_position_service
    monkeypatch.setattr(stock_position_service, "position",
                        lambda db, f, c, as_of, item_id=None: {"items": [{"service_catalogue_id": "i1", "value_paise": 0}],
                                                               "total_value_paise": 0})
    value, _ = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", USER)
    assert value["this_year"]["stock_in_trade_paise"] == 0 and value["this_year"]["stock_to_turnover_bps"] == 0


# ── a CA's own answer where nothing was derived ─────────────────────────────

def test_a_cas_own_answer_is_shown_where_the_derived_clause_has_no_value():
    reg = f3cd.build_register(client_id=CLIENT, financial_year="2025-26",
                              derived={"33": (None, "No deduction claim is recorded on the computation workspace.")},
                              manual={"33": "80C Rs 1,50,000 as per the CA's working"})
    c33 = next(c for c in reg.clauses if c.code == "33")
    assert c33.value == "80C Rs 1,50,000 as per the CA's working" and c33.derived is False
    assert "Recorded by the CA" in c33.note and "No deduction claim is recorded" in c33.note


def test_a_derived_figure_still_wins_over_a_cas_own_answer():
    figure = {"total_claimed_paise": 1}
    reg = f3cd.build_register(client_id=CLIENT, financial_year="2025-26",
                              derived={"40": (figure, "from the P&L")}, manual={"40": "typed"})
    c40 = next(c for c in reg.clauses if c.code == "40")
    assert c40.value == figure and c40.derived is True


def test_through_the_service_a_saved_answer_for_clause_33_is_read_back(monkeypatch):
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("tax_audit_checklists", {"id": "k", "firm_id": FIRM, "client_id": CLIENT, "financial_year": "2025-26",
                                     "clauses_json": {"33": "typed by the CA"}, "status": "draft"})
    _claims(monkeypatch, [])
    out = svc.build(db, FIRM, CLIENT, "2025-26", current_user=None)
    c33 = next(c for c in out["clauses"] if c["code"] == "33")
    assert c33["value"] == "typed by the CA" and c33["derived"] is False


def test_clause_40_without_the_callers_scope_is_not_read():
    value, note = c40svc.answer(stores.CURRENT, FIRM, CLIENT, "2025-26", None)
    assert value is None and "scope" in note


def test_the_register_counts_33_and_40_as_derivable():
    assert {"33", "40"} <= set(f3cd.DERIVABLE_CODES)

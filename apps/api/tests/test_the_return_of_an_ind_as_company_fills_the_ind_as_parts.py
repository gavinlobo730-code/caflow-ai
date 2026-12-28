"""ITR-6 of a company recorded as following Ind AS is laid out in the form's Ind AS parts, never in the Division I parts the portal closes to
it (POST-B-342; the portal's validation rules 13 and 14 for assessment year 2026-27).

Held here: every box is in the Department's own schema, every line of Division II is in one box or listed with its reason, the figures tie to
the ledger, and which of the two layouts a return gets is what is recorded of the company and the year.
"""
from __future__ import annotations

import pytest

from domain.income_tax import books_schedules as books, books_schedules_ind_as as B, itr_schema
from domain.reporting import ind_as, year_end_lines as ye
from services import ind_as_service, itr_books_schedules_service as service
from tests.e2e_harness import FakeDB

PATHS = [p for slot in (*B.LIABILITY_SLOTS, *B.ASSET_SLOTS, *B.PL_SLOTS) for p in (slot.path, *(part.path for part in slot.parts))]
GROUPS = [slot.group for slot in (*B.LIABILITY_SLOTS, *B.ASSET_SLOTS, *B.PL_SLOTS) if slot.group]

# (account, year-end line, balance): a sheet of 12,00,000 a side with every awkward line in it.
BOOKS = [
    ("Plant", "tangible_assets", 4_00_000_00), ("Software", "intangible_assets", 50_000_00), ("Bank", "cash_and_bank", 3_00_000_00),
    ("Debtors", "trade_receivables", 2_50_000_00), ("Prepaid Rent", "other_current_assets", 20_000_00), ("TDS Receivable", "other_current_assets", 80_000_00),
    ("Loans & Advances", "short_term_loans_and_advances", 1_00_000_00),
    ("Equity", "share_capital", 5_00_000_00), ("Bank Loan", "long_term_borrowings", 1_50_000_00), ("Creditors", "trade_payables", 90_000_00),
    ("Lease Liability", "other_current_liabilities", 60_000_00), ("GST Payable", "other_current_liabilities", 40_000_00),
    ("Sales", "revenue_from_operations", 10_00_000_00), ("Interest Received", "other_income", 30_000_00),
    ("Purchases", "purchases_of_stock_in_trade", 5_00_000_00), ("Salaries", "employee_benefit_expense", 1_50_000_00),
    ("Bank Interest", "finance_costs", 20_000_00), ("Depreciation", "depreciation_and_amortisation", 40_000_00), ("Rent", "other_expenses", 60_000_00),
    ("Fire Loss", "other_expenses", 25_000_00), ("Actuarial Gain", "other_income", 15_000_00), ("Closed Unit", "other_income", 35_000_00),
    ("Tax", "current_tax", 70_000_00), ("Tax on Gain", "current_tax", 5_000_00),
]
CHOSEN = {"Fire Loss": "exceptional_items", "Actuarial Gain": "oci_not_reclassified", "Tax on Gain": "oci_not_reclassified_tax",
          "Closed Unit": "discontinued_operations"}
PROFIT = 2_10_000_00                      # the ledger's: income 10,80,000 less costs 7,95,000 less tax 75,000


def _statements() -> dict:
    def of(lines):
        out = dict.fromkeys(lines, 0)
        for _, line, paise in BOOKS:
            if line in out:
                out[line] += paise
        return out
    funds, assets, income, expenses = (of(x) for x in (ye.BS_EQUITY_LIABILITY_LINES, ye.BS_ASSET_LINES, ye.PL_INCOME_LINES, ye.PL_EXPENSE_LINES))
    funds["reserves_and_surplus"] += PROFIT + 1_50_000_00
    tax = of(ye.PL_TAX_LINES)
    return {"fy_start": "2025-04-01", "fy_end": "2026-03-31", "trial_balance_hash": "h",
            "balance_sheet": {"equity_and_liabilities": funds, "assets": assets, "total_equity_and_liabilities_paise": sum(funds.values()),
                              "total_assets_paise": sum(assets.values()), "is_balanced": True},
            "profit_loss": {"income": income, "expenses": expenses, "current_tax_paise": tax["current_tax"], "deferred_tax_paise": 0,
                            "profit_before_tax_paise": sum(income.values()) - sum(expenses.values()),
                            "profit_after_tax_paise": sum(income.values()) - sum(expenses.values()) - tax["current_tax"]},
            "accounts": [{"account_id": a, "schedule_line": line, "balance_paise": p} for a, line, p in BOOKS]}


def _placed(statements: dict) -> ind_as.Placed:
    return ind_as.place_year(statements, {a: {"client_id": "c1", "account_code": "", "account_name": a, "account_subtype": "",
                                              "ind_as_line": CHOSEN.get(a)} for a, _, _ in BOOKS})


def _assemble(**kw) -> dict:
    statements = _statements()
    return B.assemble(assessment_year="2026-27", financial_year="2025-26", statements=statements, placed=_placed(statements), **kw)


def _boxes(out: dict) -> dict[str, int]:
    slots = out["balance_sheet"]["liability_slots"] + out["balance_sheet"]["asset_slots"] + out["profit_loss"]["slots"]
    return {s["key"]: s["amount_paise"] for s in slots}


# ── the boxes ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", PATHS)
def test_every_box_is_a_whole_number_in_the_departments_schema(path):
    node = itr_schema.resolve("ITR-6", books.root_path("ITR-6", path))
    assert node is not None and node.get("type") == "integer", path


@pytest.mark.parametrize("path", GROUPS)
def test_every_group_the_parts_are_keyed_under_is_an_object_in_the_schema(path):
    node = itr_schema.resolve("ITR-6", books.root_path("ITR-6", path))
    assert node is not None and node.get("properties"), path


def test_no_box_is_a_division_i_one_and_no_two_lines_share_a_box():
    assert all(p.startswith(("PARTA_BSIndAS.", "PARTA_PLIndAS.")) for p in PATHS)
    assert len(PATHS) == len(set(PATHS))


def test_every_line_of_division_ii_is_in_one_box_or_listed_with_its_reason():
    placed = [n for slot in (*B.LIABILITY_SLOTS, *B.ASSET_SLOTS, *B.PL_SLOTS) for n in slot.lines]
    listed = [u.line for u in (*B.BS_UNPLACED, *B.PL_UNPLACED)]
    assert sorted(placed + listed) == sorted(ind_as.CODES)
    assert all(u.question for u in (*B.BS_UNPLACED, *B.PL_UNPLACED))


# ── the figures ──────────────────────────────────────────────────────────────

def test_the_return_ties_to_the_ledger_and_shows_what_it_could_not_place():
    out = _assemble()
    assert out["tie_out"]["ok"] is True and out["tie_out"]["difference_paise"] == out["tie_out"]["lines_misplaced"] == 0
    assert out["framework"] == B.FRAMEWORK and out["balance_sheet"]["layout"] == B.LAYOUT
    boxes = _boxes(out)
    assert boxes["property_plant_and_equipment"] == 4_00_000_00 and boxes["current_tax_assets"] == 80_000_00
    assert boxes["other_current_assets"] == 20_000_00 and boxes["other_current_liabilities"] == 40_000_00
    assert boxes["other_equity"] == PROFIT + 1_50_000_00
    listed = {u["line"]: u["amount_paise"] for u in out["balance_sheet"]["unplaced"]}
    assert listed == {"non_current_lease_liabilities": 0, "current_lease_liabilities": 60_000_00, "open:short_term_loans_and_advances": 1_00_000_00}
    assert any("1 account is not placed" in g for g in out["gaps"])
    assert out["balance_sheet"]["reconciliation"]["difference_paise"] == 0


def test_the_forms_own_profit_figures_hold_what_it_has_no_row_for():
    out = _assemble()["profit_loss"]
    figures = {c["label"]: c["amount_paise"] for c in out["checks"]}
    # Item 53 is struck from the form's own heads, so the fire loss and the closed unit's income are inside it.
    assert figures["Profit before tax"] == 10_65_000_00 - 7_95_000_00
    assert figures["Profit after tax"] == 10_65_000_00 - 7_95_000_00 - 70_000_00
    assert figures["Total comprehensive income"] == PROFIT
    listed = {u["line"]: u["amount_paise"] for u in out["unplaced"]}
    assert listed["exceptional_items"] == 25_000_00 and listed["discontinued_operations"] == 35_000_00


def test_the_tax_on_other_comprehensive_income_is_keyed_with_the_sign_the_forms_total_needs():
    """Rule 159: the total (61A viii) is the sum of the rows, the tax row among them, so a charge is a minus figure."""
    slot = next(s for s in _assemble()["profit_loss"]["slots"] if s["key"] == "oci_not_reclassified")
    assert slot["amount_paise"] == 10_000_00
    assert [(p["amount_paise"], p["json_path"].split(".")[-1]) for p in slot["parts"]] == [(-5_000_00, "IncomeTaxNotPnL")]
    assert slot["not_split_paise"] == 15_000_00


def test_the_registers_cost_and_depreciation_are_used_only_where_each_line_ties():
    classes = [{"asset_class": "Plant", "closing_gross_paise": 5_00_000_00, "closing_accum_paise": 1_00_000_00, "closing_net_paise": 4_00_000_00},
               {"asset_class": "Software", "closing_gross_paise": 70_000_00, "closing_accum_paise": 20_000_00, "closing_net_paise": 50_000_00}]
    register = {"gross": 5_70_000_00, "accumulated": 1_20_000_00, "net": 4_50_000_00, "split_known": True, "classes": classes,
                "ledger_lines": {"Plant": "tangible_assets", "Software": "intangible_assets"}}
    parts = {p["json_path"].split(".")[-1]: p["amount_paise"] for s in _assemble(register=register)["balance_sheet"]["asset_slots"] for p in s["parts"]}
    assert parts == {"GrossBlock": 5_00_000_00, "Depreciation": 1_00_000_00, "OthIntAstGrossBlock": 70_000_00, "OthIntAstAmortisation": 20_000_00}
    off = _assemble(register={**register, "gross": 6_00_000_00, "net": 4_80_000_00})
    assert all(p["amount_paise"] is None for s in off["balance_sheet"]["asset_slots"] for p in s["parts"])


def test_a_line_left_out_of_the_boxes_fails_the_tie_out(monkeypatch):
    monkeypatch.setattr(B, "ASSET_SLOTS", tuple(s for s in B.ASSET_SLOTS if s.key != "trade_receivables"))
    tie = _assemble()["tie_out"]
    assert tie["ok"] is False and tie["lines_misplaced"] == 1 and tie["difference_paise"] > 0


# ── which layout a return gets ───────────────────────────────────────────────

FILING = {"itr_form": "ITR-6", "client_id": "c1", "financial_year": "2025-26", "assessment_year": "2026-27"}


def _served(monkeypatch, form: str, recorded: dict) -> dict:
    monkeypatch.setattr("services.year_end_financial_service.generate_financial_statements", lambda *a, **k: _statements())
    monkeypatch.setattr(service, "_register", lambda *a, **k: None)
    monkeypatch.setattr(service.section_32_service, "assemble", lambda *a, **k: {
        "blocks": [], "allowance_paise": 0, "short_term_capital_gain_paise": 0, "statutory_gaps": [], "unclassified_assets": [],
        "blocks_without_opening_wdv": []})
    client = {"id": "c1", "entity_type": "Private Limited", "accounting_framework": None, "ind_as_from_fy": None, **recorded}
    monkeypatch.setattr(ind_as_service, "for_return", lambda firm, cid, fy: ind_as_service.view(client, fy))
    monkeypatch.setattr(ind_as_service, "placed_year", lambda *a, **k: _placed(_statements()))
    # The heads a CA gave the ledgers (POST-A-343) are for a company on the other standards; none is given here.
    return service.for_filing(FakeDB(), firm_id="f1", filing={**FILING, "itr_form": form})


def test_a_company_that_follows_ind_as_gets_the_ind_as_parts(monkeypatch):
    out = _served(monkeypatch, "ITR-6", {"accounting_framework": "ind_as", "ind_as_from_fy": "2025-26"})
    assert out["framework"] == B.FRAMEWORK
    assert any("that answer is Yes" in g for g in out["gaps"])


@pytest.mark.parametrize("recorded,words", [
    ({}, "No standards are recorded for this company"),
    ({"accounting_framework": "as"}, "the standards recorded for this company"),
    ({"accounting_framework": "ind_as", "ind_as_from_fy": "2026-27"}, "this return is for an earlier year"),
])
def test_any_other_company_gets_division_i_and_is_told_why(monkeypatch, recorded, words):
    out = _served(monkeypatch, "ITR-6", recorded)
    assert out["framework"] == books.FRAMEWORK and any(words in g for g in out["gaps"])


@pytest.mark.parametrize("form", ["ITR-3", "ITR-5"])
def test_a_form_with_no_ind_as_parts_does_not_ask(monkeypatch, form):
    out = _served(monkeypatch, form, {"accounting_framework": "ind_as", "ind_as_from_fy": "2025-26"})
    assert out["framework"] == books.FRAMEWORK and not any("Ind AS" in g for g in out["gaps"])

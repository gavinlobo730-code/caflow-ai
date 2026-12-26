"""Exceptional items below the profit before them, and earnings per share at the foot, on a Division I statement of profit and loss.

Companies Act 2013, Schedule III, Division I, Part II: V "Profit before exceptional and extraordinary items and tax", VI "Exceptional
items", XVI "Earnings per equity share: (1) Basic (2) Diluted". Accounting Standard 20 of the Companies (Accounting Standards) Rules, 2021
says how the second is worked out (docs/compliance/sources/accounting-standards/as-20-from-the-2021-rules.txt).

The rules held here: no figure in the statements is lost or counted twice when an account is called exceptional, a gain called exceptional
adds to the profit, and no per-share figure is worked out from a number of shares nobody stated.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError as BadBody

from domain.reporting import earnings_per_share as eps
from domain.reporting import schedule_iii as s3
from domain.reporting import year_end_lines as yel
from domain.reporting.export_builders import schedule_iii_document
from models.equity_shares import EquitySharesIn

L = 1_00_000_00


def _line(caption, paise, atype="Expense", subtype=None):
    return {"account_name": caption, "account_type": atype, "account_subtype": subtype, "schedule_iii_caption": caption, "amount_paise": paise}


def _pl(revenue=(), expenses=()):
    return {"revenue": {"lines": list(revenue)}, "operating_expenses": {"lines": list(expenses)}, "cost_of_sales": {"lines": []}}


_BS = {"assets": [], "liabilities": [], "equity": []}


def _doc(pl, prior=None):
    kw = {"prior_pl": prior, "prior_bs": _BS, "prior_fy_start": "2025-04-01", "prior_fy_end": "2026-03-31"} if prior else {}
    return s3.build_schedule_iii(pl, _BS, "2026-04-01", "2027-03-31", **kw)


# ── exceptional items ────────────────────────────────────────────────────────

def test_an_exceptional_charge_comes_off_after_the_expenses_and_before_the_tax():
    pl = _doc(_pl([_line("Revenue from operations", 50 * L, "Revenue")],
                  [_line("Other expenses", 20 * L), _line("Exceptional items", 5 * L), _line("Tax expense", 3 * L)]))["profit_and_loss"]
    assert pl["total_expenses_paise"] == 20 * L
    assert (pl["profit_before_exceptional_paise"], pl["exceptional_items_paise"], pl["profit_before_tax_paise"]) == (30 * L, 5 * L, 25 * L)
    assert pl["profit_after_tax_paise"] == 22 * L


def test_an_exceptional_gain_is_a_negative_figure_that_adds_to_the_profit():
    pl = _doc(_pl([_line("Revenue from operations", 50 * L, "Revenue"), _line("Exceptional items", 4 * L, "Revenue")],
                  [_line("Other expenses", 20 * L)]))["profit_and_loss"]
    assert pl["total_revenue_paise"] == 50 * L
    assert pl["exceptional_items_paise"] == -4 * L and pl["profit_before_tax_paise"] == 34 * L


def test_an_account_mapped_to_the_other_side_of_the_statement_is_turned_and_the_profit_does_not_move():
    """An income account put under Other expenses reduces them. Unturned it was added to them, and the profit fell by twice its amount."""
    before = _doc(_pl([_line("Revenue from operations", 50 * L, "Revenue"), _line("Other income", 6 * L, "Revenue")], [_line("Other expenses", 20 * L)]))
    after = _doc(_pl([_line("Revenue from operations", 50 * L, "Revenue"), _line("Other expenses", 6 * L, "Revenue")], [_line("Other expenses", 20 * L)]))
    assert after["profit_and_loss"]["total_expenses_paise"] == 14 * L
    assert after["profit_and_loss"]["profit_before_tax_paise"] == before["profit_and_loss"]["profit_before_tax_paise"] == 36 * L


@pytest.mark.parametrize("atype", ["Expense", "Revenue"])
def test_the_word_is_the_cas_own_and_the_year_end_reads_it_the_same_way(atype):
    assert s3.pl_bucket(atype, "Exceptional items") == s3.pl_bucket(atype, "Sales", "Exceptional items") == "Exceptional items"
    assert yel.schedule_line_for_account(atype, None, "Exceptional items") == "exceptional_items"
    assert yel.normal_balance_for("exceptional_items") == "debit" and not yel.is_balance_sheet_line("exceptional_items")
    # A big loss is not exceptional because of its name: only the word puts it here.
    assert s3.pl_bucket("Expense", "Loss by fire") == "Other expenses"


def test_the_comparative_column_carries_both_rows():
    now, was = _pl([_line("Revenue from operations", 9 * L, "Revenue")], []), _pl([_line("Revenue from operations", 8 * L, "Revenue")],
                                                                                  [_line("Exceptional items", L)])
    pl = _doc(now, was)["profit_and_loss"]
    assert (pl["exceptional_items_paise"], pl["exceptional_items_prior_paise"]) == (0, L)
    assert (pl["profit_before_exceptional_prior_paise"], pl["profit_before_tax_prior_paise"]) == (8 * L, 7 * L)


# ── earnings per share ───────────────────────────────────────────────────────

def _facts(**kw):
    return eps.ShareFacts(**{"weighted_average_shares": 1_00_000, "nominal_value_paise": 10_00, **kw})


def test_basic_is_the_profit_after_the_preference_dividend_over_the_weighted_average():
    year = eps.one_year(12 * L, _facts(preference_dividend_paise=2 * L))
    assert year["earnings_paise"] == 10 * L and year["basic_paise"] == 10_00


@pytest.mark.parametrize("earnings,shares,paise", [(100, 3, 33), (200, 3, 67), (1, 2, 1), (-1, 2, -1), (-100, 3, -33), (0, 7, 0)])
def test_a_figure_is_to_the_nearest_paisa_and_a_loss_is_a_minus(earnings, shares, paise):
    assert eps.per_share(earnings, shares) == paise


def test_nothing_is_said_about_potential_shares_until_the_ca_says_it():
    out = eps.statement(10 * L, _facts())
    assert [r["paise"] for r in out["rows"]] == [10_00, None] and eps.POTENTIAL_NOT_SAID in out["notes"]
    none = eps.statement(10 * L, _facts(has_potential_shares=False))
    assert [r["paise"] for r in none["rows"]] == [10_00, 10_00] and eps.NO_POTENTIAL in none["notes"]


def test_the_standards_own_worked_examples():
    """AS 20, Illustrations III (bonus issue), V (convertible debentures) and VII's last two lines (which issue is ignored)."""
    rupees = 100
    out = eps.statement(60_00_000 * rupees, _facts(weighted_average_shares=60_00_000, prior_weighted_average_shares=60_00_000),
                        prior_profit_after_tax_paise=18_00_000 * rupees, prior_facts=_facts(weighted_average_shares=20_00_000))
    assert (out["rows"][0]["paise"], out["rows"][0]["prior_paise"]) == (1_00, 30)
    debentures = eps.one_year(1_00_00_000 * rupees, _facts(weighted_average_shares=50_00_000, has_potential_shares=True, potential_shares=10_00_000,
                                                           potential_shares_earnings_paise=(12_00_000 - 3_60_000) * rupees))
    assert (debentures["basic_paise"], debentures["diluted_earnings_paise"], debentures["diluted_paise"]) == (2_00, 1_08_40_000 * rupees, 1_81)
    assert eps.per_share(1_84_00_000 * rupees, 60_20_000) == 3_06
    preference = eps.one_year(1_84_00_000 * rupees, _facts(weighted_average_shares=60_20_000, has_potential_shares=True, potential_shares=16_00_000,
                                                           potential_shares_earnings_paise=70_40_000 * rupees))
    assert preference["diluted_is"] == "anti_dilutive" and preference["diluted_paise"] == 3_06


def test_diluted_adds_the_potential_shares_and_what_they_would_save():
    year = eps.one_year(10 * L, _facts(has_potential_shares=True, potential_shares=1_00_000, potential_shares_earnings_paise=2 * L))
    assert year["diluted_is"] == "diluted"
    assert (year["diluted_earnings_paise"], year["diluted_shares"], year["diluted_paise"]) == (12 * L, 2_00_000, 6_00)


@pytest.mark.parametrize("profit,adds", [(10 * L, 20 * L), (-10 * L, 0)])
def test_potential_shares_that_raise_the_figure_or_lessen_the_loss_are_ignored(profit, adds):
    year = eps.one_year(profit, _facts(has_potential_shares=True, potential_shares=1_00_000, potential_shares_earnings_paise=adds))
    assert year["diluted_is"] == "anti_dilutive" and year["diluted_paise"] == year["basic_paise"]


def test_without_a_stated_count_there_is_a_sentence_and_no_figure():
    out = eps.statement(10 * L, None)
    assert out["rows"] == [] and out["gap"] == eps.NOT_RECORDED


def test_a_bonus_issue_restates_last_year_and_the_statement_says_so():
    """Paragraph 44: last year on the new number of shares, with last year's own preference dividend."""
    now = _facts(weighted_average_shares=3_00_000, prior_weighted_average_shares=3_00_000)
    out = eps.statement(30 * L, now, prior_profit_after_tax_paise=16 * L, prior_facts=_facts(preference_dividend_paise=L))
    assert [r["prior_paise"] for r in out["rows"]] == [5_00, None]
    assert out["comparative"]["shares"] == 3_00_000 and eps.RESTATED in out["notes"]


def test_last_year_is_left_out_with_a_sentence_where_its_facts_are_not_recorded():
    out = eps.statement(10 * L, _facts(prior_weighted_average_shares=5_000), prior_profit_after_tax_paise=8 * L)
    assert out["rows"][0]["prior_paise"] is None and eps.PRIOR_NOT_RECORDED in out["notes"]


def test_the_printed_report_carries_the_rows_and_the_numbers_they_are_divided_from():
    doc = _doc(_pl([_line("Revenue from operations", 10 * L, "Revenue")], [_line("Exceptional items", 2 * L)]))
    doc["earnings_per_share"] = eps.statement(8 * L, _facts(has_potential_shares=False))
    out = schedule_iii_document(doc)
    cells = {str(r.cells[0]).strip(): r.cells[1] for r in out.tables[0].rows}
    assert cells["Exceptional items"] == 2 * L and cells["Profit before exceptional items and tax"] == 10 * L
    assert cells["Basic"] == cells["Diluted"] == 8_00
    assert any("over 1,00,000 equity shares" in n for n in out.notes)


# ── what the door refuses ────────────────────────────────────────────────────

@pytest.mark.parametrize("facts,word", [
    ({"weighted_average_shares": 0, "nominal_value_paise": 1000}, "weighted average"),
    ({"weighted_average_shares": 10, "nominal_value_paise": 0}, "nominal value"),
    ({"weighted_average_shares": 10, "nominal_value_paise": 1000, "preference_dividend_paise": -1}, "preference dividend"),
    ({"weighted_average_shares": 10, "nominal_value_paise": 1000, "has_potential_shares": True}, "potential equity shares would add"),
    ({"weighted_average_shares": 10, "nominal_value_paise": 1000, "has_potential_shares": True, "potential_shares": 5}, "earnings after tax"),
    ({"weighted_average_shares": 10, "nominal_value_paise": 1000, "potential_shares": 5}, "leave their number"),
    ({"weighted_average_shares": 10, "nominal_value_paise": 1000, "prior_weighted_average_shares": 0}, "restated number"),
])
def test_the_form_is_refused_in_words(facts, word):
    with pytest.raises(BadBody) as e:
        EquitySharesIn(client_id="c", fy="2026-27", facts=facts)
    assert word in str(e.value)


def test_a_firm_has_no_shares_to_record(monkeypatch):
    from services import earnings_per_share_service as svc
    with pytest.raises(HTTPException) as e:
        svc.record(None, firm_id="f", client_id="c", is_company=False, fy="2026-27", values={}, recorded_by=None)
    assert e.value.status_code == 422 and e.value.detail == svc.ONLY_A_COMPANY


def test_a_part_of_a_year_gets_a_sentence_and_asks_the_database_nothing():
    from services import earnings_per_share_service as svc
    out = svc.block(None, firm_id="f", client_id="c", fy_start="2026-04-01", fy_end="2026-12-31", profit_after_tax_paise=L,
                    prior_profit_after_tax_paise=None)
    assert out["gap"] == eps.A_WHOLE_YEAR and out["rows"] == []


# ── the year end reads the same books ────────────────────────────────────────

_CHART = [
    {"id": "A-CAP", "account_type": "Equity", "account_subtype": "Share Capital", "schedule_iii_mapping": None},
    {"id": "A-BANK", "account_type": "Asset", "account_subtype": "Bank Account", "schedule_iii_mapping": None},
    {"id": "A-SALE", "account_type": "Revenue", "account_subtype": "Sales", "schedule_iii_mapping": None},
    {"id": "A-FIRE", "account_type": "Expense", "account_subtype": "Loss", "schedule_iii_mapping": "Exceptional items"},
    {"id": "A-UNIT", "account_type": "Revenue", "account_subtype": "Gain", "schedule_iii_mapping": "Exceptional items"},
]
_BOOKS = [("1", "A-BANK", 10 * L, 0, "2026-04-01"), ("1", "A-CAP", 0, 10 * L, "2026-04-01"),
          ("2", "A-BANK", 6 * L, 0, "2026-06-01"), ("2", "A-SALE", 0, 6 * L, "2026-06-01"),
          ("3", "A-FIRE", 2 * L, 0, "2026-07-01"), ("3", "A-BANK", 0, 2 * L, "2026-07-01"),
          ("4", "A-BANK", L // 2, 0, "2026-08-01"), ("4", "A-UNIT", 0, L // 2, "2026-08-01")]


@pytest.fixture
def year_end(monkeypatch):
    import services.year_end_financial_service as mod
    from tests import test_the_year_end_statements_use_the_chart_of_accounts as base
    monkeypatch.setattr(base, "_LINES", _BOOKS)
    monkeypatch.setattr(mod, "_USE_MOCK", False)
    return mod.generate_financial_statements(base._Books(accounts=_CHART), client_id="C1", firm_id="F1", fy_start="2026-04-01",
                                             fy_end="2027-03-31", with_accounts=True)


def test_the_year_end_statements_strike_the_same_three_figures_and_still_balance(year_end):
    pl, bs = year_end["profit_loss"], year_end["balance_sheet"]
    assert pl["total_expense_paise"] == 0
    # The charge of 2,00,000 less the gain of 50,000, both called exceptional.
    assert (pl["profit_before_exceptional_paise"], pl["exceptional_items_paise"], pl["profit_before_tax_paise"]) == (6 * L, 3 * L // 2, 9 * L // 2)
    assert bs["is_balanced"] and bs["profit_for_the_year_paise"] == 9 * L // 2 and bs["total_assets_paise"] == 29 * L // 2
    assert year_end["rounding"]["current"]["profit_loss"]["profit_before_exceptional"] - year_end["rounding"]["current"]["profit_loss"][
        "exceptional_items"] == year_end["rounding"]["current"]["profit_loss"]["profit_before_tax"]


def test_the_ind_as_layout_carries_the_same_exceptional_items(year_end):
    from domain.reporting import ind_as
    placed = ind_as.place_year(year_end, {a["id"]: a for a in _CHART})
    assert placed.amounts["exceptional_items"] == 3 * L // 2
    assert ind_as._profit_steps(placed.amounts)["before_tax"] == 9 * L // 2


@pytest.mark.parametrize("form", ["ITR-3", "ITR-5", "ITR-6"])
def test_the_returns_profit_and_loss_places_them_once_and_ties(year_end, form):
    from domain.income_tax import books_schedules
    out = books_schedules.profit_loss(form, year_end)
    assert [u["amount_paise"] for u in out["unplaced"] if u["line"] == "exceptional_items"] == [3 * L // 2]
    assert out["reconciliation"]["difference_paise"] == 0


def _text_of(pdf: bytes) -> str:
    import io

    from pypdf import PdfReader
    return " ".join(" ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages).split())


def test_the_printed_year_end_draws_the_rows_and_an_older_copy_prints_as_it_was_taken(year_end):
    from services.year_end_pdf_service import generate_financial_statements_pdf
    engagement = {"client_name": "Acme Pvt Ltd", "financial_year": "2026-27", "status": "in_progress"}
    block = eps.statement(9 * L // 2, _facts(has_potential_shares=False))
    now = _text_of(generate_financial_statements_pdf(engagement, {**year_end, "earnings_per_share": block}))
    for words in ("III. Profit before exceptional items and tax", "IV. Exceptional items", "VII. Profit for the period",
                  "Earnings per equity share", "4.50", "over 1,00,000 equity shares"):
        assert words in now, words
    old = {k: v for k, v in year_end.items() if k != "rounding"}
    old["profit_loss"] = {k: v for k, v in year_end["profit_loss"].items() if "exceptional" not in k}
    then = _text_of(generate_financial_statements_pdf(engagement, old))
    assert "III. Profit Before Tax" in then and "xceptional" not in then

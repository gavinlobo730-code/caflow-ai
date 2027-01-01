"""A group's statements worked out from both companies' books and what is recorded about the group (POST-B-191, migration 1015).

The figures are worked by hand. Sharda Tools had ₹2,00,000 of capital and had earned ₹80,000 when Mehta Industries bought 80% of it for ₹3,00,000 on
1 April 2025; it earned ₹60,000 in the year after. So goodwill is 3,00,000 less 80% of 2,80,000 = 76,000, the outside owners have 20% of 3,40,000 =
68,000, and the group's reserves are Mehta's own and 48,000.
"""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.consolidation.translation import AT_THE_DAY_BOUGHT
from domain.reporting.schedule_iii import ASSET_CAPTIONS, CAPTIONS, PL_INCOME_CAPTIONS
from models.consolidation import AdjustmentIn, MemberIn, MemberYearIn
from routers import consolidation as doors
from tests import stores

FIRM, PARENT, SUB, ELSE = "F1", "C1", "C2", "C3"
ITS_CLIENTS = {FIRM: [PARENT, SUB], "F2": [ELSE]}
ITS_ROWS = {"currencies": [{"code": "INR", "display_name": "Indian rupee", "minor_unit": 2}, {"code": "USD", "display_name": "US dollar", "minor_unit": 2}]}
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "a1", "role": "Partner", "email": "p@f1.test"}
YEAR = "2025-26"
R = 100                                        # a rupee

CHART = {
    PARENT: [("bank", "Bank", "Asset", "Bank"), ("shares", "Shares in Sharda Tools", "Asset", "Non-current investments"), ("cap", "Share Capital", "Equity", "Share Capital"),
             ("sales", "Sales", "Revenue", "Revenue from operations"), ("costs", "Rent", "Expense", "Other expenses")],
    SUB: [("s_bank", "Bank", "Asset", "Bank"), ("s_cap", "Share Capital", "Equity", "Share Capital"), ("s_sales", "Sales", "Revenue", "Revenue from operations"),
          ("s_costs", "Rent", "Expense", "Other expenses")],
}


def _post(client: str, day: str, debit: str, credit: str, rupees: int) -> None:
    db = stores.CURRENT
    entry = db.seed("journal_entries", {"firm_id": FIRM, "client_id": client, "entry_date": day, "reference_no": f"{client}-{day}-{debit}-{credit}", "description": "x",
                                        "is_posted": True, "is_reversed": False, "deleted_at": None, "source_type": "Manual"})
    for account, dr, cr in ((debit, rupees * R, 0), (credit, 0, rupees * R)):
        db.seed("journal_lines", {"journal_entry_id": entry["id"], "account_id": account, "debit_paise": dr, "credit_paise": cr})


def two_companies():
    """Mehta Industries' and Sharda Tools' own books, in the running test's database."""
    db = stores.CURRENT
    for client, name, pan in ((PARENT, "Mehta Industries", "AAPFU0939F"), (SUB, "Sharda Tools", "AABCU9603R")):
        next(c for c in db.rows("clients") if c["id"] == client).update({"client_name": name, "legal_name": name, "pan": pan})
        for i, (key, account, kind, caption) in enumerate(CHART[client]):
            db.seed("chart_of_accounts", {"id": key, "firm_id": FIRM, "client_id": client, "account_code": f"{client}{i}", "account_name": account, "account_type": kind,
                                          "account_subtype": caption, "is_active": True})
    _post(PARENT, "2024-04-10", "bank", "cap", 10_00_000)
    _post(PARENT, "2025-04-01", "shares", "bank", 3_00_000)
    _post(PARENT, "2025-09-01", "bank", "sales", 5_00_000)
    _post(PARENT, "2025-10-01", "costs", "bank", 3_50_000)
    _post(SUB, "2024-06-01", "s_bank", "s_cap", 2_00_000)
    _post(SUB, "2025-01-15", "s_bank", "s_sales", 80_000)
    _post(SUB, "2025-11-20", "s_bank", "s_sales", 1_00_000)
    _post(SUB, "2025-12-20", "s_costs", "s_bank", 40_000)
    return db


@pytest.fixture(autouse=True)
def books():
    return two_companies()


def _sharda(**over) -> MemberIn:
    return MemberIn(**{"client_id": PARENT, "name": "Sharda Tools", "kind": "subsidiary", "member_client_id": SUB, "holding_bps": 8_000, "control_from": "2025-04-01",
                       "investment_account_id": "shares", "capital_at_control": 2_00_000 * R, "reserves_at_control": 80_000 * R, **over})


def _austin(**over) -> MemberIn:
    return MemberIn(**{"client_id": PARENT, "name": "Mehta Austin", "kind": "subsidiary", "country": "United States", "currency": "USD", "operation": "non_integral",
                       "holding_bps": 10_000, "control_from": "2025-04-01", "investment_paise": 80_000 * R, "capital_at_control": 1_000 * R, "rate_at_control": "80", **over})


def _add(member: MemberIn, user=PARTNER) -> str:
    return str(doors.add_group_member(member, current_user=user)["data"]["id"])


def _state(member_id: str, year=YEAR, **said) -> dict:
    return doors.state_a_members_year(member_id, MemberYearIn(client_id=PARENT, financial_year=year, **said), current_user=PARTNER)["data"]


def _group(year=YEAR, user=PARTNER) -> dict:
    return doors.group_statements(client_id=PARENT, financial_year=year, current_user=user)["data"]


def _lines(out: dict) -> dict:
    """{a line of either statement: (the group's figure, the year before's)}."""
    sheet, earned = out["statements"]["balance_sheet"], out["statements"]["profit_and_loss"]
    rows = [r for s in (*sheet["assets"], *sheet["equity_and_liabilities"], *earned["sections"]) for r in s["rows"]]
    rows += [sheet["total_assets"], sheet["total_equity_and_liabilities"], *earned["results"]]
    return {r["label"]: (r["amounts"]["total"] // R, None if r["before_paise"] is None else r["before_paise"] // R) for r in rows}


# ── both books kept here ───────────────────────────────────────────────────

def test_a_group_is_worked_out_from_both_companies_books():
    _add(_sharda())
    out = _group()
    assert out["ready"] and out["problems"] == []
    lines = _lines(out)
    assert lines["Goodwill on consolidation"] == (76_000, None)
    assert lines["Minority interest"] == (68_000, None)
    assert lines["Share capital"] == (10_00_000, None)
    assert lines["Reserves and surplus"] == (1_50_000 + 48_000, None)
    assert lines["Non-current investments"] == (0, None), "the investment is taken out in full"
    assert lines["Revenue from operations"] == (6_00_000, None) and lines["Profit for the year"] == (2_10_000, None)
    assert lines["Of it, the minority interest's"] == (12_000, None) and lines["Of it, the owners of the parent's"] == (1_98_000, None)
    assert lines["Total assets"] == lines["Total equity and liabilities"] == (12_66_000, None)
    assert out["statements"]["balance_sheet"]["out_of_balance_paise"] == 0
    assert out["no_year_before"] == "The group began this year, so there is no year before to show (AS 21, paragraph 30)."


def test_what_the_company_had_the_day_before_control_began_is_read_from_its_books():
    out = doors.interest_at_control(client_id=PARENT, member_client_id=SUB, control_from="2025-04-01", current_user=PARTNER)["data"]
    assert out == {"as_on": "2025-03-31", "capital_paise": 2_00_000 * R, "reserves_paise": 80_000 * R, "nothing_posted": False}


def test_the_next_years_statements_show_this_years_beside_them():
    _add(_sharda())
    _post(SUB, "2026-05-01", "s_bank", "s_sales", 10_000)
    lines = _lines(_group("2026-27"))
    assert lines["Minority interest"] == (70_000, 68_000)
    assert lines["Profit for the year"] == (10_000, 2_10_000)
    assert lines["Goodwill on consolidation"] == (76_000, 76_000)


def test_a_company_bought_in_the_year_brings_its_results_from_that_day_only():
    _add(_sharda(control_from="2025-12-01", reserves_at_control=1_80_000 * R))
    lines = _lines(_group())
    assert lines["Revenue from operations"] == (5_00_000, None), "its sale of 20 November was before control"
    assert lines["Goodwill on consolidation"] == (0, None) if "Goodwill on consolidation" in lines else True
    assert lines["Minority interest"] == (68_000, None)


def test_a_balance_between_the_two_is_taken_out_by_an_adjustment_and_put_back_when_it_is_removed():
    _add(_sharda())
    before = _lines(_group())["Total assets"][0]
    made = doors.add_group_adjustment(AdjustmentIn(client_id=PARENT, financial_year=YEAR, kind="transaction", debit="Revenue from operations", credit="Other expenses",
                                                   amount_paise=25_000 * R, words="Rent Sharda paid Mehta"), current_user=PARTNER)["data"]
    lines = _lines(_group())
    assert lines["Revenue from operations"][0] == 5_75_000 and lines["Profit for the year"][0] == 2_10_000 and lines["Total assets"][0] == before
    doors.remove_group_adjustment(str(made["id"]), client_id=PARENT, current_user=PARTNER)
    assert _lines(_group())["Revenue from operations"][0] == 6_00_000


# ── books in another currency ──────────────────────────────────────────────

def test_a_company_abroad_is_missing_until_its_statements_and_its_rates_are_stated():
    m = _add(_austin())
    assert _group()["ready"] is False
    assert [p["words"] for p in _group()["problems"]] == ["State its balance sheet as on 31 Mar 2026 and its income and expenses from 01 Apr 2025."]
    _state(m, statement={"balance_sheet": {"Cash and cash equivalents": 1_500 * R, "Share capital": 1_000 * R, "Reserves and surplus": 500 * R},
                         "profit_and_loss": {"Revenue from operations": 500 * R}})
    said = " ".join(p["words"] for p in _group()["problems"])
    assert "closing rate" in said.lower() and "average rate" in said.lower()


def test_a_company_abroad_at_the_closing_and_the_average_rate_with_the_difference_in_a_reserve():
    m = _add(_austin())
    _state(m, closing_rate="85", average_rate="82", rate_source="RBI reference rate", statement={
        "balance_sheet": {"Cash and cash equivalents": 1_500 * R, "Share capital": 1_000 * R, "Reserves and surplus": 500 * R},
        "profit_and_loss": {"Revenue from operations": 500 * R}})
    out = _group()
    lines = _lines(out)
    # $1,500 at 85 is ₹1,27,500: the ₹80,000 put in, $500 earned at 82 = ₹41,000, and ₹6,500 of exchange difference.
    assert lines["Revenue from operations"][0] == 5_00_000 + 41_000
    assert lines["Reserves and surplus"][0] == 1_50_000 + 41_000 + 6_500
    parts = {p["label"]: p["amount_paise"] // R for s in out["statements"]["balance_sheet"]["equity_and_liabilities"] for r in s["rows"] for p in r.get("parts") or []}
    assert parts["Foreign currency translation reserve"] == 6_500
    assert out["statements"]["translation_reserve"]["closing_paise"] == 6_500 * R


def test_the_year_after_takes_the_profits_already_counted_from_the_year_before():
    m = _add(_austin())
    _state(m, closing_rate="85", average_rate="82", statement={
        "balance_sheet": {"Cash and cash equivalents": 1_500 * R, "Share capital": 1_000 * R, "Reserves and surplus": 500 * R},
        "profit_and_loss": {"Revenue from operations": 500 * R}})
    _state(m, "2026-27", closing_rate="90", average_rate="88", statement={
        "balance_sheet": {"Cash and cash equivalents": 1_700 * R, "Share capital": 1_000 * R, "Reserves and surplus": 700 * R},
        "profit_and_loss": {"Revenue from operations": 200 * R}})
    out = _group("2026-27")
    # $1,700 at 90 = 1,53,000; less 80,000 put in, 41,000 of last year and $200 at 88 = 17,600: 14,400 of difference, 6,500 of it from the year before.
    assert out["statements"]["translation_reserve"] == {"opening_paise": 6_500 * R, "movement_paise": 7_900 * R, "closing_paise": 14_400 * R}


# ── what is not there is said ──────────────────────────────────────────────

def test_a_member_whose_books_are_not_the_readers_is_missing_and_shows_no_figure():
    _add(_sharda())
    stores.CURRENT.seed("users", {"id": "u2", "auth_user_id": "a2", "firm_id": FIRM, "role": "Executive", "full_name": "E", "email": "e@f1.test", "is_active": True, "deleted_at": None})
    stores.CURRENT.seed("user_client_assignments", {"user_id": "u2", "client_id": PARENT, "firm_id": FIRM, "access": "full", "ends_on": None})
    member = {"id": "u2", "firm_id": FIRM, "auth_user_id": "a2", "role": "Executive", "email": "e@f1.test"}
    out = _group(user=member)
    assert out["ready"] is False and out["statements"] is None
    assert out["problems"][0]["words"] == "Its books are kept here and are not among your clients, so they are not read. Somebody who may assign clients can give you this one."
    with pytest.raises(HTTPException) as refused:
        doors.interest_at_control(client_id=PARENT, member_client_id=SUB, control_from="2025-04-01", current_user=member)
    assert refused.value.status_code == 404


def test_a_company_left_out_is_named_with_the_reason_and_adds_nothing():
    _add(_sharda(left_out="temporary", left_out_reason="Bought to be sold on by June.", investment_account_id=None))
    _add(_austin(name="Another", currency="INR", operation=None, rate_at_control=None, investment_paise=0, capital_at_control=0, country="India", holding_bps=6_000))
    assert _group()["ready"] is False
    out = _group()
    assert out["left_out"] == [{"id": out["left_out"][0]["id"], "name": "Sharda Tools", "ground": "It is held only to be sold in the near future (AS 21, paragraph 11).",
                                "reason": "Bought to be sold on by June."}]


def test_a_client_with_nobody_in_its_group_has_no_group_statements():
    out = _group()
    assert out["ready"] is False and out["no_members"] is True and out["statements"] is None


def test_what_is_not_covered_is_said_every_time():
    _add(_sharda())
    said = " ".join(_group()["not_in_it"])
    assert "is taken to have been sold whole" in said and "Contingent liabilities" in said


# ── the doors ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("over,words", [
    ({"holding_bps": 4_000}, "Say what the control rests on"),
    ({"control_from": "2025-04-01", "control_to": "2025-03-01"}, "Control cannot end before it began"),
    ({"member_client_id": PARENT}, "not a member of its own group"),
    ({"currency": "USD", "operation": "integral"}, "The books kept here are in rupees"),
    ({"operation": "integral"}, "Only an operation whose books are in another currency"),
    ({"left_out": "temporary"}, "Say both why the company is left out"),
    ({"investment_account_id": None}, "Name the account the investment is on"),
    ({"rate_at_control": "abc"}, "An exchange rate is a number"),
    ({"rate_at_control": "0"}, "An exchange rate is above nil"),
])
def test_a_member_that_contradicts_itself_is_refused_in_words(over, words):
    with pytest.raises(ValidationError) as refused:
        _sharda(**over)
    assert words in str(refused.value)


def test_a_company_is_in_a_group_once_and_a_strangers_client_is_not_found():
    _add(_sharda())
    with pytest.raises(HTTPException) as twice:
        _add(_sharda(name="Sharda again"))
    assert twice.value.status_code == 409 and twice.value.detail == "Sharda Tools is already in this group."
    with pytest.raises(HTTPException) as stranger:
        _add(_sharda(name="Theirs", member_client_id=ELSE))
    assert stranger.value.status_code == 404
    with pytest.raises(HTTPException) as account:
        _add(_austin(investment_paise=None, investment_account_id="s_bank"))
    assert account.value.status_code == 404
    with pytest.raises(HTTPException) as code:
        _add(_austin(currency="XQZ"))
    assert code.value.status_code == 422 and "not a currency this product knows" in code.value.detail


def test_a_member_is_changed_and_removed_and_each_is_recorded(monkeypatch):
    from services.consolidation import records
    said = []
    monkeypatch.setattr(records, "log_event", lambda firm, what, entity, action, **k: said.append((what, action)))
    m = _add(_sharda())
    doors.change_group_member(m, _sharda(holding_bps=7_500), current_user=PARTNER)
    assert _lines(_group())["Minority interest"][0] == 85_000
    doors.remove_group_member(m, client_id=PARENT, current_user=PARTNER)
    assert doors.list_group_members(client_id=PARENT, current_user=PARTNER)["data"]["members"] == []
    assert said == [("consolidation_member", "create"), ("consolidation_member", "update"), ("consolidation_member", "delete")]
    with pytest.raises(HTTPException) as gone:
        doors.change_group_member(m, _sharda(), current_user=PARTNER)
    assert gone.value.status_code == 404


def test_statements_are_not_stated_for_books_kept_here_and_a_line_is_one_of_the_schedules():
    m = _add(_sharda())
    with pytest.raises(HTTPException) as refused:
        _state(m, statement={"balance_sheet": {"Share capital": 1}})
    assert refused.value.status_code == 422 and "its statements are read from them" in refused.value.detail
    with pytest.raises(ValidationError):
        MemberYearIn(client_id=PARENT, financial_year=YEAR, statement={"balance_sheet": {"Goodwill and such": 1}})
    with pytest.raises(ValidationError):
        AdjustmentIn(client_id=PARENT, financial_year=YEAR, kind="other", debit="Trade payables", credit="Trade payables", amount_paise=1, words="x")


# ── what the two companies did with each other ─────────────────────────────

def _sold_by_mehta_to_sharda() -> None:
    db = stores.CURRENT
    db.seed("customers", {"id": "cu", "firm_id": FIRM, "client_id": PARENT, "name": "Sharda", "gstin": "27AABCU9603R1ZN", "pan": None, "opening_balance_paise": 0})
    db.seed("vendors", {"id": "ve", "firm_id": FIRM, "client_id": SUB, "name": "Mehta", "pan": "AAPFU0939F", "gstin": None, "opening_balance_paise": 0})
    db.seed("client_sales_invoices", {"id": "in", "firm_id": FIRM, "client_id": PARENT, "customer_id": "cu", "invoice_no": "M/1", "invoice_date": "2025-08-01", "status": "issued",
                                      "taxable_amount_paise": 50_000 * R, "total_paise": 59_000 * R, "is_opening": False})
    db.seed("purchase_bills", {"id": "bi", "firm_id": FIRM, "client_id": SUB, "vendor_id": "ve", "bill_no": "M/1", "bill_date": "2025-08-02", "status": "posted",
                               "taxable_amount_paise": 50_000 * R, "total_paise": 59_000 * R, "net_payable_paise": 58_000 * R, "tds_paise": 1_000 * R, "is_opening": False})


def test_what_one_sold_the_other_is_shown_from_both_books():
    _add(_sharda())
    _sold_by_mehta_to_sharda()
    out = doors.what_is_between_the_companies(client_id=PARENT, financial_year=YEAR, current_user=PARTNER)["data"]
    assert out["pairs"] == [{"seller": "Mehta Industries", "buyer": "Sharda Tools", "seller_has_it": True, "buyer_has_it": True, "sold_paise": 50_000 * R,
                             "bought_paise": 50_000 * R, "owed_to_the_seller_paise": 59_000 * R, "owed_by_the_buyer_paise": 58_000 * R,
                             "sold_in_the_group_paise": 50_000 * R, "owed_in_the_group_paise": 59_000 * R, "jointly_controlled": []}]
    assert out["notes"] == []


# ── the file ───────────────────────────────────────────────────────────────

def test_the_file_carries_the_screens_figures_and_the_sheet_a_column_for_each_company():
    openpyxl = pytest.importorskip("openpyxl")
    _add(_sharda())
    answer = doors.export_group_statements(client_id=PARENT, financial_year=YEAR, format="xlsx", current_user=PARTNER)
    book = openpyxl.load_workbook(io.BytesIO(answer.body))
    rows = [[c.value for c in r] for sheet in book for r in sheet.iter_rows()]
    said = {str(r[0]).strip(): r[1:] for r in rows if r and r[0]}
    assert any("Mehta Industries" in [str(c) for c in r] and "Sharda Tools" in [str(c) for c in r] for r in rows), "the working has a column for each company"
    assert "Goodwill on consolidation" in said and "Minority interest" in said
    published = [str(r[0]).strip() for r in rows if r and r[0]]
    assert published.count("Non-current investments") == 1, "a line the group has nothing on is in the working and not in the statements"
    page = doors.export_group_statements(client_id=PARENT, financial_year=YEAR, format="pdf", current_user=PARTNER)
    assert page.body[:5] == b"%PDF-" and page.headers["content-disposition"] == 'attachment; filename="consolidated-2025-26.pdf"'


def test_a_group_with_something_missing_has_no_file():
    _add(_austin())
    with pytest.raises(HTTPException) as refused:
        doors.export_group_statements(client_id=PARENT, financial_year=YEAR, format="pdf", current_user=PARTNER)
    assert refused.value.status_code == 422 and "cannot be made yet. Mehta Austin: State its balance sheet" in refused.value.detail


def test_the_forms_are_drawn_from_every_line_of_the_schedule_and_the_currencies_kept():
    served = doors.list_group_members(client_id=PARENT, current_user=PARTNER)["data"]
    lines = [x["line"] for part in ("balance_sheet", "profit_and_loss") for x in served["lines"][part]]
    assert sorted(lines) == sorted(CAPTIONS), "a line a person cannot state, or one the statements do not have"
    side = {x["line"]: x["side"] for part in ("balance_sheet", "profit_and_loss") for x in served["lines"][part]}
    assert {line for line, where in side.items() if where == "assets"} == set(ASSET_CAPTIONS)
    assert {line for line, where in side.items() if where == "income"} == set(PL_INCOME_CAPTIONS)
    assert {x["line"] for x in served["lines"]["balance_sheet"] if x["at_the_day_bought"]} == set(AT_THE_DAY_BOUGHT)
    assert served["currencies"][0]["code"] == "INR" and all(set(c) == {"code", "name", "minor_unit"} for c in served["currencies"])


# ── what the browser drive is answered with ─────────────────────────────────

DRIVE = Path(__file__).resolve().parents[2] / "web" / "scripts" / "drive" / "group-answers.json"


def test_the_drive_is_answered_with_what_the_server_says():
    """`scripts/drive/scenarios/consolidatedAccounts.mjs` stands in for the server with these, so they are the server's own: run this with WRITE_DRIVE_ANSWERS=1 after a change."""
    sharda = _add(_sharda())
    austin = _add(_austin())
    pune = _add(MemberIn(client_id=PARENT, name="Pune Castings", kind="associate", holding_bps=3_000, control_from="2025-10-01", investment_paise=50_000 * R, capital_at_control=1_00_000 * R))
    waiting = {"group": doors.list_group_members(client_id=PARENT, current_user=PARTNER)["data"], "year": _group()}
    _state(austin, closing_rate="85", average_rate="84", rate_source="FBIL", statement={"balance_sheet": {"Share capital": 1_000 * R, "Reserves and surplus": 200 * R,
           "Cash and cash equivalents": 1_200 * R}, "profit_and_loss": {"Revenue from operations": 500 * R, "Other expenses": 300 * R}},
           cash_flow={"operating": 200 * R, "opening": 1_000 * R, "closing": 1_200 * R}, consideration_paise=80_000 * R, consideration_cash_paise=0)
    _state(pune, statement={"balance_sheet": {"Share capital": 1_00_000 * R, "Reserves and surplus": 20_000 * R, "Cash and cash equivalents": 1_20_000 * R},
                            "profit_and_loss": {"Revenue from operations": 20_000 * R}})
    _state(sharda, consideration_paise=3_00_000 * R, consideration_cash_paise=3_00_000 * R)
    doors.add_group_adjustment(AdjustmentIn(client_id=PARENT, financial_year=YEAR, kind="transaction", debit="Revenue from operations", credit="Other expenses", amount_paise=25_000 * R,
                                            words="Rent Sharda paid Mehta"), current_user=PARTNER)
    ready = {"group": doors.list_group_members(client_id=PARENT, current_user=PARTNER)["data"], "year": _group()}
    ready["group"]["years"].sort(key=lambda y: (sharda, austin, pune).index(y["member_id"]))      # read in the order of their ids, which are not the same twice
    assert not waiting["year"]["ready"] and ready["year"]["ready"] and ready["year"]["cash_flow"]
    text = json.dumps({"waiting": waiting, "ready": ready}, indent=1, sort_keys=True, default=str, ensure_ascii=False)
    for n, own in enumerate((sharda, austin, pune, *(str(a["id"]) for a in ready["year"]["adjustments"]), *(str(y["id"]) for y in ready["group"]["years"] if y.get("id")))):
        text = text.replace(own, f"known-{n}")
    text = re.sub(r'"(created_at|updated_at)": "[^"]*"', r'"\1": "2026-04-01T00:00:00+00:00"', text)
    text = json.dumps(json.loads(text), indent=1, sort_keys=True, ensure_ascii=False) + "\n"   # sorted again: the ids it was sorted by are not the ones it holds now
    if os.environ.get("WRITE_DRIVE_ANSWERS"):
        DRIVE.write_text(text, encoding="utf-8")
    assert DRIVE.read_text(encoding="utf-8") == text, "the drive's answers are not the server's any more: run this test with WRITE_DRIVE_ANSWERS=1"

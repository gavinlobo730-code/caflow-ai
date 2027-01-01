"""An associate, a jointly controlled company, a holding that moved and the group's cash flows, worked out from both companies' books and what is recorded (POST-A-982).

The books are `test_a_groups_statements_come_from_the_books.py`'s: Sharda Tools had ₹2,80,000 when Mehta Industries bought into it on 1 April 2025 for ₹3,00,000, and earned
₹1,00,000 in November 2025 and lost ₹40,000 in December.
"""
from __future__ import annotations

import io

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.consolidation import cash as c
from domain.consolidation import group as g
from models.consolidation import AdjustmentIn, HoldingChangeIn, MemberYearIn
from routers import consolidation as doors
from tests.test_a_groups_statements_come_from_the_books import (  # noqa: F401 (the fixture is used by name)
    ITS_CLIENTS, ITS_ROWS, PARENT, PARTNER, SUB, YEAR, R, _add, _austin, _group, _lines, _post, _sharda, _sold_by_mehta_to_sharda, _state, books,
)


def _cash(out: dict) -> dict:
    """{a line of the cash flow statement: the group's figure in rupees}."""
    moved = out["cash_flow"]
    return {r["label"]: r["amounts"]["total"] // R for s in moved["sections"] for r in (*s["rows"], s["total"])} | {r["label"]: r["amounts"]["total"] // R for r in moved["results"]}


# ── an associate and a jointly controlled company ───────────────────────────

def test_an_associate_is_worked_out_from_its_own_books():
    """30% of 2,80,000 is 84,000, so goodwill of 2,16,000 inside it; 30% of what it earned, 60,000, is 18,000."""
    _add(_sharda(kind="associate", holding_bps=3_000))
    out = _group()
    lines = _lines(out)
    assert lines[g.EQUITY_METHOD] == (3_18_000, None) and lines[g.ASSOCIATES_PROFIT] == (18_000, None) and lines["Profit for the year"] == (1_68_000, None)
    assert lines["Revenue from operations"] == (5_00_000, None) and lines["Non-current investments"] == (0, None) and g.MINORITY not in lines
    [m] = out["members"]
    assert (m["stands_at_paise"], m["profit_share_paise"], m["goodwill_paise"]) == (3_18_000 * R, 18_000 * R, 2_16_000 * R)
    assert lines["Total assets"] == lines["Total equity and liabilities"]
    assert out["cash_flow_problems"] == [] and _cash(out)["Cash and cash equivalents at the end"] == 8_50_000, "none of an associate's cash is the group's"


def test_an_associates_losses_not_taken_are_found_in_the_year_before():
    """40% for 10,000 of a company that lost more than that: the year after, its profit first makes good what was not taken."""
    _post(SUB, "2025-06-01", "s_costs", "s_bank", 3_60_000)                          # with the rest of the year, a loss of 3,00,000
    _post(SUB, "2026-07-01", "s_bank", "s_sales", 2_00_000)
    _add(_sharda(kind="associate", holding_bps=4_000, investment_account_id=None, investment_paise=1_12_000 * R))
    now = _group()
    assert _lines(now)[g.EQUITY_METHOD] == (0, None), "reported at nil, and not left out"
    assert any("8,000.00 more than the investment stood at" in n and "AS 23, paragraph 18" in n for n in now["notes"]), now["notes"]
    after = _lines(_group("2026-27"))
    assert after[g.ASSOCIATES_PROFIT] == (80_000 - 8_000, -1_12_000) and after[g.EQUITY_METHOD] == (72_000, 0)


def test_a_jointly_controlled_company_is_half_of_every_line_from_its_own_books():
    _add(_sharda(kind="joint_venture", holding_bps=5_000))
    out = _group()
    lines = _lines(out)
    assert lines["Revenue from operations"] == (5_50_000, None) and lines["Profit for the year"] == (1_80_000, None)
    assert lines["Goodwill on consolidation"] == (1_60_000, None) and lines["Cash and cash equivalents"] == (8_50_000 + 1_70_000, None)
    sales = next(r for s in out["statements"]["profit_and_loss"]["sections"] for r in s["rows"] if r["label"] == "Revenue from operations")
    assert sales["parts"] == [{"label": "Of it, the share of jointly controlled companies", "amount_paise": 50_000 * R, "before_paise": None}]
    _state(out["members"][0]["id"], consideration_paise=3_00_000 * R, consideration_cash_paise=3_00_000 * R)
    assert _cash(_group())["Cash and cash equivalents at the end"] == 10_20_000


@pytest.mark.parametrize("over, words", [
    ({"kind": "associate", "holding_bps": 5_001}, "so this is a subsidiary and not an associate"), ({"kind": "associate", "holding_bps": 1_999}, "presumed to give no significant influence"),
    ({"kind": "joint_venture", "holding_bps": 6_000}, "AS 27, paragraph 6"), ({"kind": "associate", "holding_bps": 3_000, "minority_bears_losses": True}, "Only a subsidiary has outside owners"),
    ({"kind": "joint_venture", "holding_bps": 5_000, "preference_at_control": 1}, "preference shares are not asked for"),
    ({"kind": "joint_venture", "holding_bps": 5_000, "holding_changes": [{"changed_on": "2025-10-01", "bps": 1}]}, "state the difference they make as an adjustment"),
    ({"holding_changes": [{"changed_on": "2025-10-01", "bps": 0}]}, "how much was bought or sold"), ({"holding_changes": [{"changed_on": "2025-10-01", "bps": 2_001}]}, "more than the whole"),
    ({"holding_changes": [{"changed_on": "2025-10-01", "bps": -4_000}]}, "record the day it ended"),
    ({"control_to": "2025-12-31", "holding_changes": [{"changed_on": "2026-01-01", "bps": 1}]}, "before the day it ended"),
    ({"member_client_id": None, "holding_changes": [{"changed_on": "2025-10-01", "bps": 1_000}]}, "Its books are not kept here"),
    ({"kind": "associate", "holding_bps": 4_500, "holding_changes": [{"changed_on": "2025-10-01", "bps": 600}]}, "so this is a subsidiary")])
def test_a_company_that_is_not_what_it_is_called_is_refused_in_words(over, words):
    with pytest.raises(ValidationError) as refused:
        _sharda(**over)
    assert words in str(refused.value)


def test_a_company_with_little_held_is_an_associate_where_something_else_shows_it():
    assert _sharda(kind="associate", holding_bps=1_500, control_nature="Two of its five directors").kind == "associate"
    assert _sharda(kind="associate", holding_bps=6_000, voting_bps=4_000).voting_bps == 4_000


@pytest.mark.parametrize("kind, paragraph", [("associate", "AS 23, paragraph 7"), ("joint_venture", "AS 27, paragraph 28")])
def test_an_associate_or_a_joint_venture_left_out_is_named_with_its_own_paragraph(kind, paragraph):
    _add(_sharda(kind=kind, holding_bps=3_000, left_out="restricted", left_out_reason="Its country lets no money out."))
    [out] = _group()["left_out"]
    assert out["ground"] == f"It works under severe long-term restrictions on sending money to the client ({paragraph})."


def test_what_is_between_the_client_and_a_jointly_controlled_company_is_taken_out_at_its_share():
    _add(_sharda(kind="joint_venture", holding_bps=5_000))
    _sold_by_mehta_to_sharda()
    [pair] = doors.what_is_between_the_companies(client_id=PARENT, financial_year=YEAR, current_user=PARTNER)["data"]["pairs"]
    assert (pair["sold_paise"], pair["sold_in_the_group_paise"], pair["owed_in_the_group_paise"]) == (50_000 * R, 25_000 * R, 29_500 * R)
    assert pair["jointly_controlled"] == ["Sharda Tools"]


def test_an_associate_is_not_compared_because_none_of_its_dealings_is_in_the_group():
    _add(_sharda(kind="associate", holding_bps=3_000))
    _sold_by_mehta_to_sharda()
    out = doors.what_is_between_the_companies(client_id=PARENT, financial_year=YEAR, current_user=PARTNER)["data"]
    assert out["pairs"] == [] and len(out["notes"]) == 1 and out["notes"][0].startswith("Sharda Tools is an associate, so what it sold")


# ── a holding that moved ─────────────────────────────────────────────────

def test_shares_bought_later_are_priced_by_the_companys_books_of_that_day():
    """60% on 1 April and 20% more on 1 December, when Sharda had 3,80,000 and had earned 1,00,000 of the year; it lost 40,000 after."""
    _add(_sharda(holding_bps=6_000, holding_changes=[HoldingChangeIn(changed_on="2025-12-01", bps=2_000)]))
    out = _group()
    lines = _lines(out)
    assert lines["Goodwill on consolidation"] == (3_00_000 - 1_68_000 - 76_000, None) and lines["Minority interest"] == (68_000, None)
    assert lines["Of it, the minority interest's"] == (40_000 - 8_000, None) and out["members"][0]["holding_bps"] == 8_000


def test_shares_sold_while_control_goes_on_take_back_what_was_counted_and_say_so():
    _add(_sharda(holding_bps=8_000, holding_changes=[HoldingChangeIn(changed_on="2025-12-01", bps=-2_000)]))
    out = _group()
    assert _lines(out)["Of it, the minority interest's"] == (20_000 - 16_000, None)
    assert out["statements"]["profit_and_loss"]["sections"][0]["rows"][1]["amounts"]["adjustments"] == -20_000 * R, "a quarter of 80% of 1,00,000"
    assert any("has no words of its own for a sale that leaves control" in n.replace("\n", " ") for n in out["notes"]), out["notes"]


def test_a_step_says_what_is_missing_where_the_books_cannot():
    _add(_sharda(member_client_id=None, holding_bps=6_000, holding_changes=[HoldingChangeIn(changed_on="2025-12-01", bps=1_000, equity=3_80_000 * R)]))
    _state(_group()["members"][0]["id"], statement={"balance_sheet": {"Share capital": 1, "Cash and cash equivalents": 1}, "profit_and_loss": {}})
    assert [p["words"] for p in _group()["problems"]] == ["State what it had earned in the year by 01 Dec 2025, when shares were bought."]


# ── the cash flow statement ──────────────────────────────────────────────

def test_a_company_bought_in_the_year_waits_for_its_price_and_the_other_statements_do_not():
    member = _add(_sharda())
    out = _group()
    assert out["ready"] and out["cash_flow"] is None and out["members"][0]["price"] == "paid" and _group("2026-27")["members"][0]["price"] is None
    assert [p["words"] for p in out["cash_flow_problems"]] == ["State what was paid for it and how much of that was in cash (AS 3, paragraphs 37 and 38)."]
    _state(member, consideration_paise=3_00_000 * R, consideration_cash_paise=3_00_000 * R)
    out = _group()
    rows = _cash(out)
    assert rows[c.BOUGHT] == -20_000, "3,00,000 for a company with 2,80,000 in the bank"
    assert rows["Cash from operating activities"] == 1_50_000 + 60_000 and rows["Cash and cash equivalents at the beginning"] == 10_00_000
    assert rows["Cash and cash equivalents at the end"] == 11_90_000 == _lines(out)["Cash and cash equivalents"][0]
    assert out["cash_flow"]["out_by_paise"] == 0 and out["cash_flow_notes"] == ["Sharda Tools was bought for ₹3,00,000.00, ₹3,00,000.00 of it in cash (AS 3, paragraph 38)."]


def test_the_year_after_has_the_year_before_beside_it():
    member = _add(_sharda())
    _state(member, consideration_paise=3_00_000 * R, consideration_cash_paise=3_00_000 * R)
    _post(SUB, "2026-06-01", "s_bank", "s_sales", 25_000)
    moved = _group("2026-27")["cash_flow"]
    opening = next(r for r in moved["results"] if r["label"] == "Cash and cash equivalents at the beginning")
    assert (opening["amounts"]["total"], opening["before_paise"]) == (11_90_000 * R, 10_00_000 * R)
    assert moved["sections"][0]["total"]["amounts"]["s" if "s" in opening["amounts"] else member] == 25_000 * R


def test_a_company_whose_books_are_elsewhere_states_its_cash_and_it_has_to_add_up():
    austin = _add(_austin())
    stated = {"closing_rate": "85", "average_rate": "84", "consideration_paise": 80_000 * R, "consideration_cash_paise": 0,
              "statement": {"balance_sheet": {"Share capital": 1_000 * R, "Reserves and surplus": 200 * R, "Cash and cash equivalents": 1_200 * R},
                            "profit_and_loss": {"Revenue from operations": 500 * R, "Other expenses": 300 * R}}}
    _state(austin, **stated)
    assert [p["words"] for p in _group()["cash_flow_problems"]] == ["State its cash flows from 01 Apr 2025 to 31 Mar 2026."]
    _state(austin, **stated, cash_flow={"operating": 200 * R, "opening": 1_000 * R, "closing": 1_300 * R})
    assert [p["words"] for p in _group()["cash_flow_problems"]] == ["Its cash flows do not add up: its cash at the end is more by USD 100.00 than what it began with and what moved come to."]
    _state(austin, **stated, cash_flow={"operating": 200 * R, "opening": 1_000 * R, "closing": 1_200 * R})
    rows = _cash(_group())
    assert rows["Effect of exchange rates on cash held"] == 1_200 * 85 - 1_000 * 80 - 200 * 84 and rows[c.BOUGHT] == 80_000, "no cash was paid, and it came with 80,000"


def test_cash_between_two_companies_is_an_adjustment_of_its_own_kind_and_leaves_the_other_statements_alone():
    member = _add(_sharda())
    _state(member, consideration_paise=3_00_000 * R, consideration_cash_paise=3_00_000 * R)
    _post(PARENT, "2025-08-01", "shares", "bank", 50_000)                                       # a further sum put in, which Sharda took as capital
    _post(SUB, "2025-08-01", "s_bank", "s_cap", 50_000)
    before = _group()
    doors.add_group_adjustment(AdjustmentIn(client_id=PARENT, financial_year=YEAR, kind="cash", debit=c.SHARES, credit=c.INVESTMENTS, amount_paise=50_000 * R, words="Shares Sharda issued to Mehta"),
                               current_user=PARTNER)
    after = _group()
    assert after["statements"] == before["statements"] and _cash(before)[c.SHARES] == 50_000 and c.INVESTMENTS in _cash(before)
    assert _cash(after)[c.SHARES] == 0 and _cash(after)[c.INVESTMENTS] == 0


def test_what_is_stated_of_cash_is_refused_in_words_where_it_cannot_be():
    for body, words in (({"cash_flow": {"investing": {"Interest paid": 1}}}, "not a line of the cash flow statement"), ({"consideration_paise": 1}, "nil where there was none"),
                        ({"consideration_paise": 1, "consideration_cash_paise": 2}, "more than the whole price")):
        with pytest.raises(ValidationError) as refused:
            MemberYearIn(client_id=PARENT, financial_year=YEAR, **body)
        assert words in str(refused.value)
    with pytest.raises(ValidationError) as refused:
        AdjustmentIn(client_id=PARENT, financial_year=YEAR, kind="cash", debit="Trade payables", credit=c.INVESTMENTS, amount_paise=1, words="x")
    assert "not a line of the cash flow statement" in str(refused.value)


def test_the_file_has_the_cash_flow_statement_or_says_why_not():
    openpyxl = pytest.importorskip("openpyxl")
    member = _add(_sharda())

    def said() -> list[str]:
        answer = doors.export_group_statements(client_id=PARENT, financial_year=YEAR, format="xlsx", current_user=PARTNER)
        book = openpyxl.load_workbook(io.BytesIO(answer.body))
        return [sheet.title for sheet in book] + [str(cell.value) for sheet in book for row in sheet.iter_rows() for cell in row if cell.value]
    assert any("cash flow statement is not here" in x and "Sharda Tools: State what was paid for it" in x for x in said())
    _state(member, consideration_paise=3_00_000 * R, consideration_cash_paise=3_00_000 * R)
    now = [x.strip() for x in said()]
    assert any(x.startswith("Consolidated cash flow") for x in now) and now.count("Cash from operating activities") == 2, "the statement, and its working with a column for each company"
    assert not any("cash flow statement is not here" in x for x in now)


def test_a_company_that_came_and_went_in_one_year_has_no_cash_flow_statement():
    _add(_sharda(control_to="2025-12-31"))
    assert ["which the cash flow statement does not work out" in p["words"] for p in _group()["cash_flow_problems"]] == [True]


def test_another_firms_client_is_still_not_found():
    with pytest.raises(HTTPException) as refused:
        _add(_sharda(kind="associate", holding_bps=3_000, member_client_id="C3"))
    assert refused.value.status_code == 404

"""The lines a person states a member's figures by, in the order the statements show them, for the form to be drawn from (POST-B-191).

They are Schedule III's own (`schedule_iii.lay_out`), so the form and the statements cannot differ. Each says which side it is on, because the sign a
person types depends on it, and whether an integral foreign operation carries it at the rate of the day it was bought, for which a rupee figure is asked.
"""
from __future__ import annotations

from domain.consolidation.cash import FINANCING_LINES, INVESTING_LINES, OPERATING
from domain.consolidation.group import ASSOCIATES_PROFIT, EQUITY_METHOD, GOODWILL
from domain.consolidation.translation import AT_THE_DAY_BOUGHT
from domain.reporting.schedule_iii import lay_out

LIABILITY, ASSET, INCOME, EXPENSE = "equity_and_liabilities", "assets", "income", "expenses"


def the_lines() -> dict:
    """{"balance_sheet": [...], "profit_and_loss": [...], "own": the group's own lines, which an adjustment may name and a company's statement may not, "cash": the lines
    a company's cash is stated by, and an amount between two of them taken out of}."""
    laid = lay_out({}, {}, "", "")

    def of(statement: str, kind: str, side: str) -> list[dict]:
        return [{"line": x["label"], "side": side, "at_the_day_bought": x["label"] in AT_THE_DAY_BOUGHT} for s in laid[statement][kind] for x in s["lines"]]
    after_the_expenses = [{"line": line, "side": EXPENSE, "at_the_day_bought": False} for line in ("Exceptional items", "Tax expense")]
    return {"balance_sheet": of("balance_sheet", "equity_and_liabilities", LIABILITY) + of("balance_sheet", "assets", ASSET),
            "profit_and_loss": of("profit_and_loss", "revenue", INCOME) + of("profit_and_loss", "expenses", EXPENSE) + after_the_expenses,
            "own": [{"line": line, "side": side, "at_the_day_bought": False} for line, side in ((GOODWILL, ASSET), (EQUITY_METHOD, ASSET), (ASSOCIATES_PROFIT, INCOME))],
            "cash": [{"line": line, "section": section} for section, lines in (("operating", (OPERATING,)), ("investing", INVESTING_LINES), ("financing", FINANCING_LINES))
                     for line in lines]}

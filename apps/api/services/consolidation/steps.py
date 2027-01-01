"""The steps a company's holding was built up or sold down in, read for one year (POST-A-982). The rule is `domain.consolidation.holding`."""
from __future__ import annotations

from datetime import date
from typing import Optional

from core.ist_clock import fy_bounds, ist_fy_label
from domain.consolidation.figures import net_assets, profit
from domain.consolidation.holding import Change, Held, bps_on, held
from domain.consolidation.translation import InRupees
from domain.day_text import day_text
from services.consolidation.book import Book, began, books_of, day_before, its_days


def recorded(row: dict) -> list[dict]:
    return sorted(row.get("holding_changes") or [], key=lambda c: str(c["changed_on"]))


def held_on(row: dict, day: str) -> int:
    return bps_on(int(row["holding_bps"]), began(row), (Change(str(c["changed_on"])[:10], int(c["bps"])) for c in recorded(row)), day)


def _the_company_then(book: Book, row: dict, changed_on: str) -> tuple[int, int]:
    """(what belonged to its owners the day before, what it had earned in the year until then), from its books."""
    until = day_before(changed_on)
    start = fy_bounds(ist_fy_label(date.fromisoformat(changed_on)))[0]
    first = max(start, began(row)) if changed_on > began(row) else start
    figures, _ = books_of(book, str(row["member_client_id"]), first, until)
    return net_assets(figures.balance_sheet), profit(figures.profit_and_loss) if first <= until else 0


def of_the_year(book: Book, row: dict, financial_year: str, rupees: InRupees, *, preference_at_control: int, preference_dividend: int) -> tuple[Optional[Held], tuple[str, ...]]:
    """(what is held, None where it was all there on the day control began; what is missing)."""
    first, last = its_days(row, financial_year)
    given = [c for c in recorded(row) if str(c["changed_on"])[:10] <= last]
    if not given:
        return None, ()
    changes, missing = [], []
    for c in given:
        day, equity, before = str(c["changed_on"])[:10], c.get("equity"), c.get("profit_before")
        in_the_year = first < day <= last
        if equity is None or (before is None and in_the_year):
            if not row.get("member_client_id"):
                missing.append(f"State {'what belonged to its shareholders' if equity is None else 'what it had earned in the year'} by {day_text(day)}, when shares were "
                               f"{'bought' if int(c['bps']) > 0 else 'sold'}.")
                continue
            if equity is None and int(row.get("preference_at_control") or 0):
                missing.append(f"It has preference shares held by others, so state what belonged to its ordinary shareholders on {day_text(day)}.")
                continue
            there, earned = _the_company_then(book, row, day)
            equity, before = there if equity is None else equity, earned if before is None else before
        changes.append(Change(day, int(c["bps"]), int(equity), int(before or 0)))
    if missing:
        return None, tuple(missing)
    return held(at_control_bps=int(row["holding_bps"]), ordinary_at_control=rupees.equity_at_control_paise - preference_at_control, control_from=began(row), changes=changes,
                first=first, last=last, profit=rupees.profit_paise, preference_dividend=preference_dividend), ()

"""Whether a client's bank is reconciled up to a date: the question the health score asks of it (POST-A-683).

WHAT WAS WRONG
    The health score asked "is there a bank line older than six months with `reconciled` false" and, on yes, marked the client
    Critical with "Bank reconciliation not done > 6 months". `reconciled` is true only on a line a COMPLETED reconciliation ticked,
    so two kinds of line that need nothing answered yes:
      * a line the CA SET ASIDE (a duplicate in the statement, `entry_state` set_aside): it is not a transaction, no
        reconciliation ticks it, and it stayed "unreconciled" for ever;
      * a line POSTED to the books after its month's reconciliation was completed: the month was reconciled and the line is in
        the ledger.
    The demo company had all thirteen of its monthly reconciliations completed, and 23 set-aside duplicates of January 2026 and one
    December 2025 line entered later put the red "34 Critical" badge on every page of it (7-12-2026, IST). The accounting-quality
    dimension asked the same question at 30 and 90 days and was wrong the same way.

WHAT IT ASKS NOW, ONE ANSWER FOR ALL THREE READERS
    A bank line dated before the cut-off is a gap when either
      * nobody has dealt with it: its `entry_state` is one of `domain/banking/entry.OPEN_STATES` (needs you, proposed, ready),
        or unknown, which is read as open because an unknown state is not a reason to call the bank clean; or
      * it is posted (passed, or covered by the paying side) and no COMPLETED reconciliation of its bank account covers its
        date, which is "the reconciliation is not done" in the words the label uses.
    A set-aside line is never a gap, and neither is a ticked one. The earliest gap is the answer, with its month, so the screen can
    name the month instead of only a number of days.

WHAT IT DOES NOT SAY
    A posted line inside a month whose reconciliation was completed before the line was entered is not a gap here: the month's
    reconciliation is done and the line is in the books. That the month's completed reconciliation does not include it is a
    different finding, about the reconciliation screen, and is recorded as one (POST-A-692).

This module is the pure half: the coverage of each account's completed reconciliations and the filter a read uses for "outside
them". `routers/health.py` reads, through the server's client, as every read of the bank lines there does.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Optional

from domain.banking.entry import COVERED, OPEN_STATES, PASSED

#: The states of a line that is in the books and waits only for a reconciliation to tick it.
POSTED_STATES = (PASSED, COVERED)

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")


@dataclass(frozen=True)
class Gap:
    """The earliest bank line before the cut-off that the bank is not reconciled for."""
    on: date
    not_entered: bool       # True: nobody has dealt with the line; False: posted, and no completed reconciliation covers its date

    @property
    def month(self) -> str:
        return f"{_MONTHS[self.on.month - 1]} {self.on.year}"

    def sentence(self) -> str:
        if self.not_entered:
            return f"bank lines from {self.month} are not yet entered"
        return f"{self.month} has bank lines that no completed reconciliation covers"


def open_state_filter() -> str:
    """A PostgREST `or` over `entry_state`: an open state, or none recorded (read as open)."""
    return ",".join(["entry_state.is.null", *(f"entry_state.eq.{s}" for s in OPEN_STATES)])


def _as_date(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        # An unreadable date is no date: the callers skip such a reconciliation period (it covers nothing that can be shown)
        # and such a line (no month to name), and a database date column cannot hold one, so nothing real is hidden.
        return None


def covered_spans(reconciliations: Iterable[dict]) -> dict[Optional[str], list[tuple[date, date]]]:
    """Each bank account's COMPLETED reconciliations as merged date spans, earliest first.

    Two spans merge when the second starts on or before the day after the first ends, so twelve monthly reconciliations of one
    account are one span. A row with an unreadable period is left out: it covers nothing that can be shown."""
    by_account: dict[Optional[str], list[tuple[date, date]]] = {}
    for r in reconciliations:
        start, end = _as_date(r.get("period_start")), _as_date(r.get("period_end"))
        if start is None or end is None or end < start:
            continue
        by_account.setdefault(r.get("bank_account_id"), []).append((start, end))
    merged: dict[Optional[str], list[tuple[date, date]]] = {}
    for account, spans in by_account.items():
        out: list[tuple[date, date]] = []
        for start, end in sorted(spans):
            if out and start <= out[-1][1] + timedelta(days=1):
                out[-1] = (out[-1][0], max(out[-1][1], end))
            else:
                out.append((start, end))
        merged[account] = out
    return merged


def outside_filter(spans: list[tuple[date, date]], column: str = "transaction_date") -> Optional[str]:
    """A PostgREST `or` matching a date OUTSIDE every span, or None when there is no span (every date is outside)."""
    if not spans:
        return None
    parts = [f"{column}.lt.{spans[0][0].isoformat()}"]
    for (_s1, e1), (s2, _e2) in zip(spans, spans[1:], strict=False):     # each span with the next; the last has none
        parts.append(f"and({column}.gt.{e1.isoformat()},{column}.lt.{s2.isoformat()})")
    parts.append(f"{column}.gt.{spans[-1][1].isoformat()}")
    return ",".join(parts)


def is_covered(on: date, spans: list[tuple[date, date]]) -> bool:
    return any(start <= on <= end for start, end in spans)


def earliest(*gaps: Optional[Gap]) -> Optional[Gap]:
    found = [g for g in gaps if g is not None]
    return min(found, key=lambda g: (g.on, not g.not_entered)) if found else None


def gap_from_row(row: Optional[dict], *, not_entered: bool) -> Optional[Gap]:
    on = _as_date((row or {}).get("transaction_date"))
    return Gap(on, not_entered) if on is not None else None

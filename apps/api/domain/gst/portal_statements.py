"""The portal's two running statements a GSTR-3B is checked against before it is filed (POST-C-031).

THE SOURCE
    GSTN advisory 643 of 29-12-2025 (docs/compliance/sources/gstn-advisories/), and the advisory it refers to, "Introducing Electronic Credit
    Reversal and Re-claimed statement" (stored beside it). The portal keeps, per GSTIN:

      * the ELECTRONIC CREDIT REVERSAL AND RE-CLAIMED STATEMENT: credit reversed in Table 4(B)(2) and not yet reclaimed, less what Table 4(D)(1)
        reclaims (monthly filers from August 2023, quarterly from July-September 2023);
      * the RCM LIABILITY/ITC STATEMENT: reverse-charge tax in Table 3.1(d), less the credit for it in Tables 4(A)(2) and 4(A)(3) (monthly from
        August 2024, quarterly from July-September 2024).

THE RULE (paragraphs 9 and 10)
    4(D)(1) may be at most the first statement's closing balance plus this return's 4(B)(2). 4(A)(2) and 4(A)(3) together may be at most the
    second's closing balance plus this return's 3.1(d). "In case the taxpayers are already having negative closing balance", the return is not
    accepted until the shortfall is made good in the same return: reversed again in 4(B)(2), or paid in 3.1(d) or left out of 4(A)(2)/(3). Both are
    ONE inequality: what the return uses is at most the balance (which may be below nil) plus what the return adds.

TWO THINGS THE ADVISORY DOES NOT SAY, AND SO ARE SAID ON THE FINDING
    * WHEN it starts to refuse. It says "shortly"; until then the portal warns and still lets the return be filed. So every finding is a WARNING.
    * Whether each tax is tested by itself or the total. Each is tested here: a total that is short is short in at least one tax, so this can
      only ask a CA to look where the portal might not.

THE BALANCE IS THE PORTAL'S, AND THIS PRODUCT CANNOT READ IT
    It opens with a figure the taxpayer declared to the portal, so it is known only from a day a CA recorded it (`gst_portal_statement_openings`,
    migration 911), and is carried from there through the GSTR-3Bs saved here, one after the other. A return missing from the run, or no recorded
    figure at all, is NOT RECORDED: never nil, and nothing is checked against it. A return saved and not filed has not moved the portal's
    statement, so a balance carried through one is provisional and says so.

Nothing here files, posts or reads a portal.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable, Mapping, Optional

from domain.gst.return_period import parse_month
from domain.money_sentence import rupee_text

CREDIT_RECLAIM = "credit_reclaim"
REVERSE_CHARGE = "reverse_charge"
STATEMENTS = (CREDIT_RECLAIM, REVERSE_CHARGE)

HEADS = ("igst", "cgst", "sgst", "cess")
_KEYS = {"igst": "iamt", "cgst": "camt", "sgst": "samt", "cess": "csamt"}

RECORDED = "recorded"
CARRIED = "carried"
NOT_RECORDED = "not_recorded"
UNREADABLE = "unreadable"

NAME = {
    CREDIT_RECLAIM: "Electronic Credit Reversal and Re-claimed Statement",
    REVERSE_CHARGE: "RCM Liability/ITC Statement",
}
#: What the return adds to each statement and what it takes from it, in the form's own boxes.
ADDS = {CREDIT_RECLAIM: "credit reversed in Table 4(B)(2)", REVERSE_CHARGE: "reverse-charge tax in Table 3.1(d)"}
USES = {CREDIT_RECLAIM: "credit reclaimed in Table 4(D)(1)", REVERSE_CHARGE: "reverse-charge credit in Tables 4(A)(2) and 4(A)(3)"}
_PUT_RIGHT = {
    CREDIT_RECLAIM: "reverse the difference in Table 4(B)(2) of this return, or reclaim less in Table 4(D)(1)",
    REVERSE_CHARGE: "pay the difference as reverse-charge tax in Table 3.1(d) of this return, or claim less in Tables 4(A)(2) and 4(A)(3)",
}
_BOX = {CREDIT_RECLAIM: "4(D)(1)", REVERSE_CHARGE: "4(A)(2), 4(A)(3)"}
WHERE = {
    CREDIT_RECLAIM: "Services, Ledger, Electronic Credit Reversal and Re-claimed Statement",
    REVERSE_CHARGE: "Services, Ledger, RCM Liability/ITC Statement",
}
SOURCE = "GSTN advisory 643 of 29 December 2025"

Figures = dict[str, int]
NIL: Mapping[str, int] = {h: 0 for h in HEADS}


@dataclass(frozen=True)
class Movement:
    """What one GSTR-3B does to one statement, per tax, in paise."""
    adds: Figures
    uses: Figures


def _paise(value: object) -> int:
    return int((Decimal(str(value or 0)) * 100).to_integral_value())


def _row(rows: Iterable[dict], *types: str) -> Figures:
    out = dict(NIL)
    for r in rows or []:
        if (r or {}).get("ty") in types:
            for h in HEADS:
                out[h] += _paise(r.get(_KEYS[h]))
    return out


def movements(payload: Optional[dict]) -> dict[str, Movement]:
    """The two statements' movements off a GSTR-3B as it is declared (whole rupees, CGST Act s.170), which is what the portal posts to them."""
    credit = (payload or {}).get("itc_elg") or {}
    reverse = ((payload or {}).get("sup_details") or {}).get("isup_rev") or {}
    return {
        CREDIT_RECLAIM: Movement(adds=_row(credit.get("itc_rev") or [], "OTH"), uses=_row(credit.get("itc_inelg") or [], "RUL")),
        REVERSE_CHARGE: Movement(adds={h: _paise(reverse.get(_KEYS[h])) for h in HEADS}, uses=_row(credit.get("itc_avl") or [], "IMPS", "ISRC")),
    }


@dataclass(frozen=True)
class SavedReturn:
    """A GSTR-3B kept here, for the window its key opens and its own file closes."""
    period: str
    filed: bool
    payload: dict

    @property
    def start(self) -> date:
        month, year = parse_month(self.period)
        return date(year, month, 1)

    @property
    def end(self) -> date:
        # A quarter is kept under its FIRST month and its file carries its LAST (`ReturnPeriod.payload_period`).
        month, year = parse_month(str(self.payload.get("ret_period") or self.period))
        return date(year, month, monthrange(year, month)[1])


@dataclass(frozen=True)
class Opening:
    """An opening balance a CA recorded. Signed."""
    window_start: date
    figures: Figures
    note: Optional[str] = None
    recorded_at: Optional[str] = None


@dataclass(frozen=True)
class Balance:
    """One statement's balance as the return's window opens."""
    statement: str
    source: str
    figures: Optional[Figures]
    recorded: Optional[Opening]
    provisional: tuple[str, ...]
    sentence: str

    @property
    def known(self) -> bool:
        return self.figures is not None


def _month_text(day: date) -> str:
    return f"{day:%B %Y}"


def _day_text(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def balance_at(statement: str, window_start: date, openings: Iterable[Opening], returns: Iterable[SavedReturn]) -> Balance:
    """The balance the window opens with: the latest recorded figure on or before it, carried through every GSTR-3B between."""
    before = sorted((o for o in openings if o.window_start <= window_start), key=lambda o: o.window_start)
    name = NAME[statement]
    if not before:
        return Balance(statement, NOT_RECORDED, None, None, (),
                       f"The balance of the {name} is not recorded, so this return is not checked against it. Record what the portal shows for the "
                       f"day before {_day_text(window_start)} ({WHERE[statement]}). It is not assumed to be nil: a taxpayer declares its first figure to the portal.")
    start = before[-1]
    figures, at, provisional = dict(start.figures), start.window_start, []
    by_start = _one_return_per_window(returns)
    while at < window_start:
        saved = by_start.get(at)
        if saved is None:
            return Balance(statement, NOT_RECORDED, None, start, (),
                           f"The balance of the {name} was recorded for {_day_text(start.window_start)} and cannot be carried to this return: the "
                           f"GSTR-3B for {_month_text(at)} is not saved here. Record what the portal shows for the day before {_day_text(window_start)}.")
        moved = movements(saved.payload)[statement]
        figures = {h: figures[h] + moved.adds[h] - moved.uses[h] for h in HEADS}
        if not saved.filed:
            provisional.append(_month_text(at))
        at = saved.end + timedelta(days=1)
    if at > window_start:
        return Balance(statement, NOT_RECORDED, None, start, (),
                       f"The balance of the {name} cannot be carried to this return: a GSTR-3B saved here covers part of its period. Record what the "
                       f"portal shows for the day before {_day_text(window_start)}.")
    if start.window_start == window_start:
        return Balance(statement, RECORDED, figures, start, (), f"The balance of the {name} is the one recorded from the portal for this return.")
    sentence = f"The balance of the {name} is the one recorded for {_day_text(start.window_start)}, carried through the GSTR-3Bs saved here since."
    if provisional:
        sentence += (f" Not recorded as filed: {', '.join(provisional)}. The portal's own balance has not moved for a return that is not filed.")
    return Balance(statement, CARRIED, figures, start, tuple(provisional), sentence)


def _one_return_per_window(returns: Iterable[SavedReturn]) -> dict[date, SavedReturn]:
    """A registration that changed frequency can have two rows opening on one day; the filed one is the return."""
    out: dict[date, SavedReturn] = {}
    for r in returns:
        kept = out.get(r.start)
        if kept is None or (r.filed and not kept.filed):
            out[r.start] = r
    return out


def unreadable(statement: str) -> Balance:
    return Balance(statement, UNREADABLE, None, None, (),
                   f"The balance of the {NAME[statement]} could not be read just now, so this return is not checked against it. Compute the return again.")


@dataclass(frozen=True)
class Finding:
    statement: str
    box: str
    short_by: Figures
    message: str


def check(balance: Balance, movement: Movement) -> Optional[Finding]:
    """What the portal would say of this return, or None where it is within the balance or the balance is not known."""
    if balance.figures is None:
        return None
    short = {h: max(0, movement.uses[h] - balance.figures[h] - movement.adds[h]) for h in HEADS}
    if not any(short.values()):
        return None
    name = NAME[balance.statement]
    by_tax = ", ".join(f"{rupee_text(short[h])} of {'cess' if h == 'cess' else h.upper()}" for h in HEADS if short[h])
    below = [h for h in HEADS if short[h] and balance.figures[h] < 0]
    if below:
        said = (f"The {name} stands below nil for {_taxes(below)}, and this return does not make it good: it is short by {by_tax}. "
                "The portal has said it will not accept a GSTR-3B while the balance is negative.")
    else:
        said = (f"The {USES[balance.statement]} is more than the {name} holds together with the {ADDS[balance.statement]} in this return, by {by_tax}. "
                "The portal warns about this and has said it will refuse it.")
    return Finding(balance.statement, _BOX[balance.statement], short,
                   f"{said} To put it right, {_PUT_RIGHT[balance.statement]}. {SOURCE}: it says the refusal starts \"shortly\" and gives no date, and it "
                   "does not say whether each tax is tested by itself; each is tested here.")


def _taxes(heads: list[str]) -> str:
    return " and ".join("cess" if h == "cess" else h.upper() for h in heads)


def closing(balance: Balance, movement: Movement) -> Optional[Figures]:
    if balance.figures is None:
        return None
    return {h: balance.figures[h] + movement.adds[h] - movement.uses[h] for h in HEADS}

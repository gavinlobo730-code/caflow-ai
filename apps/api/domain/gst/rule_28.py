"""CGST Rule 28: the value of goods one GST registration of a client sends to another (POST-B-221).

READ from the stored CGST Rules (docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt, Rules 28, 30 and
31), for a supply between distinct persons (s.25(4) and (5)):

    (a)  the open market value;
    (b)  "if the open market value is not available", the value of goods of like kind and quality;
    (c)  if neither can be determined, Rule 30 (one hundred and ten percent of the cost of production, manufacture or acquisition) and then
         Rule 31 (reasonable means), in that order;
    first proviso   where the goods are meant for further supply AS SUCH by the recipient, at the supplier's option, ninety percent of the
                    price the recipient charges an unrelated customer for goods of like kind and quality;
    second proviso  where the recipient is eligible for FULL input tax credit, the value declared in the invoice is deemed to be the open
                    market value.

WHICH ONE IS THE CA'S. The order of (a), (b) and (c) turns on what can be determined, the first proviso is an option, and the second turns on
the receiving registration's credit. None of it is in the books, so nothing is chosen here: the CA picks the way, a way with a condition is
refused until the condition is confirmed, and the figure is worked out only where the Rule gives the arithmetic (90% and 110%).

A PRICE A UNIT, ROUNDED UP TO A PAISA. An invoice line is a quantity at a price, so the value is reached a unit at a time. The two percentages
are rounded up, so the value is never under what the Rule gives.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Optional

DECLARED, OPEN_MARKET, LIKE_KIND = "declared", "open_market", "like_kind"
NINETY_PERCENT, COST_110, RESIDUAL = "ninety_percent", "cost_110", "residual"


@dataclass(frozen=True)
class Basis:
    code: str
    label: str
    #: What the CA types, or None where the figure comes from the books.
    asks: Optional[str]
    #: What has to be true for this way to be open, in the Rule's own terms; the CA confirms it.
    condition: Optional[str]
    citation: str


BASES: tuple[Basis, ...] = (
    Basis(DECLARED, "The value declared on the invoice", "Value a unit",
          "The receiving registration may take full input tax credit on these goods.", "Rule 28(1), second proviso"),
    Basis(OPEN_MARKET, "Open market value", "Open market value a unit", None, "Rule 28(1)(a)"),
    Basis(LIKE_KIND, "Value of goods of like kind and quality", "Value a unit of like goods",
          "The open market value is not available.", "Rule 28(1)(b)"),
    Basis(NINETY_PERCENT, "90% of what the receiving registration charges its customer", "Its price a unit to a customer who is not related",
          "The receiving registration will supply the goods on as they are.", "Rule 28(1), first proviso"),
    Basis(COST_110, "110% of cost", None, "Neither the open market value nor the value of like goods can be determined.", "Rule 28(1)(c) with Rule 30"),
    Basis(RESIDUAL, "Another reasonable means", "Value a unit", "None of the ways above can give the value.", "Rule 28(1)(c) with Rule 31"),
)
BY_CODE = {b.code: b for b in BASES}


def _up(amount: Decimal) -> int:
    return int(amount.to_integral_value(rounding=ROUND_CEILING))


def rate_a_unit(code: str, *, stated_paise: Optional[int], cost_paise: int, quantity: Decimal, confirmed: bool) -> int:
    """The price a unit the invoice is raised at. Raises ValueError with the sentence to show where the way chosen is not open yet."""
    basis = BY_CODE.get(code)
    if basis is None:
        raise ValueError("Choose how the value is reached: Rule 28 gives several ways.")
    if basis.condition and not confirmed:
        raise ValueError(f"{basis.label} is open only where this is so, and nobody has confirmed it: {basis.condition}")
    if basis.asks and not (stated_paise and stated_paise > 0):
        raise ValueError(f"Enter this amount in rupees: {basis.asks[0].lower()}{basis.asks[1:]}.")
    if code == COST_110:
        if cost_paise <= 0:
            raise ValueError("These goods moved at a cost of nil, so 110% of cost gives no value. Choose another way.")
        return _up(Decimal(cost_paise) * 110 / (100 * quantity))
    stated = int(stated_paise or 0)
    return _up(Decimal(stated) * 9 / 10) if code == NINETY_PERCENT else stated


def working(code: str, *, stated_text: str, rate_text: str) -> str:
    """How the value was reached, for the invoice's own note and the list."""
    basis = BY_CODE[code]
    how = {NINETY_PERCENT: f"90% of {stated_text}, rounded up to a paisa", COST_110: "110% of the cost the stock moved at, rounded up to a paisa"}.get(code)
    return f"Value under {basis.citation}: {basis.label[0].lower()}{basis.label[1:]}, {rate_text} a unit" + (f" ({how})." if how else ".")

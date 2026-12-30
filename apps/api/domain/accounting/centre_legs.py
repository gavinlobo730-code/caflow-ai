"""An entry's income or cost, by the ledger and the cost centre it belongs to (POST-A-965).

A document's lines are added up into one leg a ledger. Where a line names a cost centre the leg is that ledger's AND that centre's, so a bill for two shops debits one
expense ledger twice and each shop's profit and loss has its own part. The two legs of a ledger are the ledger's one figure, so no ledger, tax or return moves by a paisa.

Only these legs name a centre. What the party owes, the tax, tax deducted and a round-off belong to no department (`domain/accounting/cost_centre`).
"""
from __future__ import annotations

from typing import Callable, Iterable, Mapping, NamedTuple, Optional

COLUMN = "cost_centre_id"


class Leg(NamedTuple):
    account: str
    centre: Optional[str]


def centre_of(row: Mapping) -> Optional[str]:
    return str(row[COLUMN]) if row.get(COLUMN) else None


def by_ledger_and_centre(rows: Iterable[Mapping], account_of: Callable[[Mapping], str], value_of: Callable[[Mapping], int]) -> dict[Leg, int]:
    """What the lines come to for each ledger and centre, in the order they first appear. A leg that comes to nothing is left out."""
    legs: dict[Leg, int] = {}
    for row in rows:
        leg = Leg(account_of(row), centre_of(row))
        legs[leg] = legs.get(leg, 0) + value_of(row)
    return {leg: value for leg, value in legs.items() if value}


def in_order(legs: Mapping[Leg, int], first: str) -> dict[Leg, int]:
    """The `first` ledger's legs before the others', and within a ledger what no centre was named for before the centres: an entry posted again reads the same."""
    return dict(sorted(legs.items(), key=lambda leg: (leg[0].account != first, leg[0].account, leg[0].centre is not None, leg[0].centre or "")))


_TAX_HEADS = ("cgst_paise", "sgst_paise", "igst_paise", "cess_paise")


def blocked_tax_of(row: Mapping) -> int:
    """The tax on a purchase line that is no credit (CGST Act s.17(5)) and so is part of what the line cost."""
    return 0 if row.get("itc_eligible", True) else sum(int(row.get(head) or 0) for head in _TAX_HEADS)


def in_one_ledger(rows: Iterable[Mapping], account: str, total_paise: int) -> dict[Leg, int]:
    """A purchase note's cost, which goes to one ledger, by the centre each line names. Lines that do not come to the note's own figure are not split."""
    legs = by_ledger_and_centre(rows, lambda _row: account, lambda row: int(row.get("taxable_amount_paise") or 0) + blocked_tax_of(row))
    return in_order(legs, account) if legs and sum(legs.values()) == total_paise and all(v > 0 for v in legs.values()) else {Leg(account, None): total_paise}


def on_the_ledger(lines: list[dict], account: str, centre: Optional[str]) -> list[dict]:
    """The lines, with the centre named on those of one ledger: the rent, and not the bank it was paid from nor the tax in it."""
    return [{**line, COLUMN: centre} if centre and line.get("account_id") == account else line for line in lines]


def one_figure_by_centre(account: str, total_paise: int, parts: Mapping[Optional[str], int]) -> dict[Leg, int]:
    """One ledger's figure with each centre's part of it named and the rest with none: what an establishment pays as one, such as the least administrative charge, is
    nobody's department. Parts that come to more than the figure are not split."""
    named = {centre: value for centre, value in parts.items() if centre and value > 0}
    rest = total_paise - sum(named.values())
    if rest < 0:
        return {Leg(account, None): total_paise}
    return {leg: value for leg, value in ((Leg(account, None), rest), *((Leg(account, centre), named[centre]) for centre in sorted(named))) if value}

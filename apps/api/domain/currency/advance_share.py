"""What part of a foreign-currency advance's rupees goes with the part of it being used (POST-A-957).

An advance paid or received in a foreign currency is carried in the books at one rupee figure: the money at its day's rate, and, for a payment that bore TDS, the
tax at its own rate. When some of it is put against a bill, the same share of those rupees goes with it; the last of the foreign money takes the last
of the rupees, so nothing is left behind by rounding. The bill is relieved at the rate IT was booked at, and the gap between the two is the exchange
difference (AS 11 paragraph 13: income or expense of the period in which it arises).

Pure: integers in, integers out.
"""
from __future__ import annotations

from typing import Sequence


def shares(carried_paise: int, left_minor: int, used_minor: Sequence[int]) -> list[int]:
    """The rupees of the advance that go with each amount used, in the order given. `left_minor` is what is left of the advance before any is used."""
    if left_minor <= 0 or carried_paise < 0 or any(u <= 0 for u in used_minor) or sum(used_minor) > left_minor:
        raise ValueError("an advance cannot give more than is left of it")
    out: list[int] = []
    rupees, minor = carried_paise, left_minor
    for used in used_minor:
        part = rupees if used == minor else (2 * rupees * used + minor) // (2 * minor)
        out.append(part)
        rupees, minor = rupees - part, minor - used
    return out

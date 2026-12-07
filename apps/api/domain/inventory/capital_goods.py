"""A capital good: a good bought to keep, never stocked (POST-A-662, migration 816).

A catalogue item is one of three kinds: a `good` (stock: receiving it puts it into the stock ledger, selling it takes it out,
and it is valued in closing stock), a `service`, or a `capital_good`. A capital good is goods for GST, as its HSN code says, and
it is NEVER stock: a machine, a vehicle, a computer bought for the business's own use. Its supplier's bill posts to purchases
as any bill does, and the asset is then capitalised from that bill in the fixed asset register, which moves the cost out of
purchases into the asset.

Nothing on a stock path needs to ask this module: every one of them asks whether the item is a `good`, and a capital good is not
one. This module is the word and the question for the doors that take a kind and for anything that must tell a capital good
apart from a service, which is the other thing that is not stock.
"""
from __future__ import annotations

CAPITAL_GOOD = "capital_good"

_SPELLINGS = frozenset({"capital_good", "capital goods", "capital good", "capital_goods"})


def is_capital_good(value) -> bool:
    """True for the capital-good kind however a door spells it (`capital_good`, `Capital goods`), else False."""
    return isinstance(value, str) and value.strip().lower() in _SPELLINGS


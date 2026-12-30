"""What a fixed asset stands at once it has been revalued or impaired, and what each such entry does (POST-B-222).

AS 10, Property, Plant and Equipment, paragraphs 32 to 44 (the revaluation model) and AS 28, Impairment of Assets, paragraphs 57 to 61 and 87 to 111, read
in the Companies (Accounting Standards) Rules, 2021 (docs/compliance/sources/accounting-standards). The cost an asset was bought at is a fact and is never
rewritten: income tax, GST and the year's additions all read it. What a revaluation or an impairment moves is kept beside it:

    stands at = cost + revaluation - accumulated depreciation - accumulated impairment

`as_charged` is how the depreciation rules see such an asset: a row whose cost IS what is carried before depreciation. Every rule that works out a charge
passes the row through it, so the charge after a revaluation is on the revalued amount (AS 10 para 44) and after an impairment on the reduced one (AS 28
para 61), spread over the life that is left from the month after the day (`domain/fixed_assets/estimate`).

WHERE A CHANGE GOES. A rise is credited to the revaluation surplus, except what reverses a fall of the SAME asset already charged to profit and loss, which is
income (AS 10 para 42). A fall is charged to profit and loss, except what the same asset's surplus still holds (para 43). An impairment is an expense, or for an
asset carried at a revalued amount a revaluation decrease (AS 28 paras 58 and 59). Undoing an impairment stops at what the asset would have stood at had it never
been impaired (para 101); anything above that is a revaluation (para 102).

Nothing here reads a database.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any, Iterable, Mapping, Optional, Sequence

from domain.money_sentence import rupee_text

REVALUATION = "revaluation"
IMPAIRMENT = "impairment"
REVERSAL = "impairment_reversal"
TRANSFER = "surplus_transfer"
KINDS = (REVALUATION, IMPAIRMENT, REVERSAL, TRANSFER)

#: The two ways AS 10 para 38 lets the accumulated depreciation be treated on a revaluation.
ELIMINATE = "eliminate"            # (b) it is taken off the cost, and the asset stands at the new amount with none behind it
PROPORTIONATE = "proportionate"    # (a) cost and accumulated depreciation are both restated in the same proportion
TREATMENTS = (ELIMINATE, PROPORTIONATE)

#: The register's own columns for it (migration 1002).
COLUMNS = ("revaluation_paise", "impairment_paise", "revaluation_surplus_paise", "revaluation_loss_paise", "revalued_on")


def _n(row: Mapping[str, Any], key: str) -> int:
    return int(row.get(key) or 0)


def gross_paise(asset: Mapping[str, Any]) -> int:
    """What the asset's own ledger carries for it: the cost, and what revaluations moved it by."""
    return _n(asset, "purchase_cost_paise") + _n(asset, "revaluation_paise")


def stands_at(asset: Mapping[str, Any]) -> int:
    """The carrying amount (AS 28 para 4.6): after depreciation and impairment."""
    return gross_paise(asset) - _n(asset, "accumulated_depreciation_paise") - _n(asset, "impairment_paise")


def as_charged(asset: dict) -> dict:
    """The row as the depreciation rules read it. The same row, unless it was revalued or impaired; asking twice changes nothing."""
    if not _n(asset, "revaluation_paise") and not _n(asset, "impairment_paise"):
        return asset
    return dict(asset, purchase_cost_paise=gross_paise(asset) - _n(asset, "impairment_paise"), revaluation_paise=0, impairment_paise=0)


def is_revalued(asset: Mapping[str, Any]) -> bool:
    """Whether the asset is carried at a revalued amount (AS 10 para 34) and not at cost (para 33)."""
    return bool(asset.get("revalued_on"))


def is_moved(asset: Mapping[str, Any]) -> bool:
    """Whether a revaluation or an impairment stands on the asset."""
    return is_revalued(asset) or bool(_n(asset, "revaluation_paise") or _n(asset, "impairment_paise") or _n(asset, "revaluation_surplus_paise"))


@dataclass(frozen=True)
class Change:
    """What one entry does to one asset. Signed as it moves the register: `gross` as a debit to the asset's own ledger, the rest as a credit to theirs, but for
    `loss`, which is charged to profit and loss."""
    before_paise: int
    after_paise: int
    gross_paise: int = 0
    accumulated_paise: int = 0
    impairment_paise: int = 0
    surplus_paise: int = 0
    loss_paise: int = 0
    gain_paise: int = 0
    earnings_paise: int = 0
    #: Of `loss` or `gain`, what stands to be reversed later by a rise of the same revalued asset (AS 10 para 42).
    revaluation_loss_paise: int = 0

    @property
    def balances(self) -> bool:
        moved = self.gross_paise - self.accumulated_paise - self.impairment_paise
        return moved == self.after_paise - self.before_paise == self.surplus_paise + self.gain_paise + self.earnings_paise - self.loss_paise


def _rise(asset: Mapping[str, Any], rise: int, unimpaired_paise: Optional[int]) -> tuple[int, int]:
    """(to profit and loss, to the surplus) of an increase."""
    if is_revalued(asset):
        gain = min(rise, _n(asset, "revaluation_loss_paise"))
    else:
        # Up to what it would have stood at had it never been impaired, a rise undoes the impairment and is income (AS 28 paras 101 to 103).
        room = max(0, (stands_at(asset) if unimpaired_paise is None else unimpaired_paise) - stands_at(asset))
        gain = min(rise, room, _n(asset, "impairment_paise"))
    return gain, rise - gain


def _fall(asset: Mapping[str, Any], fall: int) -> tuple[int, int]:
    """(charged to profit and loss, taken from the surplus) of a decrease."""
    from_surplus = min(fall, _n(asset, "revaluation_surplus_paise"))
    return fall - from_surplus, from_surplus


def revalue(asset: Mapping[str, Any], to_paise: int, treatment: str, *, unimpaired_paise: Optional[int] = None) -> Change:
    """The asset carried at `to_paise` from the day on. Raises ValueError, in words, where it cannot be."""
    stands = stands_at(asset)
    if to_paise < 0:
        raise ValueError("A fair value cannot be less than nil.")
    if treatment == PROPORTIONATE:
        if stands <= 0:
            raise ValueError("It stands at nil, so its cost and depreciation cannot be restated in proportion. Take the accumulated depreciation off the cost instead.")
        gross = round(Fraction((gross_paise(asset) - _n(asset, "impairment_paise")) * to_paise, stands))
        accumulated = gross - to_paise
    else:
        gross, accumulated = to_paise, 0
    rise = to_paise - stands
    gain, surplus = _rise(asset, rise, unimpaired_paise) if rise > 0 else (0, 0)
    loss, from_surplus = _fall(asset, -rise) if rise < 0 else (0, 0)
    return Change(before_paise=stands, after_paise=to_paise, gross_paise=gross - gross_paise(asset),
                  accumulated_paise=accumulated - _n(asset, "accumulated_depreciation_paise"), impairment_paise=-_n(asset, "impairment_paise"),
                  surplus_paise=surplus - from_surplus, loss_paise=loss, gain_paise=gain,
                  revaluation_loss_paise=loss - (gain if is_revalued(asset) else 0))


def impair(asset: Mapping[str, Any], recoverable_paise: int) -> Change:
    """The asset brought down to what can be recovered from it (AS 28 para 57). Raises ValueError where it is not impaired."""
    stands = stands_at(asset)
    if recoverable_paise < 0:
        raise ValueError("What can be recovered cannot be less than nil.")
    fall = stands - recoverable_paise
    if fall <= 0:
        raise ValueError(f"It stands at {rupee_text(stands)}, which is not more than what can be recovered, so it is not impaired (AS 28 paragraph 5).")
    loss, from_surplus = _fall(asset, fall) if is_revalued(asset) else (fall, 0)
    return Change(before_paise=stands, after_paise=recoverable_paise, impairment_paise=fall, surplus_paise=-from_surplus, loss_paise=loss,
                  revaluation_loss_paise=loss if is_revalued(asset) else 0)


def reverse_impairment(asset: Mapping[str, Any], recoverable_paise: int, unimpaired_paise: int) -> Change:
    """An impairment undone as far as the law lets it be: up to what can be recovered, and never above what the asset would have stood at had it never been
    impaired (AS 28 paras 98 and 101). Raises ValueError where nothing can be undone."""
    stands, outstanding = stands_at(asset), _n(asset, "impairment_paise")
    if outstanding <= 0:
        raise ValueError("No impairment stands on this asset, so there is none to reverse.")
    if recoverable_paise <= stands:
        raise ValueError(f"It stands at {rupee_text(stands)}, and what can be recovered is not more than that, so nothing is reversed.")
    if unimpaired_paise <= stands:
        raise ValueError(f"Had it never been impaired it would stand at {rupee_text(max(unimpaired_paise, 0))} today, which is not more than the {rupee_text(stands)} it stands at, so "
                         "nothing can be reversed (AS 28 paragraph 101). A value above that is a revaluation.")
    rise = min(recoverable_paise - stands, unimpaired_paise - stands, outstanding)
    gain = min(rise, _n(asset, "revaluation_loss_paise")) if is_revalued(asset) else rise
    return Change(before_paise=stands, after_paise=stands + rise, impairment_paise=-rise, surplus_paise=rise - gain, gain_paise=gain,
                  revaluation_loss_paise=-gain if is_revalued(asset) else 0)


def transfer_surplus(asset: Mapping[str, Any], amount_paise: int) -> Change:
    """Surplus moved to the revenue reserves, never through profit and loss (AS 10 para 44)."""
    held = _n(asset, "revaluation_surplus_paise")
    if amount_paise <= 0:
        raise ValueError("Nothing of this asset's surplus is to be moved.")
    if amount_paise > held:
        raise ValueError(f"Its revaluation surplus is {rupee_text(held)}, so no more than that can be moved.")
    stands = stands_at(asset)
    return Change(before_paise=stands, after_paise=stands, surplus_paise=-amount_paise, earnings_paise=amount_paise)


def register_after(asset: Mapping[str, Any], change: Change, *, kind: str, on: str) -> dict[str, Any]:
    """The register's own columns once `change` is made on the day `on`."""
    out: dict[str, Any] = {
        "revaluation_paise": _n(asset, "revaluation_paise") + change.gross_paise,
        "impairment_paise": _n(asset, "impairment_paise") + change.impairment_paise,
        "revaluation_surplus_paise": _n(asset, "revaluation_surplus_paise") + change.surplus_paise,
        "revaluation_loss_paise": _n(asset, "revaluation_loss_paise") + change.revaluation_loss_paise,
        "revalued_on": on if kind == REVALUATION else (str(asset["revalued_on"])[:10] if asset.get("revalued_on") else None),
        "accumulated_depreciation_paise": _n(asset, "accumulated_depreciation_paise") + change.accumulated_paise,
    }
    out["current_wdv_paise"] = stands_at({**asset, **out})
    return out


@dataclass(frozen=True)
class InTheUnit:
    """One asset of a group that brings in its money together (a cash-generating unit, AS 28 para 4.10)."""
    asset_id: str
    stands_paise: int
    #: The least it may be brought to: the highest of its own selling price, its own value in use and nil (para 88); for a rise, the most it may be raised to (107).
    bound_paise: int = 0
    goodwill: bool = False


def _shares(amount: int, weights: Sequence[int]) -> list[int]:
    """`amount` in proportion to `weights`, to the paisa: the largest remainders take what flooring leaves."""
    total = sum(weights)
    exact = [Fraction(amount * w, total) for w in weights]
    out = [int(e) for e in exact]
    for i in sorted(range(len(weights)), key=lambda k: (out[k] - exact[k], k))[:amount - sum(out)]:
        out[i] += 1
    return out


def _share_out(amount: int, rows: list[InTheUnit], room: dict[str, int]) -> dict[str, int]:
    """`amount` over `rows` in proportion to what each stands at, none taking more than its room; what one cannot take goes to the others (paras 88 and 107)."""
    taken = {r.asset_id: 0 for r in rows}
    open_rows = [r for r in rows if room[r.asset_id] > 0 and r.stands_paise > 0]
    while amount > 0 and open_rows:
        shares = _shares(amount, [r.stands_paise for r in open_rows])
        for row, share in zip(open_rows, shares, strict=True):
            take = min(share, room[row.asset_id] - taken[row.asset_id])
            taken[row.asset_id] += take
            amount -= take
        open_rows = [r for r in open_rows if taken[r.asset_id] < room[r.asset_id]]
    # One written down to nil has no amount to be in proportion to: what is still left for such ones goes by what each may be raised by.
    nil = [r for r in rows if amount > 0 and r.stands_paise <= 0 < room[r.asset_id]]
    if nil:
        spaces = [room[r.asset_id] for r in nil]
        taken.update(zip((r.asset_id for r in nil), _shares(min(amount, sum(spaces)), spaces), strict=True))
    return taken


def allocate_loss(unit: Iterable[InTheUnit], recoverable_paise: int) -> tuple[dict[str, int], int]:
    """(each asset's part of a unit's loss, what no asset could take). First the unit's goodwill, then the others in proportion to what they stand at, none
    below the highest of its own selling price, its own value in use and nil (AS 28 paras 87 and 88)."""
    rows = list(unit)
    loss = sum(r.stands_paise for r in rows) - recoverable_paise
    if loss <= 0:
        raise ValueError("Together they stand at no more than what can be recovered from them, so the group is not impaired (AS 28 paragraph 87).")
    room = {r.asset_id: max(0, r.stands_paise - max(0, r.bound_paise)) for r in rows}
    goodwill = [r for r in rows if r.goodwill]
    out = _share_out(min(loss, sum(room[r.asset_id] for r in goodwill)), goodwill, room)
    out.update(_share_out(loss - sum(out.values()), [r for r in rows if not r.goodwill], room))
    return out, loss - sum(out.values())


def allocate_rise(unit: Iterable[InTheUnit], recoverable_paise: int, *, goodwill_too: bool = False) -> dict[str, int]:
    """Each asset's part of a unit's reversal, none raised above its `bound` (AS 28 paras 106 and 107): the assets other than goodwill in proportion to what they
    stand at, then the goodwill, and only where `goodwill_too` says the case is the one para 108 describes."""
    rows = list(unit)
    rise = recoverable_paise - sum(r.stands_paise for r in rows)
    if rise <= 0:
        raise ValueError("Together they stand at no less than what can be recovered from them, so nothing is reversed (AS 28 paragraph 98).")
    room = {r.asset_id: max(0, r.bound_paise - r.stands_paise) for r in rows}
    out = _share_out(rise, [r for r in rows if not r.goodwill], room)
    goodwill = [r for r in rows if r.goodwill]
    out.update(_share_out(rise - sum(out.values()), goodwill, room) if goodwill_too else {r.asset_id: 0 for r in goodwill})
    return out


def joined(changes: Iterable[Change]) -> Change:
    """The figures of several assets as one entry has them."""
    out = Change(before_paise=0, after_paise=0)
    for c in changes:
        out = replace(out, **{f: getattr(out, f) + getattr(c, f) for f in Change.__dataclass_fields__})
    return out

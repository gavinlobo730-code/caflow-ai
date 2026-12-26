"""The lines of a document billed in a foreign currency, in rupees.

A foreign invoice or bill keeps its LINES in its own currency (their "paise" are cents, or yen) and its HEADER in rupees, at the rate frozen on it.
So a reader that adds up the lines, or prints one, and calls the answer rupees is out by the exchange rate: an export of USD 1,000 reached the
GSTR-1 as a taxable value of Rs. 1,000 under an invoice value of Rs. 85,000, and goods bought for USD 1,000 went into stock at Rs. 1,000.

THE HEADER'S RUPEE FIGURE IS SHARED OUT, and no rate is applied again. Converting each line would round each one, and the return, the ledger and the
invoice would then disagree by a few paise. Each head is shared in proportion to what the lines carry of it and adds back to the header to the paisa,
which is also how a foreign sale has been shared among its sales ledgers (`services/income_ledger`).

A document in rupees comes back as it was given.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from domain.currency.policy import BASE_CURRENCY

_HEADS = ("cgst_paise", "sgst_paise", "igst_paise", "cess_paise")


def is_foreign(document: Mapping[str, Any]) -> bool:
    return str(document.get("txn_currency") or BASE_CURRENCY).strip().upper() != BASE_CURRENCY


def in_proportion(total: int, weights: Sequence[int]) -> list[int]:
    """`total` shared out by `weights`, none negative, adding back to it exactly: each part rounded down, and the paise left over given to the parts
    that lost most, the earlier first. Weights that are all nil have nothing to be shared by, and take nothing."""
    base = sum(weights)
    if base <= 0:
        return [0] * len(weights)
    parts = [total * w // base for w in weights]
    by_loss = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % base), i))
    for i in by_loss[:total - sum(parts)]:
        parts[i] += 1
    return parts


def _int(value: Any) -> int:
    return int(value or 0)


def amount_in_rupees(document: Mapping[str, Any], amount: Any) -> int:
    """One amount of a document's own currency in rupees' paise, at the rate its header was converted at. For a reader that holds only some of the
    lines; `in_rupees` is for one that holds them all."""
    if not is_foreign(document):
        return _int(amount)
    of, into = _int(document.get("txn_taxable")), _int(document.get("taxable_amount_paise"))
    return (2 * _int(amount) * into + of) // (2 * of) if of > 0 else _int(amount)


def in_rupees(document: Mapping[str, Any], lines: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """ALL the lines of `document`, with every money column in rupees' paise. Only the columns a line has are written, so a narrow read stays narrow.

    `document` needs `txn_currency`, `txn_taxable` and the rupee heads. A line's price and discount follow its taxable value; its quantity, its rate of
    tax and its rate of cess are not money and are left alone."""
    rows = [dict(ln) for ln in lines]
    if not rows or not is_foreign(document):
        return rows
    taxable = in_proportion(_int(document.get("taxable_amount_paise")), [max(0, _int(r.get("taxable_amount_paise"))) for r in rows])
    heads = {h: in_proportion(_int(document.get(h)), [max(0, _int(r.get(h))) for r in rows]) for h in _HEADS}
    for n, row in enumerate(rows):
        for column in ("rate_paise", "discount_paise", "cess_specific_paise_per_unit"):
            if row.get(column) is not None:
                row[column] = amount_in_rupees(document, row[column])
        if "taxable_amount_paise" in row:
            row["taxable_amount_paise"] = taxable[n]
        for head in _HEADS:
            if head in row:
                row[head] = heads[head][n]
        if "line_total_paise" in row:
            row["line_total_paise"] = taxable[n] + sum(heads[h][n] for h in _HEADS)
    return rows

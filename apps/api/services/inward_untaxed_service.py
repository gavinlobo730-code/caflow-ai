"""The purchases of a return's window that bear no GST, for GSTR-3B Table 5 (POST-A-059). The rule is `domain/gst/inward_untaxed`.

The bills and notes come from the caller, which has already read them under the firm, the client and the return's registration; a line
table carries no firm of its own and is confined to its document by its foreign key. Only the lines at 0% are read, so what crosses
the wire is the untaxed part of the month and not its register.
"""
from __future__ import annotations

from typing import Callable, Iterable

from core.db_paging import fetch_all
from domain.currency.lines_in_rupees import amount_in_rupees
from domain.gst import inward_untaxed as rule

_CHUNK = 150


def _lines(read: Callable[[list[str]], list[dict]], ids: Iterable[str]) -> list[dict]:
    ids = [i for i in dict.fromkeys(ids) if i]
    return [r for i in range(0, len(ids), _CHUNK) for r in read(ids[i:i + _CHUNK])]


def _bill_lines(db, ids: Iterable[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for ln in _lines(lambda some: fetch_all(lambda: db.table("purchase_bill_lines")
                                            .select("id, bill_id, taxable_amount_paise, untaxed_kind")
                                            .in_("bill_id", some).eq("gst_rate_bps", 0), key="id", label="table 5 bill lines"), ids):
        out.setdefault(str(ln.get("bill_id")), []).append(ln)
    return out


def table_5(db, *, bills: list[dict], purchase_returns: list[dict], price_increases: list[dict], abroad: set) -> rule.Table5:
    """`purchase_returns` are debit notes to a supplier (they take value back), `price_increases` purchase credit notes (they add).
    `abroad` holds the suppliers outside India: their goods bear IGST at customs and their services under reverse charge."""
    def counts(doc: dict) -> bool:
        return not doc.get("is_reverse_charge") and doc.get("vendor_id") not in abroad

    bills = [b for b in bills if counts(b)]
    returns, increases = [n for n in purchase_returns if counts(n)], [n for n in price_increases if counts(n)]
    kinds = _bill_lines(db, [str(b.get("id") or "") for b in bills] + [str(n.get("purchase_bill_id") or "") for n in returns + increases])
    lines = [rule.UntaxedLine(amount_in_rupees(b, ln.get("taxable_amount_paise")), ln.get("untaxed_kind"), bool(b.get("is_interstate")),
                              str(b.get("bill_no") or b.get("our_reference") or ""))
             for b in bills for ln in kinds.get(str(b.get("id")), [])]

    return_lines = _lines(lambda some: fetch_all(lambda: db.table("debit_note_lines").select("id, debit_note_id, taxable_amount_paise")
                                                 .in_("debit_note_id", some).eq("gst_rate_bps", 0), key="id", label="table 5 return lines"),
                          [str(n.get("id") or "") for n in returns])
    increase_lines = _lines(lambda some: fetch_all(lambda: db.table("purchase_credit_note_lines").select("id, credit_note_id, taxable_amount_paise")
                                                   .in_("credit_note_id", some).eq("gst_rate_bps", 0), key="id", label="table 5 increase lines"),
                            [str(n.get("id") or "") for n in increases])
    for notes, its_lines, fk, number, sign in ((returns, return_lines, "debit_note_id", "debit_note_no", -1),
                                               (increases, increase_lines, "credit_note_id", "credit_note_no", 1)):
        by_id = {str(n.get("id")): n for n in notes}
        for ln in its_lines:
            note = by_id[str(ln.get(fk))]
            kind = rule.kind_of_a_note(x.get("untaxed_kind") for x in kinds.get(str(note.get("purchase_bill_id") or ""), []))
            lines.append(rule.UntaxedLine(sign * amount_in_rupees(note, ln.get("taxable_amount_paise")), kind, bool(note.get("is_interstate")),
                                          str(note.get(number) or "")))
    return rule.table_5(lines)

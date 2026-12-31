"""`public.open_on_a_day` (migration 1017) over in-memory rows, for a test whose database is a double.

Written from the rule and not from the SQL: what a document or a credit is worth at the end of a day is what it is worth now, with everything that began after that day put back
and everything that stopped after it taken off again. The bench of migration 955 asks this and the function the same question over every scenario it runs
(`test_955…::_open_on`), document by document.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Optional

DEAD = ("draft", "cancelled")


def _d(v: Any) -> Optional[str]:
    return str(v)[:10] if v else None


def _i(v: Any) -> int:
    return int(v or 0)


class _Books:
    def __init__(self, rows: Callable[[str], list[dict]], firm_id: str, client_id: str):
        self._rows, self.firm_id, self.client_id = rows, firm_id, client_id

    def of(self, table: str) -> list[dict]:
        return [r for r in self._rows(table) if r.get("firm_id") == self.firm_id and r.get("client_id") == self.client_id]

    def parts(self, table: str, parent: str, parents: dict[Any, dict]) -> Iterable[tuple[dict, dict]]:
        return ((r, parents[r.get(parent)]) for r in self._rows(table) if r.get(parent) in parents)

    def undone_on(self, entry_id: Any) -> Optional[str]:
        days = [_d(e.get("entry_date")) for e in self.of("journal_entries") if entry_id and e.get("reversal_of") == entry_id and e.get("is_posted", True) and not e.get("deleted_at")]
        return min(d for d in days if d) if days else None

    def exchange(self, payment_id: Any) -> int:
        return sum(_i(x.get("base_delta_paise")) for x in self.of("fx_adjustments") if x.get("document_type") == "purchase_payment" and x.get("document_id") == payment_id)


SIDES = {
    "customer": dict(documents="client_sales_invoices", dated="invoice_date", total="total_paise", raised="debit_note_paise", lowered="credited_paise",
                     txn=("txn_total", "debit_note_txn", "credited_txn"), document="sales_invoice_id", paid="receipts", paid_on="receipt_date", paid_kind="receipt",
                     paid_parts=("receipt_allocations", "receipt_id"), lowers=("credit_notes", "credit_note_date", "credit_note_allocations", "credit_note_id", "credit_note"),
                     raises=("sales_debit_notes", "debit_note_date", "sales_debit_note_allocations", "debit_note_id"), settles="settles_invoice_id", sign=-1),
    "vendor": dict(documents="purchase_bills", dated="bill_date", total="net_payable_paise", raised="credit_note_paise", lowered="debited_paise",
                   txn=("txn_net_payable", "credit_note_txn", "debited_txn"), document="purchase_bill_id", paid="purchase_payments", paid_on="payment_date", paid_kind="payment",
                   paid_parts=("purchase_payment_allocations", "purchase_payment_id"), lowers=("debit_notes", "debit_note_date", "debit_note_allocations", "debit_note_id", "debit_note"),
                   raises=("purchase_credit_notes", "credit_note_date", "purchase_credit_note_allocations", "credit_note_id"), settles="settles_bill_id", sign=1),
}


def _after(began: Optional[str], ended: Optional[str], over: bool, day: str) -> int:
    """1 for a part that began to count after the day, -1 for one that counted on it and has stopped, 0 for one the same then as now."""
    if over and not ended:
        return 0
    return int(bool(began and began > day)) - int(bool(ended and ended > day))


def open_on_a_day(rows: Callable[[str], list[dict]], firm_id: str, client_id: str, kind: str, day: str, today: str) -> dict:
    b, s, past = _Books(rows, firm_id, client_id), SIDES[kind], day < today
    paid = {r["id"]: r for r in b.of(s["paid"])}
    note_table, note_on, note_parts, note_key, note_kind = s["lowers"]
    notes = {r["id"]: r for r in b.of(note_table) if not r.get("deleted_at")}
    raise_table, raise_on, raise_parts, raise_key = s["raises"]
    raising = {r["id"]: r for r in b.of(raise_table) if not r.get("deleted_at") and r.get("status") not in DEAD}
    dates = {r["id"]: _d(r.get(s["dated"])) for r in b.of(s["documents"])}

    def stood(row: dict) -> bool:
        """Whether something dated on or before the day and undone since was still on the books that day."""
        undone = b.undone_on(row.get("journal_entry_id")) if past else None
        return bool(undone and undone > day)

    # (document, credit kind, credit, began, ended, over, rupees off the document, rupees off the credit, own currency)
    moves: list[tuple] = []
    table, key = s["paid_parts"]
    for a, p in b.parts(table, key, paid):
        if a.get("is_voided") and not p.get("is_reversed") and not a.get("taken_back_on"):
            continue
        ended = _d(a.get("taken_back_on")) or (b.undone_on(p.get("journal_entry_id")) if p.get("is_reversed") else None)
        moves.append((a.get(s["document"]), s["paid_kind"], p["id"], _d(a.get("applied_on")) or _d(p.get(s["paid_on"])), ended, bool(p.get("is_reversed") or a.get("taken_back_on")),
                      _i(a.get("allocated_paise")), a, _i(a.get("allocated_txn"))))
    for p in paid.values():
        if p.get("purchase_bill_id"):
            worth = _i(p.get("amount_paise")) + b.exchange(p["id"])
            moves.append((p["purchase_bill_id"], "payment", p["id"], _d(p.get("payment_date")), b.undone_on(p.get("journal_entry_id")) if p.get("is_reversed") else None,
                          bool(p.get("is_reversed")), worth, {}, _i(p.get("txn_amount"))))
    for a, n in b.parts(note_parts, note_key, notes):
        if n.get("status") not in DEAD:
            moves.append((a.get(s["document"]), note_kind, n["id"], _d(a.get("applied_on")) or _d(n.get(note_on)), _d(a.get("taken_back_on")), bool(a.get("taken_back_on")),
                          _i(a.get("allocated_paise")), a, _i(a.get("allocated_txn"))))
    for a, n in b.parts(raise_parts, raise_key, raising):
        moves.append((a.get(s["document"]), None, None, _d(n.get(raise_on)), None, False, -_i(a.get("allocated_paise")), a, -_i(a.get("allocated_txn"))))
    entries = {e["id"]: e for e in b.of("journal_entries") if e.get("is_posted", True) and not e.get("deleted_at")}
    for line, e in b.parts("journal_lines", "journal_entry_id", entries):
        if line.get(s["settles"]):
            moves.append((line[s["settles"]], None, None, _d(e.get("entry_date")), None, False, s["sign"] * (_i(line.get("debit_paise")) - _i(line.get("credit_paise"))), {}, 0))

    documents = {}
    for r in b.of(s["documents"]):
        if r.get("deleted_at") or not (dates[r["id"]] or "") <= day or r.get("status") == "draft" or (r.get("status") == "cancelled" and not stood(r)):
            continue
        total, up, down = s["txn"]
        # The two generated columns, worked out: a double's stored copy is only as fresh as the write that touched it.
        paise = _i(r.get(s["total"])) + _i(r.get(s["raised"])) - _i(r.get("paid_paise")) - _i(r.get(s["lowered"]))
        minor = _i(r.get(total)) + _i(r.get(up)) - _i(r.get("paid_txn")) - _i(r.get(down))
        if past:
            for doc, _k, _c, began, ended, over, worth, _a, txn in moves:
                if doc == r["id"]:
                    way = _after(began, ended, over, day)
                    paise, minor = paise + way * worth, minor + way * txn
        if paise > 0:
            documents[str(r["id"])] = [paise, minor]

    credits: dict[str, dict] = {}
    refunds = [(line, f) for f in b.of("party_refunds") for line in rows("party_refund_lines") if line.get("refund_id") == f["id"]]
    refund_key = {"receipt": "receipt_id", "payment": "purchase_payment_id", "credit_note": "credit_note_id", "debit_note": "debit_note_id"}
    for named, table, on in ((s["paid_kind"], paid, s["paid_on"]), (note_kind, notes, note_on)):
        for r in table.values():
            if (_d(r.get(on)) or "") > day or (named in ("receipt", "payment") and r.get("is_reversed") and not stood(r)) or (named == note_kind and r.get("status") != "issued"):
                continue
            mine = [m for m in moves if m[1] == named and m[2] == r["id"]]
            if named == note_kind:
                paise = (_i(r["party_paise"]) if r.get("party_paise") is not None else _i(r.get("total_paise"))) - _i(r.get("applied_paise"))
                minor = _i(r.get("txn_total")) - _i(r.get("applied_txn"))
            else:
                paise = _i(r.get("unallocated_paise"))
                minor = _i(r.get("txn_amount")) - _i(r.get("refunded_txn")) - sum(m[8] for m in mine if not m[7].get("taken_back_on"))
            if past:
                for doc, _k, _c, began, _ended, _over, worth, a, txn in mine:
                    way = _after(max(began or "", dates.get(doc) or ""), _d(a.get("taken_back_on")), False, day)
                    worth = _i(a["advance_paise"]) if a.get("advance_paise") is not None else worth
                    paise, minor = paise + way * worth, minor + way * txn
                for line, f in refunds:
                    if line.get(refund_key[named]) == r["id"]:
                        way = _after(_d(f.get("refund_date")), _d(f.get("reversed_on")), False, day)
                        paise, minor = paise + way * _i(line.get("carried_paise")), minor + way * _i(line.get("txn_amount"))
            if paise > 0:
                credits.setdefault(named, {})[str(r["id"])] = [paise, minor]
    return {"documents": documents, "credits": credits}

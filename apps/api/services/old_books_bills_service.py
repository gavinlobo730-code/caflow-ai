"""Brings a client's unpaid bills from the opening day to where the vouchers of its old books leave them (POST-A-946, migration 948).

The bills carried over are what was unpaid when the books here began, and the vouchers of the old books that came in after them paid some and raised others.
What each party owes was right on its statement, while the ageing, the receipt screen and the payment screen listed bills since paid and missed bills since
raised. `domain/tally/open_bills` works out which are open, from the reference each voucher names.

IT POSTS NOTHING. The entries are in the ledger already; a bill is the breakup of the balance they leave, as an opening bill is of the opening balance.

WORKED FROM THE START EVERY TIME, never from the last answer: what each bill was on the opening day is kept beside it (`opening_day_paise`), so another
month's vouchers, the same file again or an undo all come to the same place. A run that stops part-way is put right by the next one.

A BILL SOMETHING HAS BEEN RECEIVED OR PAID AGAINST HERE IS LEFT AS IT IS and named: the amount set against it was set against what the screen showed.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail
from domain.accounting import opening_document_import as imp
from domain.accounting import opening_documents as od
from domain.day_text import day_text
from domain.tally import open_bills
from services import carried_over_voucher_service, opening_document_service

_logger = logging.getLogger("caflow.tally.bills")

_NOTE = "Raised in the old books after the opening day."


def _some(names: Iterable[str], show: int = 10) -> str:
    listed = sorted(set(names))
    return ", ".join(listed[:show]) + (f" and {len(listed) - show} more" if len(listed) > show else "")


def _held(db: Any, firm_id: str, client_id: str, kind: str) -> list[dict]:
    """Every carried-over document of the client that is on its books, or was on the opening day and was paid in the old books since."""
    if kind == od.RECEIVABLE:
        rows = fetch_all(lambda: db.table("client_sales_invoices").select("id, customer_id, invoice_no, total_paise, paid_paise, opening_day_paise, deleted_at")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_opening", True), label="old_books_bills.invoices")
    else:
        rows = fetch_all(lambda: db.table("purchase_bills").select("id, vendor_id, bill_no, total_paise, paid_paise, opening_day_paise, deleted_at")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_opening", True), label="old_books_bills.bills")
    return [r for r in rows if not r.get("deleted_at") or r.get("opening_day_paise") is not None]


def _moves(db: Any, firm_id: str, client_id: str) -> dict[str, list[open_bills.Moved]]:
    """What each old voucher moved on each reference, in the order of their days, for the customers and for the suppliers."""
    rows = fetch_all(lambda: privileged_for(db).table("carried_over_voucher_parties").select("id, customer_id, vendor_id, voucher_date, bills")
                     .eq("firm_id", firm_id).eq("client_id", client_id), label="old_books_bills.moves")
    out: dict[str, list[open_bills.Moved]] = {od.RECEIVABLE: [], od.PAYABLE: []}
    for row in sorted(rows, key=lambda r: (str(r["voucher_date"]), str(r["id"]))):
        kind = od.RECEIVABLE if row.get("customer_id") else od.PAYABLE
        sign = -1 if kind == od.RECEIVABLE else 1                       # Tally writes what is credited above nil
        out[kind] += [open_bills.Moved(str(row.get("customer_id") or row.get("vendor_id")), b.get("reference") or "", b.get("kind") or "",
                                       sign * int(b.get("amount_paise") or 0), b.get("billed_on") or str(row["voucher_date"])[:10], b.get("credit_period") or "")
                      for b in row.get("bills") or []]
    return out


class _Run:
    """One kind of a client's bills brought to where the old vouchers leave them."""

    def __init__(self, db: Any, firm_id: str, client_id: str, kind: str, auth_user_id: Optional[str]):
        self.db, self.firm_id, self.client_id, self.kind, self.auth_user_id = db, firm_id, client_id, kind, auth_user_id
        self.names = {str(p["id"]): p.get("name") or "" for p in opening_document_service.parties_of_kind(db, firm_id, client_id, kind)}
        self.paid = self.changed = self.raised = 0
        self.kept: list[str] = []
        self.failed: list[str] = []

    def _label(self, party_id: str, reference: str) -> str:
        return f"{self.names.get(party_id) or 'a party no longer here'}, {reference}"

    def _reference(self, row: dict) -> str:
        """Tally's own reference for a row numbered here with the customer's name beside it, because two customers share the reference."""
        number, ending = row[od.NUMBER_COLUMN[self.kind]] or "", f" ({self.names.get(str(row[od.PARTY_COLUMN[self.kind]])) or ''})"
        return number[: -len(ending)] if self.kind == od.RECEIVABLE and len(ending) > 3 and number.endswith(ending) else number

    def _save(self, row: dict, paise: int, opening_day: Optional[int]) -> bool:
        """The row at its figure, or off the books at nil. False where something was received or paid against it since it was read."""
        gone = datetime.now(timezone.utc).isoformat() if not paise else None
        shown = paise or int(row.get("total_paise") or 0)
        if self.kind == od.RECEIVABLE:
            answer = (privileged_for(self.db).table("client_sales_invoices")
                      .update({"total_paise": shown, "opening_day_paise": opening_day, "deleted_at": gone})
                      .eq("id", row["id"]).eq("firm_id", self.firm_id).eq("client_id", self.client_id).eq("paid_paise", 0).execute())
        else:
            answer = (privileged_for(self.db).table("purchase_bills")
                      .update({"total_paise": shown, "net_payable_paise": shown, "opening_day_paise": opening_day, "deleted_at": gone})
                      .eq("id", row["id"]).eq("firm_id", self.firm_id).eq("client_id", self.client_id).eq("paid_paise", 0).execute())
        return bool(answer.data)

    def _settle(self, row: dict, bill: open_bills.OpenBill) -> None:
        now = 0 if row.get("deleted_at") else int(row.get("total_paise") or 0)
        # Kept where the vouchers moved it, and for as long as they raised it: a row with nothing kept is one of the opening day.
        opening_day = None if bill.opening_paise and bill.paise == bill.opening_paise else bill.opening_paise
        if not bill.paise and not bill.opening_paise:
            opening_day = None                                          # the old vouchers raised it and settled it: nothing to come back to
        if now == bill.paise and row.get("opening_day_paise") == opening_day:
            return
        label = self._label(bill.party_id, bill.reference)
        if int(row.get("paid_paise") or 0):
            self.kept += [label] if now != bill.paise else []
            return
        try:
            saved = self._save(row, bill.paise, opening_day)
        except Exception as refused:                                    # noqa: BLE001 - said by name, and the next run tries it again
            _logger.warning("A carried-over bill of client %s was not brought up to date: %s", self.client_id, refused)
            self.failed.append(f"{label} ({document_failure_detail(refused, action='change this bill')})")
            return
        if not saved:
            self.kept.append(label)
        elif not bill.paise:
            self.paid += 1
        elif now != bill.paise:
            self.changed += 1

    def _raise(self, bills: list[open_bills.OpenBill]) -> None:
        """The bills the old vouchers raised that are unpaid and not here yet."""
        taken = opening_document_service.live_numbers(
            self.db, self.firm_id, self.client_id, self.kind, sorted({b.party_id for b in bills}),
            sorted({n for b in bills for n in (b.reference, open_bills.apart(b.reference, self.names.get(b.party_id, "")))}))
        shared: dict[tuple, int] = {}
        for b in bills:
            at = imp.number_key(self.kind, b.party_id, b.reference)
            shared[at] = shared.get(at, 0) + 1
        going = []
        for n, b in enumerate(bills, 1):
            number, note = b.reference, _NOTE
            if self.kind == od.RECEIVABLE and (shared[imp.number_key(self.kind, b.party_id, number)] > 1 or imp.number_key(self.kind, b.party_id, number) in taken):
                number = open_bills.apart(b.reference, self.names.get(b.party_id, ""))
                note = f"{_NOTE} The reference in Tally is {b.reference}, which another invoice carries here."
            if imp.number_key(self.kind, b.party_id, number) in taken:
                self.failed.append(f"{self._label(b.party_id, b.reference)} (a document of that number is here already)")
                continue
            going.append(imp.Verdict(row=n, document_no=number, status=imp.NEW, party_id=b.party_id, document_date=b.billed_on, due_date=b.due_on,
                                     outstanding_paise=b.paise, notes=note, opening_day_paise=0))
        written, failed = opening_document_service.write_verdicts(self.db, self.firm_id, self.client_id, self.kind, going, self.auth_user_id)
        self.raised += len(written)
        self.failed += [f"{v.document_no} ({failed[v.row]})" for v in going if v.row in failed]

    def bring(self, moves: list[open_bills.Moved]) -> open_bills.Worked:
        rows: dict[tuple[str, str], dict] = {}
        alike: set[tuple[str, str]] = set()
        for row in _held(self.db, self.firm_id, self.client_id, self.kind):
            at = open_bills.key(row[od.PARTY_COLUMN[self.kind]], self._reference(row))
            alike |= {at} if at in rows else set()
            rows[at] = row
        self.failed += [f"{self._label(party, rows[(party, ref)][od.NUMBER_COLUMN[self.kind]])} (two bills here carry that number)" for party, ref in sorted(alike)]
        opening = [open_bills.OpenBill(str(r[od.PARTY_COLUMN[self.kind]]), self._reference(r),
                                       opening_paise=int((r["total_paise"] if r.get("opening_day_paise") is None else r["opening_day_paise"]) or 0),
                                       ) for at, r in rows.items() if at not in alike]
        worked = open_bills.work(opening, [m for m in moves if open_bills.key(m.party_id, m.reference) not in alike])
        for at, bill in worked.bills.items():
            if at in rows:
                self._settle(rows[at], bill)
        new = [b for at, b in worked.bills.items() if at not in rows and b.paise]
        if new:
            self._raise(new)
        return worked


def _said(run: _Run, worked: open_bills.Worked) -> list[str]:
    noun = "customer" if run.kind == od.RECEIVABLE else "supplier"
    said = []
    if worked.other_way:
        said.append(f"These {noun} references end on the other side, which is money ahead of its bill and not a bill unpaid, so they are on the {noun}'s "
                    f"statement and not among the bills: {_some(run._label(p, r) for p, r, _paise in worked.other_way)}.")
    if worked.not_opened:
        said.append(f"The old vouchers move these {noun} references and nothing here opened them, so what is left on them is not among the bills: "
                    f"{_some(run._label(p, r) for p, r in worked.not_opened)}.")
    if run.kept:
        said.append(f"Something has been {'received' if run.kind == od.RECEIVABLE else 'paid'} here against {_some(run.kept)}, so "
                    f"{'it was' if len(set(run.kept)) == 1 else 'they were'} left as the screen showed. Look at what is still unpaid on "
                    f"{'it' if len(set(run.kept)) == 1 else 'each'}.")
    if run.failed:
        said.append(f"Not brought up to date: {_some(run.failed)}.")
    return said


def bring_up_to_date(db: Any, firm_id: str, client_id: str, *, auth_user_id: Optional[str]) -> list[str]:
    """Every carried-over bill of the client at what the old vouchers here leave on it. The sentences to end with; none where there was nothing to do."""
    moves = _moves(db, firm_id, client_id)
    said: list[str] = []
    paid = changed = raised = 0
    for kind in od.KINDS:
        run = _Run(db, firm_id, client_id, kind, auth_user_id)
        worked = run.bring(moves[kind])
        paid, changed, raised = paid + run.paid, changed + run.changed, raised + run.raised
        said += _said(run, worked)
    until = carried_over_voucher_service.span(db, firm_id, client_id)
    if paid or changed or raised:
        parts = [f"{n} {words}" for n, words in ((paid, "paid there"), (changed, "changed"), (raised, "raised there and still unpaid")) if n]
        head = f"The unpaid bills now stand where the old vouchers leave them on {day_text(until[1])}" if until else "The unpaid bills are back as they stood on the opening day"
        said.insert(0, f"{head}: {', '.join(parts)}.")
    return said

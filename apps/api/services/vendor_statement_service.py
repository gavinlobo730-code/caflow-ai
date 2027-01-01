"""
Vendor statement + AP aging (Phase 5) — the AP-side mirror of the customer
statement / AR aging. READ-ONLY: reconstructs the vendor's PAYABLE from posted
purchase bills, vendor payments, issued debit notes and issued purchase
credit notes. No posting.

Sign convention (payable / credit-positive — what we owe the vendor):
  • Bill        → +net_payable  (increases the payable; net of TDS withheld)
  • Credit note → +total        (§34(3) undercharge correction — increases the payable)
  • Payment     → −amount       (reduces the payable)
  • Debit note  → −total        (purchase return reduces the payable)

Bill net outstanding = (net_payable + credit_note_paise) − paid − debited, matching
the sub-ledger the GL AP control is built from. Integer paise throughout.
"""
from __future__ import annotations

import logging

from core.ist_clock import ist_today
from domain.accounting.opening_documents import without_carried_over
from domain.currency.open_in_currency import open_minor
from domain.reporting.age_of_document import days_old
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException

from services import foreign_advance_service, journal_party_service, open_on_a_day, undone_documents
from services.carried_over_voucher_service import statement_events
from domain.accounting.note_credit import credit_left_on_notes
from services.statement_currency import attach_currency_outstanding, note_in_its_currency, rupees_of_a_note, summarize_by_currency, with_minor_units
from domain.day_text import day_text
from domain.purchases import supplier_date
from domain.reporting.party_advances import (
    AdvancePosition,
    AdvanceInput, aging_bucket as _aging_bucket, empty_buckets, left_on_notes, unapplied_advances,
)
from core.db_paging import fetch_all, fetch_all_in

_logger = logging.getLogger("caflow.vendor_statement")

_DEAD_BILL = {"draft", "cancelled"}
_DEAD_DEBIT_NOTE = {"draft", "cancelled"}
_DEAD_CREDIT_NOTE = {"draft", "cancelled"}


def _d(v) -> str:
    return str(v)[:10]


def _ccy_view(row: dict, base_paise: int, txn_amount) -> dict:
    """Dual-currency display for a statement line (Multi-Currency Phase 3): txn
    currency + frozen rate + foreign amount alongside the authoritative BASE amount.
    INR rows resolve to the identity (INR / rate 1 / txn == base)."""
    return {
        "txn_currency": (row.get("txn_currency") or "INR"),
        "exchange_rate": str(row.get("exchange_rate") or 1),
        "txn_amount": int(txn_amount if txn_amount is not None else base_paise),
    }


def build_statement(vendor: dict, start: str, end: str,
                    bills: list[dict], payments: list[dict], debit_notes: list[dict],
                    credit_notes: list[dict] | None = None,
                    opening_position: dict | None = None, old_books: list[dict] | None = None) -> dict:
    """Pure builder — opening, ordered transactions with running payable, closing.

    `opening_position` is the vendor's position before `start`, from
    public.party_opening_position (migration 282). Supply it and the documents may
    be just the window's; omit it and they must be the FULL history, because the
    opening is then derived by replaying everything before `start`."""
    start, end = _d(start), _d(end)
    events: list[dict] = []
    for b in bills:
        _np = int(b.get("net_payable_paise") or 0)
        events.append({"date": _d(b.get("bill_date")), "rank": 0, "type": "bill",
                       "reference": b.get("bill_no"),
                       # Dated by the day in the books, as the ledger is; a bill that came late says its own date too (POST-A-964).
                       "particulars": (f"Bill {b.get('bill_no', '')}".strip()
                                       + (f", dated {day_text(supplier_date.document_day(b))}" if supplier_date.came_late(b) else "")),
                       "credit_paise": _np, "debit_paise": 0,
                       **_ccy_view(b, _np, b.get("txn_net_payable"))})
        if b.get("undone_on"):
            events.append(undone_documents.the_other_way(events[-1], b["undone_on"], "cancelled"))
    for cn in (credit_notes or []):
        _ct = rupees_of_a_note(cn)
        events.append({"date": _d(cn.get("credit_note_date")), "rank": 1, "type": "credit_note",
                       "reference": cn.get("credit_note_no"),
                       "particulars": f"Credit Note {cn.get('credit_note_no', '')}".strip(),
                       "credit_paise": _ct, "debit_paise": 0,
                       **note_in_its_currency(cn)})
    for dn in debit_notes:
        _dt = rupees_of_a_note(dn)
        events.append({"date": _d(dn.get("debit_note_date")), "rank": 2, "type": "debit_note",
                       "reference": dn.get("debit_note_no"),
                       "particulars": f"Debit Note {dn.get('debit_note_no', '')}".strip(),
                       "credit_paise": 0, "debit_paise": _dt,
                       **note_in_its_currency(dn)})
    for p in payments:
        # A payment relieves AP by its true settlement. For INR payments,
        # amount_paise IS that (purchase_payment_journal_lines debits Trade
        # Payables for amount_paise directly). For a FOREIGN payment,
        # amount_paise is the CASH-rate total, but the journal
        # (_create_foreign_payment) debits AP at the bill's frozen BOOKED
        # rate, routing the cash/booked-rate delta to Realized FX Gain/Loss —
        # so amount_paise alone is off by exactly that delta (task #102
        # finding). ap_relief_paise, when the caller supplies it
        # (vendor_statement_service.generate(), derived from amount_paise +
        # fx_adjustments.base_delta_paise — 0 for INR payments, a no-op
        # there), is the authoritative figure; amount_paise remains the
        # fallback for pure-builder callers without fx_adjustments on hand.
        _amt = (int(p["ap_relief_paise"]) if p.get("ap_relief_paise") is not None
                else int(p.get("amount_paise") or 0))
        events.append({"date": _d(p.get("payment_date")), "rank": 3, "type": "payment",
                       "reference": p.get("payment_no"),
                       "particulars": f"Payment {p.get('payment_no', '')}".strip(),
                       "credit_paise": 0, "debit_paise": _amt,
                       **_ccy_view(p, _amt, p.get("txn_amount"))})
        if p.get("undone_on"):
            events.append(undone_documents.the_other_way(events[-1], p["undone_on"], undone_documents.how(p)))

    events.extend(old_books or [])
    if opening_position is not None:
        # As customer_statement_service: a document undone in the window may be older than it, and its own line is in the position already.
        events = [e for e in events if e["date"] >= start]
    events.sort(key=lambda e: (e["date"], e["rank"], str(e["reference"] or "")))

    # Payable-positive running balance. Opening = seed + everything before the
    # window — asked of the database when the caller has one, replayed when not.
    if opening_position is not None:
        opening = int(opening_position.get("opening_balance_paise") or 0)
    else:
        opening = int(vendor.get("opening_balance_paise") or 0)
        for e in events:
            if e["date"] < start:
                opening += e["credit_paise"] - e["debit_paise"]

    running = opening
    transactions, billed, paid, debited, credited = [], 0, 0, 0, 0
    for e in events:
        if e["date"] < start or e["date"] > end:
            continue
        running += e["credit_paise"] - e["debit_paise"]
        # Net of what was undone in these days, as on a customer's.
        up, counts_as = e["credit_paise"] - e["debit_paise"], e.get("counts_as", e["type"])
        billed += up if counts_as == "bill" else 0
        paid -= up if counts_as == "payment" else 0
        debited -= up if counts_as == "debit_note" else 0
        credited += up if counts_as == "credit_note" else 0
        transactions.append({
            "date": e["date"], "type": e["type"], "reference": e["reference"],
            "particulars": e["particulars"], "debit_paise": e["debit_paise"],
            "credit_paise": e["credit_paise"], "running_balance_paise": running,
            # Dual-currency display (base amounts above are authoritative).
            "txn_currency": e["txn_currency"], "exchange_rate": e["exchange_rate"],
            "txn_amount": e["txn_amount"],
        })

    result = {
        "vendor": {"id": vendor.get("id"), "name": vendor.get("name"),
                   "gstin": vendor.get("gstin"), "email": vendor.get("email"),
                   "phone": vendor.get("phone")},
        "period": {"start_date": start, "end_date": end},
        "opening_balance_paise": opening,
        "transactions": transactions,
        "closing_balance_paise": running,
        "totals": {"billed_paise": billed, "paid_paise": paid, "debited_paise": debited,
                   "credited_paise": credited, "transaction_count": len(transactions)},
    }
    # Multi-Currency Phase 5 — closing payable split by transaction currency (foreign
    # + base), reconciling to closing_balance_paise. Payable = credit-positive.
    # Emitted only when the vendor has foreign activity (INR vendors unchanged).
    attach_currency_outstanding(result, vendor, events, end, credit_positive=True,
                                opening_position=opening_position)
    return result


class VendorStatementService:

    def _vendor(self, db, firm_id, client_id, vendor_id) -> dict:
        res = (db.table("vendors").select("*")
               .eq("id", vendor_id).eq("firm_id", firm_id).eq("client_id", client_id)
               .limit(1).execute())
        row = (res.data or [None])[0]
        if not row:
            raise HTTPException(status_code=404, detail="Vendor not found for this client.")
        return row

    def _opening_position(self, db, firm_id, client_id, vendor_id, before) -> Optional[dict]:
        """The vendor's position before `before`, computed in the database by
        public.party_opening_position (migration 282), or None when there is no
        database to ask. None keeps the old unbounded fetch, so a failure here
        makes the statement slow, never wrong. The AR mirror of this lives in
        customer_statement_service."""
        if not hasattr(db, "rpc"):
            return None
        try:
            res = db.rpc("party_opening_position", {
                "p_firm": firm_id, "p_client": client_id, "p_party": vendor_id,
                "p_kind": "vendor", "p_before": _d(before),
            }).execute()
            out = getattr(res, "data", None)
            if not isinstance(out, dict) or "opening_balance_paise" not in out:
                raise ValueError(
                    f"party_opening_position returned {type(out).__name__}, not a position")
            return out
        except Exception as e:  # noqa: BLE001 — degrade to the full replay
            _logger.error("party_opening_position failed (%s %s %s before %s) — falling back "
                          "to replaying the whole history: %s",
                          firm_id, client_id, vendor_id, before, e)
            return None

    def owed_at(self, db, firm_id: str, client_id: str, vendor_id: str, day: date) -> int:
        """What the supplier was owed at the end of `day`, in paise; below nil where they owed the client. The figure a statement up to that day closes on."""
        found = self._opening_position(db, firm_id, client_id, vendor_id, (day + timedelta(days=1)).isoformat())
        if found is not None:
            return int(found["opening_balance_paise"])
        return int(self.generate(db, firm_id, client_id, vendor_id, day.isoformat(), day.isoformat())["closing_balance_paise"])

    def generate(self, db, firm_id: str, client_id: str, vendor_id: str,
                 start_date: str, end_date: str) -> dict:
        if end_date < start_date:
            raise HTTPException(status_code=422, detail="end_date must not precede start_date.")
        vendor = self._vendor(db, firm_id, client_id, vendor_id)

        # See customer_statement_service.generate: the opening balance is what
        # made this fetch unbounded, and with it answered in the database the
        # documents can be bounded to the window the statement prints.
        opening_position = self._opening_position(db, firm_id, client_id, vendor_id, start_date)

        def _window(q, col):
            if opening_position is None:
                return q
            return q.gte(col, _d(start_date)).lte(col, _d(end_date))

        b = fetch_all(lambda: _window(db.table("purchase_bills")
             .select("id, bill_no, bill_date, supplier_invoice_date, net_payable_paise, status, txn_currency, exchange_rate, txn_net_payable, is_opening")
             .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id)
             .is_("deleted_at", "null"), "bill_date"))
        # A carried-over bill is part of the opening balance the statement starts from: see customer_statement_service (POST-A-943).
        bills = [x for x in without_carried_over(b) if (x.get("status") or "") not in _DEAD_BILL]
        # One cancelled since is a line on its day and another on the day it was: see customer_statement_service (POST-A-975).
        cancelled = fetch_all(lambda: db.table("purchase_bills")
             .select("id, bill_no, bill_date, supplier_invoice_date, net_payable_paise, txn_currency, exchange_rate, txn_net_payable, is_opening, journal_entry_id")
             .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id).eq("status", "cancelled")
             .is_("deleted_at", "null").lte("bill_date", _d(end_date)))
        bills += undone_documents.with_the_day(db, firm_id, without_carried_over(cancelled))

        _pay = fetch_all(lambda: _window(db.table("purchase_payments")
                .select("id, payment_no, payment_date, amount_paise, is_reversed, "
                        "txn_currency, exchange_rate, txn_amount")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id),
                "payment_date"))
        # Filtered in Python and not .eq("is_reversed", False): a row lacking the key is not reversed.
        payments = [p for p in _pay if not p.get("is_reversed")]
        # One undone since is a line on its day, and the other way on the day it was (POST-A-975).
        undone = fetch_all(lambda: db.table("purchase_payments")
                .select("id, payment_no, payment_date, amount_paise, txn_currency, exchange_rate, txn_amount, journal_entry_id, cheque_returned_on")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id).eq("is_reversed", True).lte("payment_date", _d(end_date)))
        payments += undone_documents.with_the_day(db, firm_id, undone)
        # ap_relief_paise = true AP debit per payment (task #102 FX statement
        # fix, see build_statement's payment loop). fx_adjustments carries the
        # cash/booked-rate delta per document; absent for INR payments (delta
        # always 0 there), so this is additive.
        payment_ids = [p["id"] for p in payments if p.get("id")]
        fx_delta: dict[str, int] = {}
        if payment_ids:
            adjs = fetch_all(lambda: db.table("fx_adjustments").select("id, document_id, base_delta_paise")
                    .eq("firm_id", firm_id).eq("client_id", client_id)
                    .eq("document_type", "purchase_payment").in_("document_id", payment_ids))
            for a in adjs:
                fx_delta[a.get("document_id")] = fx_delta.get(a.get("document_id"), 0) + int(a.get("base_delta_paise") or 0)
        for p in payments:
            p["ap_relief_paise"] = int(p.get("amount_paise") or 0) + fx_delta.get(p.get("id"), 0)

        dn = fetch_all(lambda: _window(db.table("debit_notes")
              .select("id, debit_note_no, debit_note_date, total_paise, status, txn_currency, exchange_rate, books_rate, txn_total, party_paise")
              .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id)
              .is_("deleted_at", "null"), "debit_note_date"))
        debit_notes = [x for x in dn if (x.get("status") or "") not in _DEAD_DEBIT_NOTE]

        cn = fetch_all(lambda: _window(db.table("purchase_credit_notes")
              .select("id, credit_note_no, credit_note_date, total_paise, status, txn_currency, exchange_rate, books_rate, txn_total, party_paise")
              .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id)
              .is_("deleted_at", "null"), "credit_note_date"))
        credit_notes = [x for x in cn if (x.get("status") or "") not in _DEAD_CREDIT_NOTE]

        # What the client's old books moved for this vendor, brought in as it stood (POST-C-154).
        window = (None, None) if opening_position is None else (_d(start_date), _d(end_date))
        old_books = statement_events(db, firm_id, client_id, "vendor", vendor_id, *window)
        # And the exchange difference of each foreign advance applied to a bill in these days (POST-A-957).
        old_books += foreign_advance_service.statement_events(db, firm_id, client_id, foreign_advance_service.SIDES["payment"], vendor_id, *window)
        # The same of what was left of a note, put against another document (POST-A-585).
        old_books += foreign_advance_service.statement_events(db, firm_id, client_id, foreign_advance_service.SIDES["debit_note"], vendor_id, *window)
        # And what a manual journal moved for them (POST-B-180): a debt written off, the same person set off as a customer.
        old_books += journal_party_service.statement_events(db, firm_id, client_id, "vendor", vendor_id, *window)

        return build_statement(vendor, start_date, end_date, bills, payments, debit_notes,
                               credit_notes, opening_position=opening_position,
                               old_books=old_books)

    def ap_aging(self, db, firm_id: str, client_id: str, as_of: Optional[str] = None) -> dict:
        """Accounts-payable aging: per non-cancelled bill, outstanding = net_payable −
        paid − debited, bucketed by age from due_date (or bill_date). Mirrors AR aging, an earlier day's included."""
        today = date.fromisoformat(_d(as_of)) if as_of else ist_today()
        then = open_on_a_day.then(db, firm_id, client_id, open_on_a_day.VENDOR, today)
        # Filtered in the query, not in Python — see customer_statement_service
        # .ar_aging for the reasoning; this is its mirror. outstanding_paise is a
        # generated column (migration 278).
        def read():
            return (db.table("purchase_bills")
                 .select("id, vendor_id, bill_no, bill_date, supplier_invoice_date, due_date, net_payable_paise, paid_paise, "
                         "debited_paise, credit_note_paise, outstanding_paise, status, txn_currency, "
                         "exchange_rate, txn_net_payable, paid_txn, debited_txn, credit_note_txn, txn_outstanding, is_disputed")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null"))
        bills = then.rows(read, label="vendor_statement.open_then") if then else fetch_all(
            lambda: read().not_.in_("status", list(_DEAD_BILL)).gt("outstanding_paise", 0))
        vnames = {v["id"]: v.get("name") for v in fetch_all(lambda: db.table("vendors").select("id, name")
                  .eq("firm_id", firm_id).eq("client_id", client_id))}

        buckets = empty_buckets()
        rows, total = [], 0
        ccy_entries: list[tuple] = []   # (currency, base_paise, foreign_minor) for the breakdown
        for b in bills:
            # (net_payable + credit notes) − paid − debited (CGST Act §34), read
            # from the generated column rather than recomputed. The status and
            # positive filters are in the query above.
            outstanding = int(b.get("outstanding_paise") or 0)
            if outstanding <= 0:                     # belt and braces: a stale fake DB
                continue
            ref = b.get("due_date") or supplier_date.document_day(b)
            # A date that cannot be read ages the bill as current, which understates what is overdue, so it is reported (POST-A-505).
            days = days_old(ref, today, operation="vendor_statement.ap_aging.unreadable_date", bill_id=str(b.get("id")))
            bucket = _aging_bucket(days)
            buckets[bucket] += outstanding
            total += outstanding
            row = {
                "bill_id": b.get("id"), "bill_no": b.get("bill_no"),
                "vendor_id": b.get("vendor_id"), "vendor_name": vnames.get(b.get("vendor_id")),
                "bill_date": _d(supplier_date.document_day(b)), "outstanding_paise": outstanding,
                "days_overdue": max(days, 0), "aging_bucket": bucket, "no_due_date": not b.get("due_date"),
                # The Schedule III mark (migration 303). "Considered doubtful"
                # has no counterpart here: the payables table splits on
                # MSME/Others, which is a property of the VENDOR, not the bill.
                "is_disputed": bool(b.get("is_disputed")),
            }
            # Multi-Currency Phase 5 — foreign outstanding on FOREIGN bills only, so an
            # INR-only aging keeps its exact shape. base outstanding stays authoritative.
            cur = (b.get("txn_currency") or "INR").upper()
            foreign_out = 0
            if cur != "INR":
                foreign_out = open_minor(b, is_bill=True)
                row["txn_currency"] = cur
                row["exchange_rate"] = str(b.get("exchange_rate") or 1)
                row["outstanding_base_paise"] = outstanding
                row["outstanding_foreign_minor"] = foreign_out
            ccy_entries.append((cur, outstanding, foreign_out))
            rows.append(row)

        # ── UNAPPLIED VENDOR ADVANCES (PUR-24) ──────────────────────────────
        # Money paid to a supplier that no bill has absorbed. Without it the
        # ageing total cannot be tied to the Trade Payables control account —
        # the vendor STATEMENT debits every payment (build_statement's payment
        # loop) while this report saw only bills, so the two legitimately
        # disagreed by exactly the advances outstanding.
        #
        # Its own section, never folded into `buckets`: a supplier advance is
        # an ASSET, and adding it to the payables ageing would misstate the
        # Schedule III payables note this report feeds.
        advances = self._unapplied_advances(db, firm_id, client_id, vnames, today, then)

        # What a manual journal put on somebody's account against no document (POST-B-180): in the control account and on the statement, so in the tie-up.
        by_journal = journal_party_service.on_account_of(db, firm_id, client_id, "vendor", vnames, today.isoformat())

        from domain.reporting.party_ageing import by_party, counted_from_its_own_date
        out = {"as_of": today.isoformat(), "buckets": buckets,
               "total_outstanding_paise": total, "bills": rows,
               "no_due_date_note": counted_from_its_own_date(rows, payable=True),
               # One line per supplier, the same buckets added up (POST-A-707).
               "by_vendor": by_party(rows, id_key="vendor_id", name_key="vendor_name"),
               "advances": advances.advances,
               "advance_buckets": advances.buckets,
               "total_advances_paise": advances.total_paise,
               # WHAT TIES TO THE CONTROL ACCOUNT. Bills outstanding less the
               # advances sitting against no bill. Reported rather than left
               # for the screen to subtract, so one figure means one thing
               # (CLAUDE.md: zero business logic in the frontend).
               **by_journal,
               "net_payable_paise": total - advances.total_paise - by_journal["total_journals_on_account_paise"],
               "advance_gaps": advances.gaps}
        if advances.by_currency:
            with_minor_units(db, out["advances"], "txn_currency")
            out["advances_by_currency"] = with_minor_units(db, advances.by_currency)
        # Advances are deliberately OUT of ccy_entries: that block reconciles to total_outstanding_paise, the DOCUMENT total.
        # `advances_by_currency` is their own split (POST-B-192).
        base_cur, by_ccy = summarize_by_currency(ccy_entries)
        if by_ccy is not None:
            out["base_currency"] = base_cur
            out["by_currency"] = by_ccy
        return out

    def _advances_then(self, db, firm_id: str, client_id: str, vnames: dict, today, then: open_on_a_day.OpenThen) -> AdvancePosition:
        """The same section for an earlier day: what each payment and note was still worth against no document then. There is no second figure to check it on, so none is."""
        held = then.held("payment")
        rows = fetch_all_in(lambda: db.table("purchase_payments").select("id, payment_no, payment_date, vendor_id, txn_currency")
                            .eq("firm_id", firm_id).eq("client_id", client_id), "id", list(held), label="vendor_statement.advances_then")
        notes = credit_left_on_notes(db, firm_id, client_id, is_bill=True, held=then.held("debit_note"))
        return unapplied_advances([
            *left_on_notes(notes, vnames),
            *(AdvanceInput(kind="payment", document_id=r["id"], document_no=r.get("payment_no"), party_id=r.get("vendor_id"), party_name=vnames.get(r.get("vendor_id")),
                           document_date=r.get("payment_date"), settlement_paise=held[str(r["id"])][0], unallocated_paise=held[str(r["id"])][0],
                           currency=(r.get("txn_currency") or "INR"),
                           left_minor=held[str(r["id"])][1] if (r.get("txn_currency") or "INR").upper() != "INR" else None) for r in rows),
        ], today=today, document_label="payment")

    def _unapplied_advances(self, db, firm_id: str, client_id: str,
                            vnames: dict, today, then: Optional[open_on_a_day.OpenThen] = None) -> AdvancePosition:
        """Vendor payments with an unapplied balance, aged.

        The filter is in the QUERY (CLAUDE.md, "Reporting performance"): a
        client with 5,000 payments and three advances fetches three rows.
        `unallocated_paise` is the column every other reader uses
        (gst_advance_service reads its AR twin) and is maintained on all three
        write paths — see domain/reporting/party_advances for why it is read
        rather than derived.
        """
        if then is not None:
            return self._advances_then(db, firm_id, client_id, vnames, today, then)
        pays = fetch_all(lambda: db.table("purchase_payments")
                .select("id, payment_no, payment_date, vendor_id, amount_paise, "
                        "unallocated_paise, refunded_paise, refunded_txn, is_reversed, txn_currency, txn_amount")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .gt("unallocated_paise", 0))
        # A reversed payment moved no money — same Python-side filter and same
        # reason as generate(): a test double lacking the key must read as NOT
        # reversed, which .eq("is_reversed", False) would get backwards.
        pays = [p for p in pays if not p.get("is_reversed")]
        # What is left of an issued note is the same thing: the party's money against no document (POST-A-585).
        on_notes = left_on_notes(credit_left_on_notes(db, firm_id, client_id, is_bill=True, as_of=today.isoformat()), vnames)
        if not pays:
            return unapplied_advances(on_notes, today=today, document_label="payment")

        # The cross-check input. Only the bridge table's own rows, and only
        # the live ones — a reversed payment's allocations are VOIDED rather
        # than deleted (migration 226), so counting them would imply the
        # payment is still applied.
        allocated: dict[str, int] = {}
        taken_abroad: dict[str, int] = {}
        seen_bridge: set[str] = set()
        ids = [p["id"] for p in pays if p.get("id")]
        for i in range(0, len(ids), 200):
            chunk = ids[i:i + 200]
            for a in fetch_all(lambda chunk=chunk: db.table("purchase_payment_allocations")
                    .select("id, purchase_payment_id, allocated_paise, allocated_txn, is_voided")
                    .in_("purchase_payment_id", chunk)):
                if a.get("is_voided"):
                    continue
                pid = a.get("purchase_payment_id")
                seen_bridge.add(pid)
                allocated[pid] = allocated.get(pid, 0) + int(a.get("allocated_paise") or 0)
                taken_abroad[pid] = taken_abroad.get(pid, 0) + int(a.get("allocated_txn") or 0)

        return unapplied_advances([
            *on_notes,
            *(AdvanceInput(
                kind="payment",
                document_id=p.get("id"),
                document_no=p.get("payment_no"),
                party_id=p.get("vendor_id"),
                party_name=vnames.get(p.get("vendor_id")),
                document_date=p.get("payment_date"),
                # A vendor payment settles its cash amount; there is no
                # withheld-tax addition on this side (that is the CUSTOMER
                # receipt, IT Act §198/§199 — see the AR mirror).
                settlement_paise=int(p.get("amount_paise") or 0) - int(p.get("refunded_paise") or 0),
                unallocated_paise=int(p.get("unallocated_paise") or 0),
                allocated_paise=(allocated.get(p.get("id"), 0)
                                 if p.get("id") in seen_bridge else None),
                currency=(p.get("txn_currency") or "INR"),
                # What `foreign_advance_service` offers for application: the payment in its own money less what its live rows took and what came back.
                left_minor=(int(p["txn_amount"]) - taken_abroad.get(p.get("id"), 0) - int(p.get("refunded_txn") or 0) if p.get("txn_amount") else None),
            )
            for p in pays),
        ], today=today, document_label="payment")


vendor_statement_service = VendorStatementService()

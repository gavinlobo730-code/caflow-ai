"""
Customer statement service (Phase 4.1) — a READ-ONLY consolidated account
statement for a client's customer: opening balance, the period's invoices /
receipts / credit notes, a running balance, and the closing outstanding.

Reuses existing accounting data only. It does NOT touch the journal engine,
banking, GST or any financial statement — it reads client_sales_invoices,
receipts, credit_notes and sales_debit_notes and reconstructs the customer's
receivable balance.

Sign convention (receivable / debit-positive):
  • Invoice    → DEBIT  (increases what the customer owes)
  • Debit note → DEBIT  (§34(3) undercharge correction — increases the balance)
  • Receipt    → CREDIT (payment received — reduces the balance)
  • Credit note→ CREDIT (reduces the balance)
Opening balance carries forward the customer's seed balance plus all prior-period
activity, so a statement for any window is correct. Integer paise throughout.
"""
from __future__ import annotations

import logging

from core.ist_clock import ist_today
from domain.accounting.opening_documents import without_carried_over
from domain.currency.open_in_currency import open_minor
from domain.reporting.age_of_document import days_old
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException

from services import foreign_advance_service, journal_party_service, open_on_a_day, undone_documents
from services.carried_over_voucher_service import statement_events
from domain.accounting.note_credit import credit_left_on_notes
from services.statement_currency import attach_currency_outstanding, note_in_its_currency, rupees_of_a_note, summarize_by_currency, with_minor_units
from domain.reporting.party_advances import (
    AdvancePosition,
    AdvanceInput, aging_bucket as _aging_bucket, empty_buckets, left_on_notes, unapplied_advances,
)
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.list_window import probe

_logger = logging.getLogger("caflow.customer_statement")

# Invoices/credit notes/debit notes in these states are not real receivable movements.
_DEAD_INVOICE = {"draft", "cancelled"}
_DEAD_CREDIT_NOTE = {"draft", "cancelled"}
_DEAD_DEBIT_NOTE = {"draft", "cancelled"}


def _d(v) -> str:
    return str(v)[:10]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ccy_view(row: dict, base_paise: int, txn_amount) -> dict:
    """Dual-currency display for a statement line (Multi-Currency Phase 3): the txn
    currency + frozen rate + foreign amount alongside the authoritative BASE amount.
    INR rows resolve to the identity (INR / rate 1 / txn == base)."""
    return {
        "txn_currency": (row.get("txn_currency") or "INR"),
        "exchange_rate": str(row.get("exchange_rate") or 1),
        "txn_amount": int(txn_amount if txn_amount is not None else base_paise),
    }


def build_statement(customer: dict, start: str, end: str,
                    invoices: list[dict], receipts: list[dict],
                    credit_notes: list[dict], debit_notes: list[dict] | None = None,
                    opening_position: dict | None = None, old_books: list[dict] | None = None) -> dict:
    """Pure builder — no DB. Computes opening, ordered transactions with running
    balance, and closing outstanding from the supplied documents.

    `opening_position` is the customer's position before `start`, from
    public.party_opening_position (migration 282). Supply it and the documents may
    be just the window's; omit it and the documents must be the FULL history,
    because the opening balance is then derived by replaying everything before
    `start` — which is what every caller without a database still does.
    """
    start, end = _d(start), _d(end)

    events: list[dict] = []   # (date, rank, debit, credit, type, reference, particulars)
    for inv in invoices:
        events.append({"date": _d(inv.get("invoice_date")), "rank": 0, "type": "invoice",
                       "reference": inv.get("invoice_no"),
                       "particulars": f"Invoice {inv.get('invoice_no', '')}".strip(),
                       "debit_paise": int(inv.get("total_paise") or 0), "credit_paise": 0,
                       **_ccy_view(inv, int(inv.get("total_paise") or 0), inv.get("txn_total"))})
        if inv.get("undone_on"):
            events.append(undone_documents.the_other_way(events[-1], inv["undone_on"], "cancelled"))
    for dn in (debit_notes or []):
        events.append({"date": _d(dn.get("debit_note_date")), "rank": 1, "type": "debit_note",
                       "reference": dn.get("debit_note_no"),
                       "particulars": f"Debit Note {dn.get('debit_note_no', '')}".strip(),
                       "debit_paise": rupees_of_a_note(dn), "credit_paise": 0,
                       **note_in_its_currency(dn)})
    for cn in credit_notes:
        events.append({"date": _d(cn.get("credit_note_date")), "rank": 2, "type": "credit_note",
                       "reference": cn.get("credit_note_no"),
                       "particulars": f"Credit Note {cn.get('credit_note_no', '')}".strip(),
                       "debit_paise": 0, "credit_paise": rupees_of_a_note(cn),
                       **note_in_its_currency(cn)})
    for r in receipts:
        # A receipt relieves AR by its full SETTLEMENT — for INR receipts that's
        # cash + TDS deducted at source (the receipt's Trade Receivables
        # credit). For a FOREIGN receipt, amount_paise is the CASH-rate total,
        # but the journal (create_foreign_receipt) credits AR at each invoice's
        # frozen BOOKED rate, routing the cash/booked-rate delta to Realized FX
        # Gain/Loss — so amount_paise alone understates/overstates the true AR
        # relief by exactly that delta (task #102 finding). ar_relief_paise, when
        # the caller supplies it (customer_statement_service.generate(), summed
        # from receipt_allocations.allocated_paise + receipts.unallocated_paise —
        # which for INR receipts is algebraically identical to amount_paise +
        # tds_paise, so this is a byte-for-byte no-op there), is the authoritative
        # figure; the old formula remains the fallback for pure-builder callers
        # that don't have allocation data on hand.
        settlement = (int(r["ar_relief_paise"]) if r.get("ar_relief_paise") is not None
                      else int(r.get("amount_paise") or 0) + int(r.get("tds_paise") or 0))
        events.append({"date": _d(r.get("receipt_date")), "rank": 3, "type": "receipt",
                       "reference": r.get("receipt_no"),
                       "particulars": f"Receipt {r.get('receipt_no', '')}".strip(),
                       "debit_paise": 0, "credit_paise": settlement,
                       **_ccy_view(r, settlement, r.get("txn_amount"))})
        if r.get("undone_on"):
            events.append(undone_documents.the_other_way(events[-1], r["undone_on"], undone_documents.how(r)))

    events.extend(old_books or [])
    if opening_position is not None:
        # The position is every day before the window. A document undone in the window may be older than it, and its own line is in the position already.
        events = [e for e in events if e["date"] >= start]
    events.sort(key=lambda e: (e["date"], e["rank"], str(e["reference"] or "")))

    # Opening = seed balance + everything strictly before the period start —
    # asked of the database when the caller has one, replayed here when not.
    if opening_position is not None:
        opening = int(opening_position.get("opening_balance_paise") or 0)
    else:
        opening = int(customer.get("opening_balance_paise") or 0)
        for e in events:
            if e["date"] < start:
                opening += e["debit_paise"] - e["credit_paise"]

    running = opening
    transactions: list[dict] = []
    invoiced = received = credited = debited = 0
    for e in events:
        if e["date"] < start or e["date"] > end:
            continue
        running += e["debit_paise"] - e["credit_paise"]
        # Each total is net of what was undone in these days, so the four still lead from the opening balance to the closing one.
        up, counts_as = e["debit_paise"] - e["credit_paise"], e.get("counts_as", e["type"])
        invoiced += up if counts_as == "invoice" else 0
        received -= up if counts_as == "receipt" else 0
        credited -= up if counts_as == "credit_note" else 0
        debited += up if counts_as == "debit_note" else 0
        transactions.append({
            "date": e["date"], "type": e["type"], "reference": e["reference"],
            "particulars": e["particulars"], "debit_paise": e["debit_paise"],
            "credit_paise": e["credit_paise"], "running_balance_paise": running,
            # Dual-currency display (base amounts above are authoritative).
            "txn_currency": e["txn_currency"], "exchange_rate": e["exchange_rate"],
            "txn_amount": e["txn_amount"],
        })

    result = {
        "customer": {
            "id": customer.get("id"), "name": customer.get("name"),
            "email": customer.get("email"), "gstin": customer.get("gstin"),
            "phone": customer.get("phone"),
            "address": customer.get("address"), "city": customer.get("city"),
            "state": customer.get("state"), "pincode": customer.get("pincode"),
        },
        "period": {"start_date": start, "end_date": end},
        "opening_balance_paise": opening,
        "transactions": transactions,
        "closing_balance_paise": running,
        "totals": {
            "invoiced_paise": invoiced, "received_paise": received,
            "credited_paise": credited, "debited_paise": debited,
            "transaction_count": len(transactions),
        },
    }
    # Multi-Currency Phase 5 — closing outstanding split by transaction currency
    # (foreign + base), reconciling to closing_balance_paise. EMITTED ONLY when the
    # customer has foreign activity, so an INR-only statement is byte-for-byte today's.
    attach_currency_outstanding(result, customer, events, end,
                                opening_position=opening_position)
    return result


class CustomerStatementService:

    def _customer(self, db, firm_id, client_id, customer_id) -> dict:
        res = (db.table("customers").select("*")
               .eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id)
               .limit(1).execute())
        row = (res.data or [None])[0]
        if not row:
            raise HTTPException(status_code=404, detail="Customer not found for this client.")
        return row

    def _opening_position(self, db, firm_id, client_id, customer_id, before) -> Optional[dict]:
        """The customer's position before `before`, computed in the database by
        public.party_opening_position (migration 282), or None when there is no
        database to ask — a test double without .rpc().

        None is the signal to keep the old unbounded fetch, so a failure here
        makes the statement slow, never wrong."""
        if not hasattr(db, "rpc"):
            return None
        try:
            res = db.rpc("party_opening_position", {
                "p_firm": firm_id, "p_client": client_id, "p_party": customer_id,
                "p_kind": "customer", "p_before": _d(before),
            }).execute()
            out = getattr(res, "data", None)
            if not isinstance(out, dict) or "opening_balance_paise" not in out:
                raise ValueError(
                    f"party_opening_position returned {type(out).__name__}, not a position")
            return out
        except Exception as e:  # noqa: BLE001 — degrade to the full replay
            _logger.error("party_opening_position failed (%s %s %s before %s) — falling back "
                          "to replaying the whole history: %s",
                          firm_id, client_id, customer_id, before, e)
            return None

    def owed_at(self, db, firm_id: str, client_id: str, customer_id: str, day: date) -> int:
        """What the customer owed at the end of `day`, in paise; below nil where the client owed them. The figure a statement up to that day closes on."""
        found = self._opening_position(db, firm_id, client_id, customer_id, (day + timedelta(days=1)).isoformat())
        if found is not None:
            return int(found["opening_balance_paise"])
        return int(self.generate(db, firm_id, client_id, customer_id, day.isoformat(), day.isoformat())["closing_balance_paise"])

    def generate(self, db, firm_id: str, client_id: str, customer_id: str,
                 start_date: str, end_date: str) -> dict:
        if end_date < start_date:
            raise HTTPException(status_code=422, detail="end_date must not precede start_date.")
        customer = self._customer(db, firm_id, client_id, customer_id)

        # The whole reason this used to fetch the customer's entire history was
        # the opening balance. With that answered in the database, the documents
        # can be bounded to the window the statement actually prints — five
        # unbounded reads become five bounded ones (CLAUDE.md, "Reporting
        # performance"). Without the function the fetch stays as it was
        # and build_statement replays.
        opening_position = self._opening_position(db, firm_id, client_id, customer_id, start_date)

        def _window(q, col):
            if opening_position is None:
                return q
            return q.gte(col, _d(start_date)).lte(col, _d(end_date))

        inv = fetch_all(lambda: _window(db.table("client_sales_invoices")
               .select("id, invoice_no, invoice_date, total_paise, status, txn_currency, exchange_rate, txn_total, is_opening")
               .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id)
               .is_("deleted_at", "null"), "invoice_date"))
        # A carried-over invoice is the breakup of the opening balance this statement STARTS from, so it is not counted again as a transaction
        # (POST-A-943). The database's opening position leaves it out the same way (migration 937).
        invoices = [i for i in without_carried_over(inv) if (i.get("status") or "") not in _DEAD_INVOICE]
        # One cancelled since stood on the books until it was, so it is a line on its day and another on that one, whatever its own day was (POST-A-975).
        cancelled = fetch_all(lambda: db.table("client_sales_invoices")
               .select("id, invoice_no, invoice_date, total_paise, txn_currency, exchange_rate, txn_total, is_opening, journal_entry_id")
               .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id).eq("status", "cancelled")
               .is_("deleted_at", "null").lte("invoice_date", _d(end_date)))
        invoices += undone_documents.with_the_day(db, firm_id, without_carried_over(cancelled))

        _rcpt = fetch_all(lambda: _window(db.table("receipts")
                 .select("id, receipt_no, receipt_date, amount_paise, tds_paise, unallocated_paise, "
                         "refunded_paise, is_reversed, txn_currency, exchange_rate, txn_amount")
                 .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id),
                 "receipt_date"))
        # Filtered in Python and not .eq("is_reversed", False): a row lacking the key is not reversed.
        receipts = [r for r in _rcpt if not r.get("is_reversed")]
        # One undone since (a cheque the bank returned) stood on the books until it was: it is a line on its day, and the other way on that one (POST-A-975).
        undone = fetch_all(lambda: db.table("receipts")
                 .select("id, receipt_no, receipt_date, amount_paise, tds_paise, unallocated_paise, refunded_paise, txn_currency, exchange_rate, txn_amount, "
                         "journal_entry_id, cheque_returned_on")
                 .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id).eq("is_reversed", True).lte("receipt_date", _d(end_date)))
        receipts += undone_documents.with_the_day(db, firm_id, undone)
        # ar_relief_paise = true AR credit per receipt (task #102 FX statement fix,
        # see build_statement's receipt loop for why amount_paise alone is wrong
        # for a foreign receipt). Sourced from receipt_allocations (each row is the
        # invoice's booked-rate relief) + unallocated_paise (excess also credited
        # to AR) — both already correct for INR receipts too, so this is additive.
        receipt_ids = [r["id"] for r in receipts if r.get("id")]
        alloc_sum: dict[str, int] = {}
        if receipt_ids:
            allocs = fetch_all(lambda: db.table("receipt_allocations")
                      .select("id, receipt_id, allocated_paise, advance_paise, taken_back_on")
                      .in_("receipt_id", receipt_ids))
            for a in allocs:
                if a.get("taken_back_on"):
                    continue            # its money is in what is left of the receipt again
                rid = a.get("receipt_id")
                # A part of an advance applied LATER came off the customer on the receipt's day at what it was carried at; the gap from the
                # invoice's booked rate is a movement of the day it was applied (`foreign_advance_service.statement_events`).
                relieved = a.get("advance_paise") if a.get("advance_paise") is not None else a.get("allocated_paise")
                alloc_sum[rid] = alloc_sum.get(rid, 0) + int(relieved or 0)
        for r in receipts:
            # The receipt brought the customer down by all of it on its own day; what was paid back since is a movement of the day it was paid back (POST-A-969).
            r["ar_relief_paise"] = alloc_sum.get(r.get("id"), 0) + int(r.get("unallocated_paise") or 0) + int(r.get("refunded_paise") or 0)

        cns = fetch_all(lambda: _window(db.table("credit_notes")
               .select("id, credit_note_no, credit_note_date, total_paise, status, txn_currency, exchange_rate, books_rate, txn_total, party_paise")
               .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id)
               .is_("deleted_at", "null"), "credit_note_date"))
        credit_notes = [c for c in cns if (c.get("status") or "") not in _DEAD_CREDIT_NOTE]

        dns = fetch_all(lambda: _window(db.table("sales_debit_notes")
               .select("id, debit_note_no, debit_note_date, total_paise, status, txn_currency, exchange_rate, books_rate, txn_total, party_paise")
               .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id)
               .is_("deleted_at", "null"), "debit_note_date"))
        debit_notes = [d for d in dns if (d.get("status") or "") not in _DEAD_DEBIT_NOTE]

        # What the client's old books moved for this customer, brought in as it stood (POST-C-154).
        window = (None, None) if opening_position is None else (_d(start_date), _d(end_date))
        old_books = statement_events(db, firm_id, client_id, "customer", customer_id, *window)
        # And the exchange difference of each foreign advance applied to an invoice in these days (POST-A-957).
        old_books += foreign_advance_service.statement_events(db, firm_id, client_id, foreign_advance_service.SIDES["receipt"], customer_id, *window)
        # The same of what was left of a note, put against another document (POST-A-585).
        old_books += foreign_advance_service.statement_events(db, firm_id, client_id, foreign_advance_service.SIDES["credit_note"], customer_id, *window)
        # And what a manual journal moved for them (POST-B-180): a debt written off, the same person set off as a supplier. A refund of their credit names them the same way.
        old_books += journal_party_service.statement_events(db, firm_id, client_id, "customer", customer_id, *window)

        return build_statement(customer, start_date, end_date, invoices, receipts,
                               credit_notes, debit_notes, opening_position=opening_position,
                               old_books=old_books)

    def ar_aging(self, db, firm_id: str, client_id: str, as_of: Optional[str] = None) -> dict:
        """Client-scoped accounts-receivable aging (the AR mirror of ap_aging): per
        open invoice, outstanding = total − paid − credited, bucketed by age from
        due_date (or invoice_date). Adds dual-currency detail on FOREIGN invoices only
        and a per-currency breakdown, so an INR-only client's aging is unchanged.
        Base amounts stay authoritative and reconcile with the AR sub-ledger / GL.
        For an earlier day it is what was open at the end of that day (`services/open_on_a_day`)."""
        today = date.fromisoformat(_d(as_of)) if as_of else ist_today()
        then = open_on_a_day.then(db, firm_id, client_id, open_on_a_day.CUSTOMER, today)
        # BOTH filters belong in the query (CLAUDE.md, "Reporting performance").
        # This used to fetch every non-deleted invoice the client had ever raised
        # and drop the settled ones in Python — 5,655 rows on the live client, to
        # list the ones still open. outstanding_paise is a generated column
        # (migration 278), which is what lets the arithmetic be a filter at all:
        # PostgREST can compare a column, not a four-term expression.
        def read():
            return (db.table("client_sales_invoices")
                .select("id, customer_id, invoice_no, invoice_date, due_date, total_paise, paid_paise, "
                        "credited_paise, debit_note_paise, outstanding_paise, status, txn_currency, "
                        "exchange_rate, txn_total, paid_txn, credited_txn, debit_note_txn, txn_outstanding, is_disputed, considered_doubtful, credit_risk")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("deleted_at", "null"))
        invs = then.rows(read, label="customer_statement.open_then") if then else fetch_all(
            lambda: read().not_.in_("status", list(_DEAD_INVOICE)).gt("outstanding_paise", 0))
        cnames = {c["id"]: c.get("name") for c in fetch_all(lambda: db.table("customers").select("id, name")
                  .eq("firm_id", firm_id).eq("client_id", client_id))}

        buckets = empty_buckets()
        rows, total = [], 0
        ccy_entries: list[tuple] = []
        for inv in invs:
            # (total + debit notes) − paid − credited (CGST Act §34), read from
            # the generated column rather than recomputed. One formula, in the
            # schema, so an invoice's outstanding figure cannot depend on which
            # code path asked. The status/positive filters are in the query above.
            outstanding = int(inv.get("outstanding_paise") or 0)
            if outstanding <= 0:                     # belt and braces: a stale fake DB
                continue
            ref = inv.get("due_date") or inv.get("invoice_date")
            # A date that cannot be read ages the invoice as current, which understates what is overdue, so it is reported (POST-A-505).
            days = days_old(ref, today, operation="customer_statement.ar_aging.unreadable_date", invoice_id=str(inv.get("id")))
            bucket = _aging_bucket(days)
            buckets[bucket] += outstanding
            total += outstanding
            row = {
                "invoice_id": inv.get("id"), "invoice_no": inv.get("invoice_no"),
                "customer_id": inv.get("customer_id"), "customer_name": cnames.get(inv.get("customer_id")),
                "invoice_date": _d(inv.get("invoice_date")), "outstanding_paise": outstanding,
                "days_overdue": max(days, 0), "aging_bucket": bucket, "no_due_date": not inv.get("due_date"),
                # The Schedule III marks (migration 303), carried so the ageing
                # screen can show what is already marked rather than offer a
                # one-way button. They change which ROW of the statutory note
                # the amount lands in, never the amount itself.
                "is_disputed": bool(inv.get("is_disputed")),
                "considered_doubtful": bool(inv.get("considered_doubtful")),
                "credit_risk": inv.get("credit_risk"),
            }
            cur = (inv.get("txn_currency") or "INR").upper()
            foreign_out = 0
            if cur != "INR":
                foreign_out = open_minor(inv, is_bill=False)
                row["txn_currency"] = cur
                row["exchange_rate"] = str(inv.get("exchange_rate") or 1)
                row["outstanding_base_paise"] = outstanding
                row["outstanding_foreign_minor"] = foreign_out
            ccy_entries.append((cur, outstanding, foreign_out))
            rows.append(row)

        # ── UNAPPLIED CUSTOMER ADVANCES (the AR half of PUR-24) ─────────────
        # Money taken from a customer that no invoice has absorbed. The
        # finding named the AP side; the defect is symmetric and the customer
        # STATEMENT already credits every receipt, so the same two figures
        # disagreed here for the same reason.
        #
        # Its own section, never folded into `buckets`: a customer advance is
        # a LIABILITY, and adding it to the receivables ageing would misstate
        # the Schedule III receivables note this report feeds.
        advances = self._unapplied_advances(db, firm_id, client_id, cnames, today, then)

        # What a manual journal put on somebody's account against no document (POST-B-180): in the control account and on the statement, so in the tie-up.
        by_journal = journal_party_service.on_account_of(db, firm_id, client_id, "customer", cnames, today.isoformat())

        from domain.reporting.party_ageing import by_party, counted_from_its_own_date
        out = {"as_of": today.isoformat(), "buckets": buckets,
               "total_outstanding_paise": total, "invoices": rows,
               "no_due_date_note": counted_from_its_own_date(rows, payable=False),
               # One line per customer, the same buckets added up (POST-A-707): what a CA chases from.
               "by_customer": by_party(rows, id_key="customer_id", name_key="customer_name"),
               "advances": advances.advances,
               "advance_buckets": advances.buckets,
               "total_advances_paise": advances.total_paise,
               # What ties to the Trade Receivables control account.
               **by_journal,
               "net_receivable_paise": total - advances.total_paise - by_journal["total_journals_on_account_paise"],
               "advance_gaps": advances.gaps}
        if advances.by_currency:
            with_minor_units(db, out["advances"], "txn_currency")
            out["advances_by_currency"] = with_minor_units(db, advances.by_currency)
        # Advances stay out of ccy_entries: that block adds up to the invoices. `advances_by_currency` is their own.
        base_cur, by_ccy = summarize_by_currency(ccy_entries)
        if by_ccy is not None:
            out["base_currency"] = base_cur
            out["by_currency"] = by_ccy
        return out

    def _advances_then(self, db, firm_id: str, client_id: str, cnames: dict, today, then: open_on_a_day.OpenThen) -> AdvancePosition:
        """The same section for an earlier day: what each receipt and note was still worth against no document then. There is no second figure to check it on, so none is."""
        held = then.held("receipt")
        rows = fetch_all_in(lambda: db.table("receipts").select("id, receipt_no, receipt_date, customer_id, txn_currency")
                            .eq("firm_id", firm_id).eq("client_id", client_id), "id", list(held), label="customer_statement.advances_then")
        notes = credit_left_on_notes(db, firm_id, client_id, is_bill=False, held=then.held("credit_note"))
        return unapplied_advances([
            *left_on_notes(notes, cnames),
            *(AdvanceInput(kind="receipt", document_id=r["id"], document_no=r.get("receipt_no"), party_id=r.get("customer_id"), party_name=cnames.get(r.get("customer_id")),
                           document_date=r.get("receipt_date"), settlement_paise=held[str(r["id"])][0], unallocated_paise=held[str(r["id"])][0],
                           currency=(r.get("txn_currency") or "INR"),
                           left_minor=held[str(r["id"])][1] if (r.get("txn_currency") or "INR").upper() != "INR" else None) for r in rows),
        ], today=today, document_label="receipt")

    def _unapplied_advances(self, db, firm_id: str, client_id: str,
                            cnames: dict, today, then: Optional[open_on_a_day.OpenThen] = None) -> AdvancePosition:
        """Customer receipts with an unapplied balance, aged.

        THE SETTLEMENT IS CASH PLUS THE TAX THE CUSTOMER WITHHELD. IT Act §198
        deems tax deducted to be income received and §199 gives the deductee
        credit for it, so a ₹1,00,000 invoice paid ₹90,000 net of ₹10,000
        §194J is settled in full — `receipt_service` writes
        `unallocated_paise = (amount + tds) − Σ allocated` for exactly that
        reason. Passing `amount_paise` alone as the settlement here would make
        the cross-check below report a ₹10,000 discrepancy on every receipt
        that carried withholding.
        """
        if then is not None:
            return self._advances_then(db, firm_id, client_id, cnames, today, then)
        rcpts = fetch_all(lambda: db.table("receipts")
                 .select("id, receipt_no, receipt_date, customer_id, amount_paise, tds_paise, "
                         "unallocated_paise, refunded_paise, refunded_txn, is_reversed, txn_currency, txn_amount")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .gt("unallocated_paise", 0))
        rcpts = [r for r in rcpts if not r.get("is_reversed")]
        # What is left of an issued note is the same thing: the party's money against no document (POST-A-585).
        on_notes = left_on_notes(credit_left_on_notes(db, firm_id, client_id, is_bill=False, as_of=today.isoformat()), cnames)
        if not rcpts:
            return unapplied_advances(on_notes, today=today, document_label="receipt")

        allocated: dict[str, int] = {}
        taken_abroad: dict[str, int] = {}
        seen_bridge: set[str] = set()
        ids = [r["id"] for r in rcpts if r.get("id")]
        for i in range(0, len(ids), 200):
            chunk = ids[i:i + 200]
            for a in fetch_all(lambda chunk=chunk: db.table("receipt_allocations")
                    .select("id, receipt_id, allocated_paise, allocated_txn, is_voided")
                    .in_("receipt_id", chunk)):
                if a.get("is_voided"):
                    continue
                rid = a.get("receipt_id")
                seen_bridge.add(rid)
                allocated[rid] = allocated.get(rid, 0) + int(a.get("allocated_paise") or 0)
                taken_abroad[rid] = taken_abroad.get(rid, 0) + int(a.get("allocated_txn") or 0)

        return unapplied_advances([
            *on_notes,
            *(AdvanceInput(
                kind="receipt",
                document_id=r.get("id"),
                document_no=r.get("receipt_no"),
                party_id=r.get("customer_id"),
                party_name=cnames.get(r.get("customer_id")),
                document_date=r.get("receipt_date"),
                settlement_paise=int(r.get("amount_paise") or 0) + int(r.get("tds_paise") or 0) - int(r.get("refunded_paise") or 0),
                unallocated_paise=int(r.get("unallocated_paise") or 0),
                allocated_paise=(allocated.get(r.get("id"), 0)
                                 if r.get("id") in seen_bridge else None),
                currency=(r.get("txn_currency") or "INR"),
                # What `foreign_advance_service` offers for application: the receipt in its own money less what its live rows took and what was paid back.
                left_minor=(int(r["txn_amount"]) - taken_abroad.get(r.get("id"), 0) - int(r.get("refunded_txn") or 0) if r.get("txn_amount") else None),
            )
            for r in rcpts),
        ], today=today, document_label="receipt")

    # ── email delivery tracking (mirrors invoice_deliveries) ───────────────────
    def record_delivery(self, db, firm_id, client_id, customer_id, start, end,
                        sent_to, actor_id, actor_email) -> str:
        # Written with the privileged client (POST-A-008, the payment and delivery records): the route asked the person's invoice
        # permission and the client.
        row = (privileged_for(db).table("customer_statement_deliveries").insert({
            "firm_id": firm_id, "client_id": client_id, "customer_id": customer_id,
            "period_start": _d(start), "period_end": _d(end), "sent_to": sent_to,
            "sent_by_id": actor_id, "sent_by_email": actor_email, "status": "sending",
        }).execute().data or [{}])[0]
        return row.get("id")

    def finish_delivery(self, db, firm_id, client_id, delivery_id, success, provider_id=None, error=None) -> None:
        update: dict = {"status": "sent" if success else "failed"}
        if provider_id:
            update["provider_message_id"] = provider_id
        if success:
            update["sent_at"] = _now()
        elif error:
            update["error_message"] = error[:200]
        privileged_for(db).table("customer_statement_deliveries").update(update).eq("id", delivery_id).eq(
            "firm_id", firm_id).eq("client_id", client_id).execute()

    #: What a delivery row shows a person. `provider_message_id` is the mail service's own reference and `firm_id`,
    #: `client_id` and `customer_id` are what the read was keyed on; none is for the screen.
    DELIVERY_COLUMNS = ("id, period_start, period_end, sent_to, sent_by_email, status, error_message, sent_at, created_at")

    def deliveries(self, db, firm_id, client_id, customer_id, limit: int) -> list[dict]:
        """The newest `limit` rows PLUS ONE (`core.list_window.probe`): the caller splits the extra row off to learn whether
        older deliveries exist. Ordered by `created_at` then `id`, both newest first, so a tie is never on two windows."""
        return (db.table("customer_statement_deliveries").select(self.DELIVERY_COLUMNS)
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id)
                .order("created_at", desc=True).order("id", desc=True)
                .limit(probe(limit)).execute().data or [])


customer_statement_service = CustomerStatementService()

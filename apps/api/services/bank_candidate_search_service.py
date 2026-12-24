"""
"Find other matches" (Tier 1.6) — the searchable candidate picker.

`bank_matching_service.suggestions()` offers the best five candidates within an
amount band. This is the same candidate model with the band LIFTED, so a CA who
knows which invoice it is can simply find it.

WHAT IS DELIBERATELY DIFFERENT FROM suggestions()
    * NO amount band. The band is what makes automatic ranking safe; it is also
      exactly what hides the answer when the bank line differs from the document
      by more than a TDS-shaped shortfall. Lifting it is the feature.
    * Receipts, payments and journals are fetched by DATE window rather than
      exact amount, for the same reason — `suggestions()` requires
      amount equality on those, which is right for a suggestion and wrong for a
      search.
    * Paged, with a total, so "narrow it further" is visible rather than implied.

WHAT IS NOT DIFFERENT
    Direction still decides what can be settled at all, and the same document
    states are excluded — draft, cancelled, fully-paid, soft-deleted. Those are
    rules about what the ledger permits, not preferences about what to show, so
    a search box does not get to override them.

Every read is firm + client scoped. A free-text search over financial documents
is exactly where a missing tenant filter would surface.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException

from domain.banking.matcher import Candidate, invoice_open_paise, bill_open_paise
from services import bank_tie_service
from domain.banking.candidate_search import (
    search as search_candidates, describe, allowed_types, CandidateHit, MAX_RESULTS,
)
from core.ist_clock import ist_today
from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.bank_candidate_search")

# How far either side of the bank line to look when no date filter is given.
# Wide enough to cover a quarter-old invoice settled late; bounded so a search
# over a client with years of history stays one quick query.
DEFAULT_WINDOW_DAYS = 400
FETCH_LIMIT = 500

SEARCHABLE_TYPES = ("sales_invoice", "purchase_bill", "receipt",
                    "purchase_payment", "journal_entry")


def _iso(d: date) -> str:
    return d.isoformat()


class BankCandidateSearchService:

    def _get_txn(self, db, firm_id: str, txn_id: str) -> dict:
        rows = (privileged_for(db).table("bank_transactions").select("*")
                .eq("id", txn_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Bank transaction not found.")
        return rows[0]

    def _party_names(self, db, table, firm_id, client_id) -> dict:
        try:
            rows = (db.table(table).select("id, name")
                    .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
            return {r["id"]: r.get("name") for r in rows}
        except Exception:  # pragma: no cover - a name is a nicety, not the match
            return {}

    # ── candidate fetch, WITHOUT an amount band ─────────────────────────────
    def _fetch(self, db, firm_id, client_id, is_credit, d_from, d_to, txn: dict) -> list[Candidate]:
        out: list[Candidate] = []
        try:
            if is_credit:
                out += self._invoices(db, firm_id, client_id, d_from, d_to)
                out += self._simple(db, firm_id, client_id, "receipts", "receipt",
                                    "receipt_no", "receipt_date", "Receipt", d_from, d_to)
            else:
                out += self._bills(db, firm_id, client_id, d_from, d_to)
                out += self._simple(db, firm_id, client_id, "purchase_payments",
                                    "purchase_payment", "payment_no", "payment_date",
                                    "Payment", d_from, d_to)
            out += self._journals(db, firm_id, client_id, txn)
        except Exception as e:  # pragma: no cover - a search must degrade, not 500
            _logger.warning("candidate search fetch failed for client %s: %s", client_id, e)
        return out

    def _invoices(self, db, firm_id, client_id, d_from, d_to) -> list[Candidate]:
        rows = (db.table("client_sales_invoices")
                .select("id, invoice_no, invoice_date, total_paise, paid_paise, "
                        "credited_paise, debit_note_paise, outstanding_paise, "
                        "customer_id, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("deleted_at", "null")
                .gte("invoice_date", d_from).lte("invoice_date", d_to)
                .limit(FETCH_LIMIT).execute().data) or []
        customers = self._party_names(db, "customers", firm_id, client_id)
        out = []
        for r in rows:
            # Same exclusions as suggestions(): a draft was never issued, so no
            # AR journal exists for a bank line to settle against.
            if str(r.get("status")) in ("cancelled", "draft"):
                continue
            total = int(r.get("total_paise") or 0)
            # s.34 notes move what is recoverable — see invoice_open_paise.
            open_paise = invoice_open_paise(r)
            if open_paise <= 0:
                continue
            party = customers.get(r.get("customer_id"))
            out.append(Candidate(
                entity_type="sales_invoice", entity_id=r["id"],
                label=f"{r.get('invoice_no', '')} · {party or 'Customer'}",
                amount_paise=total, entity_date=str(r.get("invoice_date") or "")[:10],
                party_name=party, party_id=r.get("customer_id"),
                outstanding_paise=open_paise,
            ))
        return out

    def _bills(self, db, firm_id, client_id, d_from, d_to) -> list[Candidate]:
        rows = (db.table("purchase_bills")
                .select("id, bill_no, bill_date, total_paise, net_payable_paise, "
                        "paid_paise, credit_note_paise, debited_paise, "
                        "outstanding_paise, vendor_id, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("deleted_at", "null")
                .gte("bill_date", d_from).lte("bill_date", d_to)
                .limit(FETCH_LIMIT).execute().data) or []
        vendors = self._party_names(db, "vendors", firm_id, client_id)
        out = []
        for r in rows:
            if str(r.get("status")) in ("cancelled", "paid", "draft"):
                continue
            # The payable (TDS-net), not the gross total — that is what actually
            # leaves the bank and what settlement relieves.
            net = int(r.get("net_payable_paise") or r.get("total_paise") or 0)
            # The module docstring calls fully-paid a RULE, not a filter, and
            # the invoice branch above enforces it. This one did not: it never
            # fetched paid_paise, so a settled bill whose `status` had not been
            # flipped was still offered, with its whole net payable presented as
            # outstanding.
            open_paise = bill_open_paise(r)
            if open_paise <= 0:
                continue
            party = vendors.get(r.get("vendor_id"))
            out.append(Candidate(
                entity_type="purchase_bill", entity_id=r["id"],
                label=f"{r.get('bill_no', '')} · {party or 'Vendor'}",
                amount_paise=net, entity_date=str(r.get("bill_date") or "")[:10],
                party_name=party, party_id=r.get("vendor_id"),
                outstanding_paise=open_paise,
            ))
        return out

    def _simple(self, db, firm_id, client_id, table, entity_type, no_col, date_col,
                prefix, d_from, d_to) -> list[Candidate]:
        """Receipts and payments — fetched by DATE, not by exact amount.

        suggestions() requires amount equality on these, which is right for an
        automatic offer and wrong for a search: the reason someone is searching
        is that the amounts do not line up.
        """
        # A reversed one never moved the bank, or moved it back; a returned cheque's own entry is offered by "Already in the books".
        rows = (db.table(table).select(f"id, {no_col}, {date_col}, amount_paise, is_reversed, journal_entry_id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .gte(date_col, d_from).lte(date_col, d_to)
                .limit(FETCH_LIMIT).execute().data) or []
        return [Candidate(
            entity_type=entity_type, entity_id=r["id"],
            label=f"{prefix} {r.get(no_col, '')}".strip(),
            amount_paise=int(r.get("amount_paise") or 0),
            entity_date=str(r.get(date_col) or "")[:10], journal_entry_id=r.get("journal_entry_id"),
        ) for r in rows if not r.get("is_reversed")]

    def _journals(self, db, firm_id, client_id, txn: dict) -> list[Candidate]:
        """The journals this line could be: entries that moved the line's own bank by exactly its amount, from a screen of their own (a
        salary payment, an asset paid for, a manual journal). It used to be any posted entry of any size, an invoice's own booking among
        them, and choosing one led to a second posting. A receipt or a payment is offered as itself, above, and not again as its entry."""
        amount = abs(int(txn.get("credit_paise") or 0) - int(txn.get("debit_paise") or 0))
        return [Candidate(
            entity_type="journal_entry", entity_id=str(e["journal_entry_id"]),
            label=f"{e.get('reference_no') or 'JE'} · {(e.get('narration') or '')[:40]}",
            amount_paise=amount, entity_date=e["entry_date"], journal_entry_id=str(e["journal_entry_id"]),
        ) for e in bank_tie_service.money_in_the_books(db, firm_id, client_id, [txn]).get(str(txn["id"]), [])
            if e.get("source_type") not in ("receipt", "purchase_payment")]

    # ── the search ──────────────────────────────────────────────────────────
    def search(self, db, firm_id: str, txn_id: str, *,
               q: Optional[str] = None,
               date_from: Optional[str] = None, date_to: Optional[str] = None,
               min_amount_paise: Optional[int] = None,
               max_amount_paise: Optional[int] = None,
               entity_type: Optional[str] = None,
               party_id: Optional[str] = None,
               limit: int = 25, offset: int = 0) -> dict:
        if entity_type and entity_type not in SEARCHABLE_TYPES:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown type '{entity_type}'. Allowed: {', '.join(SEARCHABLE_TYPES)}")
        if date_from and date_to and date_from > date_to:
            raise HTTPException(status_code=422,
                                detail="The start date must not follow the end date.")
        if (min_amount_paise is not None and max_amount_paise is not None
                and min_amount_paise > max_amount_paise):
            raise HTTPException(status_code=422,
                                detail="The minimum amount cannot exceed the maximum.")

        # Client-assignment scope is asserted by the router (_assert_txn_scope),
        # which is where every other client-scope check in this module lives —
        # one seam, and a test that walks the registered routes can prove none
        # was missed. A second copy here would only be a second thing to keep
        # in step.
        txn = self._get_txn(db, firm_id, txn_id)
        debit = int(txn.get("debit_paise") or 0)
        credit = int(txn.get("credit_paise") or 0)
        amount, is_credit = max(debit, credit), credit > 0

        # A type the caller asked for that this DIRECTION cannot settle is a
        # refusal, not an empty result — silently returning nothing would read
        # as "there are none", which is a different and misleading answer.
        permitted = allowed_types(is_credit)
        if entity_type and entity_type not in permitted:
            raise HTTPException(
                status_code=422,
                detail=(f"Money {'arriving in' if is_credit else 'leaving'} the bank cannot "
                        f"settle a {entity_type.replace('_', ' ')}. "
                        f"Allowed here: {', '.join(permitted)}."))

        txn_date = str(txn.get("transaction_date") or "")[:10]
        base = date.fromisoformat(txn_date) if txn_date else ist_today()
        fetch_from = date_from or _iso(base - timedelta(days=DEFAULT_WINDOW_DAYS))
        fetch_to = date_to or _iso(base + timedelta(days=DEFAULT_WINDOW_DAYS))

        candidates = self._fetch(db, firm_id, txn["client_id"], is_credit,
                                 fetch_from, fetch_to, txn)
        hits, total = search_candidates(
            candidates, bank_amount_paise=amount, bank_date=txn_date,
            is_credit=is_credit, q=q, date_from=date_from, date_to=date_to,
            min_amount_paise=min_amount_paise, max_amount_paise=max_amount_paise,
            entity_type=entity_type, party_id=party_id, limit=limit, offset=offset)

        return {
            "transaction_id": txn_id,
            "amount_paise": amount,
            "direction": "credit" if is_credit else "debit",
            "allowed_types": list(permitted),
            "results": [self._out(h) for h in hits],
            "total": total,
            "limit": max(1, min(int(limit), MAX_RESULTS)),
            "offset": max(0, int(offset)),
            # True when the fetch itself may have truncated, so a CA can tell
            # "nothing matches" from "too much matched to look at".
            "truncated": len(candidates) >= FETCH_LIMIT,
        }

    @staticmethod
    def _out(h: CandidateHit) -> dict:
        return {
            "matched_entity_type": h.entity_type,
            "matched_entity_id": h.entity_id,
            # Set for money already in the books: the screen ties the line to this entry instead of linking and posting it.
            "journal_entry_id": h.journal_entry_id,
            "label": h.label,
            "amount_paise": h.amount_paise,
            "entity_date": h.entity_date,
            "party_name": h.party_name,
            "party_id": h.party_id,
            "outstanding_paise": h.outstanding_paise,
            "difference_paise": h.difference_paise,
            "tds_rate_bps": h.tds_rate_bps,
            "is_exact": h.is_exact,
            "summary": describe(h),
        }


bank_candidate_search_service = BankCandidateSearchService()

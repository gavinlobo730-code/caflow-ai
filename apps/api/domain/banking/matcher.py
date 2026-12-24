"""
Bank transaction match suggestion engine (Banking B.2.1) — SUGGESTIONS ONLY.

Given an unmatched bank transaction and a set of candidate entities (open sales
invoices / purchase bills / receipts / payments / journal entries), produce a
RANKED list of suggestions with a confidence score. No posting, no DB access —
the service fetches candidates and calls the pure ranker here, which keeps the
scoring logic unit-testable.

Confidence methodology (0–100):
  • Exact amount: base = 50.
  • SHORT amount (candidate larger than the bank line, within the near-match
    band): base = 25, and the shortfall is reported. See below.
  • Date proximity:  same day +30, ≤3d +20, ≤7d +10, ≤30d +5.
  • Same customer/vendor (party name appears in the narration): +15.
  • The document's own number is printed in the narration: +25.
  • Candidate's outstanding balance equals the amount (open invoice/bill): +15.
  • Settlement entities (invoice/bill) rank above a bare journal candidate: +5.
  • Shortfall that is exactly a common TDS rate on the candidate: +20.
Labels: high ≥ 80, medium ≥ 50, else low. A non-exact amount is capped below the
"high" threshold, so "high confidence" continues to mean the amounts agree.

A HARD GATE COMES BEFORE ANY OF THAT: a sales invoice or purchase bill dated
AFTER the bank transaction is refused outright, never merely scored down — see
`_entity_dated_after_txn`. A payment cannot settle a document that did not
exist yet, and no amount of amount-band or date-proximity agreement changes
that.

WHY SHORT AMOUNTS ARE RANKED, NOT FILTERED
    This used to be an exact-amount GATE: `if c.amount_paise != txn_amount_paise:
    continue`. That is wrong for the single most common receipt in Indian
    practice — a customer settles a ₹1,00,000 invoice, withholds 10% TDS under
    s.194J, and remits ₹90,000. The invoice is settled in full; only the cash is
    short. Under the gate that transaction returned ZERO suggestions, so the one
    correct answer was the one answer the CA never saw.

    Short candidates are now ranked below exact ones and carry an explicit
    `difference_paise` plus a reason, so the CA sees the shortfall rather than
    having it silently applied. Accepting the match still goes through the normal
    settlement path, where the TDS amount is entered explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional
from domain.money_sentence import rupee_text

from .narration import parse_narration, party_matches, prints_number

# How far below a candidate's amount a bank line may fall and still be offered.
# 25% comfortably covers the highest routine withholding (20% under s.206AA)
# plus bank charges, without pulling in unrelated documents.
NEAR_MATCH_BAND_BPS = 2500

# Common TDS rates in basis points, withheld by the PAYER under Chapter XVII-B
# of the Income-tax Act, 1961.
#
# THE SECTIONS ARE NOT NAMED HERE ANY MORE, and that is the fix. This comment
# said 5% was "s.194H, s.194-I(a)" — s.194H has been 2% since the Finance
# (No. 2) Act 2024 (domain/tds/section_rates.py has it at 200 bps), and
# s.194-I(a)'s rate is not held anywhere as a verified figure, with two places
# in this repository stating it differently. A comment that names a section
# beside a percentage is a rate table, and there is one rate table:
# domain/tds/section_rates.py.
#
# What this list is FOR is unchanged and does not need the sections: it
# recognises the SHAPE of a shortfall so it can be labelled.
#
# This list RECOGNISES the shape of a shortfall so it can be labelled. It never
# computes a liability and never decides a rate — the actual TDS figure is
# entered by the CA at settlement.
TDS_RATES_BPS: tuple[int, ...] = (10, 100, 200, 500, 1000, 2000)

# Deductors routinely round the withheld amount to whole rupees, so an exact
# basis-point match is not expected. ±₹1 absorbs that without admitting
# shortfalls that have nothing to do with TDS.
TDS_TOLERANCE_PAISE = 100

# A non-exact amount can never reach the "high" band (≥ 80).
NEAR_MATCH_CONFIDENCE_CAP = 75


@dataclass(frozen=True)
class Candidate:
    entity_type: str            # sales_invoice | purchase_bill | receipt | purchase_payment | journal_entry
    entity_id: str
    label: str                  # human label (e.g. "INV-2526-0001 · Acme Pvt Ltd")
    amount_paise: int
    entity_date: Optional[str] = None      # ISO
    party_name: Optional[str] = None
    party_id: Optional[str] = None         # customer / vendor id, for deep-linking
    outstanding_paise: Optional[int] = None
    document_no: Optional[str] = None      # the invoice's or bill's own number, looked for in the narration
    # The ledger entry, for money ALREADY in the books (a receipt, a payment, a journal). The line is tied to it and posts nothing.
    journal_entry_id: Optional[str] = None


# ── What a document still has open ───────────────────────────────────────────
# Two services build Candidates from client_sales_invoices and purchase_bills —
# bank_matching_service (the amount-banded automatic offer) and
# bank_candidate_search_service (the unbanded search). Both must report the same
# outstanding figure, so the arithmetic lives here, beside the Candidate they
# fill in, rather than four times across the two files.
#
# `outstanding_paise` is a GENERATED STORED column on both tables (migration
# 278) carrying exactly the formulas transcribed below, so the value is read
# whenever it is present and Postgres owns the definition. The fallback is for
# rows that never came from Postgres — mock mode and the in-memory test doubles,
# which hold hand-built dicts. This is the pattern collections_service._open_
# invoices already uses; the difference is that these two read the column and
# then keep the parts, because a Candidate needs the face amount as well.
#
# The note terms are CGST Act s.34 — a note moves what is actually owed, so a
# settlement must follow that and not the document's face value. WHICH WAY each
# column moves it is not guessable from its name, which is the reason these are
# two functions rather than one parameterised on a column:
#
#   client_sales_invoices.debit_note_paise  (migration 210)  ADDS to what is owed
#   client_sales_invoices.credited_paise    (migration 140)  SUBTRACTS
#   purchase_bills.credit_note_paise        (migration 210)  ADDS to what is owed
#   purchase_bills.debited_paise            (migration 145)  SUBTRACTS
#
# Migration 210 adds the INCREASE document to both sides at once — a sales debit
# note and a purchase credit note — so "credit note" is the subtracting column on
# one table and the adding column on the other. Transcribed from migration 278's
# generated expressions, which are the definition; the same reasoning
# domain/reporting/ageing.py records for the two Schedule III tables.


def invoice_open_paise(row: dict) -> int:
    """Still recoverable on a sales invoice: total + debit notes - paid - credited."""
    stored = row.get("outstanding_paise")
    if stored is not None:
        return int(stored)
    return (int(row.get("total_paise") or 0)
            + int(row.get("debit_note_paise") or 0)
            - int(row.get("paid_paise") or 0)
            - int(row.get("credited_paise") or 0))


def bill_open_paise(row: dict) -> int:
    """Still payable on a purchase bill: net payable + credit notes - paid - debited.

    NET payable, not total: the money that leaves the bank for a vendor is the
    bill net of TDS withheld, and that is what settlement relieves. Matching on
    the gross meant a bill with any TDS never surfaced against its own payment.
    """
    stored = row.get("outstanding_paise")
    if stored is not None:
        return int(stored)
    return (int(row.get("net_payable_paise") or row.get("total_paise") or 0)
            + int(row.get("credit_note_paise") or 0)
            - int(row.get("paid_paise") or 0)
            - int(row.get("debited_paise") or 0))


def candidate_open_paise(c: "Candidate") -> int:
    """What this candidate still has OPEN — the figure a bank line settles.

    BANK-10. `outstanding_paise` was carried on the Candidate and used for the
    fetch band and for a scoring bonus, while the RANKER measured the difference
    against `amount_paise`, the face value. So a ₹1,18,000 invoice half settled
    by a ₹59,000 advance, paid off by a ₹59,000 bank credit, was measured as
    "short by ₹59,000" — beyond the 25% near-match band, so it was not offered
    at all, and in the unbanded search it was OFFERED and labelled short by the
    money the customer had already sent.

    `amount_paise` stays the FACE value and is what the row is labelled with;
    this is what the arithmetic runs on. Not every candidate carries the column
    — a receipt, a payment and a journal entry have no `outstanding_paise` — and
    None means the face value IS the open figure, which is true of all three.
    """
    return int(c.outstanding_paise) if c.outstanding_paise is not None else int(c.amount_paise)


@dataclass
class Suggestion:
    entity_type: str
    entity_id: str
    label: str
    amount_paise: int
    confidence: int
    confidence_label: str
    reasons: list[str] = field(default_factory=list)
    # Lets the UI open the settlement modal already on the right party/document
    # instead of making the CA re-find what we just showed them.
    party_id: Optional[str] = None
    outstanding_paise: Optional[int] = None
    # candidate amount − bank amount. 0 when they agree; positive when the bank
    # line is SHORT of the document (the TDS / bank-charge shape).
    difference_paise: int = 0
    # The TDS rate the shortfall is consistent with, in basis points (None if it
    # doesn't look like TDS). A LABEL, never an instruction to deduct.
    tds_rate_bps: Optional[int] = None
    # The bank printed this document's own number on the line.
    number_in_narration: bool = False
    journal_entry_id: Optional[str] = None


def _days_between(a: Optional[str], b: Optional[str]) -> Optional[int]:
    try:
        return abs((date.fromisoformat(str(a)[:10]) - date.fromisoformat(str(b)[:10])).days)
    except Exception:
        return None


# Only these two carry a date that is a statement about the WORLD — when the
# document was raised — rather than about this product's own records. A
# receipt, a purchase payment and a journal entry are dated when THEY were
# recorded, which is not a constraint on what a bank line may settle.
_DATED_SETTLEMENT_DOCUMENTS = ("sales_invoice", "purchase_bill")


def _entity_dated_after_txn(entity_date: Optional[str], txn_date: Optional[str]) -> bool:
    """True only when both dates parse AND the candidate is dated strictly
    LATER than the bank transaction.

    A payment cannot settle an invoice or bill that did not exist yet —
    confirmed against production (Apex Trading Solutions) data: a salary
    payment dated 2026-04-18 drafted against a bill dated 2026-04-21, a
    self-transfer dated 2026-04-22 drafted against a bill dated 2026-05-11.
    This is a hard "cannot be true" gate, not a proximity score, so a missing
    or unparseable date answers False rather than manufacturing a rejection
    out of absent data — the ordinary date-proximity bonus below already
    handles that generously.

    Strictly later only: the ordinary, correct case this ranker exists for is
    a bank line dated well AFTER a much older outstanding document, and a
    same-day invoice-and-payment is unremarkable too. Neither is touched."""
    try:
        return (date.fromisoformat(str(entity_date)[:10])
                > date.fromisoformat(str(txn_date)[:10]))
    except Exception:
        return False


def _confidence_label(score: int) -> str:
    return "high" if score >= 80 else "medium" if score >= 50 else "low"


def _rupees(paise: int) -> str:
    """Display-only rupee rendering for a reason string. Integer paise in, never
    used for arithmetic."""
    return rupee_text(int(paise))


def _rate_label(rate_bps: int) -> str:
    """'1000' -> '10%', '10' -> '0.1%'. Display only."""
    whole, frac = divmod(int(rate_bps), 100)
    return f"{whole}%" if frac == 0 else f"{whole + frac / 100:g}%"


def near_match_floor_paise(candidate_amount_paise: int) -> int:
    """Lowest bank amount that may still be offered against `candidate_amount_paise`.

    Integer paise throughout (CLAUDE.md) — the band is applied in basis points and
    floor-divided, never via float percentages.
    """
    amount = int(candidate_amount_paise)
    if amount <= 0:
        return 0
    return amount - (amount * NEAR_MATCH_BAND_BPS) // 10000


def detect_tds_rate_bps(candidate_amount_paise: int, shortfall_paise: int) -> Optional[int]:
    """The TDS rate (bps) `shortfall_paise` is consistent with, or None.

    Compares the shortfall against each common rate applied to the candidate,
    allowing TDS_TOLERANCE_PAISE for whole-rupee rounding by the deductor. Returns
    the closest matching rate when several are within tolerance (only possible for
    very small amounts). Recognition only — this computes no liability.
    """
    amount = int(candidate_amount_paise)
    shortfall = int(shortfall_paise)
    if amount <= 0 or shortfall <= 0:
        return None
    best: Optional[int] = None
    best_delta: Optional[int] = None
    for rate_bps in TDS_RATES_BPS:
        expected = (amount * rate_bps) // 10000
        delta = abs(shortfall - expected)
        if delta <= TDS_TOLERANCE_PAISE and (best_delta is None or delta < best_delta):
            best, best_delta = rate_bps, delta
    return best


def _the_offers(ranked: list[Suggestion], max_results: int) -> list[Suggestion]:
    """The best few. Money already in the books at exactly this amount is never the one that is cut: it is what turns "this invoice" into a
    question (entry.from_documents), and it ranks below open documents, which carry a party and a number for the narration to agree with."""
    top = ranked[:max_results]
    booked = next((s for s in ranked if s.journal_entry_id and s.difference_paise == 0), None)
    if booked is not None and top and booked not in top:
        top[-1] = booked
    return top


def rank_suggestions(
    txn_amount_paise: int,
    txn_date: Optional[str],
    narration: Optional[str],
    candidates: list[Candidate],
    max_results: int = 5,
) -> list[Suggestion]:
    parsed = parse_narration(narration)
    out: list[Suggestion] = []
    for c in candidates:
        # A sales invoice or purchase bill dated AFTER this bank line is a
        # document that did not exist yet when the money moved, and cannot be
        # what it settles — a hard refusal, never a scoring penalty, and
        # asked before the amount band so a wrongly-dated document is never
        # offered regardless of how well the amount happens to line up.
        if (c.entity_type in _DATED_SETTLEMENT_DOCUMENTS
                and _entity_dated_after_txn(c.entity_date, txn_date)):
            continue

        # MEASURED AGAINST WHAT IS STILL OPEN, not the face value (BANK-10) —
        # the band, the TDS shape and the difference the CA is shown all read
        # the same figure, so they cannot disagree about what this bank line
        # settles.
        open_paise = candidate_open_paise(c)
        difference = open_paise - int(txn_amount_paise)
        tds_rate_bps: Optional[int] = None

        if difference == 0:
            # "exact amount" would be wrong on a part-paid document: the bank
            # line does not equal the invoice, it clears what is left of it.
            score = 50
            reasons = (["exact amount"] if open_paise == int(c.amount_paise)
                       else [f"settles the {_rupees(open_paise)} still open"])
        elif difference > 0 and txn_amount_paise >= near_match_floor_paise(open_paise):
            # Bank line is short of what is open, but within the near-match band.
            score, reasons = 25, [f"short by {_rupees(difference)}"]
            tds_rate_bps = detect_tds_rate_bps(open_paise, difference)
            if tds_rate_bps is not None:
                score += 20
                reasons.append(f"shortfall = {_rate_label(tds_rate_bps)} TDS")
        else:
            # Over what is still OPEN, or short by more than the band allows —
            # not a settlement of this document. Over the open figure is a real
            # refusal rather than a stricter one: offering it would invite an
            # allocation larger than the document can take.
            continue

        days = _days_between(txn_date, c.entity_date)
        if days is not None:
            if days == 0:
                score += 30; reasons.append("same date")
            elif days <= 3:
                score += 20; reasons.append(f"within {days}d")
            elif days <= 7:
                score += 10; reasons.append(f"within {days}d")
            elif days <= 30:
                score += 5; reasons.append(f"within {days}d")

        # Party recognition now goes through the narration parser, which
        # normalises entity suffixes and compares the counterparty the bank
        # actually printed. The old test was `party_name.lower() in narration`,
        # so "Acme Pvt Ltd" never matched a narration reading "ACME PRIVATE
        # LIMITED" — a perfectly good match that simply never surfaced.
        # party_matches keeps that substring test as its first branch, so
        # nothing that matched before stops matching.
        if c.party_name and c.party_name.strip() and party_matches(c.party_name, parsed):
            score += 15
            reasons.append("party in narration")

        named = prints_number(narration, c.document_no)
        if named:
            score += 25
            reasons.append("its number is in the narration")
        if c.journal_entry_id:
            reasons.append("already in the books")

        # NO "matches outstanding balance" TERM ANY MORE. It existed because the
        # difference was measured on the face value, so agreeing with the open
        # figure was a separate fact worth rewarding. It is now exactly
        # `difference == 0`, and a term that restates the branch above it only
        # inflates the score of documents that happen to carry the column —
        # `candidate_search.rank` records the same reasoning for not adding an
        # "exact first" term beside a zero difference.

        if c.entity_type in ("sales_invoice", "purchase_bill"):
            score += 5; reasons.append("open document")

        # "high" must keep meaning "the amounts agree", so a short match is
        # capped below the high band no matter how much corroboration it gathers.
        score = min(score, 100 if difference == 0 else NEAR_MATCH_CONFIDENCE_CAP)
        out.append(Suggestion(
            entity_type=c.entity_type, entity_id=c.entity_id, label=c.label,
            amount_paise=c.amount_paise, confidence=score,
            confidence_label=_confidence_label(score), reasons=reasons,
            party_id=c.party_id, outstanding_paise=c.outstanding_paise,
            difference_paise=difference, tds_rate_bps=tds_rate_bps,
            number_in_narration=named, journal_entry_id=c.journal_entry_id,
        ))

    # Highest confidence first; exact amounts ahead of short ones at equal
    # confidence; settlement docs tie-break ahead of journals.
    _tier = {"sales_invoice": 0, "purchase_bill": 0, "receipt": 1, "purchase_payment": 1, "journal_entry": 2}
    out.sort(key=lambda s: (-s.confidence, s.difference_paise != 0, _tier.get(s.entity_type, 3)))
    return _the_offers(out, max_results)

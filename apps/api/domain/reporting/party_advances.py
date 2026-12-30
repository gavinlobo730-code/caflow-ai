"""What an ageing report OWES the control account: the unapplied advances.

An AR or AP ageing report that lists only OPEN DOCUMENTS cannot be tied to
its control account, and the gap is exactly the money that has moved without
a document to sit against — a payment made to a supplier before the bill
arrives, or a receipt taken from a customer before the invoice is raised.

`ap_aging` and `ar_aging` each summed their open documents and stopped there
(PUR-24). The vendor and customer STATEMENTS, by contrast, debit or credit
every payment and receipt, so the statement's closing balance and the ageing
total legitimately disagreed the moment an advance existed — and the figure a
CA needs, the one that ties to Trade Payables or Trade Receivables, was
neither of them.

WHICH FIGURE IS AUTHORITATIVE. `purchase_payments.unallocated_paise` and
`receipts.unallocated_paise` (migrations 226 and 050) are maintained on every
path that can change them:

  • `purchase_payment_service.create_payment_core` and `receipt_service`
    write `settlement − Σ allocated` at creation;
  • `allocate_payment` rewrites it when an advance is applied later;
  • `routers/purchase_payments.py` writes `0` when the payment names a bill
    and the whole amount when it does not — the single-bill path, which has
    no allocation rows at all.

That last one is why the column is READ rather than DERIVED. Deriving the
advance as `settlement − Σ allocations` looks more careful and is WRONG for
every single-bill payment: there are no allocation rows, so the derivation
returns the whole payment as an advance on money that discharged a bill. The
derivation is used only as a CROSS-CHECK, and only where allocation rows
actually exist; a disagreement is NAMED (`gaps`) rather than absorbed, the
same discipline `fixed_asset_movement` uses when the ledger and the register
differ.

WHAT IS DELIBERATELY NOT DONE HERE.

  • An advance is NOT added into the document buckets. A supplier advance is
    an ASSET and a customer advance a LIABILITY; folding either into the
    payables or receivables ageing would misstate the very note it exists to
    reconcile. They are their own section with their own total.
  • These buckets are NOT the Schedule III ageing columns. `domain/reporting/
    ageing.py` holds those, and they are a different shape on purpose —
    receivables age in five columns from six months, payables in four from
    one year (MCA G.S.R. 207(E), 24-03-2021). The buckets here are the
    OPERATIONAL ones a collections or payments run is worked from. Do not
    reconcile one to the other.
  • The ageing's own `by_currency` block reconciles to the DOCUMENT total and
    advances stay out of it. They have a split of their own (`by_currency` on
    the position, POST-B-192).

WHAT IS LEFT OF AN ADVANCE ABROAD, IN ITS OWN MONEY (POST-B-192). The rupee
figure is stored (`unallocated_paise`); the foreign one is not and does not need
to be, because both its parts are: what was paid (`txn_amount`) less what its
live allocation rows took (`allocated_txn`). It is the figure `foreign_advance_
service` offers for application, so the report and the dialog cannot disagree.

AND IT IS WHAT A FOREIGN ADVANCE IS CHECKED ON. An allocation takes a bill off
the ledger at the BILL's booked rate while the money moved at the payment's, so
`settlement − Σ allocated_paise` differs from the stored balance by the exchange
gain or loss on every part-applied foreign payment. The rupee cross-check below
used to run on those too, and told a CA that rows which were right needed
reconciling.

WHAT IS LEFT OF A NOTE IS ONE OF THESE (POST-A-585). A credit note worth more
than its invoice still owed leaves the customer in credit, and a debit note does
the same on a supplier: money of the party's against no document, in the control
account and in no bucket. Its figure is a generated column of the note, so there
is no second derivation of it to check.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping, Optional, Sequence
from domain.money_sentence import rupee_text
from domain.reporting.age_of_document import days_old

# The operational ageing buckets, in presentation order. One definition:
# `vendor_statement_service`, `customer_statement_service` and
# `collections_service` each carried an identical private copy of the
# function below, which is three places for one rule to drift in.
BUCKET_KEYS: tuple[str, ...] = ("not_due", "0-30", "31-60", "61-90", "90+")


def aging_bucket(days_overdue: int) -> str:
    """The operational bucket a document or advance falls in.

    NOT the Schedule III columns — see the module docstring. `days_overdue`
    is measured from the due date where a document has one and from the
    document date where it does not; for an advance there is no due date, so
    it is measured from the payment or receipt date and means AGE, not
    lateness.
    """
    if days_overdue <= 0:
        return "not_due"
    if days_overdue <= 30:
        return "0-30"
    if days_overdue <= 60:
        return "31-60"
    if days_overdue <= 90:
        return "61-90"
    return "90+"


def empty_buckets() -> dict[str, int]:
    return {k: 0 for k in BUCKET_KEYS}


@dataclass(frozen=True)
class AdvanceInput:
    """One payment or receipt, already fetched and normalised by the caller.

    `settlement_paise` is what the document relieved in total — for a customer
    receipt that is cash PLUS the tax the customer withheld (IT Act §198/§199,
    see CLAUDE.md), which is why the caller passes it rather than this module
    reading `amount_paise`.

    `allocated_paise` is `None` when the document has no allocation rows at
    all. None and 0 mean different things here and must not be collapsed:
    None is "this document was never allocated through the bridge table", 0
    is "it was, and nothing is applied".
    """
    document_id: str
    document_no: Optional[str]
    party_id: Optional[str]
    party_name: Optional[str]
    document_date: Optional[str]
    settlement_paise: int
    unallocated_paise: int
    allocated_paise: Optional[int] = None
    currency: str = "INR"
    #: What is left of it in its own currency's smallest unit; None in rupees, and where a foreign document records no amount.
    left_minor: Optional[int] = None
    #: 'payment', 'receipt', 'credit_note' or 'debit_note': what the row is, for a screen that names it or offers to apply it.
    kind: Optional[str] = None


@dataclass(frozen=True)
class AdvancePosition:
    advances: list[dict] = field(default_factory=list)
    total_paise: int = 0
    buckets: dict[str, int] = field(default_factory=empty_buckets)
    gaps: list[str] = field(default_factory=list)
    #: One line per currency, only where an advance is in a foreign one.
    by_currency: list[dict] = field(default_factory=list)


def _what_disagrees(row: AdvanceInput, stored: int, named: str) -> Optional[str]:
    """The cross-check of one document, in the money its allocations were made in. None where they agree or there is nothing to compare."""
    if (row.currency or "INR").upper() != "INR":
        if row.left_minor is None:
            return f"{named} is in {row.currency.upper()} and the amount in that currency is not on record, so only its rupee balance is shown."
        if stored > 0 and row.left_minor <= 0:
            return (f"{named}: {rupee_text(stored)} is stored as unapplied, but its allocation rows have used all of its {row.currency.upper()}. "
                    f"The stored figure is reported; the two need reconciling.")
        return None
    # THE RUPEE CHECK, and only where the bridge table was actually used. See the module docstring: on the single-bill path there are
    # no allocation rows and the derivation would call the whole payment an advance.
    if row.allocated_paise is None:
        return None
    derived = int(row.settlement_paise or 0) - int(row.allocated_paise or 0)
    if derived == stored:
        return None
    return (f"{named}: the stored unapplied balance is {rupee_text(stored)} but its allocation rows imply {rupee_text(derived)}. "
            f"The stored figure is reported; the two need reconciling.")


def _split_by_currency(advances: Sequence[Mapping]) -> list[dict]:
    """One line per currency, in the shape of the ageing's own split; nothing for a client whose advances are all in rupees. A currency holding a
    document with no amount on record has no foreign total: a sum that leaves one out reads as the whole."""
    if not any(a.get("txn_currency") for a in advances):
        return []
    out = []
    for currency in sorted({a.get("txn_currency") or "INR" for a in advances}):
        mine = [a for a in advances if (a.get("txn_currency") or "INR") == currency]
        line = {"currency": currency, "documents": len(mine), "unapplied_base_paise": sum(a["unapplied_paise"] for a in mine)}
        if currency != "INR":
            left = [a.get("unapplied_foreign_minor") for a in mine]
            line["unapplied_foreign_minor"] = None if None in left else sum(int(v) for v in left if v is not None)
        out.append(line)
    return out


def left_on_notes(notes: Sequence[Mapping], names: Mapping) -> list[AdvanceInput]:
    """What is left of the notes (`domain/accounting/note_credit.credit_left_on_notes`), as rows of the same section."""
    return [AdvanceInput(document_id=n["id"], document_no=n["number"], party_id=n["party_id"], party_name=names.get(n["party_id"]), document_date=n["date"],
                         settlement_paise=n["left_paise"], unallocated_paise=n["left_paise"], currency=n["currency"],
                         left_minor=n["left_minor"] if n["currency"] != "INR" else None, kind=n["kind"]) for n in notes]


def unapplied_advances(
    rows: Sequence[AdvanceInput | Mapping],
    *,
    today: date,
    document_label: str = "document",
) -> AdvancePosition:
    """The unapplied portion of every payment or receipt, aged and totalled.

    `document_label` names the thing in a gap sentence ("payment VPMT-2526-0007
    …") so one message serves both sides without the reader having to guess
    which ledger it came from.
    """
    advances: list[dict] = []
    buckets = empty_buckets()
    gaps: list[str] = []
    total = 0

    for raw in rows:
        row = raw if isinstance(raw, AdvanceInput) else AdvanceInput(**dict(raw))
        stored = int(row.unallocated_paise or 0)
        ref = row.document_no or row.document_id

        # OVER-ALLOCATED. A negative unapplied balance means the allocations
        # claim more than the document settled. Treated as nil (a negative
        # advance is not a thing) and NAMED, because the arithmetic that
        # produced it is wrong somewhere upstream and silently clamping is how
        # that stays hidden.
        if stored < 0:
            gaps.append(
                f"{document_label.capitalize()} {ref} has an unapplied balance of "
                f"{rupee_text(stored)} — allocations exceed what it settled. Reported as nil; "
                f"the allocation rows need correcting."
            )
            stored = 0

        disagrees = _what_disagrees(row, stored, f"{(row.kind or document_label).replace('_', ' ').capitalize()} {ref}")
        if disagrees:
            gaps.append(disagrees)

        if stored <= 0:
            continue

        # A date that cannot be read ages the advance as current, which understates how old it is, so it is reported (POST-A-505).
        days = days_old(row.document_date, today, operation="party_advances.unreadable_date", document_id=str(row.document_id))
        bucket = aging_bucket(days)
        buckets[bucket] += stored
        total += stored
        entry = {
            "kind": row.kind,
            "document_id": row.document_id,
            "document_no": row.document_no,
            "party_id": row.party_id,
            "party_name": row.party_name,
            "document_date": (str(row.document_date)[:10] if row.document_date else None),
            "unapplied_paise": stored,
            "days_old": max(days, 0),
            "aging_bucket": bucket,
        }
        cur = (row.currency or "INR").upper()
        if cur != "INR":
            # What is left in its own money is counted off the rows, never re-divided by the rate: that would put a float in an amount.
            entry["txn_currency"] = cur
            entry["unapplied_foreign_minor"] = max(row.left_minor, 0) if row.left_minor is not None else None
        advances.append(entry)

    advances.sort(key=lambda a: (a["document_date"] or "", str(a["document_no"] or "")))
    return AdvancePosition(advances=advances, total_paise=total, buckets=buckets, gaps=gaps, by_currency=_split_by_currency(advances))

"""
Which purchase bills have gone 180 days unpaid, and what credit that reverses.

WHY THIS MATTERS MORE THAN IT LOOKS
    Rule 37 is not a warning the taxpayer can choose to act on. Credit taken on
    a bill the supplier has not been paid for within 180 days STOPS BEING
    AVAILABLE, whether or not anyone noticed, and interest under §50 runs from
    the date it was availed. A client can be quietly out of compliance for
    months because nothing in their books connects "this vendor is still
    unpaid" to "that credit is no longer ours".

    Nothing in this product connected them either, until now.

WHAT THIS DOES AND DOES NOT DO
    It reports. It does not post the reversal journal and it does not touch a
    return — the figures go in front of the CA, who decides. That is the same
    posture as everything else that would change a filed number, and CLAUDE.md's
    rule about never auto-submitting is the same instinct applied one step
    later.

    The arithmetic lives in domain/gst/itc_reversal.py, unit-tested against the
    rule rather than against a database. This module is the query and nothing
    more.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from core.db_paging import fetch_all
from core.ist_clock import ist_today
import domain.gst.late_filing as late_filing
from domain.compliance import dates_in_force
from domain.compliance.due_date_extensions import CLOCK_INTEREST
from domain.accounting import opening_documents as _opening
from domain.day_text import day_text
from domain.gst import isd
from services import carried_over_voucher_service, client_gst_registration_service, itc_register_service, journal_party_service
from domain.purchases import supplier_date
from domain.gst.itc_reversal import (
    RULE37_DAYS, days_outstanding, is_overdue, parse_iso, payment_due_by, reversal_for_bill,
    reversal_period,
)

_logger = logging.getLogger("caflow.itc_reversal")

# A bill only carries credit worth reversing once it is on the books. Drafts
# were never claimed and cancelled bills were undone.
_LIVE_STATUSES = ("received", "partially_paid", "paid")



def _all_bills(db, firm_id: str, client_id: Optional[str]) -> list[dict]:
    """Every live purchase bill for the client, walked by keyset.

    PostgREST caps a read at db-max-rows (1000 here) and returns the truncated
    page without complaint — the failure this codebase has now hit six times.
    A silently short list here would under-report the reversal, which is the
    direction that costs the client interest.
    """
    # RULE 37'S 180 DAYS NEVER STARTED HERE FOR AN OPENING BILL (ACC-14,
    # migration 391): the credit was availed in the system the client
    # migrated from, so a reversal computed here would give back credit
    # this client's own electronic credit ledger never took.
    # `is_opening` is in the projection because the filter reads it off the
    # row — a select that omitted it would match nothing, silently.
    def query():
        q = (db.table("purchase_bills")
             .select("id, client_id, bill_no, bill_date, supplier_invoice_date, vendor_id, status, total_paise, registration_gstin, "
                     "paid_paise, tds_paise, cgst_paise, sgst_paise, igst_paise, "
                     "debited_paise, credit_note_paise, is_opening, "
                     "ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, "
                     "ineligible_itc_igst_paise")
             .eq("firm_id", firm_id)
             .in_("status", list(_LIVE_STATUSES)))
        return q.eq("client_id", client_id) if client_id else q

    return _opening.without_carried_over(fetch_all(query, label="rule37.purchase_bills"))


def _blocked_head(row: dict, head: str) -> int:
    """The tax of one head a document's lines marked blocked under CGST Act
    s.17(5) (migrations 240 and 685), never more than the head itself."""
    whole = max(0, int(row.get(f"{head}_paise") or 0))
    return min(whole, max(0, int(row.get(f"ineligible_itc_{head}_paise") or 0)))


def _creditable(row: dict, head: str) -> int:
    """The tax of one head the document moved GST Input by: its whole tax
    less what its lines marked blocked. A row read before the blocked
    columns existed carries none, so its whole tax is creditable, which is
    what every such document posted."""
    return max(0, int(row.get(f"{head}_paise") or 0)) - _blocked_head(row, head)


def _blocked(row: dict) -> int:
    return sum(_blocked_head(row, h) for h in ("cgst", "sgst", "igst"))


def _fold_notes(rows: list, sign: int, out: dict) -> None:
    """Add one note table's rows into the per-bill accumulator.

    `sign` is decided by the CALLER and not by anything on the row: a purchase
    DEBIT note is a return and reduces the supply, a purchase CREDIT note is the
    supplier's undercharge and increases it. Getting it backwards is the
    difference between reversing twice and not reversing at all.
    """
    for n in rows:
        bill = n.get("purchase_bill_id")
        # A note not linked to a bill adjusts the vendor account rather than
        # this supply, so Rule 37 has nothing to net it against.
        if not bill or n.get("deleted_at"):
            continue
        if str(n.get("status") or "").lower() == "cancelled":
            continue
        acc = out.setdefault(bill, {"total": 0, "cgst": 0, "sgst": 0, "igst": 0,
                                    "blocked": 0})
        acc["total"] += sign * int(n.get("total_paise") or 0)
        # THE NOTE'S CREDITABLE TAX, NOT ITS WHOLE TAX (POST-A-463). Since
        # POST-A-459 a purchase note moves GST Input by the tax its lines
        # did not mark blocked under CGST Act s.17(5), as the bill did; the
        # blocked part went to the cost and was never credit. Netting the
        # whole tax against the bill's credit would take blocked tax off
        # credit that never held it.
        for head in ("cgst", "sgst", "igst"):
            acc[head] += sign * _creditable(n, head)
        acc["blocked"] += sign * _blocked(n)


def _note_adjustments(db, firm_id: str, client_id: Optional[str]) -> dict:
    """bill id -> the §34 movement on it, in total and per tax head.

    ONE READ PER NOTE TABLE, not one per bill: the Rule 37 report already walks
    every live bill, and CLAUDE.md's reporting rule is that what crosses the
    wire is proportional to the ANSWER. A per-bill lookup would be a round trip
    each, from Singapore to Mumbai, for a report a CA opens once a month.

    THE TWO TABLE NAMES ARE WRITTEN OUT, not looped over a tuple of them. A
    `db.table(name)` with a variable is invisible to
    tests/test_backend_columns_exist_pg.py, which checks every select list
    against the real schema — the first draft of this cost that guard one more
    blind spot, and a blind spot on a select feeding a statutory reversal is the
    wrong place to spend the budget. Two literal blocks, both checked.
    """
    out: dict = {}

    def debit_notes():
        q = (db.table("debit_notes")
             .select("id, purchase_bill_id, total_paise, cgst_paise, "
                     "sgst_paise, igst_paise, status, deleted_at, "
                     "ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, "
                     "ineligible_itc_igst_paise")
             .eq("firm_id", firm_id))
        return q.eq("client_id", client_id) if client_id else q

    def purchase_credit_notes():
        q = (db.table("purchase_credit_notes")
             .select("id, purchase_bill_id, total_paise, cgst_paise, "
                     "sgst_paise, igst_paise, status, deleted_at, "
                     "ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, "
                     "ineligible_itc_igst_paise")
             .eq("firm_id", firm_id))
        return q.eq("client_id", client_id) if client_id else q

    _fold_notes(fetch_all(debit_notes, label="rule37.debit_notes"), -1, out)
    _fold_notes(fetch_all(purchase_credit_notes, label="rule37.purchase_credit_notes"), +1, out)
    return out


def _filing_frequencies(db, firm_id: str, client_ids: set) -> dict:
    """Each client's recorded GSTR-3B frequency ('monthly' or 'quarterly'), for the reversal return's due date."""
    if not client_ids:
        return {}
    rows = (db.table("clients").select("id, gst_filing_frequency").eq("firm_id", firm_id)
            .in_("id", sorted(client_ids)).execute().data) or []
    return {r.get("id"): r.get("gst_filing_frequency") for r in rows}


def _from_reversal_due_date(reversal_paise: int, bill_date, today, frequency: Optional[str]) -> dict:
    """Section 50(1) from the day after the due date of the GSTR-3B Rule 37(1) puts the reversal in, to `today`: nil where that
    date has not passed (POST-A-726 (8), POST-A-728 (3)). Worked out for a monthly filer only: a quarterly filer's reversal
    return and its due date are not settled here (POST-A-726 (9)), and an unrecorded frequency is not guessed."""
    if frequency != "monthly":
        return {"interest_paise": None, "days": None,
                "basis": ("Not worked out: this client's GSTR-3B frequency is "
                          + ("quarterly, and which quarterly return takes the reversal is not settled here."
                             if frequency == "quarterly" else "not recorded. Record it on the client."))}
    period = reversal_period(bill_date)
    # The interest's own clock: an extension moves it only where its notification says so (dates_in_force).
    due = dates_in_force.gstr3b(int(period[2:]), int(period[:2]), clock=CLOCK_INTEREST)
    return late_filing.interest_on_rule_37_reversal(
        reversal_paise=reversal_paise, from_date=due, to_date=today,
        clock=f"{late_filing.RULE_37_FROM_REVERSAL_DUE_DATE} (the GSTR-3B for {period[:2]}/{period[2:]}, due {day_text(due)})",
    ).as_dict()


#: Said only where it bites: the working runs on the whole reversal and cannot know the day the part already given back was paid.
INTEREST_IS_ON_THE_WHOLE = (
    "Credit on one or more of these bills has been given back already. The interest shown is still worked on the whole of the bill's "
    "reversal to the date above; for the part given back, it stopped on the day the return that declared it was filed.")


def _say_what_is_reversed_already(db, firm_id: str, items: list[dict]) -> None:
    """Each bill's reversal less what the register carries for it, head by head."""
    done = itc_register_service.reversed_by_bill(db, firm_id, [str(i["bill_id"]) for i in items if i.get("bill_id")]) if items else {}
    for i in items:
        heads = done.get(str(i["bill_id"])) or {}
        i["already_reversed_paise"] = sum(max(0, v) for v in heads.values())
        i["left_to_reverse_paise"] = sum(max(0, i["reversal"][f"{h}_paise"] - max(0, heads.get(f"{h}_paise", 0)))
                                         for h in ("igst", "cgst", "sgst"))


#: The day GST began: no purchase before it carries this credit.
GST_BEGAN = "2017-07-01"


def _settled_by_journal_note(db, firm_id: str, client_id: Optional[str], as_at: date) -> Optional[str]:
    """Rule 37 asks whether the supplier was PAID, and a bill a manual journal settled reads as paid here (POST-B-186). Asked of one client."""
    count = len(journal_party_service.bills_settled_by_journal(db, firm_id, client_id, as_at.isoformat())) if client_id else 0
    if not count:
        return None
    return (f"{count} bill{' was' if count == 1 else 's were'} settled wholly or partly by a manual journal, and this report counts what it settled as paid. Where the sum was "
            "written off or given up and not paid, its credit is still to be reversed: check those entries.")


def _shared_out_note(db, firm_id: str, client_id: Optional[str], registrations_named: list[str]) -> Optional[str]:
    """Bills an Input Service Distributor received, asked of one client (POST-B-102). `registrations_named` is the registration each bill of the report names, where it names one."""
    if not client_id or not registrations_named:
        return None
    theirs = set(client_gst_registration_service.distributors_of(db, firm_id, client_id))
    count = sum(1 for gstin in registrations_named if gstin in theirs)
    return isd.each_gives_back_its_own(count) if count else None


def _old_books_note(db, firm_id: str, client_id: Optional[str], as_at: date) -> Optional[str]:
    """The purchases of the client's old books that are past the 180 days (POST-A-945). Asked of one client; the firm's own list reads every client's bills."""
    last_day = as_at - timedelta(days=RULE37_DAYS + 1)
    return None if not client_id else carried_over_voucher_service.bills_left_out(
        db, firm_id, client_id, GST_BEGAN, last_day.isoformat(), "Whether the supplier was paid within 180 days is not worked out for them here: take a reversal still owed on one from the "
        "old books.")


def rule37_report(db, firm_id: str, client_id: Optional[str] = None,
                  as_of: Optional[str] = None) -> dict:
    """Bills past the 180-day mark with credit still to reverse.

    `as_of` lets the CA ask the question as at a period end rather than today,
    which is how they will actually use it — the reversal belongs in a specific
    return, not in whatever month they happen to open the screen.
    """
    today = parse_iso(as_of) or ist_today()
    rows = _all_bills(db, firm_id, client_id)
    notes = _note_adjustments(db, firm_id, client_id)
    frequencies = _filing_frequencies(db, firm_id, {r.get("client_id") for r in rows if r.get("client_id")})

    items: list[dict] = []
    received_under: list[str] = []
    totals = {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "total_paise": 0}

    for r in rows:
        # 180 days "from the date of issue of invoice by the supplier" (section 16(2), the second proviso): the invoice's own day, on a bill that came late too.
        bill_date = parse_iso(supplier_date.document_day(r))
        if not bill_date or not is_overdue(bill_date, today):
            continue
        # `debited_paise` / `credit_note_paise` are what the BILL row records
        # was noted against it; the per-head tax is only on the notes. Both are
        # read, and they answer different halves of the same proportion.
        n = notes.get(r.get("id")) or {"cgst": 0, "sgst": 0, "igst": 0,
                                       "blocked": 0}
        reversal = reversal_for_bill(
            total_paise=int(r.get("total_paise") or 0),
            paid_paise=int(r.get("paid_paise") or 0),
            tds_paise=int(r.get("tds_paise") or 0),
            # The bill's CREDITABLE tax per head (POST-A-463): Rule 37(1)
            # reverses the credit availed, and tax the bill's lines marked
            # blocked under s.17(5) was posted to the cost, never availed.
            cgst_paise=_creditable(r, "cgst"),
            sgst_paise=_creditable(r, "sgst"),
            igst_paise=_creditable(r, "igst"),
            debited_paise=int(r.get("debited_paise") or 0),
            credit_note_paise=int(r.get("credit_note_paise") or 0),
            debit_note_cgst_paise=max(0, -n["cgst"]),
            debit_note_sgst_paise=max(0, -n["sgst"]),
            debit_note_igst_paise=max(0, -n["igst"]),
            credit_note_cgst_paise=max(0, n["cgst"]),
            credit_note_sgst_paise=max(0, n["sgst"]),
            credit_note_igst_paise=max(0, n["igst"]),
        )
        # Overdue but settled, or overdue with no credit on it, is not a finding.
        # Reporting those would bury the ones that matter.
        if reversal["total_paise"] <= 0:
            continue

        if r.get("registration_gstin"):
            received_under.append(str(r["registration_gstin"]).strip().upper())
        items.append({
            "bill_id": r.get("id"),
            "bill_no": r.get("bill_no"),
            "bill_date": supplier_date.document_day(r),
            "vendor_id": r.get("vendor_id"),
            "status": r.get("status"),
            "total_paise": int(r.get("total_paise") or 0),
            "paid_paise": int(r.get("paid_paise") or 0),
            "tds_paise": int(r.get("tds_paise") or 0),
            "debited_paise": int(r.get("debited_paise") or 0),
            "credit_note_paise": int(r.get("credit_note_paise") or 0),
            # The tax on this supply blocked under s.17(5), net of the
            # notes' blocked tax: never availed, so never reversed. Shown so
            # a reversal smaller than the bill's tax says why.
            "blocked_itc_paise": max(0, _blocked(r) + n["blocked"]),
            # The value of the supply AS IT NOW STANDS, which is what the
            # proportion runs on. Shown because a CA reading "₹59,000 unpaid"
            # against a ₹1,18,000 bill needs to see why.
            "supply_value_paise": reversal["supply_value_paise"],
            "unpaid_paise": reversal["unpaid_paise"],
            "days_outstanding": days_outstanding(bill_date, today),
            "payment_due_by": payment_due_by(bill_date).isoformat(),
            # Which GSTR-3B this belongs in — Rule 37(1) says the period AFTER
            # the one the 180 days expired in, which is not obvious from the
            # dates and is the usual thing to get wrong.
            "reverse_in_period": reversal_period(bill_date),
            "reversal": {k: v for k, v in reversal.items()
                         if k not in ("unpaid_paise", "supply_value_paise")},
            # WHAT BEING LATE COSTS (GST-28). Rule 37(1) requires the credit to
            # be paid back "along with interest payable thereon under section
            # 50", and the report used to state the reversal and stop there —
            # so a CA reading it saw the tax and not the charge that has been
            # running since.
            #
            # TWO figures, because the rule no longer says which. Both are
            # §50(1) at 18% on the same base; only the window differs, and the
            # caveat beside them names the substitution that removed the
            # answer. Showing one silently would over- or under-state a sum the
            # client pays over.
            "interest": {
                "from_invoice_date": late_filing.interest_on_rule_37_reversal(
                    reversal_paise=reversal["total_paise"],
                    from_date=bill_date, to_date=today,
                    clock=late_filing.RULE_37_FROM_INVOICE_DATE,
                ).as_dict(),
                "from_reversal_due_date": _from_reversal_due_date(
                    reversal["total_paise"], bill_date, today, frequencies.get(r.get("client_id"))),
            },
        })
        for head in totals:
            totals[head] += reversal[head]

    _say_what_is_reversed_already(db, firm_id, items)

    # Longest overdue first: that is the one accruing the most §50 interest and
    # the one the CA wants to see without scrolling.
    items.sort(key=lambda i: (-i["days_outstanding"], str(i["bill_no"] or "")))

    return {
        "as_of": today.isoformat(),
        "rule": "CGST Act §16(2) second proviso; CGST Rule 37",
        "bills": items,
        "bill_count": len(items),
        "totals": totals,
        # Summed over the same bills, so a CA can see the whole exposure
        # without adding a column up. Both readings, same as each row.
        "interest_totals": {
            "from_invoice_date_paise": sum(
                i["interest"]["from_invoice_date"]["interest_paise"] for i in items),
            # None where any bill's figure could not be worked out: a total over
            # some of the bills is not the total.
            "from_reversal_due_date_paise": (
                None if any(i["interest"]["from_reversal_due_date"]["interest_paise"] is None for i in items)
                else sum(i["interest"]["from_reversal_due_date"]["interest_paise"] for i in items)),
        },
        # What the register already carries on these bills, and what is left (POST-B-101).
        "already_reversed_paise": sum(i["already_reversed_paise"] for i in items),
        "left_to_reverse_paise": sum(i["left_to_reverse_paise"] for i in items),
        "interest_caveats": [late_filing.RULE_37_CLOCK_NOT_STATED,
                             *([INTEREST_IS_ON_THE_WHOLE] if any(i["already_reversed_paise"] > 0 for i in items) else [])],
        # CA REVIEW REQUIRED — this reports what the rule requires; it posts
        # nothing and files nothing.
        "ca_review_required": True,
        "old_books_note": _old_books_note(db, firm_id, client_id, today),
        "settled_by_journal_note": _settled_by_journal_note(db, firm_id, client_id, today),
        "shared_out_note": _shared_out_note(db, firm_id, client_id, received_under),
    }

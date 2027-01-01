"""
Which invoices owe an IRN and have none, and how long is left (GST-20).

WHAT WAS MISSING

    `irn_scope.assess` decides, invoice by invoice, whether CGST Rule 48(4)
    reaches a supply — but only for the invoice somebody has open. Nothing in the
    product listed, across a client or a practice, the in-scope invoices that
    have no recorded IRN. That matters more than most omissions because of
    Rule 48(5): an invoice Rule 48(4) reaches, issued without an IRN, "shall not
    be treated as an invoice" — so the RECIPIENT's input tax credit goes with it,
    and the supplier finds out when a customer asks why their credit is gone.

    The router's own header (`routers/einvoice.py`) records the second half: for
    a taxpayer whose aggregate turnover is ₹10 crore or more, the IRP refuses to
    REGISTER an invoice more than thirty days old (from 01-04-2025). Past that
    the IRN cannot simply be obtained, so a clock matters as much as a list.

WHAT THIS DOES

    It applies `irn_scope.assess` (WHO owes an IRN — never re-derived here) to a
    set of invoices, drops the ones that already carry a live IRN, and for each of
    the rest says where it stands against the IRP's reporting window. It reports.
    It mints no IRN, reaches no portal and files nothing: an IRN is obtained on
    the IRP by a human and RECORDED afterwards (`routers/einvoice.py`).
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.

THE REPORTING WINDOW IS NOT RULE 48(4) AND IS KEPT APART FROM IT

    Rule 48(4) says which supplies need an IRN, at ₹5 crore and over. The thirty
    days is the IRP's own validation, for ₹10 crore and over — a different
    threshold from a different instrument. So an in-scope invoice of a ₹7 crore
    client OWES an IRN and has NO reporting clock: it is listed, with
    `no_reporting_limit`, rather than dropped (it still has no IRN and Rule 48(5)
    still bites) and rather than given a deadline nobody imposes.

    Four states, and none stands in for another:

        within_window        days left, counted to the day the IRP stops accepting
        last_day             today is the last day
        past_window          the IRP will refuse it; what a CA does next is theirs
        no_reporting_limit   below the ₹10 crore floor; owed, but no clock
        not_known            the turnover (or the date) is unrecorded, so whether
                             the clock runs is not known and none is shown

    An unrecorded turnover is never read as "below the floor": that would hide a
    clock from exactly the client nobody has looked at. Nor is it read as above it
    (POST-A-998; until then the clock was shown and marked assumed): the document
    stays on the list as a question, and says what to record.

DAYS, COUNTED AS GSTN'S OWN EXAMPLE COUNTS THEM

    GSTN's advisory of 05-11-2024 (www.gst.gov.in, news 543) gives the count in
    an example: "if an invoice is dated 1st April 2025, it cannot be reported
    after 30th April 2025". So an invoice dated on day D can be reported up to
    and including D + 29, and `deadline = D + (REPORTING_WINDOW_DAYS - 1)`:
    a 28-day-old invoice has one day left, a 29-day-old one is on its LAST day,
    a 30-day-old one is past. Until 30-11-2026 this read "D + 30" from a
    secondary note and told a CA an invoice was on its last day when the IRP
    was already refusing it.

GRADING. The thirty days, the ₹10 crore floor ("AATO of 10 crores and above")
    and the 01-04-2025 start were read on 30-11-2026 from that advisory, which
    is GSTN's own text: the limit is an IRP validation and no notification
    carries it. `VERIFIED` is True for those three. They stay NAMED CONSTANTS,
    never inline figures, and `tests/test_the_invoices_that_owe_an_irn_and_have_none_are_listed.py`
    pins each so a later change (the advisory says "as of now" of the floor)
    is deliberate. The turnover that decides
    whether the floor is met is the HIGHEST recorded across `irn_scope`'s own
    qualifying years — the same figure the Rule 48(4) limb uses. Which AATO the
    portal reads is not in the advisory, and every answer says so.

WHAT IT DOES NOT COVER, said on every answer
    * Credit and debit notes ARE covered since migration 860 let a record name one
      (`assess_note`, POST-A-067). A note with no GST against a taxed invoice is
      listed and said, because whether it is a section 34 note is the CA's answer.
    * The first proviso's exempted classes — `irn_scope.EXEMPTED_CLASSES`, which
      it names. Nothing records which class a client is in.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Optional

from domain.gst import irn_cancellation, irn_scope, treatment as _treatment

#: The window's three figures were read from GSTN's advisory of 05-11-2024: see the header.
VERIFIED = True

#: The IRP refuses to register an invoice older than this (advisory of 05-11-2024).
REPORTING_WINDOW_DAYS = 30

#: The window has been enforced from this date (advisory of 05-11-2024).
WINDOW_IN_FORCE_FROM = "2025-04-01"

#: It binds a taxpayer whose aggregate turnover is at or above this — ₹10 crore.
#: Deliberately its own constant and NOT `irn_scope.THRESHOLDS`: Rule 48(4)'s
#: ₹5 crore and the IRP's ₹10 crore are different instruments. Read from the
#: advisory of 05-11-2024: "taxpayers with an AATO of 10 crores and above".
WINDOW_TURNOVER_FLOOR_PAISE = 10_00_00_000_00

#: How far back the worklist looks unless asked for more. An unbounded look-back
#: is a read proportional to the ledger; and an invoice that lapsed years ago is
#: past any action this list could prompt. `since` widens it and the answer
#: always says what it covered.
DEFAULT_LOOKBACK_DAYS = 120

WITHIN_WINDOW = "within_window"
LAST_DAY = "last_day"
PAST_WINDOW = "past_window"
NO_REPORTING_LIMIT = "no_reporting_limit"
NOT_IN_FORCE = "not_in_force"
NOT_KNOWN = "not_known"

IRN_NONE = "none"
IRN_RECORD_PREPARED = "record_prepared_not_generated"
IRN_CANCELLED = "irn_cancelled"

WINDOW_SOURCE = (
    "The thirty-day limit, its ₹10 crore floor and its 01-04-2025 start are read "
    "from GSTN's advisory of 5 November 2024, which counts the days with an "
    "example: an invoice dated 1 April cannot be reported after 30 April. The "
    "IRP is authoritative and the advisory says the floor applies 'as of now', "
    "so check the portal for an invoice near its last day."
)
WINDOW_TURNOVER_BASIS = (
    "Whether the ₹10 crore floor is met is judged on the highest aggregate "
    "turnover recorded for the client across the years Rule 48(4) reads on — "
    "the same figure that decides whether an IRN is owed at all. Which AATO the "
    "IRP itself reads for the limit could not be confirmed."
)
NOTES_ARE_LISTED = (
    "Credit and debit notes to a registered customer or for an export are listed "
    "beside the invoices: the same Notification covers invoices and the other "
    "prescribed documents, and the thirty days reach them (GSTN advisory 543)."
)
NOTE_WITHOUT_TAX = (
    "This note carries no GST against an invoice that did. Look at whether it is "
    "a section 34 note before you obtain an IRN for it."
)
PAST_WINDOW_IS_NOT_OURS_TO_DECIDE = (
    "Past the window the IRP will refuse the invoice, and Rule 48(5) then treats "
    "it as no invoice at all. What to do about that — cancel and reissue, or "
    "seek relief — is a decision for the CA; this product does not take it."
)
UNKNOWN_TURNOVER_WINDOW = (
    "No aggregate turnover is recorded for this client, so whether the IRP's "
    "thirty-day limit binds is not known and no clock is shown. Record it on the "
    "client's GST settings."
)


def _iso(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def reporting_window(invoice_date: str, highest_aato_paise: Optional[int],
                     as_at: date) -> dict:
    """Where this invoice stands against the IRP's reporting window.

    `highest_aato_paise` is None where nobody has recorded one, which is a
    THIRD state and never 0: 0 is a client who turned over nothing and is below
    the floor; None is nobody having said, and has no clock until somebody does.
    """
    issued = _iso(invoice_date)
    base = {
        "days": REPORTING_WINDOW_DAYS,
        "floor_paise": WINDOW_TURNOVER_FLOOR_PAISE,
        "in_force_from": WINDOW_IN_FORCE_FROM,
        "deadline": None, "days_left": None,
        "applies": None, "status": NO_REPORTING_LIMIT,
    }
    if highest_aato_paise is None:
        base["status"] = NOT_KNOWN
        return base
    applies = int(highest_aato_paise) >= WINDOW_TURNOVER_FLOOR_PAISE
    base["applies"] = applies
    if not applies:
        return base                       # owed, with no clock
    if issued is None:
        # An invoice with no usable date cannot be run against a clock, and
        # inventing one would be the failure this module exists to stop.
        base["status"] = NOT_KNOWN
        return base

    in_force = _iso(WINDOW_IN_FORCE_FROM)
    if in_force and as_at < in_force:
        base["status"] = NOT_IN_FORCE
        return base
    # The last day the IRP accepts it: D + 29 for a thirty-day window, as the
    # advisory's own example counts (dated 1 April, not after 30 April).
    deadline = issued + timedelta(days=REPORTING_WINDOW_DAYS - 1)
    left = (deadline - as_at).days
    base["deadline"] = deadline.isoformat()
    base["days_left"] = left
    base["status"] = (PAST_WINDOW if left < 0
                      else LAST_DAY if left == 0 else WITHIN_WINDOW)
    return base


def irn_state(records: Iterable[dict]) -> Optional[str]:
    """What the e-invoice records matched to ONE invoice say — None if it has a
    live IRN, otherwise which kind of "no IRN" this is.

    A LIVE IRN is a `generated` record that carries one. A `cancelled` record that
    carried one is a document the portal will never take again (POST-A-932), so the
    CA needs to know it is that case and not a never-attempted one; a record
    cancelled before it carried an IRN is not. A `draft` record is a prepared record
    with nothing obtained from the portal.
    """
    rows = list(records or [])
    for r in rows:
        if str(r.get("status") or "").lower() == "generated" and str(r.get("irn") or "").strip():
            return None
    if irn_cancellation.cancelled_irn(rows):
        return IRN_CANCELLED
    if any(str(r.get("status") or "").lower() != "cancelled" for r in rows):
        return IRN_RECORD_PREPARED
    return IRN_NONE


def assess_invoice(inv: dict, records: Iterable[dict],
                   highest_aato_paise: Optional[int],
                   as_at: date) -> Optional[dict]:
    """One worklist row, or None where the invoice is not on the list.

    Not on the list: Rule 48(4) does not reach it (asked of `irn_scope`, whose
    supply limb short-circuits first, so a B2C invoice never even reaches the
    turnover), or it already carries a live IRN.
    """
    kind = _treatment.treatment_for_invoice(
        supply_type=inv.get("supply_type"),
        invoice_type=inv.get("invoice_type"),
        igst_paise=int(inv.get("igst_paise") or 0),
    )
    scope = irn_scope.assess(
        treatment=kind,
        recipient_gstin=(inv.get("customers") or {}).get("gstin"),
        invoice_date=str(inv.get("invoice_date") or ""),
        highest_aato_paise=highest_aato_paise,
    )
    if scope.verdict == "not_required":
        return None
    state = irn_state(records)
    if state is None:
        return None
    window = reporting_window(str(inv.get("invoice_date") or ""),
                              highest_aato_paise, as_at)
    return {
        "invoice_id": inv.get("id"),
        "client_id": inv.get("client_id"),
        "invoice_no": inv.get("invoice_no"),
        "invoice_date": str(inv.get("invoice_date") or "")[:10],
        "customer_name": (inv.get("customers") or {}).get("name"),
        "total_paise": int(inv.get("total_paise") or 0),
        "treatment": kind,
        "irn_state": state,
        "why_in_scope": scope.supply_reason,
        "owes_an_irn": True if scope.verdict == "required" else None,
        "turnover_unknown": bool(scope.turnover_unknown),
        "window": window,
        # `irn_scope`'s own gap sentences. Carried so the caller can say each
        # ONCE rather than per row, and never worded again here.
        "scope_gaps": list(scope.gaps),
    }


def assess_self_invoice(doc: dict, records: Iterable[dict], highest_aato_paise: Optional[int],
                        as_at: date) -> Optional[dict]:
    """One worklist row for an s.31(3)(f) self-invoice, or None where it is not on the list (POST-A-711).

    `doc` is an `rcm_documents` row of kind self_invoice with its vendor under "vendors" (name, residential_status) and its
    amounts. Not on the list: Rule 48(4) does not reach it yet (`irn_scope.assess_self_invoice`, by its date), or it carries a
    live IRN. The IRP's thirty days reach it as they reach any document an IRN is generated for (GSTN advisory 543, para 3:
    "all document types (Invoices/Credit Notes/Debit Notes) for which an IRN is to be generated"), so the window is the same one.
    The row has the invoice row's shape, so one list shows both, with `document_kind` and the supplier named instead of a
    customer."""
    vendor = doc.get("vendors") or {}
    irp_type, type_gap = irn_scope.self_invoice_irp_type(vendor.get("residential_status"))
    day = str(doc.get("document_date") or "")[:10]
    scope = irn_scope.assess_self_invoice(document_date=day, irp_type=irp_type, highest_aato_paise=highest_aato_paise)
    if scope.verdict == "not_required":
        return None
    state = irn_state(records)
    if state is None:
        return None
    total = sum(int(doc.get(k) or 0) for k in ("taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "cess_paise"))
    return {
        "invoice_id": None,
        "rcm_document_id": doc.get("id"),
        "document_kind": "self_invoice",
        "irp_supply_type": irp_type,
        "client_id": doc.get("client_id"),
        "invoice_no": doc.get("document_no"),
        "invoice_date": day,
        "customer_name": None,
        "supplier_name": vendor.get("name"),
        "total_paise": total,
        "treatment": None,
        "irn_state": state,
        "why_in_scope": scope.supply_reason,
        "owes_an_irn": True if scope.verdict == "required" else None,
        "turnover_unknown": bool(scope.turnover_unknown),
        "window": reporting_window(day, highest_aato_paise, as_at),
        "scope_gaps": list(scope.gaps) + ([type_gap] if type_gap else []),
    }


def assess_note(note: dict, records: Iterable[dict], highest_aato_paise: Optional[int],
                as_at: date, *, kind: str) -> Optional[dict]:
    """One worklist row for a credit or debit note to a customer, or None where it is not on the list (POST-A-067).

    Notification 13/2020-Central Tax has a notified person prepare "invoice and other prescribed documents" through the IRP, whose
    document types are INV, CRN and DBN, so a note is asked the invoice's own question: is it to a registered person or for an
    export, and is the client above the limit on the note's date? What the supply IS comes from the invoice the note is against
    (its supply type and invoice type under "sales_invoices"), because a note declares nothing of its own; the IGST is the note's.

    `kind` is "credit_note" or "debit_note". `note` carries its number and date under `number` and `day`, its customer under
    "customers" and the invoice it is against under "sales_invoices" (absent where it names none). A note with no GST against an
    invoice that charged some is LISTED and said (`NOTE_WITHOUT_TAX`): whether it is a section 34 note is the CA's to answer."""
    against = note.get("sales_invoices") or {}
    treatment = _treatment.treatment_for_invoice(
        supply_type=against.get("supply_type"), invoice_type=against.get("invoice_type"), igst_paise=int(note.get("igst_paise") or 0))
    day = str(note.get("day") or "")[:10]
    scope = irn_scope.assess(treatment=treatment, recipient_gstin=(note.get("customers") or {}).get("gstin"),
                             invoice_date=day, highest_aato_paise=highest_aato_paise)
    if scope.verdict == "not_required":
        return None
    state = irn_state(records)
    if state is None:
        return None
    no_tax = not _tax(note) and _tax(against) > 0
    return {
        "invoice_id": None,
        "note_id": note.get("id"),
        "document_kind": kind,
        "client_id": note.get("client_id"),
        "invoice_no": note.get("number"),
        "invoice_date": day,
        "against_invoice_no": against.get("invoice_no"),
        "customer_name": (note.get("customers") or {}).get("name"),
        "total_paise": int(note.get("total_paise") or 0),
        "treatment": treatment,
        "irn_state": state,
        "why_in_scope": scope.supply_reason,
        "owes_an_irn": True if scope.verdict == "required" else None,
        "turnover_unknown": bool(scope.turnover_unknown),
        "window": reporting_window(day, highest_aato_paise, as_at),
        "note": NOTE_WITHOUT_TAX if no_tax else None,
        "scope_gaps": list(scope.gaps),
    }


def _tax(row: dict) -> int:
    return sum(int(row.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise"))


#: Most urgent first within an equal date: a lapsed invoice is the one nothing
#: can be done about by waiting, so it sorts with the rest by AGE, not apart.
def sort_oldest_first(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (r.get("invoice_date") or "",
                                       str(r.get("invoice_no") or "")))


def counts(rows: list[dict]) -> dict:
    out = {WITHIN_WINDOW: 0, LAST_DAY: 0, PAST_WINDOW: 0, NO_REPORTING_LIMIT: 0,
           NOT_IN_FORCE: 0, NOT_KNOWN: 0, "total": len(rows)}
    for r in rows:
        out[r["window"]["status"]] += 1
    return out

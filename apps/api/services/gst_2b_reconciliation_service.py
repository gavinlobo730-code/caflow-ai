"""
GSTR-2B reconciliation — read the books here, persist the answer (GST-04, PUR-11).

WHAT THIS REPLACES
    Two things that both looked like a reconciliation and were not.

    1. `POST /gst-workspace/gstr2b/upload` took the BOOKS side out of the same
       pasted JSON — `raw.get("book_invoices", [])` — and looked for
       `data.docDetails[]` keyed on `sgstin`, neither of which appears in a
       real GSTR-2B. So a CA who pasted a genuine download got "Matched 0,
       Mismatched 0, Missing 0": a clean result produced by comparing nothing
       against nothing.

    2. `/gst/reconciliation` matched in the BROWSER, over a purchase register
       the CA had to export from this product and upload back into it, and
       persisted nothing. Reopening it next month started from zero, and there
       was no way to see from the Purchases tab that a bill was unmatched.

    Nothing anywhere INSERTed into `gstr2a_records`, so every GSTR-3B ever
    computed printed `gstr2a_record_count: 0` in its Rule 36(4) working.

WHAT IT DOES INSTEAD
    Parses the real envelope (domain/gst/gstr2b), reads `purchase_bills` for
    the period SERVER-SIDE, matches with domain/gst/itc_matching, and writes one
    `gstr2a_records` row per portal document carrying its match, its `itcavl`
    flag and the bill it matched. The answer survives a refresh, and the
    Purchases tab can ask a bill whether the supplier filed it.

WHAT IS DELIBERATELY NOT AUTOMATIC
    Nothing is posted, no credit is claimed, and no return is changed. This
    reports; the CA decides. §16(2)(aa) makes the credit turn on what 2B says,
    and a piece of software that quietly reduced a client's claimed ITC because
    a supplier was late would be acting on a judgement that is not its to make.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional, Sequence

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.accounting import opening_documents as _opening
from domain.gst import draft_bill_from_2b, gstr2b_intake, itc_probable
from domain.gst.gstr2b_routing import Holder, normalise as _normalise_gstin
from services import carried_over_voucher_service, gst_registration_scope
from services import supplier_dated_bills
from domain.gst.gstr2b import GSTR2BFile, parse_gstr2b, table_3_totals
from domain.purchases import supplier_date
from domain.gst.itc_matching import (
    BookBill, PortalDocument, Reconciliation, defaulters, reconcile,
)

_logger = logging.getLogger("caflow.gst_2b_reconciliation")

#: A bill is on the books once it has been received. A draft is not a document
#: the supplier could have filed against, and a cancelled one is not a claim.
#: The same set gst_return_service uses for Table 4(A).
BILL_ON_THE_BOOKS = ("received", "partially_paid", "paid")


def _period_bounds(period: str) -> tuple[str, str]:
    """'MMYYYY' → (first_iso, last_iso). Deliberately a duplicate of
    gst_return_service._period_bounds rather than an import: this module must
    not drag the whole return engine in to get a date pair."""
    import calendar
    if len(period) != 6 or not period.isdigit():
        raise ValueError("period must be MMYYYY, e.g. 042025")
    mm, yyyy = int(period[:2]), int(period[2:])
    if not 1 <= mm <= 12:
        raise ValueError("period month must be 01-12")
    last = calendar.monthrange(yyyy, mm)[1]
    return f"{yyyy:04d}-{mm:02d}-01", f"{yyyy:04d}-{mm:02d}-{last:02d}"


def read_book_bills(db, firm_id: str, client_id: str, period: str) -> list[BookBill]:
    """The client's purchase bills for the period, with their supplier GSTIN.

    THE GSTIN IS ON THE VENDOR, not the bill, so it is joined here. A bill whose
    vendor has no GSTIN recorded cannot be matched to a portal document at all —
    it is kept, with an empty GSTIN, so it surfaces as missing_in_2b rather than
    disappearing. Dropping it would hide a bill from the one report that exists
    to find unfiled ones.
    """
    start, end = _period_bounds(period)
    # AN OPENING BILL HAS NO 2B COUNTERPART AND NEVER WILL (ACC-14, migration
    # 391). It was received in the system the client migrated from, so the
    # portal's 2B for this period says nothing about it — leaving it in would
    # report it as "missing in 2B" every month and send the CA to chase a
    # supplier about a bill from before the engagement started.
    # `is_opening` is in the projection on purpose: the filter reads the key off
    # the row, so a select that omitted it would quietly match nothing.
    # BY THE DAY ON THE SUPPLIER'S INVOICE (POST-A-964): a bill that came late is
    # in the books of a later month, and the supplier reported it in the month
    # of its invoice, whose 2B is the one that carries it.
    rows = _opening.without_carried_over(supplier_dated_bills.read(
        lambda: db.table("purchase_bills")
            .select("id, vendor_id, bill_no, bill_date, supplier_invoice_date, taxable_amount_paise, "
                    "igst_paise, cgst_paise, sgst_paise, status, is_opening, registration_gstin")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(BILL_ON_THE_BOOKS))
            .is_("deleted_at", "null"),
        start, end, label="gstr2b.book_bills"))

    # THE BILLS OF THE REGISTRATION THE 2B IS FOR (POST-B-091): a 2B lists what suppliers reported to one GSTIN, so it is matched
    # against the bills received under that GSTIN (the scope `reconcile_2b` opens); with no scope open, every bill, as before.
    rows = gst_registration_scope.keep(rows)
    vendor_ids = sorted({r.get("vendor_id") for r in rows if r.get("vendor_id")})
    gstins: dict[str, str] = {}
    names: dict[str, str] = {}
    for i in range(0, len(vendor_ids), 200):
        got = (db.table("vendors").select("id, gstin, name")
               .eq("firm_id", firm_id).in_("id", vendor_ids[i:i + 200])
               .execute().data) or []
        gstins.update({v["id"]: (v.get("gstin") or "").strip().upper() for v in got})
        names.update({v["id"]: (v.get("name") or "").strip() for v in got})

    return [
        BookBill(
            bill_id=str(r["id"]),
            supplier_gstin=gstins.get(r.get("vendor_id"), ""),
            supplier_name=names.get(r.get("vendor_id"), ""),
            bill_no=r.get("bill_no") or "",
            bill_date=supplier_date.document_day(r),
            taxable_paise=int(r.get("taxable_amount_paise") or 0),
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
        )
        for r in rows
    ]


def _portal_documents(parsed: GSTR2BFile) -> list[PortalDocument]:
    return [
        PortalDocument(
            section=d.section,
            document_type=d.document_type,
            supplier_gstin=d.supplier_gstin,
            supplier_name=d.supplier_name,
            document_number=d.document_number,
            document_date=d.document_date,
            taxable_paise=d.taxable_value_paise,
            igst_paise=d.igst_paise,
            cgst_paise=d.cgst_paise,
            sgst_paise=d.sgst_paise,
            cess_paise=d.cess_paise,
            itc_available=d.itc_available,
        )
        for d in parsed.documents
    ]


def _record_rows(firm_id: str, client_id: str, period: str,
                 parsed: GSTR2BFile, rec: Reconciliation) -> list[dict]:
    """One gstr2a_records row per PORTAL document.

    Per portal document and not per match: the table is the portal's side of
    the reconciliation, and a bill the supplier never filed has no document to
    be a row of. `missing_in_2b` lives on the bill instead, and the screen and
    the defaulter list read it off the reconciliation.
    """
    # The document type is in the key: `cdnr` carries credit notes and debit notes, and a supplier numbers the two series on their own.
    by_number: dict[tuple[str, str, str, str], object] = {}
    for m in rec.matches:
        if m.document is not None:
            by_number[(m.document.section, m.document.document_type, m.document.supplier_gstin,
                       m.document.document_number)] = m

    now = datetime.now(timezone.utc).isoformat()
    rows = []
    for d in parsed.documents:
        m = by_number.get((d.section, d.document_type, d.supplier_gstin, d.document_number))
        rows.append({
            "firm_id": firm_id,
            "client_id": client_id,
            "return_period": period,
            "section": d.section,
            "document_type": d.document_type,
            "supplier_gstin": d.supplier_gstin,
            "supplier_name": d.supplier_name,
            "supplier_trade_name": d.supplier_name,
            "invoice_number": d.document_number,
            "invoice_date": d.document_date,
            "taxable_value_paise": d.taxable_value_paise,
            "igst_paise": d.igst_paise,
            "cgst_paise": d.cgst_paise,
            "sgst_paise": d.sgst_paise,
            "cess_paise": d.cess_paise,
            "invoice_value_paise": d.invoice_value_paise,
            "itc_available": d.itc_available,
            "itc_unavailable_reason_code": d.itc_unavailable_reason_code,
            "itc_unavailable_reason": d.itc_unavailable_reason,
            "supplier_filed_on": d.supplier_filed_on,
            "is_amendment": d.is_amendment,
            "amends_document_number": d.amends_document_number,
            "source": "upload",
            "purchase_bill_id": getattr(m, "bill_id", None) if m else None,
            "match_status": getattr(m, "status", "unmatched") if m else "unmatched",
            "match_difference_paise": getattr(m, "difference_paise", 0) if m else 0,
            "reconciled_at": now,
            "updated_at": now,
        })
    return rows


def reconcile_2b(db, *, firm_id: str, client_id: str, period: str,
                 raw: object) -> dict:
    """Parse, match against the books, persist, and answer.

    Returns the whole picture rather than a count: the four buckets, the
    defaulter list, and the ITC figures §16(2)(aa) actually turns on. A summary
    of "Matched 12" is not an answer to "how much credit may I take".
    """
    parsed = parse_gstr2b(raw)

    # A FILE THAT IS NOT A 2B IS REPORTED AND NEVER PERSISTED. Writing zero rows
    # and calling it reconciled is exactly the false clean result this module
    # replaces. `docdata_seen` is the test, not `documents` — see below.
    if not parsed.docdata_seen:
        return {
            "period": period,
            "gstin": parsed.gstin,
            "return_period_in_file": parsed.return_period,
            "generated_on": parsed.generated_on,
            "sections_seen": parsed.sections_seen,
            "problems": parsed.problems,
            "persisted": False,
            "summary": None,
            "matches": [],
            "defaulters": [],
            "probable_matches": [],
        }

    # A 2B THAT PARSED AND CARRIES NO DOCUMENTS IS AN ANSWER, and it is recorded.
    # It means nobody the client bought from filed anything for the month, which
    # under §16(2)(aa) means NO input credit is available — the single most
    # consequential thing this reconciliation can discover. Treating it as "not
    # reconciled", which is what the first version did by returning early here,
    # left Rule 36(4) uncapped and let the return claim the whole book ITC.
    # A FILE FOR ANOTHER MONTH IS REFUSED, NOT WARNED ABOUT (gst-09). This used to
    # append "almost certainly not what you meant" to `problems` and carry on —
    # writing the file's documents under the TYPED period, which replaced that
    # month's reconciliation with another month's documents matched against the
    # wrong month's bills. `gstr2b_intake` is the rule; the router asks it first
    # (with the client's registrations, which only the router can fetch) and this
    # asks it again, because this is the function that WRITES and a check on one
    # door only is one caller from being no check at all. Whose GSTIN the file
    # carries is deliberately NOT asked here: it needs the client's
    # registrations, and the router has them.
    intake = gstr2b_intake.assess(parsed, typed_period=period)
    if intake.refusals:
        raise ValueError(" ".join(intake.refusals))

    with gst_registration_scope.for_gstin(db, firm_id, client_id, parsed.gstin):
        bills = read_book_bills(db, firm_id, client_id, period)
    rec = reconcile(bills, _portal_documents(parsed))
    rows = _record_rows(firm_id, client_id, period, parsed, rec)

    problems = list(parsed.problems)

    # Replace, do not accumulate. A CA re-uploads when the first download was
    # for the wrong month, and two runs of the same 2B must not double the
    # credit the Rule 36(4) working reads back.
    #
    # THE HEADER IS WRITTEN EVEN WHEN `rows` IS EMPTY, and that is the point of
    # it: it is the only record that this period was reconciled at all, and
    # everything downstream — the Rule 36(4) cap, the Purchases column, the
    # read-back — asks it rather than inferring from the presence of document
    # rows.
    _replace_period(db, firm_id=firm_id, client_id=client_id, period=period,
                    rows=rows, parsed=parsed, book_bill_count=len(bills),
                    problems=problems)

    # PROBABLE MATCHES ARE READ OFF THE RESULT AND NEVER BACK INTO IT (gst-12).
    # `reconcile` has already decided and `_record_rows` has already written:
    # the bill is `missing_in_2b`, the document is unmatched, and
    # `purchase_bill_id` is empty — so §16(2)(aa)'s per-document pass goes on
    # withholding the credit. What follows only TELLS the CA the two rows may be
    # one invoice; it is computed after the write on purpose, so nothing it
    # concludes can reach a stored row.
    probable = itc_probable.suggest(rec)

    return {
        "period": period,
        "gstin": parsed.gstin,
        "return_period_in_file": parsed.return_period,
        "generated_on": parsed.generated_on,
        "sections_seen": parsed.sections_seen,
        "problems": problems,
        "old_books_note": old_books_note(db, firm_id, client_id, period),
        "persisted": True,
        "book_bill_count": len(bills),
        "portal_document_count": len(parsed.documents),
        "summary": rec.summary(),
        "matches": [_match_json(m) for m in rec.matches],
        "defaulters": defaulters(rec),
        "probable_matches": [p.to_json() for p in probable],
    }


def _match_json(m) -> dict:
    d, b = m.document, m.bill
    return {
        "status": m.status,
        "reason": m.reason,
        "difference_paise": m.difference_paise,
        # Which of the file's sections the document came from. With the
        # document type, the supplier's GSTIN and the number it is the stored
        # row's whole natural key (uq_gstr2a_records_document), which is what
        # "create a draft bill from this document" addresses it by (gst-13).
        "section": d.section if d else None,
        "bill_id": m.bill_id,
        "bill_no": b.bill_no if b else None,
        "bill_date": b.bill_date if b else None,
        "book_taxable_paise": b.taxable_paise if b else None,
        "book_tax_paise": b.tax_paise if b else None,
        # Whether a draft purchase bill may be created from this row, and if
        # not, why — decided by `domain/gst/draft_bill_from_2b` so the screen
        # keeps no list of which kinds of document are draftable (gst-13). Only
        # a document the books have no bill for is ever offered one.
        "draft_bill_offered": bool(
            m.status == "missing_in_books" and d is not None
            and draft_bill_from_2b.refusal_for_kind(d.section, d.document_type) is None),
        "draft_bill_refusal": (
            draft_bill_from_2b.refusal_for_kind(d.section, d.document_type)
            if m.status == "missing_in_books" and d is not None else None),
        "supplier_gstin": (d.supplier_gstin if d else (b.supplier_gstin if b else "")),
        # The portal's name where there is a document, else the vendor's name from
        # the books (a bill the supplier has not filed has no document to take one
        # from), else None. Display only: the key is the GSTIN and the number.
        "supplier_name": ((d.supplier_name or None) if d else None)
                         or ((b.supplier_name or None) if b else None),
        "document_number": d.document_number if d else (b.bill_no if b else None),
        "document_date": d.document_date if d else None,
        "document_type": d.document_type if d else None,
        "portal_taxable_paise": d.taxable_paise if d else None,
        "portal_tax_paise": d.tax_paise if d else None,
        "itc_available": d.itc_available if d else None,
    }


def find_records(db, *, firm_id: str, client_id: str, period: str, section: str,
                 document_type: str, supplier_gstin: str,
                 document_number: str) -> list[dict]:
    """The stored 2B row(s) at one natural key — the address a screen names a
    document by (gst-13).

    `uq_gstr2a_records_document` makes (client, period, section, document type,
    supplier GSTIN, number) unique, so this answers 0 or 1 rows; a LIST is
    returned so a caller that meets two says so instead of silently taking the
    first. Firm- AND client-scoped: the service-role key bypasses RLS.

    The request supplies the KEY and never the figures — what a draft bill is
    built from comes off the stored row, so a caller cannot draft a bill for an
    amount the portal never carried.
    """
    return (db.table("gstr2a_records")
            .select("id, return_period, section, document_type, supplier_gstin, "
                    "supplier_name, invoice_number, invoice_date, "
                    "taxable_value_paise, igst_paise, cgst_paise, sgst_paise, "
                    "cess_paise, itc_available, itc_unavailable_reason, "
                    "purchase_bill_id, match_status")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("return_period", period).eq("section", section)
            .eq("document_type", document_type)
            .eq("supplier_gstin", supplier_gstin)
            .eq("invoice_number", document_number)
            .limit(2).execute().data) or []


def read_kept_file(db, *, firm_id: str, client_id: str, period: str) -> Optional[dict]:
    """The GSTR-2B file the CA uploaded for this period, as parsed JSON.

    Kept by `gstr2b_uploads` on every upload and until now read by one route
    that returns a row by id. A draft bill needs it because the stored rows hold
    each document's TOTALS and the file alone holds the rate it was charged at,
    per line (`domain/gst/gstr2b.RateLine`). The newest RECONCILED upload is the
    one the stored rows came from — a re-upload replaces them — and a refused or
    unparseable file is never marked reconciled, so it cannot be mistaken for it.
    """
    rows = (db.table("gstr2b_uploads").select("id, raw_data, status, uploaded_at")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("period", period).eq("status", "reconciled")
            .order("uploaded_at", desc=True).limit(1).execute().data) or []
    raw = (rows[0] if rows else {}).get("raw_data")
    return raw if isinstance(raw, dict) else None


def holders_of(db, *, firm_id: str, gstins: Sequence[str]) -> list[Holder]:
    """Every (client, GSTIN) pair of THIS FIRM that holds one of `gstins` (gst-10).

    A client's PRIMARY GSTIN is `clients.gstin` and its additional registrations
    are `client_gst_registrations` rows (GST-20) — two tables, one answer, which
    is why both are read and neither replaces the other. A soft-deleted client
    or registration holds nothing.

    FIRM-SCOPED in both reads: the service-role key bypasses RLS, so this filter
    is the isolation control. It names the firm and no client — whose book the
    caller may see is `domain/gst/gstr2b_routing.route`'s `visible` argument,
    which is the caller's assignment scope and not a column.

    Only the GSTINs asked about are fetched (`.in_`), so the read is
    proportional to the files in the upload and not to the firm's client list.
    """
    wanted = sorted({_normalise_gstin(g) for g in gstins if _normalise_gstin(g)})
    if not wanted:
        return []
    out: list[Holder] = []
    for i in range(0, len(wanted), 100):
        chunk = wanted[i:i + 100]
        clients = fetch_all(
            lambda chunk=chunk: db.table("clients").select("id, gstin")
            .eq("firm_id", firm_id).in_("gstin", chunk).is_("deleted_at", "null"),
            key="id", label="2b holders: clients")
        out.extend(Holder(str(c["id"]), _normalise_gstin(c.get("gstin")), True)
                   for c in clients if c.get("id"))
        regs = fetch_all(
            lambda chunk=chunk: db.table("client_gst_registrations")
            .select("id, client_id, gstin")
            .eq("firm_id", firm_id).in_("gstin", chunk).is_("deleted_at", "null"),
            key="id", label="2b holders: registrations")
        out.extend(Holder(str(r["client_id"]), _normalise_gstin(r.get("gstin")), False)
                   for r in regs if r.get("client_id"))
    return out


def previous_reconciliation(db, *, firm_id: str, client_id: str,
                            period: str) -> Optional[dict]:
    """When this period was last reconciled, and from which download — or None.

    Read BEFORE a replace, so an upload that is about to supersede an earlier
    one can SAY so: a reconciliation is replaced whole, and a stale download
    dropped into a folder of sixty must not silently overwrite a newer one.
    `gstin` is the registration that reconciliation was for: a client with two
    holds one a month, and only the same registration's download can be older.
    """
    rows = gst_registration_scope.keep_by((db.table("gstr2b_reconciliations").select("reconciled_at, generated_on, gstin")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("return_period", period).execute().data) or [], "gstin")
    return rows[0] if rows else None


def keep_upload(db, *, firm_id: str, client_id: str, period: str, raw: dict,
                file_url: Optional[str], created_by: Optional[str],
                result: dict) -> None:
    """Keep the file the CA uploaded, whether or not it reconciled.

    A file that would not parse is exactly the one a CA needs to be able to
    point at, and a draft bill (gst-13) needs the file's rate lines. ONE writer,
    for the single upload and the bulk one alike: two copies of this payload is
    how the second door comes to keep a different row from the first.

    `reconciliation_result` is the answer WITHOUT its per-document `matches`,
    which would be a second copy of what `gstr2a_records` already holds.
    """
    privileged_for(db).table("gstr2b_uploads").insert({
        "id": str(uuid.uuid4()),
        "firm_id": firm_id,
        "client_id": client_id,
        "period": period,
        "file_url": file_url,
        "raw_data": raw,
        "reconciliation_result": {k: v for k, v in result.items()
                                  if k != "matches"},
        "status": "reconciled" if result.get("persisted") else "parse_failed",
        "created_by": created_by,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }).execute()


def log_discrepancies(timeline, *, firm_id: str, client_id: str, period: str,
                      summary: Optional[dict]) -> None:
    """The timeline entry a reconciliation that found something leaves behind.

    Shared by the single upload and the bulk one so the notice a CA reads on a
    client's timeline is the same sentence whichever door the file came through.
    `timeline` is the caller's own `timeline_service` — passed in rather than
    imported so this module keeps no dependency on it.
    """
    summary = summary or {}
    if not (summary.get("missing_in_2b_count") or summary.get("amount_mismatch_count")):
        return
    timeline.log_timeline_event(
        client_id=client_id, firm_id=firm_id,
        financial_year="", category="gst", event_type="gst_mismatch_detected",
        title=(f"GSTR-2B for {period}: "
               f"{summary.get('missing_in_2b_count', 0)} bills the supplier "
               f"has not filed, {summary.get('amount_mismatch_count', 0)} "
               f"amount mismatches"),
        severity="warning",
    )


def old_books_note(db, firm_id: str, client_id: str, period: str) -> Optional[str]:
    """A month whose purchases came over from the client's old books as entries has suppliers' invoices with no bill to match (POST-A-945)."""
    return carried_over_voucher_service.bills_left_out(
        db, firm_id, client_id, *_period_bounds(period),
        "The suppliers' invoices for them are listed as missing in the books, though the credit may already have been taken there: check those against the old books.")


def read_reconciliation(db, *, firm_id: str, client_id: str, period: str, gstin: Optional[str] = None) -> dict:
    """What was persisted, for a screen reopening next month: the reconciliation of the registration `gstin` names (None: the main
    one), since each registration keeps its own for a month (POST-B-091, migration 794).

    The whole point of persisting: the browser reconciliation this replaces
    started from zero every time it was opened.
    """
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        return _read_reconciliation(db, firm_id=firm_id, client_id=client_id, period=period)


def _read_reconciliation(db, *, firm_id: str, client_id: str, period: str) -> dict:
    rows = gst_registration_scope.keep(fetch_all(lambda: db.table("gstr2a_records").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("return_period", period)))
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.get("match_status") or "unmatched"] = counts.get(
            r.get("match_status") or "unmatched", 0) + 1

    # The HEADER, so the screen can tell "reconciled, and the 2B was empty" from
    # "never reconciled". Zero records means opposite things in those two cases
    # and the record count alone cannot say which.
    header = gst_registration_scope.keep_by((db.table("gstr2b_reconciliations").select("*")
              .eq("firm_id", firm_id).eq("client_id", client_id)
              .eq("return_period", period).execute().data) or [], "gstin")
    head = header[0] if header else None

    return {
        "period": period,
        "reconciled": head is not None,
        "reconciled_at": (head or {}).get("reconciled_at"),
        "gstin": (head or {}).get("gstin"),
        "generated_on": (head or {}).get("generated_on"),
        "book_bill_count": (head or {}).get("book_bill_count"),
        "problems": (head or {}).get("problems") or [],
        "old_books_note": old_books_note(db, firm_id, client_id, period),
        "record_count": len(rows),
        "by_status": counts,
        "records": rows,
    }


def status_for_bills(db, *, firm_id: str, client_id: str,
                     bill_ids: list[str]) -> dict[str, dict]:
    """{bill_id: the 2B row that matched it}, for the Purchases tab.

    A bill with no entry here has not been reconciled OR was not filed by its
    supplier, and those are different — which is why the caller is given the
    row rather than a boolean.
    """
    if not bill_ids:
        return {}
    out: dict[str, dict] = {}
    for i in range(0, len(bill_ids), 200):
        rows = (db.table("gstr2a_records")
                .select("purchase_bill_id, return_period, match_status, "
                        "match_difference_paise, itc_available, "
                        "itc_unavailable_reason, supplier_filed_on")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("purchase_bill_id", bill_ids[i:i + 200])
                .execute().data) or []
        for r in rows:
            if r.get("purchase_bill_id"):
                out[str(r["purchase_bill_id"])] = r
    return out


def _header_row(parsed: GSTR2BFile, document_count: int,
                book_bill_count: int, problems: list[str]) -> dict:
    """The one header fact, built once so both write paths write the same row.

    `reconciled_at` IS STAMPED HERE rather than left to migration 341's
    `DEFAULT now()` (GST-19). The default fires against a real Postgres and
    against nothing else, so mock mode wrote a header with no timestamp — and
    the per-document §16(2)(aa) pass reads that timestamp to tell a bill the
    reconciliation examined from one recorded after it ran. Without it, mock
    mode treats every bill as unexamined and the pass is inert there while it
    fires in production, which is a statutory figure differing between the two.

    Migration 366's SQL path writes its own `now()` for this column and ignores
    what is sent, which is the same instant and not a second rule: the value is
    a clock reading, not a decision.
    """
    return {
        "reconciled_at": datetime.now(timezone.utc).isoformat(),
        "gstin": parsed.gstin or None,
        "file_return_period": parsed.return_period or None,
        "generated_on": parsed.generated_on or None,
        "sections_seen": sorted(parsed.sections_seen),
        "document_count": int(document_count),
        "book_bill_count": int(book_bill_count),
        "parsed_ok": True,
        "problems": list(problems),
        # GSTR-9 Table 8A reads these twelve times a year instead of a year of documents (POST-A-063, migration 859).
        **table_3_totals(parsed),
    }


def _replace_period(db, *, firm_id: str, client_id: str, period: str,
                    rows: list[dict], parsed: GSTR2BFile,
                    book_bill_count: int, problems: list[str]) -> None:
    """Replace this period's documents AND header, atomically where possible.

    WHY THE ATOMICITY MATTERS, and it is not a tidiness argument. Over PostgREST
    this is four statements and therefore four transactions: delete documents,
    insert documents, delete header, insert header. Anything interrupting the
    middle — and `apps/api` runs in Singapore against Postgres in Mumbai, so
    every one is a cross-region round trip — leaves the period with its previous
    reconciliation DESTROYED and nothing in its place.

    WHICH WAY IT GOES WRONG DEPENDS ON WHERE IT FAILS, and both directions are
    reachable. A failure during the DOCUMENT insert destroys the documents and
    leaves the PREVIOUS HEADER standing — it is deleted later — so
    `was_reconciled` is true over zero documents and Rule 36(4) caps the month's
    ITC AT NIL. A failure during the HEADER insert leaves the documents with no
    header, so the period reads back as never reconciled, `have_2b` is false,
    nothing caps, and the return claims credit §16(2)(aa) may withhold.

    The first was MEASURED against a real Postgres: a period holding one
    document and one header came back holding zero documents and one header
    after a single failed insert. Both are recoverable by re-uploading and both
    are visible on the screen — but nothing tells the CA to look, and the first
    puts a wrong figure on a filed return.

    Migration 366's `replace_gstr2b_reconciliation` does the whole replacement
    in one transaction: it commits entirely or leaves the tables as they were.

    THE FALLBACK IS NOT A SECOND IMPLEMENTATION OF A RULE. Mock mode has no
    DATABASE_URL and the in-memory source has no SQL functions, so the
    statement-by-statement path stays for it. Both write the same rows, from the
    same `rows` list and the same `_header_row`; only the atomicity differs, and
    atomicity is exactly what an in-memory double cannot offer. That is the same
    arrangement as cash_flow_report, schedule_iii_ageing and
    stock_position_as_at — except that those two paths compute, so they are
    pinned by a parity test, while these two only WRITE.
    """
    header = _header_row(parsed, len(rows), book_bill_count, problems)
    # WHICH REGISTRATION'S 2B (POST-B-091, migration 794): the file's GSTIN, or the main one where it names none. Each document row
    # carries it, and only that registration's earlier reconciliation is replaced, on both paths (the SQL function decides the same).
    main = _main_gstin(db, firm_id, client_id)
    registration = _normalise_gstin(header.get("gstin")) or main
    rows = [{**r, "registration_gstin": registration} for r in rows]

    rpc = getattr(db, "rpc", None)
    if callable(rpc):
        try:
            rpc("replace_gstr2b_reconciliation", {
                "p_firm_id": firm_id,
                "p_client_id": client_id,
                "p_period": period,
                # The function takes firm, client and period from its PARAMETERS
                # and ignores whatever the payload says, so these are stripped
                # rather than sent — a document row cannot address another firm.
                "p_documents": [
                    {k: v for k, v in r.items()
                     if k not in ("firm_id", "client_id", "return_period")}
                    for r in rows],
                "p_header": header,
            }).execute()
            return
        except Exception:
            # A database that does not yet carry migration 366 — a local dev
            # copy, or the window between a deploy and the migration job — must
            # still be able to reconcile. Falling through is strictly better
            # than refusing: it is the behaviour that shipped for months.
            _logger.warning(
                "caflow.gst2b: replace_gstr2b_reconciliation unavailable; "
                "falling back to a non-atomic replace for %s %s",
                client_id, period)

    _delete_registrations_period(db, "gstr2a_records", "registration_gstin", firm_id=firm_id, client_id=client_id, period=period,
                                 registration=registration, main=main)
    for i in range(0, len(rows), 500):
        db.table("gstr2a_records").insert(rows[i:i + 500]).execute()

    # Written AFTER the documents so a failed document insert leaves no header
    # claiming a reconciliation that did not land.
    _delete_registrations_period(db, "gstr2b_reconciliations", "gstin", firm_id=firm_id, client_id=client_id, period=period,
                                 registration=registration, main=main)
    _record_reconciliation(
        db, firm_id=firm_id, client_id=client_id, period=period,
        header={**header, "gstin": registration})


def _main_gstin(db, firm_id: str, client_id: str) -> Optional[str]:
    rows = db.table("clients").select("gstin").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or []
    return (_normalise_gstin(rows[0].get("gstin")) or None) if rows else None


def _delete_registrations_period(db, table: str, column: str, *, firm_id: str, client_id: str, period: str,
                                 registration: Optional[str], main: Optional[str]) -> None:
    """The non-atomic path's delete of one registration's month (the SQL function's own rule): a stored row is the registration it
    names, or the main one where it names none. The table and column are one of two pairs, named by the caller."""
    if table == "gstr2a_records":
        named = db.table("gstr2a_records").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("return_period", period)
        unnamed = db.table("gstr2a_records").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("return_period", period)
    else:
        named = db.table("gstr2b_reconciliations").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("return_period", period)
        unnamed = db.table("gstr2b_reconciliations").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("return_period", period)
    if registration:
        named.eq(column, registration).execute()
    if registration == main:
        unnamed.is_(column, "null").execute()


def _record_reconciliation(db, *, firm_id: str, client_id: str, period: str,
                           header: dict) -> None:
    """One row per (client, period) saying a 2B was reconciled — see migration 341.

    The NON-ATOMIC path only; _replace_period prefers migration 366's RPC and
    calls this when the database has no SQL functions (mock mode, local dev).

    Replace, not upsert-by-id: a re-upload for the same period and registration supersedes the earlier answer completely, exactly
    as the document rows do; the caller deletes that registration's earlier header first (`_delete_registrations_period`), because
    since migration 794 each registration keeps its own and another registration's must survive.
    """
    now = datetime.now(timezone.utc).isoformat()
    # WRITTEN OUT, not `**header`. tests/test_backend_inserts_supply_every_
    # required_column_pg.py reads this payload STATICALLY to check it against
    # the real schema, and a dict spread is opaque to it — the ratchet caught
    # the spread the moment it was introduced. The keys are restated; the
    # VALUES still come from the one _header_row, so the two write paths cannot
    # disagree about what a header says.
    db.table("gstr2b_reconciliations").insert({
        "firm_id": firm_id,
        "client_id": client_id,
        "return_period": period,
        "gstin": header["gstin"],
        "file_return_period": header["file_return_period"],
        "generated_on": header["generated_on"],
        "sections_seen": header["sections_seen"],
        "document_count": header["document_count"],
        "book_bill_count": header["book_bill_count"],
        "parsed_ok": header["parsed_ok"],
        "problems": header["problems"],
        "credit_igst_paise": header["credit_igst_paise"],
        "credit_cgst_paise": header["credit_cgst_paise"],
        "credit_sgst_paise": header["credit_sgst_paise"],
        "credit_cess_paise": header["credit_cess_paise"],
        "credit_note_igst_paise": header["credit_note_igst_paise"],
        "credit_note_cgst_paise": header["credit_note_cgst_paise"],
        "credit_note_sgst_paise": header["credit_note_sgst_paise"],
        "credit_note_cess_paise": header["credit_note_cess_paise"],
        "credit_documents_left_out": header["credit_documents_left_out"],
        "reconciled_at": now,
        "updated_at": now,
    }).execute()


def was_reconciled(db, *, firm_id: str, client_id: str, period: str) -> bool:
    """Has a GSTR-2B been reconciled for this period at all?

    THE QUESTION RULE 36(4) NEEDS, and it is not the same question as "are there
    any 2B rows". A 2B on file showing no eligible credit caps the head at NIL;
    no 2B at all leaves book ITC alone. Asking the document rows conflates them
    and answers "no cap" to both — which claims the credit §16(2)(aa) withholds.
    """
    # The open scope's registration's own (POST-B-091): another registration's 2B says nothing about this one's credit.
    rows = (db.table("gstr2b_reconciliations").select("id, gstin")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("return_period", period).execute().data) or []
    return len(gst_registration_scope.keep_by(rows, "gstin")) > 0


def reconciled_periods(db, *, firm_id: str, client_id: str) -> list[str]:
    """Every period this client has had a 2B reconciled for.

    For the Purchases tab, which must tell "this period was never reconciled"
    apart from "reconciled, and the supplier has not filed this bill". Those are
    different sentences to a CA: one is their own job, the other is a phone call
    to the supplier.
    """
    return sorted(reconciled_at_by_period(db, firm_id=firm_id,
                                          client_id=client_id))


def table_3_by_period(db, *, firm_id: str, client_id: str, periods: list[str]) -> dict[str, dict]:
    """{period: the reconciliation header's Table 3 totals}, for GSTR-9 Table 8A (POST-A-063, migration 859).

    A month reconciled before the totals were kept holds NULL and is ABSENT here, so its reader names it rather than adding nothing."""
    rows = gst_registration_scope.keep_by(fetch_all(lambda: db.table("gstr2b_reconciliations").select(
        "id, return_period, gstin, credit_igst_paise, credit_cgst_paise, credit_sgst_paise, credit_cess_paise, credit_note_igst_paise, "
        "credit_note_cgst_paise, credit_note_sgst_paise, credit_note_cess_paise, credit_documents_left_out")
        .eq("firm_id", firm_id).eq("client_id", client_id).in_("return_period", list(periods))), "gstin")
    return {str(r["return_period"]): r for r in rows if r.get("credit_igst_paise") is not None}


def reconciled_at_by_period(db, *, firm_id: str, client_id: str) -> dict[str, str]:
    """{period: when its reconciliation last ran}.

    WHEN is a different question from WHETHER, and GST-19 needs both. The
    per-document §16(2)(aa) pass reads a match that was written at upload time
    against the bills that existed THEN, so a bill recorded afterwards was
    never examined and its absence from the map says nothing. Only this
    timestamp can tell the two apart.

    It comes off the HEADER and not off `gstr2a_records.reconciled_at`,
    because a period reconciled against a 2B carrying no documents has a header
    and no rows — and that is exactly a period whose every bill would otherwise
    read as unexamined.

    Both write paths stamp it: `_header_row` sets it explicitly so mock mode
    carries one, and migration 366's SQL path writes its own `now()`. A
    re-upload replaces the header, so the value always names the LAST
    reconciliation of that period, which is the one whose match is stored.
    """
    # The open scope's registration's own (POST-B-091): each registration keeps its own reconciliation for a month (migration 794).
    rows = gst_registration_scope.keep_by(fetch_all(lambda: db.table("gstr2b_reconciliations")
                         .select("id, return_period, reconciled_at, gstin")
                         .eq("firm_id", firm_id).eq("client_id", client_id)), "gstin")
    out: dict[str, str] = {}
    for r in rows:
        period = str(r.get("return_period") or "")
        if not period:
            continue
        # A header written before 341's column existed, or by a mock double
        # that does not stamp it, reads as the EPOCH — every bill then looks
        # recorded afterwards and is named rather than withheld, which is the
        # safe direction and is the one this whole verdict exists for.
        out[period] = str(r.get("reconciled_at") or "")
    return out

"""The differences a GSTR-2B reconciliation leaves, and the log of what was decided about each (POST-B-096, migration 972).

THE DIFFERENCES ARE WORKED OUT AGAIN, from the documents the last upload stored and the books as they are now, by the matcher the upload itself uses. A bill nobody
has filed is no row of `gstr2a_records` (that table is the portal's side), so the stored rows alone could not list it, and a CA coming back to the month would need the
file again only to say what they decided. Where the books have moved since the file was reconciled, the answer says so: the credit held back follows the stored
reconciliation, and only another upload brings it up to date.

**Nothing here changes a figure.** `domain/gst/variance_review` says what a decision is; this module reads and adds rows.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.gst import variance_review as rule
from domain.gst.itc_matching import Match, PortalDocument, reconcile
from services import gst_2b_reconciliation_service as recon
from services import gst_registration_scope

NOT_RECONCILED = "No GSTR-2B has been reconciled for this month and registration, so there is no difference to decide on. Upload the month's file first."
GONE = "One of the differences chosen is not on the list any more: the books or the reconciliation have changed. Nothing was recorded. Read the list again."


def reconciled_months(db, firm_id: str, client_id: str) -> list[dict]:
    """Every month and registration a GSTR-2B has been reconciled for, latest month first."""
    rows = fetch_all(lambda: db.table("gstr2b_reconciliations").select("id, return_period, gstin, reconciled_at").eq("firm_id", firm_id).eq("client_id", client_id),
                     label="2b variances: months")
    rows.sort(key=lambda r: (str(r["return_period"])[2:] + str(r["return_period"])[:2], str(r.get("gstin") or "")), reverse=True)
    return [{"period": r["return_period"], "gstin": r.get("gstin"), "reconciled_at": r.get("reconciled_at")} for r in rows]


def _document(row: Mapping) -> PortalDocument:
    def paise(column: str) -> int:
        return int(row.get(column) or 0)
    return PortalDocument(
        section=str(row.get("section") or ""), document_type=str(row.get("document_type") or ""), supplier_gstin=str(row.get("supplier_gstin") or ""),
        supplier_name=str(row.get("supplier_name") or ""), document_number=str(row.get("invoice_number") or ""), document_date=row.get("invoice_date"),
        taxable_paise=paise("taxable_value_paise"), igst_paise=paise("igst_paise"), cgst_paise=paise("cgst_paise"), sgst_paise=paise("sgst_paise"),
        cess_paise=paise("cess_paise"), itc_available=str(row.get("itc_available") or ""))


def _reviews(db, firm_id: str, client_id: str, period: str, gstin: str) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("gstr2b_variance_reviews").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("return_period", period).eq("registration_gstin", gstin), label="2b variances: decisions")


def _names(db, firm_id: str, reviews: Sequence[Mapping]) -> dict[str, str]:
    ids = sorted({str(r["decided_by"]) for r in reviews if r.get("decided_by")})
    if not ids:
        return {}
    return {str(u["id"]): u.get("full_name") or u.get("email") or "" for u in fetch_all_in(
        lambda: db.table("users").select("id, full_name, email").eq("firm_id", firm_id), "id", ids, label="2b variances: people")}


def _read(db, firm_id: str, client_id: str, period: str, gstin: Optional[str]) -> Optional[dict]:
    """The month's header, its rows matched against the books as they are, and how many documents read differently from the stored answer. None: never reconciled."""
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        heads = gst_registration_scope.keep_by((db.table("gstr2b_reconciliations").select("id, gstin, reconciled_at").eq("firm_id", firm_id).eq("client_id", client_id)
                                                .eq("return_period", period).execute().data) or [], "gstin")
        if not heads:
            return None
        stored = gst_registration_scope.keep(fetch_all(
            lambda: db.table("gstr2a_records").select(
                "id, section, document_type, supplier_gstin, supplier_name, invoice_number, invoice_date, taxable_value_paise, igst_paise, cgst_paise, sgst_paise, "
                "cess_paise, itc_available, match_status, registration_gstin").eq("firm_id", firm_id).eq("client_id", client_id).eq("return_period", period),
            label="2b variances: documents"))
        bills = recon.read_book_bills(db, firm_id, client_id, period)
        scope = gst_registration_scope.current()
    rec = reconcile(bills, [_document(r) for r in stored])
    was = {rule.key_of(Match("missing_in_books", None, _document(r), None, 0, "")): r.get("match_status") for r in stored}
    moved = sum(1 for m in rec.matches if m.document is not None and was.get(rule.key_of(m)) != m.status)
    return {"head": heads[0], "matches": rec.matches, "moved": moved, "gstin": str(heads[0].get("gstin") or (scope.gstin if scope else "") or "").upper()}


def _review_json(r: Mapping, names: Mapping[str, str], *, still_speaks: Optional[bool]) -> dict:
    return {
        "id": r.get("id"), "decision": r["decision"], "label": rule.BY_KEY[str(r["decision"])].label, "note": r.get("note"),
        "decided_at": r.get("decided_at"), "decided_by_name": names.get(str(r.get("decided_by"))) or None,
        "match_status": r.get("match_status"), "supplier_gstin": r.get("supplier_gstin"), "supplier_name": r.get("supplier_name"),
        "document_number": r.get("document_number") or r.get("bill_no"),
        "book_tax_paise": r.get("book_tax_paise"), "portal_tax_paise": r.get("portal_tax_paise"),
        # None where the row is no longer a difference at all, so the question does not arise.
        "figures_unchanged": still_speaks,
    }


def _row_json(m: Match, reviews: Sequence[Mapping], names: Mapping[str, str]) -> dict:
    d, b = m.document, m.bill
    answer = rule.standing(m, reviews)
    return {
        "key": rule.key_of(m), "status": m.status, "reason": m.reason, "difference_paise": m.difference_paise,
        "supplier_gstin": d.supplier_gstin if d else (b.supplier_gstin if b else ""),
        "supplier_name": (d.supplier_name if d else "") or (b.supplier_name if b else "") or None,
        "document_number": d.document_number if d else (b.bill_no if b else None), "bill_no": b.bill_no if b else None,
        "document_date": d.document_date if d else (b.bill_date if b else None),
        **rule.figures_of(m),
        "decision": str(answer["decision"]) if answer else None, "decision_label": rule.BY_KEY[str(answer["decision"])].label if answer else None,
        "signed_off": rule.signed_off(m, reviews),
        "history": [_review_json(r, names, still_speaks=rule.speaks_to(r, m)) for r in rule.about(m, reviews)],
    }


def _moved_note(moved: int) -> Optional[str]:
    if not moved:
        return None
    which = "One document reads" if moved == 1 else f"{moved} documents read"
    return (f"{which} differently from when this file was reconciled, because the books have changed since. This list follows the books as they are now. The credit "
            "held back still follows the reconciliation: upload the file again to bring it up to date.")


def differences(db, firm_id: str, client_id: str, period: str, gstin: Optional[str]) -> dict:
    """The month's differences, the largest first, each with what has been decided about it."""
    kinds = [{"key": d.key, "label": d.label, "needs_note": d.needs_note, "signs_off": d.signs_off} for d in rule.DECISIONS]
    found = _read(db, firm_id, client_id, period, gstin)
    if found is None:
        return {"period": period, "gstin": gstin, "reconciled": False, "reconciled_at": None, "rows": [], "settled": [], "decisions": kinds,
                "what_this_is": rule.EVIDENCE_ONLY, "books_moved_note": None, "counts": {"differences": 0, "signed_off": 0, "decided": 0, "open": 0}}
    reviews = _reviews(db, firm_id, client_id, period, found["gstin"])
    names = _names(db, firm_id, reviews)
    rows = [_row_json(m, reviews, names) for m in found["matches"] if m.status in rule.DIFFERENCES]
    rows.sort(key=lambda r: (-abs(int(r["difference_paise"])), r["key"]))
    signed = sum(1 for r in rows if r["signed_off"])
    decided = sum(1 for r in rows if r["decision"])
    return {
        "period": period, "gstin": found["gstin"], "reconciled": True, "reconciled_at": found["head"].get("reconciled_at"), "rows": rows,
        "settled": [_review_json(r, names, still_speaks=None) for r in rule.no_longer_a_difference(found["matches"], reviews)], "decisions": kinds,
        "what_this_is": rule.EVIDENCE_ONLY, "books_moved_note": _moved_note(found["moved"]),
        "counts": {"differences": len(rows), "signed_off": signed, "decided": decided, "open": len(rows) - decided},
    }


def _sides_of(m: Match) -> dict:
    """What the two sides of a row say, the supplier's document first."""
    d, b = m.document, m.bill
    return {
        "section": d.section if d else None, "document_type": d.document_type if d else None,
        "supplier_gstin": d.supplier_gstin if d else (b.supplier_gstin if b else None),
        "supplier_name": (d.supplier_name if d else "") or (b.supplier_name if b else "") or None,
        "document_number": d.document_number if d else None, "bill_no": b.bill_no if b else None, **rule.figures_of(m),
    }


def record(db, firm_id: str, client_id: str, period: str, gstin: Optional[str], *, keys: Sequence[str], decision: str, note: Optional[str], by: Optional[str]) -> dict:
    """Add one decision for each row named. The request names rows; what is written about each is read here, so a decision is on the figures the server holds."""
    text = (note or "").strip() or None
    if rule.BY_KEY[decision].needs_note and not text:
        raise HTTPException(status_code=422, detail=rule.NEEDS_A_REASON)
    found = _read(db, firm_id, client_id, period, gstin)
    if found is None:
        raise HTTPException(status_code=409, detail=NOT_RECONCILED)
    rows = {rule.key_of(m): m for m in found["matches"] if m.status in rule.DIFFERENCES}
    wanted = list(dict.fromkeys(keys))
    if any(k not in rows for k in wanted):
        raise HTTPException(status_code=409, detail=GONE)
    now, sides = datetime.now(timezone.utc).isoformat(), {k: _sides_of(rows[k]) for k in wanted}
    privileged_for(db).table("gstr2b_variance_reviews").insert([{
        "firm_id": firm_id, "client_id": client_id, "return_period": period, "registration_gstin": found["gstin"], "match_status": rows[k].status,
        "section": sides[k]["section"], "document_type": sides[k]["document_type"], "supplier_gstin": sides[k]["supplier_gstin"],
        "supplier_name": sides[k]["supplier_name"], "document_number": sides[k]["document_number"], "purchase_bill_id": rows[k].bill_id, "bill_no": sides[k]["bill_no"],
        "book_taxable_paise": sides[k]["book_taxable_paise"], "book_tax_paise": sides[k]["book_tax_paise"],
        "portal_taxable_paise": sides[k]["portal_taxable_paise"], "portal_tax_paise": sides[k]["portal_tax_paise"],
        "decision": decision, "note": text, "decided_by": by, "decided_at": now,
    } for k in wanted]).execute()
    return differences(db, firm_id, client_id, period, gstin)

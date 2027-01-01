"""
Many IRNs recorded from one file (POST-B-117): each is matched to the document whose IRN it is, shown first, and recorded only when the
CA confirms. The rule is `domain/gst/irn_import`; this reads the books and writes the records.

    * The preview stores nothing. The confirmation sends back the IRNs and the server matches them AGAIN: a document id is never taken from
      the browser, so what is recorded is what the books say at that moment.
    * A document that has a draft e-invoice record gets the IRN on it; one with none gets a record and the IRN.
    * A second import of the same file records nothing: every row answers "already recorded".

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: the IRNs were obtained by the CA's own tool and nothing here reaches a portal.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.exceptions import _sqlstate
from core.ist_clock import ist_today
from domain.gst import irn_cancellation, irn_import as rule
from domain.income_tax import einvoice_service

#: How far before the first acknowledgement in the file a document may be dated. A document reported late is dated before its
#: acknowledgement; the IRP takes one up to a year old or more where no thirty-day limit binds the client, so two years are read.
LOOK_BACK = timedelta(days=730)

#: The column a record names each kind of document by.
_LINK = {"invoice": "sales_invoice_id", **einvoice_service.NOTE_COLUMNS}


def preview(db, firm_id: str, client_id: str, imported: list) -> list:
    """What each IRN is for and what would be done with it. Nothing is stored."""
    documents, records = _documents_by_irn(db, firm_id, client_id, imported)
    return _shown(imported, documents, records)


def _shown(imported: list, documents: dict, records: dict) -> list:
    out, seen = [], set()
    for row in imported:
        document = documents.get(row.irn)
        record = records.get((document["kind"], document["id"])) if document else None
        state, sentence = rule.decide(row, document, record, row.irn in seen)
        seen.add(row.irn)
        out.append({
            "irn": row.irn, "ack_number": row.ack_number, "ack_date": row.ack_date, "qr_data": row.qr_data, "where": row.where,
            "state": state, "sentence": sentence, "note": rule.value_note(row, document),
            "document": None if document is None else {
                "kind": document["kind"], "number": document["number"], "date": document["day"], "total_paise": int(document["total_paise"] or 0)},
        })
    return out


def apply(db, firm_id: str, client_id: str, user_id: str, imported: list, treatment_of: Callable[[str], Optional[str]]) -> list:
    """Record every IRN the preview calls ready, matching each one again. Returns the preview's rows, each with `recorded`: the e-invoice
    record's id where this call recorded it. One row that cannot be stored says so and does not stop the others."""
    documents, records = _documents_by_irn(db, firm_id, client_id, imported)
    rows = _shown(imported, documents, records)
    for shown, row in zip(rows, imported, strict=True):
        shown["recorded"] = None
        if shown["state"] != "ready":
            continue
        document = documents[row.irn]
        word = rule.WORDS[document["kind"]]
        try:
            record = records.get((document["kind"], document["id"])) or _new_record(firm_id, client_id, user_id, document, treatment_of)
            # The portal's DAY, held as midnight UTC of it: what a bare date becomes in this column, written out (`ist_clock.portal_day`).
            einvoice_service.record_irn_generated(
                firm_id=firm_id, record_id=record["id"], irn=row.irn, ack_number=row.ack_number, ack_date=f"{row.ack_date}T00:00:00+00:00",
                qr_data=row.qr_data, provider_response={"recorded_from": "import"})
        except Exception as e:
            if _sqlstate(e) != "23505":
                raise
            # Someone recorded this document a moment ago: the database holds one live record for each (migrations 518 and 860).
            shown["state"], shown["sentence"] = "just_recorded", f"The {word} was given a record a moment ago. Read the file again to see it."
            continue
        shown["recorded"] = record["id"]
        shown["state"], shown["sentence"] = "recorded", f"Recorded on the {word}."
    return rows


def _new_record(firm_id: str, client_id: str, user_id: str, document: dict, treatment_of: Callable[[str], Optional[str]]) -> dict:
    return einvoice_service.create_einvoice_record(
        firm_id=firm_id, client_id=client_id, invoice_number=document["number"], invoice_date=document["day"], created_by=user_id,
        gst_treatment=treatment_of(document["id"]) if document["kind"] == "invoice" else None,
        **{_LINK[document["kind"]]: document["id"]})


def _documents_by_irn(db, firm_id: str, client_id: str, imported: list) -> tuple[dict, dict]:
    """({irn: document}, {(kind, id): its live record, or its cancelled IRN}) for the IRNs in the file.

    The IRN of every document in the window is worked out and only the ones the file names are kept. The window is the file's own
    acknowledgement days, so what is read is a few months' numbers and dates and never a client's whole history."""
    from services.client_gst_registration_service import listing
    gstins = {r["gstin"] for r in listing(db, firm_id, client_id) if r.get("gstin")}
    wanted = {r.irn for r in imported}
    days = sorted(r.ack_date for r in imported if r.ack_date)
    floor = ((date.fromisoformat(days[0]) if days else ist_today()) - LOOK_BACK).isoformat()
    documents: dict = {}
    for d in _issued(db, firm_id, client_id, floor):
        for irn in rule.irns_of(gstins, d["day"], d["kind"], str(d["number"] or "")) & wanted:
            documents[irn] = d
    return documents, _live_records(db, firm_id, documents.values())


def _issued(db, firm_id: str, client_id: str, floor: str) -> list:
    """The client's invoices and notes dated from `floor`, drafts and cancelled ones included so that a row can say so."""
    invoices = fetch_all(
        lambda: db.table("client_sales_invoices").select("id, invoice_no, invoice_date, status, total_paise, tcs_paise, is_opening")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").gte("invoice_date", floor),
        key="id", label="irn_import.invoices")
    credit = fetch_all(
        lambda: db.table("credit_notes").select("id, credit_note_no, credit_note_date, status, total_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").gte("credit_note_date", floor),
        key="id", label="irn_import.credit_notes")
    debit = fetch_all(
        lambda: db.table("sales_debit_notes").select("id, debit_note_no, debit_note_date, status, total_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").gte("debit_note_date", floor),
        key="id", label="irn_import.debit_notes")
    out = [_named("invoice", i, "invoice_no", "invoice_date") for i in invoices if not i.get("is_opening")]
    out += [_named("credit_note", n, "credit_note_no", "credit_note_date") for n in credit]
    out += [_named("debit_note", n, "debit_note_no", "debit_note_date") for n in debit]
    return [d for d in out if d["day"] and d["number"]]


def _named(kind: str, row: dict, number: str, day: str) -> dict:
    return {"kind": kind, "id": str(row["id"]), "number": row.get(number), "day": str(row.get(day) or "")[:10],
            "status": str(row.get("status") or ""), "total_paise": int(row.get("total_paise") or 0) - int(row.get("tcs_paise") or 0)}


def _live_records(db, firm_id: str, documents) -> dict:
    ids: dict = {}
    for d in documents:
        ids.setdefault(d["kind"], []).append(d["id"])
    out: dict = {}
    for kind, named in ids.items():
        rows = _records_naming(db, firm_id, kind, named)
        spent = [r for r in rows if irn_cancellation.cancelled_irn([r])]
        for r in spent + [r for r in rows if r.get("status") != "cancelled"]:
            out[(kind, str(r[_LINK[kind]]))] = r              # a live one, read last, stands before a cancelled one
    return out


def _records_naming(db, firm_id: str, kind: str, ids: list) -> list:
    return fetch_all_in(
        lambda: db.table("einvoice_records")
        .select("id, status, irn, sales_invoice_id, sales_credit_note_id, sales_debit_note_id")
        .eq("firm_id", firm_id),
        _LINK[kind], ids, key="id", label="irn_import.records")

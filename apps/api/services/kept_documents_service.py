"""The papers kept behind a record: one list, one set of rules, for every record a CA needs the paper for (POST-A-736, POST-A-199).

WHAT WAS WRONG
    A document in the client's store could be attached to a purchase bill, a supplier's note, a bank line, a manual journal and a sales invoice, each
    through code of its own, and to nothing else: a customer's purchase order behind a quotation, the payment advice behind a receipt, the Udyam
    certificate behind a supplier's MSME status and the paid challan behind a TDS deposit stayed in somebody's mail.

WHAT THIS IS
    `KINDS` is the one list of records that keep papers here. Each says which table holds it, whose permission opens it, and what a person calls it.
    The three functions are the same for all of them, so a rule is written once:
      * a paper is a link or a document of the record's OWN client, by its id (`domain/attachments`, `named_row_ownership`): the store's link expires;
      * the record is found under the firm, and the caller's reach of its client is asked with the words a missing row gets;
      * a paper is evidence and not a particular, so one can be added whatever state the record is in. From a credit or debit note it is taken away only
        while the note is a draft: what was relied on when it was issued stays with it. Everywhere else a wrong file can be taken off again;
      * every change writes who made it and the list as it stood before to the audit log, and one that lost a race is refused, never written over.

    A paper never reaches a tax figure, a return, a posting or a printed document.

WHAT IS NOT HERE
    The records that had papers before keep their own doors (a sales invoice's are part of its draft). An employee's papers are not here: the client's
    document store is read by everyone who works on the client, and an identity proof is the payroll tier's alone (`services/employee_papers_service`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import HTTPException

from core.authz import can_access_client
from core.db_provider import privileged_for
from domain import attachments as papers
from services import named_row_ownership
from services.audit_service import log_event


@dataclass(frozen=True)
class Kind:
    """One sort of record that keeps papers. `read` and `write` name the table and its columns in full, so the guard that checks every column against
    the real database reads them."""
    what: str                                   # "receipt": the words of a refusal, "That receipt was not found."
    read_pair: tuple[str, str]
    write_pair: tuple[str, str]
    read: Callable                              # (db, firm_id, record_id) -> query
    write: Callable                             # (db, firm_id, client_id, record_id, papers, stamp) -> query, on the server's own client
    entity: str                                 # the audit log's word for it
    keeps_when_issued: bool = False             # a note: a paper is not taken off once it is issued


KINDS: dict[str, Kind] = {
    "quotation": Kind(
        "quotation", ("invoice", "read"), ("invoice", "write"),
        lambda db, f, i: db.table("sales_quotations").select("id, client_id, status, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("sales_quotations").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "sales_quotation"),
    "sales-order": Kind(
        "sales order", ("invoice", "read"), ("invoice", "write"),
        lambda db, f, i: db.table("sales_orders").select("id, client_id, status, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("sales_orders").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "sales_order"),
    "credit-note": Kind(
        "credit note", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: (db.table("credit_notes").select("id, client_id, status, attachments, updated_at").eq("id", i).eq("firm_id", f)
                          .is_("deleted_at", "null")),
        lambda db, f, c, i, p, at: (privileged_for(db).table("credit_notes").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "credit_note", keeps_when_issued=True),
    "debit-note": Kind(
        "debit note", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: (db.table("sales_debit_notes").select("id, client_id, status, attachments, updated_at").eq("id", i).eq("firm_id", f)
                          .is_("deleted_at", "null")),
        lambda db, f, c, i, p, at: (privileged_for(db).table("sales_debit_notes").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "sales_debit_note", keeps_when_issued=True),
    "receipt": Kind(
        "receipt", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: db.table("receipts").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("receipts").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "receipt"),
    "supplier-payment": Kind(
        "payment", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: db.table("purchase_payments").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("purchase_payments").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "purchase_payment"),
    "customer": Kind(
        "customer", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: db.table("customers").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("customers").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "customer"),
    "supplier": Kind(
        "supplier", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: db.table("vendors").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("vendors").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "vendor"),
    "fixed-asset": Kind(
        "asset", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: (db.table("fixed_assets").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f)
                          .is_("deleted_at", "null")),
        lambda db, f, c, i, p, at: (privileged_for(db).table("fixed_assets").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "fixed_asset"),
    "asset-valuation": Kind(
        "entry", ("accounting", "read"), ("accounting", "write"),
        lambda db, f, i: privileged_for(db).table("fixed_asset_valuations").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("fixed_asset_valuations").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "fixed_asset_valuation"),
    "tds-challan": Kind(
        "challan", ("tds", "read"), ("tds", "compute"),
        lambda db, f, i: db.table("tds_challans").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f),
        lambda db, f, c, i, p, at: (privileged_for(db).table("tds_challans").update({"attachments": p, "updated_at": at})
                                    .eq("id", i).eq("firm_id", f).eq("client_id", c)),
        "tds_challan"),
    "task": Kind(
        "task", ("task", "read"), ("task", "write"),
        lambda db, f, i: (db.table("tasks").select("id, client_id, attachments, updated_at").eq("id", i).eq("firm_id", f)
                          .is_("deleted_at", "null")),
        lambda db, f, c, i, p, at: privileged_for(db).table("tasks").update({"attachments": p, "updated_at": at}).eq("id", i).eq("firm_id", f),
        "task"),
}

FROZEN = "This note has been issued, so the papers kept with it stay. You can add another."
CHANGED = "Somebody changed this record at the same moment. Open its papers again and try once more."
NO_CLIENT = "This is not about one client, so there is no client's document store to take a file from. Paste a link instead."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record(db, kind: Kind, user: dict, record_id: str) -> dict:
    """The record, if it is the caller's firm's and they reach its client; the same 404 for one that is not there and one that is not theirs."""
    rows = named_row_ownership.rows_of(kind.read(db, user["firm_id"], record_id).limit(1))
    missing = f"That {kind.what} was not found."
    if not rows:
        raise HTTPException(status_code=404, detail=missing)
    row = rows[0]
    if row.get("client_id") and not can_access_client(user, row["client_id"]):
        raise HTTPException(status_code=404, detail=missing)
    return row


def _shown(kind: Kind, row: dict) -> dict:
    """The list as the screen reads it. One stored before a rule existed is said, never handed over as if it were fine."""
    try:
        kept, unreadable = [p.to_dict() for p in papers.parse_attachments(row.get("attachments"))], None
    except papers.AttachmentError as exc:
        kept, unreadable = [], str(exc)
    return {"documents": kept, "unreadable": unreadable, "client_id": row.get("client_id"), "can_remove": not _frozen(kind, row)}


def _frozen(kind: Kind, row: dict) -> bool:
    return kind.keeps_when_issued and (row.get("status") or "") != "draft"


def documents_of(db, kind: Kind, user: dict, record_id: str) -> dict:
    return _shown(kind, _record(db, kind, user, record_id))


def _save(db, kind: Kind, user: dict, row: dict, after: list[dict], source: str) -> dict:
    before = row.get("attachments") or []
    if after == before:
        return _shown(kind, row)
    stamp = _now()
    q = kind.write(db, user["firm_id"], row.get("client_id"), row["id"], after, stamp)
    # The stamp the list was read under: two people adding at once must not lose one of the papers.
    q = q.eq("updated_at", row["updated_at"]) if row.get("updated_at") else q.is_("updated_at", "null")
    if not (q.execute().data or []):
        raise HTTPException(status_code=409, detail=CHANGED)
    log_event(user["firm_id"], kind.entity, row["id"], "update", actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              old_data={"attachments": before}, new_data={"attachments": after}, metadata={"source": source})
    return _shown(kind, {**row, "attachments": after, "updated_at": stamp})


def keep(db, kind: Kind, user: dict, record_id: str, *, name: str, url: Optional[str], document_id: Optional[str]) -> dict:
    """Add one paper to a record."""
    row = _record(db, kind, user, record_id)
    try:
        after = papers.add(row.get("attachments"), name, url, document_id)
    except papers.AttachmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if document_id:
        if not row.get("client_id"):
            raise HTTPException(status_code=422, detail=NO_CLIENT)
        named_row_ownership.client_document_is_the_clients(db, user["firm_id"], row["client_id"], document_id)
    return _save(db, kind, user, row, after, "kept_document_added")


def take_off(db, kind: Kind, user: dict, record_id: str, *, url: Optional[str], document_id: Optional[str]) -> dict:
    """Take one paper off a record. The file stays in the client's documents. One already gone is not an error."""
    row = _record(db, kind, user, record_id)
    if _frozen(kind, row):
        raise HTTPException(status_code=409, detail=FROZEN)
    try:
        after = papers.remove(row.get("attachments"), url, document_id)
    except papers.AttachmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _save(db, kind, user, row, after, "kept_document_removed")

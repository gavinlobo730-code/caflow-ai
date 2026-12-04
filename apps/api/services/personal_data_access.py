"""Who opened a person's payroll, bank or document record, or exported it (POST-B-008, migration 799).

WHAT THE OWNER DECIDED (1-12-2026)
    The API keeps an append-only log of the sensitive READS: an employee's payroll record and salary slips, a bank statement or
    reconciliation and a stored document opened or downloaded, and exports. It is kept 12 months at least and shown, client by
    client, to the members who may read the firm's audit log (a Partner's to start with).

HOW A ROUTE USES IT
    A route that serves such a read calls `record(...)` once it has the data in hand and has checked who may see it, and BEFORE it
    returns it. If the row cannot be written, `record` raises a 503 in words and the data is not sent: a read that is not recorded
    is not served. (A check after the handler cannot hold that: by then the answer is decided.) The route names its own path
    template, never the path as typed, so a token in a path can never reach the log; the guard
    `tests/test_a_read_of_personal_data_is_recorded.py` holds every such route to calling this, with its own template.

WHAT IS NOT RECORDED
    A read made over PostgREST (the payroll, bank and document tables were taken out of the browser's reach first, POST-A-339), a
    client portal contact or an employee reading their own records (a data principal looking at their own data), and a read that
    was refused. Mock mode keeps the rows in memory so the rule is the same.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable, Literal, Optional
from uuid import uuid4

from fastapi import HTTPException

from core import db_provider
from core.request_context import current_request_id

log = logging.getLogger("caflow.personal_data_access")

Kind = Literal["payroll", "bank", "document", "export"]
KINDS: frozenset[str] = frozenset({"payroll", "bank", "document", "export"})

NOT_RECORDED = ("This was not opened: the record that you opened it could not be written, and personal data is never shown without "
                "that record. Try again in a minute.")

#: Mock mode's rows (no database), newest last.
_MOCK: list[dict] = []


def _row(current_user: dict, *, kind: str, what: str, route: str, client_id: Optional[str], record_type: Optional[str],
         record_id: Optional[str]) -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown kind of personal-data read: {kind!r}")
    if not route.startswith("/") or "?" in route or "#" in route:
        raise ValueError(f"a route template is a path with no query: {route!r}")
    return {
        "id": str(uuid4()),
        "firm_id": str(current_user["firm_id"]),
        "client_id": str(client_id) if client_id else None,
        "reader_email": current_user.get("email"),
        "reader_role": current_user.get("role"),
        "kind": kind,
        "what": what.strip()[:200],
        "route": route,
        "record_type": record_type,
        "record_id": str(record_id) if record_id is not None else None,
        "request_id": current_request_id(),
    }


def record(current_user: dict, *, kind: Kind, what: str, route: str, client_id: Optional[str] = None,
           record_type: Optional[str] = None, record_id: Optional[Any] = None) -> None:
    """Write one row for a read the route is about to serve; refuse the read (503) if it cannot be written."""
    _write(current_user, [_row(current_user, kind=kind, what=what, route=route, client_id=client_id, record_type=record_type,
                               record_id=record_id)], kind=kind, route=route)


def record_for_clients(current_user: dict, client_ids: Iterable[Optional[str]], *, kind: Kind, what: str, route: str,
                       record_type: Optional[str] = None) -> None:
    """A read whose answer spans several clients (a firm-wide roster): one row per client in the answer, written together, so
    each client's own view shows it. Nothing is written for an empty answer: nothing was read."""
    ids = sorted({str(c) for c in client_ids if c})
    if not ids:
        return
    _write(current_user, [_row(current_user, kind=kind, what=what, route=route, client_id=c, record_type=record_type,
                               record_id=None) for c in ids], kind=kind, route=route)


def _write(current_user: dict, rows: list[dict], *, kind: str, route: str) -> None:
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK.extend({**r, "read_by": str(current_user["id"])} for r in rows)
        return
    try:
        db.table("personal_data_access_log").insert([{
            "id": r["id"], "firm_id": r["firm_id"], "client_id": r["client_id"], "read_by": current_user["id"],
            "reader_email": r["reader_email"], "reader_role": r["reader_role"], "kind": r["kind"], "what": r["what"],
            "route": r["route"], "record_type": r["record_type"], "record_id": r["record_id"], "request_id": r["request_id"],
        } for r in rows]).execute()
    except Exception as exc:                                   # noqa: BLE001 - any failure refuses the read, said in words
        log.error("caflow.personal_data_access: could not record a %s read on %s: %s", kind, route, type(exc).__name__)
        raise HTTPException(status_code=503, detail=NOT_RECORDED) from None


def window(firm_id: str, *, client_id: Optional[str], limit: int, offset: int) -> tuple[list[dict], int]:
    """The firm's rows, newest first, optionally for one client, as a window of `limit` from `offset`, with the total."""
    db = db_provider.service_db_or_none()
    if db is None:
        rows = [r for r in reversed(_MOCK) if r["firm_id"] == str(firm_id) and (client_id is None or r["client_id"] == str(client_id))]
        return rows[offset:offset + limit], len(rows)
    q = (db.table("personal_data_access_log")
         .select("id, client_id, read_by, reader_email, reader_role, kind, what, route, record_type, record_id, created_at",
                 count="exact")
         .eq("firm_id", firm_id))
    if client_id:
        q = q.eq("client_id", client_id)
    res = q.order("created_at", desc=True).order("id").range(offset, offset + limit - 1).execute()
    return list(res.data or []), int(res.count or 0)

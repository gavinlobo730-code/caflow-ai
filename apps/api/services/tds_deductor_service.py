"""The two rows a TDS statement's deductor block is read from: the client's statutory identity and the client itself.

`domain/tds/deductor.resolve` is the rule over them. It is a service because three routers read them, the statements', the workspace's and the statement file's,
and a router does not import another.
"""
from __future__ import annotations

from typing import Optional

from core.exceptions import ValidationError
from core.observability import capture_soft_failure
from domain.tds import deductor


def deductor_sources(db, firm_id: str, client_id: str) -> tuple[dict, dict]:
    """The two rows `tds_deductor.resolve` reads: the client's statutory
    identity (migration 325, created for exactly this) and the client itself.

    A FAILED read produces gaps rather than an exception — the caller then sees
    "no TAN recorded", which is the safe direction. It is never treated as
    "the identifiers are fine".
    """
    identity: dict = {}
    client: dict = {}
    if db is None:
        return identity, client
    try:
        identity = (db.table("client_statutory_identity")
                    .select("tan")
                    .eq("firm_id", firm_id).eq("client_id", client_id)
                    .maybe_single().execute().data) or {}
    except Exception as exc:                                       # noqa: BLE001
        capture_soft_failure(exc, operation="tds_deductor_identity_read",
                             client_id=client_id)
    try:
        client = (db.table("clients")
                  .select("client_name, legal_name, pan, address_line1, "
                          "address_line2, city, state, pincode")
                  .eq("firm_id", firm_id).eq("id", client_id)
                  .maybe_single().execute().data) or {}
    except Exception as exc:                                       # noqa: BLE001
        capture_soft_failure(exc, operation="tds_deductor_client_read",
                             client_id=client_id)
    return identity, client


def deductor_for(db, firm_id: str, client_id: str, *, tan: Optional[str] = None, name: Optional[str] = None, pan: Optional[str] = None,
                 address: Optional[str] = None) -> deductor.Deductor:
    """Who a statement is filed under: what was typed for it, else what the books hold.

    REFUSES rather than substituting. A TDS statement carries the deductor's
    TAN, name, PAN and address; a blank or invented one files the quarter
    against no account, and the deductees get no credit for tax that was
    actually withheld from them. `domain/tds/deductor.py` holds the rule and
    the CA-facing sentences.
    """
    identity, client = deductor_sources(db, firm_id, client_id)
    block, codes = deductor.resolve(identity, client, tan=tan, name=name, pan=pan, address=address)
    if block is None:
        raise ValidationError("deductor", deductor.refusal_detail(codes))
    return block

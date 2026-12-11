"""A client's sales register or purchase register, served (POST-A-681).

Summed by the database (`public.document_register`, migration 820) on the privileged client, which the caller reaches only after
the route has asked whether they may see the client; the firm and the client are named in the call. With no service database (mock
mode, local development) the twin `domain.reporting.document_register.register` answers over no documents, an empty register in
the right shape rather than a made-up one. A failed call is raised, never answered from the twin: two answers to one question, one
of them silent, is how figures drift.

The parties are named here, from the client's own customers or suppliers, so the screen shows a name and never an id.
"""
from __future__ import annotations

from typing import Optional

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import fy_bounds
from domain.reporting.document_register import register as register_twin

def register(firm_id: str, client_id: str, kind: str, fy: str) -> dict:
    start, end = fy_bounds(fy)
    db = db_provider.service_db_or_none()
    if db is None:
        out = register_twin([], kind, start, end)
    else:
        res = db.rpc("document_register", {
            "p_firm": firm_id, "p_client": client_id, "p_kind": kind, "p_from": start, "p_to": end,
        }).execute()
        out = getattr(res, "data", None)
        if not isinstance(out, dict) or "by_month" not in out or "by_party" not in out:
            raise ValueError(f"document_register returned {type(out).__name__}, not a register")
    names = _party_names(db, firm_id, client_id, kind, [r.get("party_id") for r in out.get("by_party") or []])
    for row in out.get("by_party") or []:
        row["party_name"] = names.get(row.get("party_id"))
    return {"kind": kind, "financial_year": fy, "from": start, "to": end, **out,
            "covers": ("Invoices issued, part paid or paid" if kind == "sales" else "Bills received, part paid or paid")
                      + ", dated in the year. Drafts, cancelled documents, documents carried over as opening balances, "
                        "and credit and debit notes are not in it."}


def _party_names(db, firm_id: str, client_id: str, kind: str, ids: list[Optional[str]]) -> dict:
    wanted = [i for i in ids if i]
    if db is None or not wanted:
        return {}
    # Each table spelled out, so every read here visibly carries its firm and its client.
    if kind == "sales":
        rows = fetch_all(lambda: db.table("customers").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id)
                         .in_("id", wanted), label="customers")
    else:
        rows = fetch_all(lambda: db.table("vendors").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id)
                         .in_("id", wanted), label="vendors")
    return {r["id"]: r.get("name") for r in rows}

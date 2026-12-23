"""Whether a supplier's GSTR-3B for a month was found filed on the portal, as a member recorded it (POST-B-100, migration 873).

CGST Rule 37A turns on it and no file carries it (`domain/gst/rule_37a.SUPPLIER_FILING_NOT_HELD`), so the owner decided on 1-12-2026 that
a CA records it by hand, for a supplier and a period. The row is the FIRM's and names no client: the return is the supplier's, so what was
found for one client's supplier is true for every client they sell to.

WHO MAY RECORD ONE is asked of a client the caller may see: the supplier has to be in that client's own GSTR-2B for the months named, so
nobody records a filing for a supplier they have no business with. The day and the member are kept, and clearing an answer removes the
row, because "not checked" is not an answer. Nothing here reaches a portal.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today

_CHUNK = 200


def recorded(db, firm_id: str, gstins: Iterable[str]) -> dict[tuple[str, str], dict]:
    """`{(supplier GSTIN, MMYYYY): {"gstr3b_filed", "checked_on"}}` for these suppliers, every month recorded."""
    wanted = sorted({str(g).strip().upper() for g in gstins if g})
    out: dict[tuple[str, str], dict] = {}
    read = privileged_for(db)
    for i in range(0, len(wanted), _CHUNK):
        rows = fetch_all(lambda i=i: read.table("supplier_return_checks")
                         .select("id, supplier_gstin, return_period, gstr3b_filed, checked_on")
                         .eq("firm_id", firm_id).in_("supplier_gstin", wanted[i:i + _CHUNK]),
                         key="id", label="supplier return checks")
        out.update({(str(r["supplier_gstin"]), str(r["return_period"])):
                    {"gstr3b_filed": bool(r["gstr3b_filed"]), "checked_on": str(r.get("checked_on") or "")[:10] or None} for r in rows})
    return out


def _in_this_clients_2b(db, firm_id: str, client_id: str, gstin: str, periods: list[str]) -> set[str]:
    rows = fetch_all(lambda: db.table("gstr2a_records").select("id, return_period").eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("supplier_gstin", gstin).in_("return_period", periods), key="id", label="supplier return checks: this client's 2B")
    return {str(r.get("return_period") or "") for r in rows}


def record_check(db, firm_id: str, client_id: str, *, supplier_gstin: str, periods: list[str], filed: Optional[bool],
                 actor_id: Optional[str]) -> dict:
    """Record what the CA found for these months, or clear it (`filed` None)."""
    gstin = str(supplier_gstin or "").strip().upper()
    months = sorted({str(p) for p in periods})
    if not months:
        raise HTTPException(status_code=422, detail="Name at least one month.")
    known = _in_this_clients_2b(db, firm_id, client_id, gstin, months)
    missing = [m for m in months if m not in known]
    if missing:
        raise HTTPException(status_code=404, detail="This client's GSTR-2B has no document from that supplier for "
                            + ", ".join(f"{m[:2]}/{m[2:]}" for m in missing) + ".")
    write = privileged_for(db)
    today = ist_today().isoformat()
    if filed is None:
        write.table("supplier_return_checks").delete().eq("firm_id", firm_id).eq("supplier_gstin", gstin).in_("return_period", months).execute()
    else:
        for month in months:
            write.table("supplier_return_checks").upsert(
                {"firm_id": firm_id, "supplier_gstin": gstin, "return_period": month, "gstr3b_filed": filed, "checked_on": today,
                 "checked_by": actor_id, "updated_at": datetime.now(timezone.utc).isoformat()},
                on_conflict="firm_id,supplier_gstin,return_period").execute()
    return {"supplier_gstin": gstin, "periods": months, "gstr3b_filed": filed, "checked_on": None if filed is None else today}

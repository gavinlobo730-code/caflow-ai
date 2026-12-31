"""What `public.replace_gstr2b_reconciliation` does (migrations 366, 794 and 859), over any database double that has tables.

One registration's earlier answer for the month goes, and the documents and the header of this one are written. A stored row is the
registration it names, or the client's main one where it names none; the firm, the client and the month come from the parameters and never
from the payload. The real function does it in one transaction, which `test_a_2b_reconciliation_replaces_atomically_pg.py` holds.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace


class Replaced:
    """What a double's `rpc` returns for the function: the replacement runs when it is executed."""

    def __init__(self, db, params: dict):
        self.db, self.params = db, params

    def execute(self):
        p, db = self.params, self.db
        key = {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "return_period": p["p_period"]}
        client = db.table("clients").select("gstin").eq("id", key["client_id"]).eq("firm_id", key["firm_id"]).limit(1).execute().data or [{}]
        main = client[0].get("gstin") or None
        ours, now = p["p_header"].get("gstin") or main, datetime.now(timezone.utc).isoformat()
        for table, column in (("gstr2a_records", "registration_gstin"), ("gstr2b_reconciliations", "gstin")):
            def of_the_month(t=table):
                return db.table(t).delete().eq("firm_id", key["firm_id"]).eq("client_id", key["client_id"]).eq("return_period", key["return_period"])
            if ours:
                of_the_month().eq(column, ours).execute()
            if ours == main:
                of_the_month().is_(column, "null").execute()
        if p["p_documents"]:
            db.table("gstr2a_records").insert([{"reconciled_at": now, "updated_at": now, **d, **key, "registration_gstin": ours}
                                               for d in p["p_documents"]]).execute()
        db.table("gstr2b_reconciliations").insert({**p["p_header"], **key, "gstin": ours, "reconciled_at": now, "updated_at": now}).execute()
        return SimpleNamespace(data=[{"document_count": len(p["p_documents"])}])


def rpc(db, fn: str, params: dict | None = None) -> Replaced:
    """A double's `rpc`, for a test whose database runs this one function."""
    assert fn == "replace_gstr2b_reconciliation", f"this double has no function {fn!r}"
    return Replaced(db, params or {})

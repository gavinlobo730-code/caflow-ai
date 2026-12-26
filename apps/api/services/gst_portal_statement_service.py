"""The two portal statements a GSTR-3B is checked against, read and recorded (POST-C-031). `domain/gst/portal_statements` is the rule.

READS `gst_portal_statement_openings` (migration 911: what a CA read off the portal) and the GSTR-3Bs saved for the same registration. WRITES one
row of the first, through `routers/gst_portal_statements`. A failed read is "could not be read", never "not recorded", and never stops the return.
The first is the server's own table (no privilege for the signed-in role), so it is read with the privileged client whatever client the caller holds;
every caller has asserted the client first, and each statement names the firm and the client.

AN OPENING MAY BE RECORDED FOR A MONTH THAT IS ALREADY FILED, unlike the electronic credit ledger's (`gst_credit_ledger_service`): no figure of any
return is worked out from it, only the check on this return and the ones after it.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

from core import db_provider
from core.db_paging import fetch_all
from core.observability import capture_soft_failure
from domain.gst import portal_statements as rule
from domain.gst.return_period import ReturnPeriod

_logger = logging.getLogger("caflow.gst_portal_statements")


def _openings(db: Any, firm_id: str, client_id: str, gstin: str, upto: str) -> dict[str, list[rule.Opening]]:
    rows = (db_provider.privileged_for(db).table("gst_portal_statement_openings").select("id, statement, window_start, igst_paise, cgst_paise, sgst_paise, cess_paise, note, updated_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin)
            .lte("window_start", upto).order("window_start", desc=True).limit(200).execute().data) or []
    out: dict[str, list[rule.Opening]] = {s: [] for s in rule.STATEMENTS}
    for r in rows:
        out[r["statement"]].append(rule.Opening(
            window_start=date.fromisoformat(str(r["window_start"])[:10]),
            figures={h: int(r[f"{h}_paise"]) for h in rule.HEADS}, note=r.get("note"), recorded_at=str(r.get("updated_at") or "") or None))
    return out


def _returns(db: Any, firm_id: str, client_id: str, gstin: str) -> list[rule.SavedReturn]:
    rows = fetch_all(lambda: db.table("gstr3b_returns").select("id, period, status, payload_json")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin))
    return [rule.SavedReturn(period=str(r["period"]), filed=r.get("status") == "submitted", payload=r["payload_json"])
            for r in rows if isinstance(r.get("payload_json"), dict) and r["payload_json"]]


def balances(db: Any, firm_id: str, client_id: str, gstin: str, window_start: str) -> dict[str, rule.Balance]:
    """Both statements' balances as the window opens. Never raises."""
    try:
        opened = _openings(db, firm_id, client_id, gstin, window_start)
        # The saved returns are read only where a recorded figure has to be carried forward.
        carries = any(o and o[0].window_start.isoformat() < window_start for o in opened.values())
        saved = _returns(db, firm_id, client_id, gstin) if carries else []
        return {s: rule.balance_at(s, date.fromisoformat(window_start), opened[s], saved) for s in rule.STATEMENTS}
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="gstr3b.portal_statements", firm_id=firm_id, client_id=client_id)
        return {s: rule.unreadable(s) for s in rule.STATEMENTS}


def _figures(f: Optional[rule.Figures]) -> Optional[dict]:
    return None if f is None else {**{f"{h}_paise": f[h] for h in rule.HEADS}, "total_paise": sum(f.values())}


def block(db: Any, firm_id: str, client_id: str, gstin: str, window: ReturnPeriod, payload: dict) -> tuple[list[dict], list[rule.Finding]]:
    """What the screen shows for each statement, and what the portal would say of this return."""
    moved = rule.movements(payload)
    rows, findings = [], []
    for statement, balance in balances(db, firm_id, client_id, gstin, window.start).items():
        finding = rule.check(balance, moved[statement])
        if finding:
            findings.append(finding)
        rows.append({
            "statement": statement, "name": rule.NAME[statement], "where": rule.WHERE[statement],
            "adds_label": rule.ADDS[statement], "uses_label": rule.USES[statement],
            "source": balance.source, "known": balance.known, "provisional_periods": list(balance.provisional), "sentence": balance.sentence,
            "opening": _figures(balance.figures), "adds": _figures(moved[statement].adds), "uses": _figures(moved[statement].uses),
            "closing": _figures(rule.closing(balance, moved[statement])),
            "short_by": _figures(finding.short_by) if finding else None,
            "recorded_here": balance.recorded is not None and balance.recorded.window_start.isoformat() == window.start,
            "note": balance.recorded.note if balance.recorded else None,
        })
    return rows, findings


def _row_id(db: Any, firm_id: str, client_id: str, gstin: str, statement: str, window_start: str) -> Optional[str]:
    rows = (db.table("gst_portal_statement_openings").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin)
            .eq("statement", statement).eq("window_start", window_start).limit(1).execute().data) or []
    return rows[0]["id"] if rows else None


def record(db: Any, *, firm_id: str, client_id: str, gstin: str, statement: str, window_start: str, figures: rule.Figures, note: Optional[str],
           recorded_by: Optional[str]) -> dict:
    """Record (or replace) what the portal showed as this window opened. `recorded_by` is the internal user id."""
    row_id = _row_id(db, firm_id, client_id, gstin, statement, window_start)
    if row_id:
        (db.table("gst_portal_statement_openings").update({
            "igst_paise": figures["igst"], "cgst_paise": figures["cgst"], "sgst_paise": figures["sgst"], "cess_paise": figures["cess"],
            "note": note, "recorded_by": recorded_by, "updated_at": datetime.now(timezone.utc).isoformat()})
         .eq("id", row_id).eq("firm_id", firm_id).execute())
        return {"id": row_id, "created": False}
    made = db.table("gst_portal_statement_openings").insert({
        "firm_id": firm_id, "client_id": client_id, "gstin": gstin, "statement": statement, "window_start": window_start,
        "igst_paise": figures["igst"], "cgst_paise": figures["cgst"], "sgst_paise": figures["sgst"], "cess_paise": figures["cess"],
        "note": note, "recorded_by": recorded_by}).execute().data or []
    return {"id": made[0].get("id") if made else None, "created": True}


def forget(db: Any, *, firm_id: str, client_id: str, gstin: str, statement: str, window_start: str) -> bool:
    """Take a recorded figure back: the balance is then carried from an earlier one, or not recorded. It never means nil."""
    row_id = _row_id(db, firm_id, client_id, gstin, statement, window_start)
    if row_id is None:
        return False
    db.table("gst_portal_statement_openings").delete().eq("id", row_id).eq("firm_id", firm_id).execute()
    return True

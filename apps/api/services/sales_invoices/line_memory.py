"""The HSN or SAC a firm uses for each line description, learned as invoices are saved."""

import re
import logging
from datetime import datetime, timezone
from typing import Optional
from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.sales_invoices")


def _normalize_desc(description: Optional[str]) -> str:
    """Normalise a line description into a stable lookup key: lower-cased,
    whitespace-collapsed, trimmed. Used to match HSN/SAC suggestions (migration
    101). Pure string handling — no tax/financial meaning."""
    return re.sub(r"\s+", " ", (description or "").strip()).lower()


def _record_hsn_preferences(db, firm_id: str, client_id: str, lines: list[dict]) -> None:
    """Learn the HSN/SAC a firm uses for each line description so the invoice form
    can auto-suggest it next time and reduce manual entry (CGST Rule 46(g): HSN/SAC
    is a mandatory tax-invoice field). The most recently / most frequently chosen
    code surfaces first, so a user override is prioritised on the next invoice.

    Pure UX metadata — this table is NEVER read by any GST, journal, or report
    code. Non-fatal: a failure here must never break an invoice save (same
    contract as the audit logger).
    """
    if not firm_id or not client_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    for ln in lines or []:
        try:
            desc = (ln.get("description") or "").strip()
            hsn = (ln.get("hsn_sac") or "").strip()
            if not desc or not hsn:
                continue
            key = _normalize_desc(desc)
            gst_rate_bps = ln.get("gst_rate_bps")
            existing = (
                db.table("hsn_sac_preferences")
                .select("id,use_count")
                .eq("firm_id", firm_id)
                .eq("client_id", client_id)
                .eq("description_key", key)
                .eq("hsn_sac", hsn)
                .limit(1)
                .execute()
            )
            if existing.data:
                row = existing.data[0]
                privileged_for(db).table("hsn_sac_preferences").update({
                    "use_count":          (row.get("use_count") or 0) + 1,
                    "last_used_at":       now_iso,
                    "sample_description": desc,
                    "gst_rate_bps":       gst_rate_bps,
                }).eq("id", row["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
            else:
                privileged_for(db).table("hsn_sac_preferences").insert({
                    "firm_id":            firm_id,
                    "client_id":          client_id,
                    "description_key":    key,
                    "sample_description": desc,
                    "hsn_sac":            hsn,
                    "gst_rate_bps":       gst_rate_bps,
                    "use_count":          1,
                    "last_used_at":       now_iso,
                }).execute()
        except Exception as e:
            _logger.warning("hsn preference record skipped: %s", e)

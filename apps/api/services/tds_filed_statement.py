"""Whether a deduction being recorded belongs on a TDS statement already recorded as filed (POST-B-170).

WHAT IT IS FOR
    A supplier payment, a purchase bill or a typed deduction dated in a quarter whose 26Q or 27Q the CA has recorded as filed goes into
    the register for that quarter, and the statement that went to the portal does not change. Nothing said so: the retraction of a
    challan does (`tds_challan_retraction_service.statement_note`), and a deduction joining the quarter did not.

IT WARNS AND REFUSES NOTHING, by the owner's decision of 24-12-2026. June's bank statement is worked in July, after June's returns are
in, and the January to March statement is due on 31 May, after most books are closed, so a refusal would stop ordinary lawful work. The
money was paid and the tax was withheld: the books must say so, and the quarter needs a correction statement.

A FAILED READ SAYS NOTHING AND IS REPORTED, for the reason the challan's note gives: the document has posted by then, and a payment that
was recorded correctly is not failed because a warning could not be worked out.
"""
from __future__ import annotations

import logging

from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.tds.filed_statement")

#: A statement the CA has recorded as sent to the portal. `revised` is a later version of one that was.
FILED_STATEMENT_STATUSES = ("filed", "revised")


def is_filed(db, *, firm_id: str, client_id: str, financial_year: str, quarter: str, return_type: str) -> bool:
    """True where this client's statement of this kind for this quarter is recorded as filed or revised."""
    if db is None or not (firm_id and client_id):
        return False
    try:
        rows = (privileged_for(db).table("tds_returns").select("id, status")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("return_type", return_type)
                .eq("financial_year", financial_year).eq("quarter", quarter)
                .in_("status", list(FILED_STATEMENT_STATUSES)).execute().data) or []
    except Exception as exc:                                # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="tds.filed_statement.is_filed", firm_id=firm_id, client_id=client_id)
        return False
    return bool(rows)

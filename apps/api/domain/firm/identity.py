"""WHICH COLUMN HOLDS THE FIRM'S OWN GSTIN, AND WHY THERE ARE TWO.

WHAT WAS WRONG

`public.firms` carries BOTH `gst_number` (migration 003, with a shape CHECK) and
`gstin` (added by migration 014, given the same CHECK by 112/316). Nothing has
ever synced them, and the two sides of the product picked different ones:

  * BOTH screens wrote `gst_number`, straight over PostgREST — the Settings firm
    profile and the onboarding wizard's update step;
  * every backend reader read `gstin` — `invoice_pdf_service._firm_party` puts it
    on the CA's own fee invoice as the SUPPLIER's GSTIN (CGST Rule 46(a)), the
    same module's fallback decides CGST+SGST against IGST from
    `_state_code(firm["gstin"])`, `routers/onboarding` reports
    `gstin_configured` from it, and `routers/practice` provisions the
    firm-as-internal-client with it.

So a CA who typed their GSTIN into Settings got an invoice with no supplier
GSTIN on it and, because `_state_code(None)` is None, the whole tax on a LOCAL
supply landed in IGST. `POST /api/onboarding/firm` writes `gstin` correctly —
but the onboarding SCREEN does not call it for the update step, so which path a
firm came through decided whether its own GSTIN was readable at all.

MEASURED, because the severity turns on it: on 17-09-2026 production held 2
firms with BOTH columns NULL on both. So this was latent, not live — it became
live the moment anybody typed a GSTIN into Settings. The same shape as
`capital_wip` and the FX revaluation: built, reachable, and structurally nil.

THE RULE

    `gstin` is the column, written by one writer and read through one function.

One writer — `PATCH /api/firms/profile`, where `domain/gst/gstin.problem_with`
runs the CHECK DIGIT the column's CHECK constraint cannot — and one reader,
below.

THE FALLBACK IS GONE (POST-B-305). Until 8-12-2026 `gstin_of` fell back to
`gst_number` for a firm saved before 17-09-2026. Migration 399 back-filled
`gstin` from it, and on 8-12-2026 production held no firm whose GSTIN was only
in `gst_number` and none where the two differed, so nothing reads it now and
the next migration drops the column. The reads stop first, in a change of
their own, so the API never names a column the database has just lost.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

#: The column the product writes and reads. Everything else is history.
CANONICAL_COLUMN = "gstin"

#: What a `select()` must name for `gstin_of` to be able to answer. A narrow
#: projection that omits it answers None — the same trap
#: `domain/accounting/opening_documents` records for `is_opening`.
COLUMNS = (CANONICAL_COLUMN,)


def gstin_of(firm: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The firm's own GSTIN, from whichever column carries it.

    `None` where the firm has not recorded one — which is a real state, not an
    error: a practice below the §22 threshold has no registration to record, and
    `invoice_pdf_service` already prints a fee invoice without one.
    """
    if not firm:
        return None
    for column in COLUMNS:
        value = firm.get(column)
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
    return None


def writes(gstin: Optional[str]) -> dict:
    """The column(s) a firm-profile save sets for a GSTIN.

    Only the canonical one, the only one there is.
    """
    return {CANONICAL_COLUMN: (gstin or None)}

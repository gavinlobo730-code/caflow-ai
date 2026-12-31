"""The invoice furnishing facility, and the returns of a composition dealer and an e-commerce operator."""

from __future__ import annotations


from typing import Optional
from fastapi import HTTPException
from models.gst_period import PeriodMMYYYY
from core.authz import assert_client_access
from models.fy import FYLabel


def compute_iff(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str], current_user: dict):
    """One month's Invoice Furnishing Facility — CGST Rule 59(2).

    A QRMP filer furnishes GSTR-1 once a quarter, and their customer's input
    tax credit rests on s.16(2)(aa) — the SUPPLIER's furnished invoice as
    communicated in GSTR-2B. So a January invoice reaches the buyer's 2B in
    April unless this facility is used: months 1 and 2 of a quarter, documents
    to a REGISTERED person only, between the 1st and the 13th of the following
    month.

    `period` is a CALENDAR MONTH and is deliberately not widened to the client's
    filing frequency, which every other return endpoint here does. Widening it
    would answer with the quarter — the very thing the facility exists to get
    ahead of.

    `gstin` selects the REGISTRATION (GST-20); omitting it means the primary.

    Optional in the strict sense — nothing is owed if it is not used — so this
    raises no deadline and refuses no return. Writes nothing and transmits
    nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    from services import gst_iff_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    registration = regs.resolve(db, firm_id, client_id, gstin)
    return gst_iff_service.month(db, firm_id, client_id, period, registration.gstin)


def compute_cmp08(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str], interest_paise: int, current_user: dict):
    """FORM GST CMP-08 for one quarter — a COMPOSITION registration's flat-rate
    statement under CGST s.10 (GST-25), never GSTR-1/GSTR-3B.

    `gstin` selects the registration (GST-20); omitting it means the primary —
    the common case for a small composition dealer holding one GSTIN. A
    registration that is not composition, or a GSTIN the client does not hold,
    is refused with a 422 naming which.

    `interest_paise` is the CA's own figure (row 4) — s.50(1) interest on a
    late CMP-08 depends on how late the PAYMENT actually was, which this
    computation has no visibility into; see domain/gst/composition.py.

    The central half of each rate is read off Rule 7 and the State half in Maharashtra alone: `composition_rates_note` on the
    response says which — and this reads and writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import gst_return_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return gst_return_service.cmp08_statement(
            db, firm_id, client_id, period, gstin,
            interest_paise=interest_paise)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def compute_gstr8(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str], current_user: dict):
    """FORM GSTR-8 for one month — a s.52 e-commerce operator's TCS statement
    (GST-25), built from the seller-supply rows recorded under
    `/api/ecommerce-operator/supplies`, never from this client's own books.

    `gstin` selects the registration (GST-20); omitting it means the primary.
    A registration that is not a TCS_COLLECTOR, or a GSTIN the client does not
    hold, is refused with a 422 naming which.

    This CHECKS the CA-entered IGST/CGST/SGST split against the statutory
    rate band rather than deriving it — see `domain/gst/gstr8.py` for why.
    The State half of the rate is read in Maharashtra alone: `gstr8_rates_note` on the response says which. It reads and
    writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import gst_return_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return gst_return_service.gstr8_statement(
            db, firm_id, client_id, period, gstin)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def compute_gstr4_annual(*, client_id: str, financial_year: FYLabel, gstin: Optional[str], current_user: dict):
    """FORM GSTR-4 Annual for one financial year — a COMPOSITION
    registration's annual return under CGST s.39(2)/Rule 62(1)(ii) (GST-25), built
    from Tables 4A-4D recorded under `/api/gstr4-annual/*` plus Table 5,
    which is four already-computed CMP-08 statements summed.

    `gstin` selects the registration (GST-20); omitting it means the
    primary. A registration that is not COMPOSITION, or a GSTIN the client
    does not hold, is refused with a 422 naming which.

    Reads and writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import gstr4_annual_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return gstr4_annual_service.gstr4_annual_statement(
            db, firm_id, client_id, financial_year, gstin)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

"""Tax paid before the return is furnished (IT Act s.140A): the challans, and how the total lands."""

from __future__ import annotations


from fastapi import HTTPException
from typing import Optional
from domain.day_text import day_text
from core.authz import assert_client_access
from services import self_assessment_service
from models.fy import FYLabel
from core import db_provider
from models.income_tax_requests import SelfAssessmentChallanIn
from services.income_tax import return_working

_db = db_provider.service_db


def list_self_assessment_challans(*, client_id: str, fy: FYLabel, tax_due_paise: Optional[int], interest_due_paise: Optional[int], fee_due_paise:
                                  Optional[int], current_user: dict):
    """Every §140A challan for one client-year, and how the total lands.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    assert_client_access(current_user, client_id)
    return return_working._about_year(self_assessment_service.position(
        _db(), firm_id=current_user["firm_id"], client_id=client_id,
        financial_year=fy, tax_due_paise=tax_due_paise,
        interest_due_paise=interest_due_paise, fee_due_paise=fee_due_paise), fy)


def create_self_assessment_challan(*, req: SelfAssessmentChallanIn, current_user: dict):
    """Record a Challan 280 against a client-year.

    A DUPLICATE IS REFUSED WITH A SENTENCE. The same BSR code, deposit date and
    serial number is the same payment, and recording it twice would double the
    credit claimed on the return — the one error this table can cause on its
    own. Migration 407's unique index is the backstop; this is the message.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    assert_client_access(current_user, req.client_id)
    db = _db()
    existing = (db.table("self_assessment_challans")
                .select("id, bsr_code, deposit_date, challan_serial_no")
                .eq("firm_id", current_user["firm_id"])
                .eq("bsr_code", req.bsr_code)
                .eq("deposit_date", req.deposit_date.isoformat())
                .eq("challan_serial_no", req.challan_serial_no)
                .limit(1).execute())
    if existing.data:
        raise HTTPException(status_code=409, detail=(
            f"Challan {req.challan_serial_no} deposited on "
            f"{day_text(req.deposit_date)} at BSR {req.bsr_code} is already "
            f"recorded. The same three particulars are the same payment, and "
            f"entering it twice would claim the credit twice on the return."))
    # THE PAYLOAD IS A LITERAL AT THE CALL SITE, not a dict built above and
    # passed by name. `test_backend_columns_exist_pg` reads inserts as
    # LITERALS and counts a payload reached through a name as unreadable —
    # and PostgREST rejects the WHOLE write with PGRST204 for one wrong key,
    # so an unreadable payload is exactly where a typo has nothing else to
    # catch it. The same decision the §32(1)(iia) asset write records.
    res = db.table("self_assessment_challans").insert({
        "firm_id": current_user["firm_id"],
        "client_id": req.client_id,
        "financial_year": req.financial_year,
        "bsr_code": req.bsr_code,
        "deposit_date": req.deposit_date.isoformat(),
        "challan_serial_no": req.challan_serial_no,
        "tax_paise": req.tax_paise,
        "surcharge_paise": req.surcharge_paise,
        "cess_paise": req.cess_paise,
        "interest_paise": req.interest_paise,
        "fee_paise": req.fee_paise,
        "total_paise": req.total_paise,
        "major_head": req.major_head,
        "minor_head": req.minor_head,
        "bank_name": req.bank_name,
        "notes": req.notes,
        "created_by": current_user.get("id"),
    }).execute()
    return (res.data or [{}])[0]


def delete_self_assessment_challan(*, challan_id: str, current_user: dict):
    """Remove a challan recorded in error.

    Nothing is posted by recording one, so nothing is unwound by removing one:
    this table holds the record of a payment made at a bank, not a journal. A
    challan the client actually paid should be corrected rather than deleted,
    which is why the screen asks.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    db = _db()
    # The client scope is checked off the ROW rather than off a caller-supplied
    # client_id — a challan id alone must not authorise a read of somebody
    # else's client, and the firm filter is the primary isolation control.
    found = (db.table("self_assessment_challans").select("id, client_id")
             .eq("id", challan_id).eq("firm_id", current_user["firm_id"])
             .limit(1).execute())
    if not found.data:
        raise HTTPException(status_code=404, detail="Challan not found")
    assert_client_access(current_user, str(found.data[0].get("client_id")), detail="Challan not found")
    (db.table("self_assessment_challans").delete().eq("id", challan_id)
     .eq("firm_id", current_user["firm_id"]).execute())
    return {"id": challan_id}

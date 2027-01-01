"""The statutory bonus: a year's register, its declaration and a disqualification."""

from typing import cast

from core.authz import assert_client_access
from services import personal_data_access
from services.payroll_access_service import employee_of_client as _employee_of_client
from core import db_provider
from models.fy import FYLabel
from models.payroll_requests import BonusDeclarationIn, BonusDisqualificationIn

_db = db_provider.service_db


def bonus_register_for_year(*, client_id: str, accounting_year: FYLabel, current_user: dict):
    """Who is owed statutory bonus for this accounting year, and why.

    Every employee on the master appears, INCLUDING those the Act does not
    reach — a register that silently drops them cannot be checked against the
    payroll. Each carries its own reason (§2(13)'s ceiling, §8's thirty days,
    §9's forfeiture) or its own gap.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    from services import bonus_register_service as svc
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the bonus register",
                                route="/api/payroll/bonus-register", client_id=client_id)
    return svc.read_register(
        db, firm_id=current_user.get("firm_id") or "",
        client_id=client_id, accounting_year=accounting_year)


def put_bonus_declaration(*, data: BonusDeclarationIn, current_user: dict):
    """Record the employer's §10/§11 rate and §12 minimum wage for the year."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    from services import bonus_register_service as svc
    row = svc.save_declaration(
        db, firm_id=current_user.get("firm_id") or "", client_id=data.client_id,
        accounting_year=data.accounting_year, rate_bps=cast(int, data.rate_bps),   # the request is refused without one
        allocable_surplus_paise=data.allocable_surplus_paise,
        minimum_wage_monthly_paise=data.minimum_wage_monthly_paise,
        scheduled_employment=data.scheduled_employment, notes=data.notes,
        actor_id=current_user.get("id"), governing_law=data.governing_law,
    )
    from services.audit_service import log_event
    log_event(
        current_user.get("firm_id") or "", "bonus_declaration",
        str(row.get("id") or data.client_id), "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"accounting_year": data.accounting_year,
                  "rate_bps": data.rate_bps,
                  "governing_law": data.governing_law,
                  "minimum_wage_monthly_paise": data.minimum_wage_monthly_paise},
    )
    return row


def put_bonus_disqualification(*, data: BonusDisqualificationIn, current_user: dict):
    """Record a §9 forfeiture for one employee for one accounting year.

    AUDITED, because it takes a statutory debt away from a person. Replacing
    an existing record for the same employee and year is an update rather than
    a second row — the UNIQUE key says so — so a correction is possible and a
    duplicate is not.
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    firm_id = current_user.get("firm_id") or ""
    _employee_of_client(db, current_user, data.employee_id, data.client_id)
    existing = (
        db.table("bonus_disqualifications").select("id")
        .eq("firm_id", firm_id).eq("employee_id", data.employee_id)
        .eq("accounting_year", data.accounting_year).limit(1).execute().data
    ) or []
    payload = {"ground": data.ground, "dismissed_on": data.dismissed_on,
               "notes": data.notes}
    if existing:
        # The tenant filter on the UPDATE as well as the id: the service-role
        # key bypasses RLS, so the app-layer filter is the isolation control.
        # Columns written out rather than passed as `payload`, so the column
        # ratchet can read which ones this touches.
        (db.table("bonus_disqualifications").update({
            "ground": data.ground,
            "dismissed_on": data.dismissed_on,
            "notes": data.notes,
         }).eq("firm_id", firm_id).eq("id", existing[0]["id"]).execute())
        row = {**existing[0], **payload}
    else:
        # Written out rather than spread, so the NOT NULL ratchet
        # (tests/test_backend_inserts_supply_every_required_column_pg.py) can
        # read what this insert actually supplies.
        inserted = db.table("bonus_disqualifications").insert({
            "firm_id": firm_id, "client_id": data.client_id,
            "employee_id": data.employee_id,
            "accounting_year": data.accounting_year,
            "created_by": current_user.get("id"),
            "ground": data.ground,
            "dismissed_on": data.dismissed_on,
            "notes": data.notes,
        }).execute()
        row = (inserted.data or [{}])[0]
    from services.audit_service import log_event
    log_event(
        firm_id, "bonus_disqualification", data.employee_id, "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"accounting_year": data.accounting_year,
                  "ground": data.ground, "dismissed_on": data.dismissed_on},
    )
    return row


def delete_bonus_disqualification(*, client_id: str, employee_id: str, accounting_year: FYLabel, current_user: dict):
    """Undo a §9 forfeiture. It takes a statutory debt away from a person, so
    recording one in error must be correctable."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user.get("firm_id") or ""
    _employee_of_client(db, current_user, employee_id, client_id)
    db.table("bonus_disqualifications").delete().eq("firm_id", firm_id).eq(
        "employee_id", employee_id).eq("accounting_year", accounting_year).execute()
    from services.audit_service import log_event
    log_event(
        firm_id, "bonus_disqualification", employee_id, "delete",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        old_data={"accounting_year": accounting_year},
    )
    return {"removed": True}

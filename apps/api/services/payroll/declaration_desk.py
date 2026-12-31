"""Employees' tax declarations: recorded, listed and checked against their proofs (Rule 26C, Form 12BB)."""

from fastapi import HTTPException
from datetime import datetime, timezone
from models.payroll import DeclarationIn, DeclarationVerifyIn
from core.authz import assert_client_access
from services.timeline_service import timeline_service
from services import it_declaration_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from domain.tds.provisions import provision
from domain.payroll import declarations as decl_domain
from core import db_provider
from models.fy import FYLabel
from domain.money_sentence import rupee_text
from services.payroll import slip_inputs

_db = db_provider.service_db


# ─── Employee income-tax declarations (IT Act §192, Rule 26C / Form 12BB) ─────
#
# Three statutory objects, kept apart — see domain/payroll/declarations.py for
# why conflating any two of them gets §192 wrong:
#   * the REGIME INTIMATION to the employer (Circular 04/2023) — withholding;
#   * the §115BAC(6) ELECTION (Form 10-IEA or the return) — the assessment;
#   * the FORM 12BB statement (Rule 26C) — the evidence.
def upsert_declaration(*, body: DeclarationIn, current_user: dict):
    """Record or replace an employee's declaration for a financial year.

    Submitted, not draft: a declaration reaching this endpoint is one the
    employee is standing behind, and payroll withholds on it from the next run.
    Its Chapter VI-A lines are replaced wholesale rather than merged — a
    declaration is a statement of the whole year's intent, and merging would
    leave a withdrawn investment silently in place.

    Validation refuses what cannot be given effect (a missing landlord PAN
    above the Rule 26C threshold, a section this module does not compute) and
    reports separately, without refusing, the things a CA must know — chiefly
    that an old-regime intimation is not a §115BAC(6) election.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)

    candidate = decl_domain.Declaration(
        employee_id=body.employee_id,
        fy=body.fy,
        regime=body.regime,
        status=decl_domain.STATUS_SUBMITTED,
        rent_paid_declared_paise=max(0, body.rent_paid_declared_paise),
        landlord_name=body.landlord_name or "",
        landlord_address=body.landlord_address or "",
        landlord_pan=(body.landlord_pan or "").upper(),
        rent_is_metro=bool(body.rent_is_metro),
        lta_declared_paise=max(0, body.lta_declared_paise),
        home_loan_interest_declared_paise=max(0, body.home_loan_interest_declared_paise),
        lender_name=body.lender_name or "",
        lender_pan=(body.lender_pan or "").upper(),
        other_income_declared_paise=max(0, body.other_income_declared_paise),
        house_property_loss_declared_paise=max(0, body.house_property_loss_declared_paise),
        other_tds_declared_paise=max(0, body.other_tds_declared_paise),
        other_tcs_declared_paise=max(0, body.other_tcs_declared_paise),
    )
    for it in body.items:
        candidate.items.append(decl_domain.DeclarationItem(
            section=it.section,
            label=it.label or "",
            amount_declared_paise=max(0, it.amount_declared_paise),
            proof_reference=it.proof_reference or "",
            proof_attachments=it.proof_attachments or [],
        ))

    problems = decl_domain.validate(candidate)
    if problems:
        raise HTTPException(status_code=422, detail={"message": "The declaration was not saved.", "problems": problems})

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    _employee_of_client(db, current_user, body.employee_id, body.client_id)

    # ONE TRANSACTION (migration 548, POST-A-340): the header is written, every verified column is RESET, the lines are replaced
    # wholesale and the declaration's row is locked meanwhile, all inside `file_it_declaration`. It used to be an upsert on the
    # (employee_id, fy) index, a delete of the old lines and an insert per line, with no put-back at all, so two filings at the
    # same instant could leave the header of one beside the lines of the other. The staff door replaces a VERIFIED declaration as it
    # always has (`refuse_verified=False`): re-declaring means the figures claimed are no longer the figures the CA checked, and
    # carrying the old verdict forward would let a raised claim inherit the proof for a smaller one.
    try:
        decl_id = it_declaration_service.file_declaration(
            db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=body.employee_id, fy=body.fy,
            regime=body.regime,
            rent_paid_declared_paise=max(0, body.rent_paid_declared_paise),
            landlord_name=body.landlord_name or "", landlord_address=body.landlord_address or "",
            landlord_pan=(body.landlord_pan or "").upper(), rent_is_metro=bool(body.rent_is_metro),
            lta_declared_paise=max(0, body.lta_declared_paise),
            home_loan_interest_declared_paise=max(0, body.home_loan_interest_declared_paise),
            lender_name=body.lender_name or "", lender_pan=(body.lender_pan or "").upper(),
            other_income_declared_paise=max(0, body.other_income_declared_paise),
            house_property_loss_declared_paise=max(0, body.house_property_loss_declared_paise),
            other_tds_declared_paise=max(0, body.other_tds_declared_paise),
            other_tcs_declared_paise=max(0, body.other_tcs_declared_paise),
            # Already parsed and normalised by DeclarationItemIn: what is stored is the shape `domain/attachments` produced,
            # never what the caller sent.
            items=[{"section": i.section, "label": i.label, "amount_declared_paise": i.amount_declared_paise,
                    "proof_reference": i.proof_reference, "proof_attachments": i.proof_attachments or []}
                   for i in candidate.items],
            refuse_verified=False)
    except it_declaration_service.DeclarationBusy as exc:
        raise HTTPException(status_code=409, detail="This declaration was being changed at the same moment. Reload it and "
                                                    "record it again.") from exc
    except it_declaration_service.DeclarationOutOfScope as exc:
        raise HTTPException(status_code=404, detail="Employee not found.") from exc

    timeline_service.log(
        body.client_id, "work", "IT Declaration Recorded",
        f"Tax declaration recorded for {body.fy} on the "
        f"{body.regime} regime", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_it_declaration", entity_id=decl_id,
        actor_id=current_user.get("auth_user_id"))

    return {
        "declaration_id": decl_id,
        "problems": [],
        "notices": decl_domain.notices(candidate),
    }


#: The provisions the declarations screen names beside a claim (domain/tds/provisions.py holds both Acts' words).
_DECLARED_PROVISIONS = ("reported_to_employer", "rent_allowance", "leave_travel", "home_loan_interest", "declared_deductions", "standard_deduction", "default_regime",
                        "salary_estimate")


def list_declarations(*, client_id: str, fy: FYLabel, current_user: dict):
    """Every declaration for a client and financial year, with what is wrong
    with it and what the CA must know about it.

    PROBLEMS are reasons a claim cannot be allowed as it stands — a missing
    landlord PAN above the Rule 26C threshold, a section this module cannot
    give effect to. NOTICES are things that do not block: an old-regime
    intimation that still needs Form 10-IEA, a claim the new regime disallows,
    proofs outstanding with the fourth quarter approaching.

    Both are computed here rather than by the caller. A declaration an employee filed before 25-10-2026 was written straight
    through PostgREST and never passed through validate(), so for those this list is the first place anyone sees what is wrong
    with what they filed; since then the employee's own door (`PUT /api/portal/employee/tax-declaration`) applies the same
    validation before anything is stored.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    # What each claim's provision is called in this year's Act, so the screen labels a claim without knowing which Act that is (POST-A-899).
    named = {name: provision(name, fy_label=fy, short=True) for name in _DECLARED_PROVISIONS}
    named.update({key: provision(f"claim_{key}", fy_label=fy, short=True) for key in decl_domain.VALID_SECTIONS})

    heads = (db.table("payroll_it_declarations").select("*")
             .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
             .eq("fy", fy).execute().data) or []
    items_by_decl: dict = {}
    if heads:
        rows = (db.table("payroll_it_declaration_items").select("*")
                .in_("declaration_id", [h["id"] for h in heads]).execute().data) or []
        for r in rows:
            items_by_decl.setdefault(r.get("declaration_id"), []).append(r)

    out = []
    for h in heads:
        d = slip_inputs._declaration_from_rows(h, items_by_decl.get(h["id"], []))
        out.append({**h,
                    "items": items_by_decl.get(h["id"], []),
                    # PROBLEMS as well as notices, because an employee filing
                    # through the portal writes the tables directly and never
                    # passes through this module's validate(). Rule 26C lives
                    # here, in one place; this list is where the person who has
                    # to act on it sees it. A declaration missing the landlord's
                    # PAN is a claim that cannot be allowed as it stands, and
                    # the CA needs to know that before Q4, not after.
                    "problems": decl_domain.validate(d),
                    "notices": decl_domain.notices(d)})
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the employees' tax declarations",
                                route="/api/payroll/declarations", client_id=client_id)
    return {"declarations": out, "provisions": named}


def verify_declaration(*, declaration_id: str, body: DeclarationVerifyIn, current_user: dict):
    """Record what the proofs actually support.

    A verified amount may be LESS than what was declared and never more; the
    domain layer refuses the reverse and migration 296 carries the same rule as
    a CHECK constraint, because a table's own rules are the last line of defence for a write that reaches it by any door.

    `proofs_verified` is the switch that matters. Until it is set, the declared
    figures keep reducing tax for the first three quarters; from the fourth they
    stop, because §192(1) makes the EMPLOYER answerable for a correct deduction
    and an unproved claim left in place becomes a Q4 shortfall with no salary
    left to recover it from.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    db = _db()

    head = (db.table("payroll_it_declarations").select("*")
            .eq("id", declaration_id).eq("firm_id", current_user["firm_id"])
            .eq("client_id", body.client_id)
            .maybe_single().execute().data)
    if not head:
        raise HTTPException(status_code=404, detail="Declaration not found")

    rows = (db.table("payroll_it_declaration_items").select("*")
            .eq("declaration_id", declaration_id).execute().data) or []
    by_section = {r.get("section"): r for r in rows}

    def _proved(value, declared_field: str, label: str) -> int:
        """A proof may support LESS than was claimed, never more."""
        declared = int(head.get(declared_field) or 0)
        if value is None:
            return int(head.get(declared_field.replace("declared", "verified")) or 0)
        if value > declared:
            raise HTTPException(
                status_code=422,
                detail=f"{label}: {rupee_text(value)} verified against "
                       f"{rupee_text(declared)} declared. A proof can support less "
                       f"than was claimed, never more — raise the declaration first.")
        return max(0, int(value))

    now = datetime.now(timezone.utc).isoformat()

    for it in body.items:
        row = by_section.get(it.section)
        if not row:
            raise HTTPException(
                status_code=422,
                detail=f"No {it.section} line was declared, so there is nothing to "
                       f"verify against it.")
        declared = int(row.get("amount_declared_paise") or 0)
        verified = int(it.amount_verified_paise or 0)
        if verified > declared:
            raise HTTPException(
                status_code=422,
                detail=f"{it.section}: {rupee_text(verified)} verified against "
                       f"{rupee_text(declared)} declared. A proof can support less "
                       f"than was claimed, never more — raise the declaration first.")
        # Spelled out rather than assembled so the column check can read it.
        # `proof_attachments` is omitted entirely when the request did not send
        # it: None means UNCHANGED and an empty list REMOVES, so writing
        # `or []` here would wipe an employee's uploads every time a CA saved
        # a verified amount without re-sending them.
        patch = {
            "amount_verified_paise": max(0, verified),
            "status": it.status or decl_domain.ITEM_VERIFIED,
            "proof_reference": it.proof_reference or row.get("proof_reference") or "",
        }
        if it.proof_attachments is not None:
            patch["proof_attachments"] = it.proof_attachments
        db.table("payroll_it_declaration_items").update(
            patch).eq("id", row["id"]).execute()

    # Spelled out rather than assembled, so the column check can read it.
    db.table("payroll_it_declarations").update({
        "proofs_verified": bool(body.proofs_verified),
        "rent_paid_verified_paise": _proved(
            body.rent_paid_verified_paise, "rent_paid_declared_paise", "Rent"),
        "lta_verified_paise": _proved(
            body.lta_verified_paise, "lta_declared_paise", "Leave travel"),
        "home_loan_interest_verified_paise": _proved(
            body.home_loan_interest_verified_paise,
            "home_loan_interest_declared_paise", "Home loan interest"),
        "status": (decl_domain.STATUS_VERIFIED if body.proofs_verified
                   else head.get("status") or decl_domain.STATUS_SUBMITTED),
        "verified_at": now if body.proofs_verified else head.get("verified_at"),
        "verified_by": (current_user.get("id") if body.proofs_verified
                        else head.get("verified_by")),
        "updated_at": now,
    }).eq("id", declaration_id).execute()

    timeline_service.log(
        body.client_id, "work", "IT Declaration Verified",
        f"Investment proofs reviewed for {head.get('fy')}", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_it_declaration", entity_id=declaration_id,
        actor_id=current_user.get("auth_user_id"))

    return {"declaration_id": declaration_id, "problems": []}

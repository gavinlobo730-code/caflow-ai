"""Profit per the accounts down to taxable income, and the clauses of FORM 3CD this product can honestly answer."""

from __future__ import annotations


from fastapi import HTTPException
from fastapi.responses import Response
from typing import Literal, Optional
from services.audit_service import log_event
from core.authz import assert_client_access
from core.permissions import can_user
from models.fy import FYLabel
from core import db_provider
from models.income_tax_requests import BookToTaxBridgeRequest, Clause40ConcernIn, Clause40LedgerIn, Form3cdManualClauses
from services.income_tax import return_working

_db = db_provider.service_db


def book_to_tax_bridge(*, req: BookToTaxBridgeRequest, current_user: dict):
    """Profit per the accounts, down to taxable income, one named adjustment at
    a time.

    The §32 figure is READ from the block register rather than taken from the
    caller — that was the whole reason the bridge sat unreachable. Where the
    block register is incomplete the figure is withheld and the bridge marks
    ITSELF incomplete, which is exactly what it was built to do: assuming the
    two depreciation figures equal would make the bridge foot perfectly while
    understating the difference to nil, and a bridge that reconciles and lies is
    worse than one that refuses to reconcile.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, req.client_id)
    from domain.income_tax import bridge_fixed_assets
    from domain.income_tax.book_to_tax_bridge import GRATUITY_1961, GRATUITY_2025, TAX_ON_INCOME_1961, TAX_ON_INCOME_2025, build_bridge
    from domain.tds.vocabulary import ACT_2025, act_for_fy
    from services import book_to_tax_service as _b2t

    section_32 = None
    db = _db()
    from services.section_32_service import section_32_service
    section_32 = section_32_service.assemble(
        db, current_user["firm_id"], req.client_id, req.fy)

    # THE THREE DERIVABLE INPUTS. A caller's value wins; anything omitted is
    # read out of these books and carries a sentence saying so. A figure that
    # could not be read comes back None and is passed as 0 WITH ITS REASON —
    # zero depreciation in the accounts and depreciation that could not be read
    # are different facts, and the bridge's `reasons` is where the second one
    # belongs.
    resolved = _b2t.resolve_inputs(
        db, current_user["firm_id"], req.client_id, req.fy, current_user,
        book_profit_paise=req.book_profit_paise,
        disallowances_paise=req.disallowances_paise,
        depreciation_per_books_paise=req.depreciation_per_books_paise)
    unreadable = [d.source for d in resolved.values() if d.value is None]

    bridge = build_bridge(
        book_profit_paise=resolved["book_profit"].value or 0,
        tax_on_income_paise=resolved["tax_on_income"].value or 0,
        tax_on_income_reference=(TAX_ON_INCOME_2025 if act_for_fy(req.fy) == ACT_2025 else TAX_ON_INCOME_1961),
        gratuity_provided_paise=resolved["gratuity_provided"].value or 0,
        gratuity_reference=(GRATUITY_2025 if act_for_fy(req.fy) == ACT_2025 else GRATUITY_1961),
        fixed_assets=bridge_fixed_assets.lines({k: resolved[k].value or 0 for k in bridge_fixed_assets.KEYS}, act_for_fy(req.fy) == ACT_2025),
        disallowances_paise=resolved["disallowances"].value or 0,
        depreciation_per_books_paise=(
            resolved["depreciation_per_books"].value or 0),
        depreciation_under_section_32_paise=(
            section_32["allowance_paise"]
            if section_32 and section_32["allowance_is_complete"] else None),
        brought_forward_loss_set_off_paise=req.brought_forward_loss_set_off_paise,
    )
    return return_working._about_year({
        "book_profit_paise": bridge.book_profit_paise,
        "lines": [
            {"label": l.label, "amount_paise": l.amount_paise,
             "direction": l.direction, "reference": l.reference,
             "derived": l.derived, "note": l.note}
            for l in bridge.lines
        ],
        "taxable_income_paise": bridge.taxable_income_paise,
        # A figure that could not be READ makes the bridge incomplete, for the
        # same reason a withheld §32 figure does: it foots on a zero that is
        # not a measurement.
        "is_complete": bridge.is_complete and not unreadable,
        "missing": list(bridge.missing),
        "reasons": list(bridge.reasons) + unreadable
                   + [resolved[k].source for k in ("tax_on_income", "gratuity_provided", "asset_value_loss") if not resolved[k].derived]
                   + [_b2t.BF_LOSS_IS_NOT_DERIVED],
        "foots": bridge.foots(),
        # Where each input came from, so a reader can tell a figure this
        # product derived from one somebody typed.
        "inputs": {k: v.to_dict() for k, v in resolved.items()},
        # The §32 answer beside the bridge, so a CA who sees "incomplete" can
        # see WHY without a second request.
        "section_32": section_32,
    }, req.fy)


# ── Form 3CD (IT-11) — the statement of particulars annexed to a tax audit ──
# report. See domain/income_tax/form_3cd.py for the clause vocabulary (which
# clauses this product derives, and why the rest are named rather than
# guessed) and services/form_3cd_service.py for where each derived figure
# comes from. Every derived clause reuses an existing module — nothing here
# recomputes §32, §43B(h), MSMED §16 interest, brought-forward losses, TDS
# compliance or the GST-registration split.
def form_3cd_register(*, client_id: str, fy: FYLabel, nature: Optional[str], bank_rate_bps: Optional[int], current_user: dict,
                      bank_rate_since_bps: Optional[int] = None):
    """The 44-clause register: every clause this product can honestly answer,
    computed from the books, and every other clause named with the reason —
    or the CA's own recorded answer, where one has been saved.

    Reads only. `PUT /form-3cd` is where a CA records a manual clause.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, client_id)
    db = _db()
    from services.form_3cd_service import build
    return build(
        db, current_user["firm_id"], client_id, fy,
        nature=nature, bank_rate_bps=bank_rate_bps, bank_rate_since_bps=bank_rate_since_bps, current_user=current_user)


def form_3cd_working_paper(*, client_id: str, fy: FYLabel, format: Literal["pdf", "xlsx"], nature: Optional[str], bank_rate_bps: Optional[int],
                           current_user: dict, bank_rate_since_bps: Optional[int] = None):
    """The register above as a printable working paper (PDF) or a spreadsheet: every clause with its number and heading, the answer
    and where it came from, and the basis of each. It is built by `services.form_3cd_service.build`, the function the register's own
    endpoint calls, so the file shows exactly what the screen shows; it carries what the CA has SAVED on the register, not what is typed
    and unsaved. A working paper, not Form 3CD as the portal takes it: nothing is filed or submitted, and no portal file is produced.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, client_id)
    db = _db()
    from domain.reporting.export_document import ExportRefused
    from services.form_3cd_service import build
    from services.report_export_service import export_form_3cd
    register = build(db, current_user["firm_id"], client_id, fy,
                     nature=nature, bank_rate_bps=bank_rate_bps, bank_rate_since_bps=bank_rate_since_bps, current_user=current_user)
    try:
        out = export_form_3cd(register, format, db=db, firm_id=current_user["firm_id"], client_id=client_id)
    except ExportRefused as e:
        # A refusal is the answer, in words, as on every other report file.
        raise HTTPException(status_code=422, detail=str(e)) from e
    return Response(
        content=out.content, media_type=out.media_type,
        headers={"Content-Disposition": f'attachment; filename="{out.filename}"'})


def _live_db():
    """The database, or a refusal in words: what these three read and write is kept nowhere else."""
    db = _db()
    return db


def clause_40_setup(*, client_id: str, current_user: dict):
    """What the CA has recorded for clause 40's ratios: the client's business, and which ledgers are the cost of making goods."""
    assert_client_access(current_user, client_id)
    from services import clause_40_service
    return clause_40_service.setup(_live_db(), current_user["firm_id"], client_id)


def record_clause_40_concern(*, req: Clause40ConcernIn, current_user: dict):
    """Record what the client's business is for clause 40 (ICAI Guidance Note on Tax Audit, paragraph 78.1)."""
    assert_client_access(current_user, req.client_id)
    from services import clause_40_service
    db, firm_id = _live_db(), current_user["firm_id"]
    was = clause_40_service.record_concern(db, firm_id=firm_id, client_id=req.client_id, concern=req.concern)
    log_event(firm_id, "client", req.client_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=was, new_data={"clause_40_concern": req.concern})
    return clause_40_service.setup(db, firm_id, req.client_id)


def record_clause_40_ledger(*, req: Clause40LedgerIn, current_user: dict):
    """Mark one ledger of the client's as a part of the cost of making goods (paragraph 78.6), or take the mark away."""
    assert_client_access(current_user, req.client_id)
    from services import clause_40_service
    db, firm_id = _live_db(), current_user["firm_id"]
    was = clause_40_service.record_ledger(db, firm_id=firm_id, client_id=req.client_id, account_id=req.account_id, part=req.part,
                                          recorded_by=current_user.get("id"))
    log_event(firm_id, "manufacturing_ledger", req.account_id, "update", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data={"client_id": req.client_id, **was},
              new_data={"client_id": req.client_id, "part": req.part})
    return clause_40_service.setup(db, firm_id, req.client_id)


def save_form_3cd_manual_clauses(*, client_id: str, fy: FYLabel, req: Form3cdManualClauses, current_user: dict):
    """Record the CA's own answers for clauses this product does not derive.

    Stored on `tax_audit_checklists` (migration 014) — a table that has
    existed since the first schema sweep with no reader or writer anywhere in
    this codebase until now. A clause code that is ALSO one this product
    derives is stored but never shown in its place: `GET /form-3cd` only
    consults a manual entry for a code absent from what it could derive, so a
    note saved against clause 18 can never shadow a live §32 figure.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, client_id)
    # Recording the checklist as finalised is an approver's act, asked PER PERSON (`can_user`) so a Partner's grid
    # decision is the answer here and in the service, which also refuses to reopen a finalised checklist.
    may_approve = can_user(current_user, "income_tax", "approve")
    if req.status == "finalised" and not may_approve:
        raise HTTPException(
            status_code=403,
            detail="Only someone who may approve income tax work can record the Form 3CD checklist as finalised.")
    db = _db()
    from services.form_3cd_service import FinalisedNeedsApprover, save_manual_clauses
    try:
        saved = save_manual_clauses(
            db, current_user["firm_id"], client_id, fy, req.clauses, req.status, may_approve=may_approve)
    except FinalisedNeedsApprover as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return saved

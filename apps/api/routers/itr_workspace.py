"""
ITR Preparation Workspace — Filing workflow, computation snapshots, disallowances, deductions, losses.
IT Act 1961 — Sections 139, 140, 40A(3), 43B, 72, 74, 80C–80JJAA.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.exceptions import _sqlstate, unhandled_failure
from core.ist_clock import assessment_year_for
from core.permissions import can_user, rbac
from core.authz import assert_client_access, can_access_client
from domain.day_text import day_text
from domain.income_tax.act_2025 import return_year
from models.common import api_response
from services.audit_service import audited
from services import named_row_ownership
from services.timeline_service import timeline_service
from models.fy import AYLabel, FYLabel, OptionalAYLabel
from core import db_provider
from core.query_day import query_day

router = APIRouter(prefix="/api/itr", tags=["itr_workspace"])
_logger = logging.getLogger("caflow.itr.router")


#: What `tax_computation_snapshots.regime` may hold — migration 427's CHECK,
#: and the vocabulary the computation screen's `regimeLabel()` already renders.
#:
#: WHY SEVEN AND NOT TWO. The CHECK migration 319 declared (copied from what
#: production enforced) allowed only 'new' and 'old', which
#: are the two answers to s.115BAC and nothing else. A company is taxed at the
#: normal rate or under s.115BAA/s.115BAB, and a firm or LLP has no regime
#: choice at all — so every company, firm and LLP snapshot failed the CHECK and
#: the screen reported success over a snapshot that was never saved.
#: Recording a company as 'old' was rejected on purpose: it stamps a s.115BAC
#: election on an assessee who cannot make one.
#:
#: A Literal rather than a free string, so a value outside the list is a 422
#: naming the field instead of a 500 carrying the constraint's name.
#: tests/test_a_snapshot_records_the_regime_an_entity_is_taxed_under.py pins
#: this tuple to the migration, so the two cannot drift apart.
SnapshotRegime = Literal["new", "old", "normal", "115BAA", "115BAB", "firm", "llp", "cooperative_society", "115BAD", "115BAE"]


def _assessment_year_must_follow(financial_year: str, assessment_year: str) -> None:
    """Refuse a financial year and an assessment year that are not a pair.

    IT Act s.2(9) with s.3: the assessment year is the one AFTER the previous
    year, so FY 2025-26 is assessed in AY 2026-27 and in no other. Both labels
    are validated for SHAPE by their own types, and both shapes are fine on
    '2025-26' beside '2027-28' — so a filing was created for FY 2025-26 / AY
    2027-28 and nothing noticed. Refused rather than corrected, because which
    of the two the CA meant is exactly what the request does not say.
    """
    expected = assessment_year_for(financial_year)
    if expected and assessment_year != expected:
        raise ValueError(
            f"{return_year(assessment_year)} is not the year FY {financial_year} is "
            f"returned for (it is {return_year(expected)}).")


def _known_form_facts(codes: list[str]) -> list[str]:
    """The facts a caller says are true of the client, each one `form_eligibility` asks."""
    from domain.income_tax.form_eligibility import CODES
    unknown = sorted({c for c in codes if c not in CODES})
    if unknown:
        raise ValueError(f"Not a question the return forms ask: {', '.join(unknown)}.")
    return codes


def _database_refusal(exc: Exception, *, action: str) -> tuple[int, str]:
    """A status and a sentence for a write the database refused.

    These handlers used to answer every failure with HTTPException(500,
    str(e)), which hands the CA a PostgREST payload with a constraint name in
    it and calls a refused CHECK a server fault. `unhandled_failure` already
    turns a recognised SQLSTATE into a 4xx and a sentence; anything else is
    logged by the caller and gets a sentence saying so, never the raw text.
    """
    spoken = unhandled_failure(exc)
    if spoken:
        return spoken
    return 500, (f"Could not {action}. The cause has been logged; please try "
                 f"again, and report it if it keeps failing.")


def _assert_snapshot_scope(current_user: dict, snapshot_id: str) -> dict:
    """Resolve a tax_computation_snapshots row and 404 unless the caller may
    access its client."""
    from domain.income_tax.computation_workspace import get_snapshot
    snap = get_snapshot(current_user["firm_id"], snapshot_id)
    if not snap or not can_access_client(current_user, snap.get("client_id")):
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return snap


# The handle `services/self_assessment_service` reads §140A challans with.
#
# Guarded rather than unconditional: this router otherwise touches no table
# directly, and the keying sheet must still answer for a firm with no
# database configured (mock mode, local dev) — where the service returns no
# challans and the sheet says so.
_challan_db = db_provider.request_db_or_none


def _assert_filing_scope(current_user: dict, filing_id: str) -> dict:
    """Resolve an itr_filings row and 404 unless the caller may access its
    client. Shared by every endpoint addressed by filing_id (transition,
    save_version, acknowledge) — they all act on the same row."""
    from domain.income_tax.itr_workflow import get_filing
    filing = get_filing(current_user["firm_id"], filing_id)
    if not filing or not can_access_client(current_user, filing.get("client_id")):
        raise HTTPException(status_code=404, detail="Filing not found")
    return filing


def _assert_disallowance_scope(current_user: dict, disallowance_id: str) -> dict:
    """Resolve a tax_disallowances row and 404 unless the caller may access
    its client."""
    from domain.income_tax.computation_workspace import get_disallowance
    dis = get_disallowance(current_user["firm_id"], disallowance_id)
    if not dis or not can_access_client(current_user, dis.get("client_id")):
        raise HTTPException(status_code=404, detail="Disallowance not found")
    return dis


def _assert_bf_loss_scope(current_user: dict, loss_id: str) -> dict:
    """Resolve a brought_forward_losses row and 404 unless the caller may
    access its client."""
    from domain.income_tax.computation_workspace import get_bf_loss
    loss = get_bf_loss(current_user["firm_id"], loss_id)
    if not loss or not can_access_client(current_user, loss.get("client_id")):
        raise HTTPException(status_code=404, detail="Loss record not found")
    return loss


# ── Request Models ─────────────────────────────────────────────────────────────

class CreateFilingRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    assessment_year: AYLabel
    # ALL SEVEN. The description used to name four, and so did the screen's
    # own list — so a salaried or presumptive client could not have a filing
    # record at all. `itr_workflow.validated_form` is the one place that
    # decides, off `itr_json.ITR_FORMS`; a Literal here would be a second copy
    # to keep in step.
    itr_form: str = Field(..., description="ITR-1 … ITR-7")
    computation_snapshot_id: Optional[str] = None
    notes: Optional[str] = None
    # WHICH KIND OF RETURN (IT-23, migration 381). Defaults to the original, so
    # every caller written before this keeps creating exactly what it created.
    # `return_type.validated_return_type` is the one place that decides; a
    # Literal here would be a second copy to keep in step, the same argument
    # `itr_form` above makes.
    return_type: str = Field("original", description="original | revised | updated")
    # The return this one supersedes, where it was prepared here. The receipt
    # is READ off it when the caller does not send one.
    original_filing_id: Optional[str] = None
    original_acknowledgement_number: Optional[str] = None
    original_filing_date: Optional[str] = None      # YYYY-MM-DD
    # What the CA said of the client that this product does not hold (a directorship, an unlisted share): the codes that are true, and whether
    # the rest were checked. `domain/income_tax/form_eligibility` reads them; a code it does not know is refused.
    form_facts: list[str] = Field(default_factory=list, max_length=40)
    form_facts_checked: bool = False

    @field_validator("form_facts")
    @classmethod
    def _each_fact_is_one_the_rule_asks(cls, v):
        return _known_form_facts(v)

    @field_validator("original_filing_date")
    @classmethod
    def _earlier_return_date_is_a_real_past_date(cls, v):
        """The earlier return's filing date is a date on a receipt that exists, so it is judged as the acknowledgement's filing date is: a real
        day, not in the future (IST). It was a bare string, which reached a DATE column: free text was a 500 from Postgres. Blank is the same as
        absent, and the workflow refuses a revised or updated return that has no date in words."""
        if v is None or not str(v).strip():
            return None
        from domain.compliance_record_service import clean_filed_date
        try:
            return clean_filed_date(v, "The earlier return's filing date")
        except ValueError as refusal:
            raise ValueError(str(refusal)) from None

    @model_validator(mode="after")
    def _years_are_a_pair(self):
        _assessment_year_must_follow(self.financial_year, self.assessment_year)
        return self


class TransitionFilingRequest(BaseModel):
    #: `filed` is not a step a transition can take: a return becomes filed when its acknowledgement is recorded.
    new_status: str = Field(..., description="draft|review|partner_review|ready_for_filing")
    notes: Optional[str] = None


class SaveVersionRequest(BaseModel):
    json_payload: dict


class AcknowledgementRequest(BaseModel):
    acknowledgement_number: str = Field(..., min_length=1)
    #: The day the CA filed on the portal: YYYY-MM-DD, a real date, not in the future (IST). Free text reached a DATE
    #: column and came back as a 500 from Postgres; `clean_filed_date` is the rule the GST status door applies too.
    filing_date: str

    @field_validator("acknowledgement_number")
    @classmethod
    def _number_is_present(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("Enter the acknowledgement number from the income-tax portal.")
        return text

    @field_validator("filing_date")
    @classmethod
    def _date_is_a_filing_date(cls, v: str) -> str:
        from domain.compliance_record_service import clean_filed_date
        try:
            return clean_filed_date(v, "The filing date")
        except ValueError as refusal:
            raise ValueError(str(refusal)) from None


class VerificationRequest(BaseModel):
    """How and when a filed return was verified (POST-A-908). It asks for no OTP and no portal password: this records what was done there."""
    how: Literal["electronic", "itr_v", "digital_signature"]
    verified_on: str

    @field_validator("verified_on")
    @classmethod
    def _a_day_that_has_come(cls, v: str) -> str:
        from domain.compliance_record_service import clean_filed_date
        try:
            return clean_filed_date(v, "The day it was verified")
        except ValueError as refusal:
            raise ValueError(str(refusal)) from None


class TakeBackVerificationRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


class SnapshotRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    assessment_year: AYLabel
    regime: SnapshotRegime = Field(
        ..., description="new|old for an individual/HUF (s.115BAC); "
                         "normal|115BAA|115BAB for a company; firm|llp; cooperative_society|115BAD|115BAE for a co-operative society")
    income: dict = Field(default_factory=dict)
    computation_result: dict = Field(default_factory=dict)
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _years_are_a_pair(self):
        _assessment_year_must_follow(self.financial_year, self.assessment_year)
        return self


class DisallowanceRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    section: str = Field(..., description="40A(3)|43B_pf|43B_gst|43B_bonus|other")
    description: str
    amount_paise: int = Field(..., ge=0)
    evidence_document_id: Optional[str] = None
    journal_entry_id: Optional[str] = None
    notes: Optional[str] = None


#: The three states a recorded disallowance can be in. ONLY `accepted` reaches
#: the computation — the tax screen filters on it before sending the add-backs
#: — so a value outside this set is not a loud error, it is a disallowance
#: SILENTLY dropped from the return. `tax_disallowances.status` carries no
#: CHECK constraint (migration 156 records the three in a COMMENT), so the
#: database will store "Accepted" or "approve" quite happily and the filter
#: will then skip the row for ever.
DISALLOWANCE_STATUSES = ("pending", "accepted", "rejected")


class DisallowanceStatusRequest(BaseModel):
    status: str = Field(..., description="|".join(DISALLOWANCE_STATUSES))

    @field_validator("status")
    @classmethod
    def _known_status(cls, v: str) -> str:
        text = str(v or "").strip().lower()
        if text not in DISALLOWANCE_STATUSES:
            raise ValueError(
                f"Unknown status '{v}'. One of: "
                + ", ".join(DISALLOWANCE_STATUSES) + ".")
        return text


class DeductionClaimRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    section: str
    claimed_amount_paise: int = Field(..., ge=0)
    sub_head: Optional[str] = None
    evidence_document_id: Optional[str] = None
    notes: Optional[str] = None


class BFLossRequest(BaseModel):
    client_id: str
    assessment_year: AYLabel
    loss_type: str
    original_amount_paise: int = Field(..., ge=0)
    #: HOW LONG THE LOSS LIVES IS A STATUTORY FACT, AND IT WAS TYPED.
    #: §72(3) gives a business loss eight assessment years, §73(4) gives a
    #: SPECULATION loss four, §74(2) and §71B eight — so the one field in this
    #: row that the Act decides was whatever the caller sent. Optional now:
    #: `domain/income_tax/loss_carry_forward.expiry_for` derives it from the
    #: loss type and the year it was computed. A caller-supplied value still
    #: WINS where one is given — the shape domain/tds/deductor.resolve uses —
    #: because the derivation exists to spare the CA eight-year arithmetic,
    #: not to overrule them.
    expiry_assessment_year: OptionalAYLabel = None
    source_itr_ack: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("loss_type")
    @classmethod
    def _known_loss_type(cls, v: str) -> str:
        """Refuse a type the store does not hold, HERE rather than at the
        database. Without this the value reaches migration 319's CHECK, the
        insert raises, and create_bf_loss's `except Exception` turns it into a
        500 with the constraint name in it."""
        from domain.income_tax.loss_set_off import KNOWN_LOSS_TYPES
        text = str(v or "").strip().lower()
        if text not in KNOWN_LOSS_TYPES:
            raise ValueError(
                f"Unknown loss type '{v}'. One of: "
                + ", ".join(sorted(KNOWN_LOSS_TYPES)) + ".")
        return text


class YearUseRequest(BaseModel):
    """A year's use of a loss, recorded by hand (POST-A-368). The year is a typed financial-year label, the amount is a count of paise that SETS
    the year's entry (zero takes it away), and the reason is required: it is kept with the change in the audit log."""
    financial_year: FYLabel
    amount_paise: int = Field(..., ge=0)
    reason: str = Field(..., max_length=2000)


class TakeBackRequest(BaseModel):
    reason: str = Field(..., max_length=2000)


class AssessmentRequest(BaseModel):
    """The loss as assessed and the order that assessed it (POST-A-367; Form 3CD clause 32(a) column (7)), or both empty to clear them.
    The amount is a count of paise; the reason is required and kept with the change in the audit log. Whether the two go together is
    the service's to say in words (`bf_loss_service.record_assessment`), not a generic 422."""
    assessed_amount_paise: Optional[int] = Field(default=None, le=10**17)
    assessment_order_reference: Optional[str] = Field(default=None, max_length=400)
    reason: str = Field(..., max_length=2000)


# ── Computation Snapshots ──────────────────────────────────────────────────────

@router.post("/snapshots")
@audited("tax_computation_snapshot", "create")
def create_snapshot(
    req: SnapshotRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """
    Save immutable versioned tax computation snapshot.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, req.client_id)
    from domain.income_tax.computation_workspace import save_computation_snapshot
    try:
        snap = save_computation_snapshot(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            financial_year=req.financial_year,
            assessment_year=req.assessment_year,
            regime=req.regime,
            income=req.income,
            computation_result=req.computation_result,
            created_by=current_user["id"],
            notes=req.notes,
        )
        timeline_service.log(
            client_id=req.client_id,
            category="tax",
            title="Tax computation snapshot generated",
            description=f"Tax computation snapshot v{snap.get('version',1)} created for FY {req.financial_year}",
            severity="info",
            firm_id=current_user["firm_id"],
            entity_type="tax_computation_snapshot", entity_id=snap.get("id"),
        )
        return api_response(True, snap)
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("Failed to save snapshot")
        # (firm, client, financial_year, version) is unique and the version is
        # read-then-written, so two saves at the same moment collide. That is
        # the one refusal with an obvious next step, so it gets its own words.
        if _sqlstate(e) == "23505":
            raise HTTPException(409, detail=(
                f"Another computation snapshot for FY {req.financial_year} was "
                f"saved at the same moment, so this one was not. Save again to "
                f"record it as the next version.")) from e
        status, sentence = _database_refusal(
            e, action="save the computation snapshot")
        raise HTTPException(status, detail=sentence) from e


class SeasonComputeRequest(BaseModel):
    financial_year: FYLabel
    chosen_clients: list[str] = Field(..., min_length=1, description="The clients to run again (at most the server's stated limit)")


@router.get("/season")
def filing_season(
    financial_year: Annotated[FYLabel, Query(...)],
    stage: Optional[str] = Query(None, description="Only the clients at this stage"),
    papers: Optional[Literal["waiting"]] = Query(None, description="Only the clients whose papers nobody has said are in hand"),
    search: Optional[str] = Query(None, max_length=100, description="Only the clients whose name holds these words"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """Every client of the caller's own book with the stage of their return for the year (POST-A-068): not started, computed, and the
    return's own status up to filed. The counts are the whole year's; the rows are a window. Whether the client's papers are in hand and
    whether a filed return is verified are said beside the stage. Read-only."""
    from services import filing_season_service
    from core.exceptions import ValidationError
    try:
        return api_response(True, filing_season_service.season(
            db_provider.service_db(), current_user, financial_year, stage=stage, papers=papers, search=search, limit=limit, offset=offset))
    except ValidationError as refusal:
        raise HTTPException(422, detail=refusal.message) from None


class SeasonPapersIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    #: The Indian day everything needed for the return was in hand. Null takes the statement back.
    received_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=1000)


@router.put("/season/papers")
def filing_season_papers(req: SeasonPapersIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Say the day a client's papers for the year were all in hand, or take it back (POST-A-068, migration 929). It moves no return."""
    from core.exceptions import ValidationError
    from services import filing_season_service
    assert_client_access(current_user, req.client_id)
    try:
        return api_response(True, {"client_id": req.client_id, "papers": filing_season_service.record_papers(
            db_provider.service_db_or_503("This needs the live books, which could not be reached just now."), current_user, req.client_id, req.financial_year,
            req.received_on, req.note)})
    except ValidationError as refusal:
        raise HTTPException(422, detail=refusal.message) from None


@router.post("/season/compute")
@audited("tax_computation_snapshot", "create")
def filing_season_compute(
    req: SeasonComputeRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Run the saved inputs of each chosen client's latest computation again, at today's rates and records (POST-A-068).

    Only what can be computed from RECORDED inputs: the books hold no salary and no deduction, so a client with no saved computation, or
    one saved before inputs were kept, is answered in words and nothing is run for it. A result that differs is saved as the next
    version, a DRAFT; the same result saves nothing. No return moves status, nothing is reviewed and nothing goes to a portal.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT"""
    from domain.income_tax import act_2025_places
    from services import filing_season_service
    from core.exceptions import ValidationError
    try:
        return api_response(True, act_2025_places.say(filing_season_service.bulk_compute(
            db_provider.service_db(), current_user, req.financial_year, req.chosen_clients), req.financial_year))
    except ValidationError as refusal:
        raise HTTPException(422, detail=refusal.message) from None


@router.get("/snapshots")
def list_snapshots(
    client_id: str,
    financial_year: FYLabel,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    # M2 audit finding: client_id was caller-supplied and never checked.
    assert_client_access(current_user, client_id)
    from domain.income_tax.computation_workspace import list_snapshots as _list
    # `is_reviewed` is the server's word for "a CA has checked this computation", so a screen that offers the list (the filing form's choice
    # of the computation a return is built on) does not compare the stored status text itself (POST-A-073).
    return api_response(True, [{**s, "is_reviewed": s.get("status") == "reviewed"}
                               for s in _list(current_user["firm_id"], client_id, financial_year)])


@router.get("/snapshots/{snapshot_id}/sheet")
def computation_sheet(
    snapshot_id: str,
    format: Literal["pdf", "xlsx"] = Query("pdf"),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """One saved computation as the sheet a client approves, a PDF or a spreadsheet (POST-A-068). It is drawn from what was saved and computes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working for the client's approval; it files nothing.
    """
    from domain.reporting import computation_sheet as sheet
    from domain.reporting.export_document import ExportRefused
    from services import report_export_service as exports
    saved = _assert_snapshot_scope(current_user, snapshot_id)
    db = db_provider.request_db_or_503("Exports are built from the live books and are unavailable without the database.")
    try:
        out = exports.export_built(sheet.document(saved), format, db=db, firm_id=current_user["firm_id"], client_id=saved["client_id"])
    except ExportRefused as refusal:
        raise HTTPException(status_code=422, detail=str(refusal)) from refusal
    return Response(content=out.content, media_type=out.media_type, headers={"Content-Disposition": f'attachment; filename="{out.filename}"'})


@router.post("/snapshots/{snapshot_id}/review")
@audited("tax_computation_snapshot", "review")
def review_snapshot(
    snapshot_id: str,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    """
    Mark computation snapshot as CA-reviewed.
    # CA REVIEW REQUIRED
    """
    # M2 audit finding: row-addressed by snapshot_id, no client check at all.
    _assert_snapshot_scope(current_user, snapshot_id)
    from domain.income_tax.computation_workspace import review_snapshot as _review
    try:
        result = _review(current_user["firm_id"], snapshot_id, current_user["id"])
        timeline_service.log(
            client_id=result.get("client_id", ""),
            category="tax",
            title="Tax computation snapshot reviewed",
            description=f"Tax computation v{result.get('version') or 1} for FY {result.get('financial_year')} reviewed",
            severity="success",
            firm_id=current_user["firm_id"],
            entity_type="tax_computation_snapshot", entity_id=snapshot_id,
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


# ── ITR Filings ───────────────────────────────────────────────────────────────

def _the_years_computation_is_the_clients(current_user: dict, client_id: str, financial_year: str,
                                          computation_snapshot_id: Optional[str]) -> None:
    """A filing that PINS a saved computation pins this client's own computation for the year the return is for (POST-A-073). The pin decides
    which losses the return is written back to and which figures the keying sheet reads, and it was accepted whatever row it named. The
    refusal is one sentence for a computation that is absent, another firm's, another client's or another year's."""
    if not computation_snapshot_id:
        return
    from domain.income_tax.computation_workspace import get_snapshot
    snap = get_snapshot(current_user["firm_id"], computation_snapshot_id)
    if (not snap or str(snap.get("client_id")) != str(client_id)
            or str(snap.get("financial_year") or "").strip() != financial_year):
        raise HTTPException(400, detail=f"That saved computation is not one of this client's for FY {financial_year}.")


@router.post("/filings")
@audited("itr_filing", "create")
def create_filing(
    req: CreateFilingRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Create ITR filing in draft state."""
    assert_client_access(current_user, req.client_id)
    _the_years_computation_is_the_clients(current_user, req.client_id, req.financial_year, req.computation_snapshot_id)
    # A revised or updated return copies the earlier return's acknowledgement number and filing date from the filing it names (read by firm
    # alone), so a sibling client's receipt was copied into this client's return (POST-A-353).
    from domain.income_tax import return_type as RT
    if req.return_type in RT.NEEDS_THE_EARLIER_RECEIPT:                      # an original return discards the field (itr_workflow)
        named_row_ownership.itr_filing_is_the_clients(db_provider.request_db_or_none(), current_user["firm_id"], req.client_id, req.original_filing_id)
    # A form the client may not use is refused here, with the fact that rules it out; one still open on an unanswered question is created and says so.
    from services import itr_form_service
    form_answer = itr_form_service.refuse_a_form_that_is_ruled_out(
        current_user["firm_id"], req.client_id, req.financial_year, req.itr_form, computation_snapshot_id=req.computation_snapshot_id,
        true_of_the_client=req.form_facts, rest_checked=req.form_facts_checked)
    from domain.income_tax.itr_workflow import create_itr_filing
    try:
        filing = create_itr_filing(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            financial_year=req.financial_year,
            assessment_year=req.assessment_year,
            itr_form=req.itr_form,
            created_by=current_user["id"],
            computation_snapshot_id=req.computation_snapshot_id,
            notes=req.notes,
            return_type=req.return_type,
            original_filing_id=req.original_filing_id,
            original_acknowledgement_number=req.original_acknowledgement_number,
            original_filing_date=req.original_filing_date,
        )
        kind = filing.get("return_type") or "original"
        # s. 139(8A) bars a SECOND updated return for an assessment year. A
        # warning on the created row rather than a refusal — see
        # `already_furnished_updated_return` for why the bar is not a
        # constraint — and it travels in the response so the screen can show it.
        if kind == "updated":
            from domain.income_tax.itr_workflow import already_furnished_updated_return
            warning = already_furnished_updated_return(
                current_user["firm_id"], req.client_id, req.financial_year,
                exclude_filing_id=filing.get("id"))
            if warning:
                filing = {**filing, "statutory_warnings": [warning]}
        if form_answer:
            filing = {**filing, "statutory_warnings": [*filing.get("statutory_warnings", []), form_answer]}
        timeline_service.log(
            client_id=req.client_id,
            category="tax",
            title="ITR filing created",
            description=(f"{req.itr_form} {kind} filing created "
                         f"for FY {req.financial_year}"),
            severity="info",
            firm_id=current_user["firm_id"],
            entity_type="itr_filing", entity_id=filing.get("id"),
        )
        return api_response(True, filing)
    except ValueError as e:
        # `validated_form` refuses an unknown form with a sentence naming the
        # seven. A 500 would hide it behind "something went wrong".
        raise HTTPException(400, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("Failed to create ITR filing")
        # Migration 381's uq_itr_filings_one_original allows ONE original per
        # (firm, client, financial_year, itr_form). It is the only unique key
        # a create can hit — a revised or updated return is deliberately
        # unconstrained — so a 23505 here always means "that original already
        # exists", and the CA's next step is to open it or revise it. It used
        # to reach them as a 500 carrying the index name.
        if _sqlstate(e) == "23505":
            form = str(req.itr_form or "").strip().upper() or "ITR"
            raise HTTPException(409, detail=(
                f"An original {form} for FY {req.financial_year} already exists "
                f"for this client — open it, or create a revised return.")) from e
        status, sentence = _database_refusal(e, action="create the ITR filing")
        raise HTTPException(status, detail=sentence) from e


@router.get("/forms")
def list_itr_forms(current_user: dict = Depends(rbac("income_tax", "read"))):
    """The ITR forms a filing may be created for, SERVED rather than copied.

    The filing screen held its own list of four while `itr_json` carried field
    mappings and a committed Department schema for seven (IT-23) — the same
    shape as the Schedule III captions the mapping screen used to hardcode.
    Each entry says whether a JSON schema is held, so a screen can show the CA
    what preparing that form will and will not produce.
    """
    from domain.income_tax.itr_schema import SCHEMA_FILES
    from domain.income_tax.itr_json import FIELD_MAPPINGS
    from domain.income_tax.itr_workflow import supported_forms
    return api_response(True, {
        "forms": [
            {
                "form": f,
                "schema_file": SCHEMA_FILES.get(f),
                "field_mapping_verified": bool(
                    getattr(FIELD_MAPPINGS.get(f), "verified", False)),
            }
            for f in supported_forms()
        ]
    })


@router.get("/form-check")
def check_the_return_form(
    client_id: Annotated[str, Query()],
    financial_year: Annotated[FYLabel, Query()],
    computation_snapshot_id: Annotated[Optional[str], Query(description="The saved computation the return is built on")] = None,
    form_facts: Annotated[list[str], Query(description="The questions whose answer is yes")] = [],  # noqa: B006
    form_facts_checked: Annotated[bool, Query(description="Whether every question not named was checked and is a no")] = False,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """Which return form this client may use for the year: what rules each other form out, what is still to be answered, and the simplest that fits.

    Rule 12(1) of the Income-tax Rules 1962 for assessment year 2026-27 and rule 164 of the 2026 Rules for tax year 2026-27
    (`domain/income_tax/form_eligibility`). A read: the answers are not kept, and creating the return asks the same function."""
    assert_client_access(current_user, client_id)
    _the_years_computation_is_the_clients(current_user, client_id, financial_year, computation_snapshot_id)
    try:
        _known_form_facts(form_facts)
    except ValueError as refusal:
        raise HTTPException(422, detail=str(refusal)) from None
    from services import itr_form_service
    return api_response(True, itr_form_service.check_for_client(
        current_user["firm_id"], client_id, financial_year, computation_snapshot_id=computation_snapshot_id,
        true_of_the_client=form_facts, rest_checked=form_facts_checked))


@router.get("/return-kinds")
def list_return_kinds(
    assessment_year: Annotated[AYLabel, Query(...)],
    furnished_on: Optional[str] = Query(None, description="YYYY-MM-DD"),
    tax_paise: int = Query(0, ge=0),
    interest_paise: int = Query(0, ge=0),
    after_section_148_notice: Optional[bool] = Query(
        None, description="Whether the updated return answers a s. 148 notice (s. 140B(3A)); omitted is not stated"),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The three kinds of return for an assessment year, with each window and
    its caveats — and, where a date and the figures are given, s. 140B's
    additional tax on an updated return.

    SERVED rather than derived in the browser, the same rule the ITR form list
    above follows: the windows are statute, and `domain/income_tax/return_type`
    is the one place that reads them. Two of the three are `[S]`-graded, so
    every entry carries the caveats. The s. 139(8A) window is the 48 months for
    every year it reaches, as the e-filing portal applies it (POST-A-726 (14));
    `alternative_closes_on` stays in the shape for a window that has two
    readings, and is empty for this one.

    s. 140B is answered only when asked for: the charge is a percentage of the
    aggregate of TAX AND INTEREST, which this endpoint cannot compute and does
    not guess. Given no figures it reports the band that would apply and
    nothing more.
    """
    from datetime import date as _date

    from domain.income_tax import return_type as RT

    kinds = []
    for kind in RT.RETURN_TYPES:
        window = RT.window_for(kind, assessment_year)
        kinds.append({
            "return_type": kind,
            "section": RT.SECTION_FOR_TYPE[kind],
            "needs_the_earlier_receipt": kind in RT.NEEDS_THE_EARLIER_RECEIPT,
            "window": None if window is None else {
                "is_open": window.is_open,
                "closes_on": window.closes_on,
                "alternative_closes_on": window.alternative_closes_on,
                "caveats": list(window.caveats),
                "gaps": list(window.gaps),
            },
        })

    additional_tax = None
    furnished_on = query_day(furnished_on, "furnished_on")
    if furnished_on:
        try:
            when = _date.fromisoformat(str(furnished_on)[:10])
        except ValueError as _cause:
            raise HTTPException(422, detail="furnished_on must be YYYY-MM-DD.") from _cause
        result = RT.additional_tax(assessment_year, when, tax_paise, interest_paise,
                                   after_section_148_notice=after_section_148_notice)
        additional_tax = {
            "furnished_on": result.furnished_on,
            "months_from_ay_end": result.months_from_ay_end,
            "percent": result.percent,
            "base_paise": result.base_paise,
            "additional_tax_paise": result.additional_tax_paise,
            "refusal": result.refusal,
            "caveats": list(result.caveats),
        }

    return api_response(True, {
        "assessment_year": assessment_year,
        "kinds": kinds,
        "additional_tax": additional_tax,
        # Named on every answer: the last assessment year the s. 140B band
        # table holds, read against the stored Act on 15-12-2026.
        "additional_tax_verified_through_ay": RT.LATEST_VERIFIED_AY,
    })


@router.get("/filings")
def list_filings(
    client_id: str,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    # M2 audit finding: client_id was caller-supplied and never checked.
    assert_client_access(current_user, client_id)
    from domain.income_tax.itr_workflow import list_itr_filings
    return api_response(True, list_itr_filings(current_user["firm_id"], client_id))


@router.get("/filings/{filing_id}/keying-sheet")
def filing_keying_sheet(
    filing_id: str,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """Every computed figure and the box on the form it goes in (IT-17).

    `itr_field_placements` has said where each figure belongs since IT-17's
    first half, checked against the Department's own committed schemas — and no
    screen reached it, so a CA transcribing into the offline utility did it
    from memory. This is the door.

    IT IS BUILT OVER THE FILING'S PINNED SNAPSHOT, not over a request body.
    That is what makes it a keying sheet rather than a calculator: what the CA
    keys is the computation that was reviewed, and the form on the sheet is the
    form the filing is for. A filing pinning no snapshot is REFUSED with the
    sentence naming what to do, because a sheet of zeros reads as a computed
    return.

    Reads and writes nothing. It does NOT produce a file — see
    domain/income_tax/itr_json.generate_itr_json, which refuses for two named
    reasons and is deliberately not reachable from here.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    from domain.income_tax.keying_sheet import NO_SNAPSHOT_PINNED, keying_sheet
    from services import itr_schedule_rows_service, self_assessment_service

    filing = _assert_filing_scope(current_user, filing_id)
    snapshot_id = filing.get("computation_snapshot_id")
    if not snapshot_id:
        raise HTTPException(status_code=409, detail=NO_SNAPSHOT_PINNED)
    # Scoped like every other snapshot read here — a filing_id the caller may
    # see does not by itself authorise the snapshot it names.
    snapshot = _assert_snapshot_scope(current_user, str(snapshot_id))
    # §140A (IT-13). Read off the FILING's own client and financial year, never
    # the snapshot's: the filing is what is being furnished, and a challan is
    # proof of payment for that return. The total is computed in the service —
    # `keying_sheet` derives nothing and a test walks its AST to keep it so.
    challans = self_assessment_service.list_challans(
        _challan_db(), firm_id=current_user["firm_id"],
        client_id=str(filing.get("client_id") or ""),
        financial_year=str(filing.get("financial_year") or ""))
    sheet = keying_sheet(
        form=str(filing.get("itr_form") or ""),
        # The filing's own AY, never the snapshot's: the filing is what is
        # being furnished, and a snapshot computed for one year and pinned to
        # another is a mistake this sheet must show rather than smooth over.
        assessment_year=str(filing.get("assessment_year") or ""),
        computation=snapshot.get("computation_json"),
        snapshot=snapshot,
        self_assessment_tax_paise=self_assessment_service.total_paise_of(challans),
        self_assessment_challan_count=len(challans),
    )
    snapshot_ay = str(snapshot.get("assessment_year") or "")
    if snapshot_ay and snapshot_ay != sheet["assessment_year"]:
        sheet["gaps"].insert(0, (
            f"The pinned snapshot was computed for {return_year(snapshot_ay)} and this "
            f"filing is for {return_year(sheet['assessment_year'])}. The figures below "
            f"are the snapshot's."))
    # The insides of the House property and Capital gains schedules, a row each (POST-B-128): off the client's worksheet and register
    # as they stand, and said where they do not agree with the pinned computation.
    sheet["schedules"] = itr_schedule_rows_service.for_filing(
        _challan_db(), firm_id=current_user["firm_id"], filing=filing, computation=snapshot.get("computation_json"))
    sheet["filing_id"] = filing_id
    sheet["return_type"] = filing.get("return_type")
    sheet["status"] = filing.get("status")
    sheet["snapshot_id"] = snapshot_id
    # Whether the computation on this sheet was REVIEWED (IT-30). A draft
    # snapshot is still keyable — a CA may be checking the figures against the
    # utility as part of the review — so this is reported, not refused.
    sheet["snapshot_status"] = snapshot.get("status")
    return api_response(True, sheet)


class ReturnHeadsIn(BaseModel):
    """The head of the return each account is, by the account's id; null takes it away."""
    model_config = ConfigDict(extra="forbid")
    heads: dict[str, Optional[str]] = Field(min_length=1, max_length=500)


@router.put("/filings/{filing_id}/return-heads")
def record_return_heads(filing_id: str, body: ReturnHeadsIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Say which head of the return's trading, manufacturing or profit and loss account each account is (POST-A-343).

    It is a fact of the chart of accounts and stays there for every year, so it asks the permission that edits the chart. The filing says whose accounts: one of another
    client of the firm answers as not found, and one on the firm's shared chart may be set from any client that uses it.
    """
    from services import return_heads_service

    filing = _assert_filing_scope(current_user, filing_id)
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=422, detail="There is no chart of accounts to mark.")
    changed = return_heads_service.save(db, current_user["firm_id"], str(filing.get("client_id") or ""), body.heads)
    return api_response(True, {"changed": changed})


@router.get("/filings/{filing_id}/books-schedules")
def filing_books_schedules(
    filing_id: str,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """The books laid out the way ITR-3, ITR-5 and ITR-6 ask for them: Part A-BS, Part A-P&L and the depreciation schedules (POST-A-070).

    BUILT OVER THE FILING, NOT A REQUEST BODY, for the reason the keying sheet is: the form and the year are the return that is being
    furnished, and a caller cannot ask for a different year's books under this filing's name. A filing whose form carries no balance
    sheet is refused in a sentence.

    It reads the year-end statements, the §32 working and the fixed-asset register as they stand and DERIVES NOTHING of its own: a
    figure is placed in a box only where the books settle the box, the rest is shown whole with what would split it, and the `tie_out`
    says that every line of the statements is accounted for. `mapping_confirmed` says whether the line-to-box table was read
    against this assessment year's printed forms (POST-A-657). It is a keying aid and not a return either way.

    THE BOOKS ARE READ UNDER TWO PERMISSIONS, not one. `income_tax` compute is who prepares a return; `year_end` read is who may see the
    financial statements, and this sheet is those statements re-laid, so a person the Partner has kept from the one is kept from the
    other. Reads and writes nothing, and produces no file (`itr_json.generate_itr_json` is deliberately not reachable from here).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    from services import itr_books_schedules_service as books

    filing = _assert_filing_scope(current_user, filing_id)
    if not can_user(current_user, "year_end", "read"):
        raise HTTPException(
            status_code=403,
            detail="This sheet is the year-end financial statements laid out as the return asks for them, and you do not have "
                   "access to the financial statements.")
    try:
        sheet = books.for_filing(db_provider.service_db_or_none(), firm_id=current_user["firm_id"], filing=filing)
    except books.NotAssembled as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    sheet["filing_id"] = filing_id
    sheet["return_type"] = filing.get("return_type")
    sheet["status"] = filing.get("status")
    return api_response(True, sheet)


@router.post("/filings/{filing_id}/transition")
@audited("itr_filing", "status_change")
def transition_filing(
    filing_id: str,
    req: TransitionFilingRequest,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    """
    Advance ITR filing through workflow.
    # CA REVIEW REQUIRED — Partner review required before ready_for_filing.
    """
    # M2 audit finding: row-addressed by filing_id, no client check at all.
    _assert_filing_scope(current_user, filing_id)
    from domain.income_tax.itr_workflow import transition_itr_status
    try:
        result = transition_itr_status(
            firm_id=current_user["firm_id"],
            filing_id=filing_id,
            new_status=req.new_status,
            actor_id=current_user["id"],
            notes=req.notes,
        )
        # No "filed" entry: a transition cannot reach it, and the acknowledgement door logs "ITR filed" itself.
        event_map = {
            "ready_for_filing": ("ITR ready for filing", "warning"),
        }
        if req.new_status in event_map:
            title, sev = event_map[req.new_status]
            timeline_service.log(
                client_id=result.get("client_id", ""),
                category="tax",
                title=title,
                description=f"{result.get('itr_form') or 'The return'} for FY {result.get('financial_year')} passed the partner's review",
                severity=sev,
                firm_id=current_user["firm_id"],
                entity_type="itr_filing", entity_id=filing_id,
            )
        return api_response(True, result)
    except ValueError as e:
        raise HTTPException(400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/filings/{filing_id}/versions")
@audited("itr_filing_version", "create")
def save_version(
    filing_id: str,
    req: SaveVersionRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    # M2 audit finding: row-addressed by filing_id, no client check at all.
    _assert_filing_scope(current_user, filing_id)
    from domain.income_tax.itr_workflow import save_itr_version
    try:
        ver = save_itr_version(
            firm_id=current_user["firm_id"],
            filing_id=filing_id,
            json_payload=req.json_payload,
            created_by=current_user["id"],
        )
        return api_response(True, ver)
    except ValueError as e:
        raise HTTPException(404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


def _filed_after_the_year_it_declares(financial_year: Optional[str], filing_date: str) -> None:
    """A return cannot have been filed before the year it declares has ended: the same rule `mark_filed` applies to the
    date it is given (`compliance_record_service._filed_date_for` refuses a date earlier than the obligation's period end),
    applied to the date the CA typed BEFORE it is stored, so the acknowledgement and the calendar cannot disagree about it.
    A label that is not a year is not judged here."""
    from domain.compliance_record_service import year_end_not_yet_reached_on
    year_end = year_end_not_yet_reached_on(financial_year, filing_date)
    if year_end:
        raise HTTPException(400, detail=(
            f"A return for FY {financial_year} cannot have been filed before the year ended on {day_text(year_end)}. "
            "Check the date on the acknowledgement."))


def _close_the_obligation(current_user: dict, filing: dict, req: AcknowledgementRequest) -> dict:
    """Close the calendar's ITR obligation for the return whose acknowledgement was just recorded, and say what became
    of it. NEVER FAILS THE RECORDING: the acknowledgement is stored and the CA has said the return is filed. Whatever
    stops the obligation closing comes back in the answer for the screen to show and goes to the error reporter."""
    from core.observability import capture_soft_failure
    from services import itr_return_closes_obligation as closes
    firm_id = current_user["firm_id"]
    try:
        return closes.close_for_filed_return(
            firm_id=firm_id, client_id=filing.get("client_id") or "",
            financial_year=str(filing.get("financial_year") or ""), return_type=filing.get("return_type"),
            filed_date=req.filing_date, acknowledgement_number=req.acknowledgement_number, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="itr_workspace.close_the_obligation",
                             firm_id=firm_id, client_id=filing.get("client_id"))
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "The acknowledgement is recorded, but the compliance calendar could not be updated just now. "
                           "Mark the obligation filed from Compliance."}


class PinComputationRequest(BaseModel):
    computation_snapshot_id: str = Field(..., min_length=1)


@router.post("/filings/{filing_id}/computation")
@audited("itr_filing", "pin_computation")
def pin_filing_computation(
    filing_id: str,
    req: PinComputationRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Say which saved computation a return was built on, for a return created without saying (POST-A-368). Set once: a return that already
    has one keeps it, because the pin is the record of what the return was built on."""
    filing = _assert_filing_scope(current_user, filing_id)
    _the_years_computation_is_the_clients(current_user, str(filing.get("client_id")), str(filing.get("financial_year") or ""),
                                                   req.computation_snapshot_id)
    from domain.income_tax.itr_workflow import ITRWorkflowError, pin_computation
    try:
        pinned = pin_computation(current_user["firm_id"], filing_id, req.computation_snapshot_id)
    except ITRWorkflowError as e:
        raise HTTPException(409, detail=str(e)) from None
    timeline_service.log(
        client_id=str(filing.get("client_id")), category="tax", title="ITR filing built on a saved computation",
        description=f"{filing.get('itr_form')} filing for FY {filing.get('financial_year')} now says which saved computation it was built on",
        severity="info", firm_id=current_user["firm_id"], entity_type="itr_filing", entity_id=filing_id)
    return api_response(True, pinned)


@router.post("/filings/{filing_id}/loss-records")
def update_loss_records_from_a_filed_return(
    filing_id: str,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    """Run again, for a return already recorded as filed, the write of what it used of each brought-forward loss back to the loss records
    (POST-A-368). The same write the acknowledgement makes, idempotent, for the return whose acknowledgement could not make it: the loss write
    was refused or failed, or the return was pinned to its computation afterwards. Refused for a return that is not filed, because a draft's
    computation is a what-if and must not consume a client's loss."""
    filing = _assert_filing_scope(current_user, filing_id)
    if filing.get("status") != "filed":
        raise HTTPException(409, detail="A return's use of a loss is recorded once the return is recorded as filed. This one is not yet.")
    from services import bf_loss_service
    loss_records = bf_loss_service.write_back_filing(current_user, filing)
    _audit_the_loss_records(current_user, filing, loss_records)
    return api_response(True, {"brought_forward_losses": loss_records})


def _audit_the_loss_records(current_user: dict, filing: dict, loss_records: dict) -> None:
    """One audit event per loss record this acknowledgement changed. The row-level edit log records WHAT moved on a loss when the write is
    made under the person's own token; this is the intent-level record, written whatever client made the write, saying which return moved it
    and by how much. Non-fatal by construction (`log_event` never raises), and the acknowledgement does not wait on it."""
    from services.audit_service import log_event
    for r in loss_records.get("losses") or []:
        if r.get("state") != "written":
            continue
        log_event(current_user.get("firm_id") or "", "brought_forward_loss", str(r.get("loss_id") or ""), "update",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"itr_filing_id": filing.get("id"), "financial_year": filing.get("financial_year"),
                            "return_type": filing.get("return_type") or "original", "used_paise": r.get("used_paise"),
                            "requested_paise": r.get("requested_paise"),
                            # A use a person recorded by hand for the year, which this write replaced (absent when there was none).
                            **({"replaced_by_hand_paise": r["replaced_by_hand_paise"]} if r.get("replaced_by_hand_paise") else {})},
                  metadata={"reason": "an ITR acknowledgement was recorded; the loss record now shows what the return used"})


@router.post("/filings/{filing_id}/acknowledge")
def record_acknowledgement(
    filing_id: str,
    req: AcknowledgementRequest,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    """
    Record ITR acknowledgement after CA files on Income Tax Portal.
    # CA REVIEW REQUIRED — CA must manually file on portal before calling this
    """
    # M2 audit finding: row-addressed by filing_id, no client check at all.
    filing = _assert_filing_scope(current_user, filing_id)
    _filed_after_the_year_it_declares(filing.get("financial_year"), req.filing_date)
    from domain.income_tax.itr_workflow import record_filing_acknowledgement
    try:
        result = record_filing_acknowledgement(
            firm_id=current_user["firm_id"],
            filing_id=filing_id,
            acknowledgement_number=req.acknowledgement_number,
            filing_date=req.filing_date,
            actor_id=current_user["id"],
        )
        timeline_service.log(
            client_id=result.get("client_id", ""),
            category="tax",
            title="ITR filed",
            description=f"ITR filed — Ack: {req.acknowledgement_number}",
            severity="success",
            firm_id=current_user["firm_id"],
            entity_type="itr_filing", entity_id=filing_id,
        )
        # The year, the client and the kind of return come from the filing the scope check loaded, not from `result`: an
        # update that returns no row (the database's own answer is an empty list when it matched none) must not turn
        # into "the return names no client".
        # What the filed return used of each brought-forward loss is written back to the loss records (POST-A-073). It never fails the
        # recording; whatever it did not write comes back, loss by loss, with the reason.
        from services import bf_loss_service
        loss_records = bf_loss_service.write_back_filing(current_user, filing)
        _audit_the_loss_records(current_user, filing, loss_records)
        # The thirty days to verify it start now (POST-A-908): a line on the calendar, or a sentence saying why there is none.
        from services import itr_verification_service
        countdown = itr_verification_service.start({**filing, **result}, current_user)
        return api_response(True, {
            **result, "compliance_obligation": _close_the_obligation(current_user, filing, req),
            "brought_forward_losses": loss_records, "verification": countdown})
    except ValueError as e:
        # The state-machine refusal (IT-23): a draft cannot be marked filed,
        # and an already-filed return cannot be silently re-acknowledged. Both
        # are the CA's to see, not a 500.
        raise HTTPException(400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


def _log_verification(filing: dict, title: str, description: str, severity: str) -> None:
    timeline_service.log(client_id=filing.get("client_id", ""), category="tax", title=title, description=description, severity=severity,
                         firm_id=filing.get("firm_id", ""), entity_type="itr_filing", entity_id=filing.get("id"))


@router.get("/filings/{filing_id}/verification")
def filing_verification(filing_id: str, current_user: dict = Depends(rbac("income_tax", "read"))):
    """Whether a filed return is recorded as verified, and how many days are left (POST-A-908). Null for a return not recorded as filed."""
    from core.ist_clock import ist_today
    from domain.income_tax import return_verification as rule
    filing = _assert_filing_scope(current_user, filing_id)
    return api_response(True, {"verification": rule.position(filing, ist_today()),
                               "ways": [{"how": h, "label": rule.HOW_LABELS[h], "day_label": rule.DAY_LABELS[h]} for h in rule.HOW]})


@router.post("/filings/{filing_id}/verification")
@audited("itr_filing", "verify")
def record_filing_verification(
    filing_id: str,
    req: VerificationRequest,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    """Record that the client verified a filed return: electronically, by an ITR-V that reached CPC, or under a digital signature at upload.
    It closes the countdown on the calendar. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent to the portal."""
    filing = _assert_filing_scope(current_user, filing_id)
    from domain.day_text import day_text
    from domain.income_tax import return_verification as rule
    from services import itr_verification_service
    try:
        result = itr_verification_service.record(filing, req.how, req.verified_on, current_user,
                                                 may_write_compliance=can_user(current_user, "compliance", "write"))
    except ValueError as refusal:
        raise HTTPException(400, detail=str(refusal)) from refusal
    _log_verification(result, "ITR verified", f"{rule.HOW_LABELS[req.how]} on {day_text(req.verified_on)} "
                                              f"(FY {result.get('financial_year')})", "success")
    return api_response(True, result)


@router.post("/filings/{filing_id}/verification/take-back")
@audited("itr_filing", "take_back_verification")
def take_back_filing_verification(
    filing_id: str,
    req: TakeBackVerificationRequest,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    """Clear a verification recorded in error, with the reason, and put the countdown back."""
    filing = _assert_filing_scope(current_user, filing_id)
    from services import itr_verification_service
    try:
        result = itr_verification_service.take_back(filing, req.reason, current_user,
                                                    may_write_compliance=can_user(current_user, "compliance", "write"))
    except ValueError as refusal:
        raise HTTPException(400, detail=str(refusal)) from refusal
    _log_verification(result, "ITR verification taken back", req.reason.strip(), "warning")
    return api_response(True, result)


# ── Disallowances ─────────────────────────────────────────────────────────────

@router.post("/disallowances")
@audited("tax_disallowance", "create")
def create_disallowance(
    req: DisallowanceRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """
    Record tax disallowance (IT Act 40A(3), 43B etc.) with evidence.
    All amounts in paise — never float.
    """
    assert_client_access(current_user, req.client_id)
    # The evidence file and the ledger entry the disallowance names have to be this client's (POST-A-353); asked before the try, whose
    # handler would turn the 404 into a 500.
    db = db_provider.request_db_or_none()
    named_row_ownership.client_document_is_the_clients(db, current_user["firm_id"], req.client_id, req.evidence_document_id)
    named_row_ownership.journal_entry_is_the_clients(db, current_user["firm_id"], req.client_id, req.journal_entry_id)
    from domain.income_tax.computation_workspace import create_disallowance as _create
    try:
        result = _create(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            financial_year=req.financial_year,
            section=req.section,
            description=req.description,
            amount_paise=req.amount_paise,
            created_by=current_user["id"],
            evidence_document_id=req.evidence_document_id,
            journal_entry_id=req.journal_entry_id,
            notes=req.notes,
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.get("/disallowances")
def list_disallowances(
    client_id: str,
    financial_year: FYLabel,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    # M2 audit finding: client_id was caller-supplied and never checked.
    assert_client_access(current_user, client_id)
    from domain.income_tax.computation_workspace import list_disallowances as _list
    return api_response(True, _list(current_user["firm_id"], client_id, financial_year))


@router.patch("/disallowances/{disallowance_id}/status")
@audited("tax_disallowance", "status_change")
def update_disallowance_status(
    disallowance_id: str,
    req: DisallowanceStatusRequest,
    current_user: dict = Depends(rbac("income_tax", "approve")),
):
    # M2 audit finding: row-addressed by disallowance_id, no client check at all.
    _assert_disallowance_scope(current_user, disallowance_id)
    from domain.income_tax.computation_workspace import update_disallowance_status as _update
    result = _update(current_user["firm_id"], disallowance_id, req.status)
    return api_response(True, result)


@router.post("/disallowances/auto-detect-40a3")
@audited("tax_disallowance", "auto_detect")
def auto_detect_40a3(
    client_id: str,
    financial_year: FYLabel,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """
    Auto-detect Section 40A(3) cash payments >₹10,000 from ledger.
    IT Act Section 40A(3) — Disallowance of cash payments exceeding ₹10,000.
    """
    assert_client_access(current_user, client_id)
    from domain.income_tax.computation_workspace import auto_detect_40a3 as _detect
    detected = _detect(current_user["firm_id"], client_id, financial_year, current_user["id"])
    return api_response(True, {"detected": len(detected), "items": detected})


# ── Deduction Claims ──────────────────────────────────────────────────────────

@router.post("/deductions")
@audited("tax_deduction_claim", "create")
def create_deduction(
    req: DeductionClaimRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    assert_client_access(current_user, req.client_id)
    # The evidence file the claim names has to be this client's (POST-A-353).
    named_row_ownership.client_document_is_the_clients(
        db_provider.request_db_or_none(), current_user["firm_id"], req.client_id, req.evidence_document_id)
    from domain.income_tax.computation_workspace import create_deduction_claim
    try:
        result = create_deduction_claim(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            financial_year=req.financial_year,
            section=req.section,
            claimed_amount_paise=req.claimed_amount_paise,
            created_by=current_user["id"],
            sub_head=req.sub_head,
            evidence_document_id=req.evidence_document_id,
            notes=req.notes,
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.get("/deductions")
def list_deductions(
    client_id: str,
    financial_year: FYLabel,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    # M2 audit finding: client_id was caller-supplied and never checked.
    assert_client_access(current_user, client_id)
    from domain.income_tax.computation_workspace import list_deduction_claims
    return api_response(True, list_deduction_claims(current_user["firm_id"], client_id, financial_year))


# ── Brought Forward Losses ────────────────────────────────────────────────────

@router.post("/bf-losses")
@audited("brought_forward_loss", "create")
def create_bf_loss(
    req: BFLossRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record a loss, or depreciation, brought forward. How long it lives is the head's own section's to say
    (`loss_carry_forward`): eight assessment years, four for a speculation loss, and no limit at all for unabsorbed
    depreciation (s.32(2)) and a specified business (s.73A)."""
    assert_client_access(current_user, req.client_id)
    from domain.income_tax import loss_carry_forward
    from domain.income_tax.computation_workspace import create_bf_loss as _create

    # THE EXPIRY IS DERIVED WHERE THE CALLER DID NOT STATE ONE, and refused
    # rather than guessed where no section fixes a period — `other`, whose head
    # is not identified. Defaulting that to eight years would silently end a
    # loss the Act may not end, and there is no direction that fails safe here:
    # a period too short expires relief the client is entitled to, one too long
    # claims relief they are not.
    expiry = req.expiry_assessment_year
    derivation = None
    if loss_carry_forward.never_expires(req.loss_type):
        # No last year exists, and one that was sent would end a loss the Act does not end.
        if expiry:
            rule = loss_carry_forward.rule_for(req.loss_type)
            raise HTTPException(status_code=422, detail=(
                f"{rule.section} carries this forward with no limit of time, so it has no last assessment year. Leave that box empty."))
        derivation = loss_carry_forward.rule_for(req.loss_type).note
    elif not expiry:
        expiry, derivation = loss_carry_forward.expiry_for(
            req.loss_type, req.assessment_year)
        if not expiry:
            raise HTTPException(status_code=422, detail=derivation)
    try:
        result = _create(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            assessment_year=req.assessment_year,
            loss_type=req.loss_type,
            original_amount_paise=req.original_amount_paise,
            expiry_assessment_year=expiry,
            created_by=current_user["id"],
            source_itr_ack=req.source_itr_ack,
            notes=req.notes,
        )
        # The working travels with the row so the screen can SAY which section
        # fixed the date rather than showing a year with no provenance.
        if derivation and isinstance(result, dict):
            result = {**result, "expiry_derivation": derivation}
        return api_response(True, result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.get("/loss-types")
def loss_types(
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The loss types a brought-forward loss may carry, each with the section
    that fixes its carry-forward period and how long that is.

    Served so the FORM holds no vocabulary and no period. §73(4)'s four years
    against everything else's eight is exactly the kind of difference a
    hardcoded dropdown gets wrong, and `loss_carry_forward` is the one place
    that knows it. `never_expires` keeps "no limit of time" (§32(2), §73A)
    apart from "no period known" (`other`), which both have no years.
    """
    from domain.income_tax import loss_carry_forward as lcf
    return api_response(True, {
        "types": [
            {"loss_type": r.loss_type, "label": lcf.LABELS[r.loss_type], "section": r.section,
             "years": r.years, "never_expires": r.never_expires, "note": r.note}
            for r in lcf.known_types()
        ],
        "verified": lcf.VERIFIED,
    })


@router.get("/bf-losses")
def list_bf_losses(
    client_id: str,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    # M2 audit finding: client_id was caller-supplied and never checked.
    assert_client_access(current_user, client_id)
    from domain.income_tax.computation_workspace import list_bf_losses as _list
    from services import bf_loss_service
    rows = _list(current_user["firm_id"], client_id)
    # Each record also says where it went (`uses`, `hand_recorded_paise`), built by the same rule that offers and writes back the loss, so
    # the screen shows which return holds which part and does no arithmetic of its own.
    seen = bf_loss_service.uses_by_loss(current_user, client_id, rows)
    return api_response(True, [{**row, **seen[str(row.get("id"))]} for row in rows])


@router.post("/bf-losses/{loss_id}/year-use")
def record_year_use(
    loss_id: str,
    req: YearUseRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record, by hand, that a financial year used part of a brought-forward loss (POST-A-368).

    For a return filed before this product, or one whose saved computation was never pinned, which leaves no entry on the record. The year's
    entry is SET and never added to, a year that a filed return's entry holds is refused (correct it on that return), and an amount past what
    the record could take is refused with the figure it could. Nothing is filed. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT."""
    _assert_bf_loss_scope(current_user, loss_id)
    from services import bf_loss_service
    try:
        return api_response(True, bf_loss_service.record_year_use(
            current_user, loss_id, req.financial_year, req.amount_paise, req.reason))
    except bf_loss_service.UseRefused as exc:
        raise HTTPException(exc.status, detail=exc.sentence) from None


@router.post("/bf-losses/{loss_id}/assessment")
def record_loss_assessment(
    loss_id: str,
    req: AssessmentRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record the loss as assessed and the order that assessed it, or clear both (POST-A-367): what Form 3CD clause 32(a) column (7) asks.
    The reason and what the record held are kept in the audit log before anything changes. It changes nothing a computation offers."""
    _assert_bf_loss_scope(current_user, loss_id)
    from services import bf_loss_service
    try:
        return api_response(True, bf_loss_service.record_assessment(
            current_user, loss_id, req.assessed_amount_paise, req.assessment_order_reference, req.reason))
    except bf_loss_service.UseRefused as exc:
        raise HTTPException(exc.status, detail=exc.sentence) from None


@router.post("/bf-losses/{loss_id}/uses/{entry_id}/take-back")
def take_back_loss_use(
    loss_id: str,
    entry_id: str,
    req: TakeBackRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Take one entry off a brought-forward loss record: a hand entry, or the use a filed return wrote (POST-A-368). A reason is required and is
    kept, with what the record held, in the audit log before anything changes."""
    _assert_bf_loss_scope(current_user, loss_id)
    from services import bf_loss_service
    try:
        return api_response(True, bf_loss_service.take_back_use(current_user, loss_id, entry_id, req.reason))
    except bf_loss_service.UseRefused as exc:
        raise HTTPException(exc.status, detail=exc.sentence) from None

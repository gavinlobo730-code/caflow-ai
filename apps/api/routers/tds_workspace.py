"""
TDS Workspace router — challan management, returns, certificates, 26AS reconciliation.

IT Act §192-194Q (TDS sections), §203 (Form 16/16A certificates).
All monetary amounts in integer paise — never float.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or any government portal.
"""
from __future__ import annotations

import os
import uuid
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from domain.day_text import day_text
from models.common import api_response
from core.permission_words import refused_sentence
from core.permissions import can_user, rbac
from core.authz import assert_client_access, can_access_client, effective_client_ids
from domain.tds.tds_validator import TDSValidator
from services.audit_service import log_event
from services.internal_client_service import assert_partner_for_internal_id
from services.timeline_service import timeline_service
from services.period_validation_service import period_validation_service
from models.fy import FYLabel, OptionalFYLabel
from models.iso_date import IsoDate, PatchIsoDate, a_real_date
from models.tds_from_books import FromBooksRequest
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.exceptions import ValidationError
from core.ist_clock import fy_bounds, ist_today
from core.query_day import query_day
from domain.tds import deductor_26as as D26
from services import tds_register_lists_service as lists
from services import tds_challan_retraction_service as challan_retraction
from services import tds_challan_ledger_service as challan_ledger
from services import tds_deductor_service, tds_filed_statement, tds_return_service
from services import lower_deduction_certificate_service as ldc_service
from services import no_deduction_declaration_service as ndd_service
from services import buyer_turnover_service
from domain.tds import screen_counts
from domain.pan import pan_problem
from domain.tds.provisions import both, certificate, provision
from domain.tds import manual_register, payment_kind
from services.tds_register_lists_service import TDS_LIST_MAX
from domain.money_sentence import rupee_text

router = APIRouter(prefix="/api/tds-workspace", tags=["tds_workspace"])
_logger = logging.getLogger("caflow.tds_workspace")

_USE_MOCK = not os.environ.get("SUPABASE_URL")

# ── Mock stores ───────────────────────────────────────────────────────────────
_MOCK_CHALLANS: dict[str, dict] = {}
_MOCK_RETURNS: dict[str, dict] = {}
_MOCK_CERTIFICATES: dict[str, dict] = {}
_MOCK_LOWER_DEDUCTION: dict[str, dict] = {}
_MOCK_FORM26AS: dict[str, dict] = {}
_MOCK_DEDUCTIONS: dict[str, dict] = {}


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`.
#
# This router already imported core.authz and already called
# assert_client_access -- on the four POST bodies. Every endpoint that took its
# client from a QUERY PARAMETER, and every one addressed by a row id, was
# unguarded. A guard on the input and none on the record reads as handled.
#
# TWO SHAPES, BECAUSE THIS ROUTER REPORTS "NOT FOUND" TWO DIFFERENT WAYS.
#
#   * Endpoints that NAME a client (`client_id` query param) get
#     `assert_client_access`, which raises 404 -- the same answer every other
#     audited router gives. It goes BEFORE the `try`, and every handler's broad
#     `except Exception` is preceded by `except HTTPException: raise`, so the
#     refusal is never swallowed into a generic failure.
#
#   * Endpoints addressed by a ROW id answer a missing row with a 404 "Not
#     found" (a 200 carrying success false until POST-A-033). A row of another
#     client must give the SAME answer, or the status code would be the oracle
#     (one answer for "the id is real and belongs to someone else", another for
#     "it does not exist"). So those go through `_visible_or_none`, which sends
#     the refusal down the router's own not-found path byte for byte.

def _visible_or_none(current_user: dict, rec: Optional[dict]) -> Optional[dict]:
    """`rec` if the caller may see its client, otherwise None.

    Deliberately the boolean check rather than the raising one: the caller's
    existing not-found branch is the response we want, and re-implementing it
    at each call site is how the two answers drift apart.
    """
    if rec is None:
        return None
    if not can_access_client(current_user, rec.get("client_id")):
        return None
    return rec


def _bank_proposals_may_have_changed(firm_id: str, client_id: str) -> None:
    """A challan recorded, retracted, tied or untied changes what the bank queue should propose for the client's open debits (POST-A-272:
    a debit equal to a recorded, untied challan is offered as its payment). Marks the open lines stale so the next look at the queue
    re-proposes them in chunks. BEST EFFORT and never a failure of the route that called it: the register change has already happened
    and a proposal is an offer, so a failed mark only leaves a stale offer until the next redraft."""
    if _USE_MOCK:
        return
    try:
        from core.supabase_client import get_supabase
        from services import bank_draft_staleness
        bank_draft_staleness.mark_stale(get_supabase(), firm_id, client_id)
    except Exception as e:                                        # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(e, operation="tds_workspace.bank_proposals_may_have_changed", firm_id=firm_id, client_id=client_id)


def _could_not(exc: Exception, action: str):
    """The answer for a handler whose body raised something nobody anticipated.

    WHAT THIS REPLACES
        `return api_response(False, None, str(e))` at twelve sites. For a
        PostgREST failure `str(e)` is the error DICT — table, column, constraint
        and hint — handed to a CA inside an HTTP 200, which is database text
        nobody asked to publish and nothing they can act on. Only some of the
        twelve logged the cause at all.

    WHAT IT DOES
        Logs the exception with its traceback (every site, now) and RAISES an
        error status (500, or the status the shared speaker gives; a 200 with
        success false until POST-A-033) with a sentence naming the ACTION. A database refusal a CA can act on — a
        duplicate, a value the schema forbids — is worded by
        `core.exceptions.unhandled_failure`, the same speaker `create_return`
        already uses and `main.py` applies to every uncaught exception, which
        stays silent (returns None) for anything it has no honest sentence for.
        There is deliberately no second wording table here.
    """
    _logger.error("caflow.tds_workspace: could not %s", action, exc_info=exc)
    from core.exceptions import unhandled_failure
    spoken = unhandled_failure(exc)
    raise HTTPException(status_code=spoken[0] if spoken else 500, detail=spoken[1] if spoken else (
        f"Could not {action}. The cause has been logged; please try again, "
        f"and report it if it keeps failing.")) from exc


# ── Helpers ───────────────────────────────────────────────────────────────────

def _tds_return_due_date(quarter: str, fy: str, return_type: Optional[str] = None) -> str:
    """The statement of tax collected (27EQ) has dates of its own up to FY 2025-26 (`compliance_engine.tcs_statement_due_date`, Rule 31AA(2)).
    24Q/26Q filing due date per IT Rules Rule 31A: Q1 → 31 Jul, Q2 → 31 Oct,
    Q3 → 31 Jan, Q4 → 31 May. F17 fix: this used to compute Q4 as
    "{fy_start_year}-04-31" — a date that does not exist (April has 30 days),
    in the wrong month (Rule 31A gives Q4 until 31 May, not "the month after
    quarter end" like Q1-Q3) and the wrong year (the FY's START year instead
    of the year Q4 actually ends in). Delegates to the shared FY-aware
    calendar in domain/tds/section_rates.py."""
    from domain.compliance_engine import tcs_statement_due_date
    from domain.tds.section_rates import quarter_dates
    try:
        if return_type == "27EQ":
            return tcs_statement_due_date(quarter, int(fy[:4]) + 1).isoformat()
        return quarter_dates(fy, quarter)[2]
    except ValueError:
        return quarter_dates(fy, "Q1")[2]  # preserve old .get(quarter, Q1) fallback


def _certificate_display(certificate_type: str, fy: str) -> dict:
    """What this certificate is CALLED in its own period, and what else changed.

    The stored key stays the 1961-Act one — '16' / '16A' — because that is what
    migration 037's CHECK holds and because CLAUDE.md's rule is to translate at
    the boundary and never rekey a store. This is that boundary.

    `certificate_note` is not decoration: Form 130 has three parts where Form 16
    had two. Form 131 is quarterly as Form 16A was (Rule 215(1) of the 2026
    Rules and Rule 31(3) of the 1962 Rules, read 8-12-2026: the earlier note said
    16A was annual, which the 1962 Rule's own table contradicts). The quarter is
    a field of the request. domain/tds/vocabulary.py holds the notes.

    16B and 16C (s. 194-IA / s. 194-IB property deductions) belong to a payer's own
    statement (`domain/tds/challan_statement`, POST-A-592), not to this register, so a
    row of it that names one is returned under the name it was stored with.
    """
    from domain.tds import vocabulary
    kind = _CERTIFICATE_KIND.get(certificate_type)
    if kind is None:
        return {"certificate_form": certificate_type, "certificate_note": None}
    try:
        return {"certificate_form": vocabulary.certificate_form(kind, fy_label=fy),
                "certificate_note": vocabulary.certificate_note(kind, fy_label=fy)}
    except vocabulary.VocabularyError:
        # An FY the vocabulary cannot place. Say the stored name rather than
        # inventing one; the row is still correct, only its label is unknown.
        return {"certificate_form": certificate_type, "certificate_note": None}


def _tds_quarter_end(quarter: str, fy: str) -> str:
    """The quarter's last day — 30 Jun, 30 Sep, 31 Dec, 31 Mar.

    tds_returns.quarter_end is DATE NOT NULL with no default (migration 037).
    create_return never wrote it, so the insert raised on every real database
    and the handler's `except Exception` turned that into an HTTP 200 carrying
    {success: false} that the screen did not inspect (TDS-03). Mock mode never
    saw it: a dict store has no NOT NULL.

    Same quarter_dates call the due date uses, and the same Q1 fallback, so an
    unrecognised quarter cannot give a row whose end and due date describe
    different periods.
    """
    from domain.tds.section_rates import quarter_dates
    try:
        return quarter_dates(fy, quarter)[1]
    except ValueError:
        return quarter_dates(fy, "Q1")[1]


# ── Request Models ─────────────────────────────────────────────────────────────

class LowerDeductionCertificateRequest(BaseModel):
    """One IT Act §197 lower-deduction certificate (POST-A-293). The rate is basis points (0.5% is 50, a nil certificate is 0), the
    ceiling integer paise; every refusal that has a sentence is said by `services/lower_deduction_certificate_service`, so the
    ranges are not repeated here as a generic 422."""
    client_id: str
    vendor_id: str
    section: str
    certificate_no: str
    rate_bps: int
    valid_from: date
    valid_to: date
    ceiling_paise: int = Field(..., le=10**17)
    notes: Optional[str] = Field(default=None, max_length=500)


def _deductee_pan_refusal(pan: str) -> str:
    """Why this deductee's PAN is refused (`domain/pan`), and what to type where the payee gave none."""
    return f"Deductee PAN '{pan}': {pan_problem(pan)} Type PANNOTAVBL or PANAPPLIED where the payee has given no PAN."


class NoDeductionDeclarationIn(BaseModel):
    """One no-deduction declaration the client received as a payer: Form 15G or 15H up to tax year 2025-26 (rule 29C), Form No.
    121 from 2026-27 (rule 211); POST-A-724. Or a transporter's declaration (s.194C(6); s.393(4), Table Sl. No. 8; POST-A-940). Which form a year takes, the PAN, the number's uniqueness, the supplier and the
    statement are judged by `services/no_deduction_declaration_service` and refused in words. `exemption_regime` is POST-A-726
    point (1): old, new or not recorded, with no default."""
    client_id: str
    vendor_id: Optional[str] = None
    declarant_name: str = Field(..., max_length=200)
    declarant_pan: str = Field(..., max_length=10)
    form: Literal["15G", "15H", "121", "TRANSPORTER"]
    financial_year: FYLabel
    received_on: date
    manner: Literal["paper", "electronic"]
    identification_number: Optional[str] = Field(default=None, max_length=40)
    income_nature: Optional[str] = Field(default=None, max_length=120)
    declared_amount_paise: Optional[int] = Field(default=None, ge=0, le=10**15)
    aggregate_income_paise: Optional[int] = Field(default=None, ge=0, le=10**15,
                                                  description="All the income declared for in the year, this one included: row 12 of Form No. 121")
    estimated_total_income_paise: Optional[int] = Field(default=None, ge=0, le=10**15)
    aged_sixty_or_more: Optional[bool] = None
    exemption_regime: Optional[Literal["old", "new"]] = None
    copy_delivered_on: Optional[date] = None
    tds_return_id: Optional[str] = None
    note: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("declarant_pan")
    @classmethod
    def upper_pan(cls, v: str) -> str:
        return (v or "").strip().upper()


class WithdrawDeclarationIn(BaseModel):
    client_id: str
class BuyerTurnoverIn(BaseModel):
    """The client's total sales, gross receipts or turnover from the business for a year, stated by the CA (POST-A-612). It decides
    whether the client is a buyer under s.194Q in the FOLLOWING year (the Explanation to s.194Q(1); s.402(6) of the 2025 Act)."""
    client_id: str
    financial_year: FYLabel
    turnover_paise: int = Field(..., ge=0, le=10**17)
    note: Optional[str] = Field(default=None, max_length=500)


class CreateChallanRequest(BaseModel):
    """One challan 281 deposit.

    `amount_paise` is the TOTAL that left the bank — the figure printed on the
    counterfoil — and the three component fields say how much of it was not
    tax. Tax is the remainder, so a request that sends none of them behaves
    exactly as this endpoint always did (`tds_paise == total_paise`), which is
    what made the split safe to add: no existing caller changes meaning.

    Until this, the whole amount was booked as pure TDS (TDS-08/TDS-30), so a
    challan that was part §201(1A) interest went into the books as tax and the
    next reconciliation reported the section as over-deposited — while
    `interest_paise` and `penalty_paise` sat unused on the table since
    migration 037.
    """
    client_id: str
    bsr_code: str = Field(..., description="7-digit BSR code of bank branch")
    challan_date: str = Field(..., description="YYYY-MM-DD")
    amount_paise: int = Field(..., ge=0,
                              description="TOTAL paid, integer paise — tax plus "
                                          "surcharge, interest and penalty")
    challan_no: str
    section: str = Field(..., description="e.g. 194A, 192, 194Q")
    financial_year: FYLabel = Field(..., description="e.g. 2025-26")
    quarter: str = Field(..., description="Q1, Q2, Q3, Q4")
    surcharge_paise: int = Field(default=0, ge=0, description="Integer paise")
    #: IT Act §201(1A) — 1% a month or part from the date tax was deductible to
    #: the date deducted, 1.5% from the date deducted to the date paid over.
    #: domain/tds/interest.py computes it; this records what was actually paid.
    interest_paise: int = Field(default=0, ge=0, description="§201(1A), integer paise")
    #: §234E's ₹200-a-day late-filing fee, and any §271H penalty, go here.
    penalty_paise: int = Field(default=0, ge=0, description="§234E/§271H, integer paise")
    #: Challan 281's minor head. 200 is tax the deductor pays over of their own
    #: motion; 400 is a deposit against a demand raised on regular assessment.
    #: The column has existed since migration 037 with a '200' default and no
    #: way to send anything else, so a 400 could not be recorded at all.
    minor_head: Literal["200", "400"] = Field(
        default="200",
        description="200 = TDS payable by the deductor; 400 = regular assessment")
    #: POST-A-267 (migration 695): on a salary challan, the wage month (YYYY-MM) whose section 192 tax it deposits, as the person
    #: recording it states it. It is what lets the challan close that month's salary deposit obligation on the calendar; blank closes
    #: none. Refused on any other section and for a month outside the challan's own quarter (`month_problem`).
    deduction_month: Optional[str] = Field(default=None, description="Salary challans only: the wage month it pays, YYYY-MM")

    @field_validator("minor_head")
    @classmethod
    def _known_minor_head(cls, v: str) -> str:
        return (v or "200").strip()

    @field_validator("amount_paise")
    @classmethod
    def _a_challan_is_whole_rupees(cls, v: int) -> int:
        """POST-A-726 (6): the Department's statement format (Form 26Q v7.8 field 27; Form 140 field F) says of the challan amount
        "No fractional portion is allowed in this field (value should be integer)", with "'1000.50' will not be allowed". A challan
        is paid and recorded in whole rupees; the deductee figures it covers carry paise."""
        if v % 100:
            raise ValueError(
                "A challan amount is in whole rupees: the statement format allows no fraction (1000.50 will not be allowed). "
                "Enter the amount printed on the counterfoil.")
        return v

    @field_validator("bsr_code", "challan_no", "section")
    @classmethod
    def _a_challan_is_known_by_these(cls, v, info):
        """A challan is matched to the bank's record by its BSR code and serial number and to a deduction by its section. `tds_challans.bsr_code` and
        `challan_no` are NOT NULL, which a blank text satisfies, so a challan typed with a box skipped was stored nameless (found by the fourteenth
        slice's review of the client's New Challan form). Only that something was written is judged: no BSR format or section list is assumed here."""
        text = (v or "").strip()
        if not text:
            raise ValueError(f"{info.field_name} is required.")
        return text

    @field_validator("challan_date")
    @classmethod
    def _challan_date_is_a_day(cls, v):
        """The date on the challan is a real day (PRE-A-015, fourteenth slice). It was a bare string handed to `validate_posting_date`, which raised a ValueError for
        "" or "30/09/2026" that the broad handler below turned into a sentence the client's TDS tab ignored while it closed the form as though the challan was saved.
        A day after today in India is refused too (seventeenth slice): a challan is recorded from the bank's counterfoil, whose BSR code and serial number exist only once the bank has
        taken the tax, so the tax has been deposited by the day it is dated. How far back it may go is the period lock's (`validate_posting_date`); no statutory reading is assumed here."""
        day = a_real_date(v, "challan_date")
        if day > ist_today().isoformat():
            raise ValueError("The challan date cannot be after today's date in India.")
        return day

    @model_validator(mode="after")
    def _a_wage_month_belongs_to_a_salary_challan_of_its_quarter(self):
        from services.tds_salary_deposit_closes_obligation import month_problem
        if self.deduction_month is not None and not self.deduction_month.strip():
            self.deduction_month = None
        problem = month_problem(deduction_month=self.deduction_month, section=self.section,
                                financial_year=str(self.financial_year), quarter=self.quarter)
        if problem:
            raise ValueError(problem)
        if self.deduction_month is not None:
            self.deduction_month = self.deduction_month.strip()
        return self

    def tds_paise(self) -> int:
        """What of the total is TAX. Never negative — the components are
        validated against the total before this is called."""
        return (self.amount_paise - self.surcharge_paise
                - self.interest_paise - self.penalty_paise)


def _a_supplier_id(value: Optional[str]) -> Optional[str]:
    """A supplier id is a uuid or nothing: anything else is refused at the door in words (a 422), not answered with a failed read."""
    if value is None or not str(value).strip():
        return None
    try:
        return str(uuid.UUID(str(value).strip()))
    except ValueError:
        raise ValueError("vendor_id is not a supplier's id: pick the supplier again.") from None


class CreateDeductionRequest(BaseModel):
    """A deduction a CA types in, rather than one a purchase bill produced.

    NOTE WHAT IS ABSENT: there is no rate and no tax amount. Both are the
    ENGINE's answers. The /tds screen used to send its own, computed in the
    browser from a hardcoded table that had s.194D and s.194H at 5% where the
    statute says 2%, s.194C flat at the company rate, s.194Q charged on the
    whole sum instead of the excess, and no threshold on anything (TDS-05).
    Accepting a caller's rate here would keep that defect alive behind an
    endpoint that looks authoritative.
    """
    client_id: str
    # The supplier the payment was made to, where it was one (POST-A-078): the form's picker sends it, and the deduction is then charged in
    # that supplier's year by the bill path's resolver. Optional, because a dividend, a partner's remuneration, a winning or a landowner's
    # compensation is paid to someone who is not a supplier; the CSV import sends a PAN, which names the supplier when exactly one holds it.
    vendor_id: Optional[str] = None
    deductee_name: str = Field(..., min_length=1)
    # The payee's PAN. Optional because a deduction genuinely can be made
    # without one — and when it is, IT Act s.206AA floors the rate at 20%,
    # which resolve_tds applies from this very field.
    deductee_pan: Optional[str] = None
    section: str = Field(..., description="e.g. 194C, 194J — must be one the engine holds")
    # The TAXABLE amount, excluding GST (CBDT Circular 23/2017) — the same
    # meaning services/tds_register_service.py gives the column it lands in.
    payment_amount_paise: int = Field(..., ge=0)
    transaction_date: IsoDate = Field(..., description="YYYY-MM-DD")
    nature_of_payment: Optional[str] = None
    challan_no: Optional[str] = None
    notes: Optional[str] = None
    # What the payment is, where the section has more than one payment code on a 2025-Act statement (POST-B-133): one of the keys
    # `GET /api/tds/sections` serves under `payment_kinds`. For s.194A it is also which of the section's limits applies.
    payment_kind: Optional[str] = Field(default=None, max_length=40)

    @field_validator("vendor_id")
    @classmethod
    def _vendor_id_is_a_uuid(cls, v):
        return _a_supplier_id(v)


class UpdateDeductionRequest(BaseModel):
    """Every field optional; whatever is supplied is re-run through the engine.

    A hand-entered row has to be correctable — without this the only way to fix
    a typo would be a direct PostgREST write, which is the hole migration 345
    closed.
    """
    vendor_id: Optional[str] = None
    deductee_name: Optional[str] = None
    deductee_pan: Optional[str] = None
    section: Optional[str] = None
    payment_amount_paise: Optional[int] = Field(default=None, ge=0)
    transaction_date: PatchIsoDate = None
    nature_of_payment: Optional[str] = None
    challan_no: Optional[str] = None
    notes: Optional[str] = None
    #: See CreateDeductionRequest. An empty string takes a recorded kind back.
    payment_kind: Optional[str] = Field(default=None, max_length=40)

    @field_validator("vendor_id")
    @classmethod
    def _vendor_id_is_a_uuid(cls, v):
        return _a_supplier_id(v)


#: What `tds_returns.return_type` CHECKs (migration 037), and what this
#: endpoint therefore accepts.
#:
#: IT WAS A BARE `str`, AND THE FORM NUMBER CHANGED UNDER IT (TDS-18).
#:     `tds_vocabulary.statement_form` returns the number the period's own Act
#:     uses — 26Q up to 31-03-2026 and **140** from FY 2026-27 (CBDT
#:     Notification 22/2026) — and every compute endpoint returns that as its
#:     `form`. A caller that wrote `form` into this field was writing a display
#:     name into a ROUTING column: the browser-side save in
#:     `apps/web/lib/data/tds.ts` did exactly that, so from 1 April 2026 the
#:     insert hit the CHECK and the CA saw "Failed to save TDS return".
#:
#:     The routing key is the 1961-Act spelling permanently, on both sides of
#:     the fork, because that is what the column stores and what
#:     `residency.return_type_for` decides. The Act's own number is derived
#:     from it for DISPLAY (`domain/tds/vocabulary.py` — translate at the
#:     boundary, never rekey a store). A `Literal` here means a caller cannot
#:     reintroduce the confusion silently; it is a 422 naming the four values.
ReturnTypeKey = Literal["24Q", "26Q", "27Q", "27EQ"]


class CreateReturnRequest(BaseModel):
    client_id: str
    return_type: ReturnTypeKey = Field(
        ..., description="The routing key stored on the row — 24Q, 26Q, 27Q or "
                         "27EQ. NOT the Act's form number, which is derived "
                         "for display (Form 138/140/144/143 from FY 2026-27).")
    quarter: str
    financial_year: FYLabel
    deductee_details: list[dict] = Field(default_factory=list)
    # Populated when saving a "Compute from Books" result (services/
    # tds_return_service.py) — optional so the existing quick-create form
    # (which never supplies these) keeps working unchanged.
    total_deductions_paise: Optional[int] = None
    total_deposits_paise: Optional[int] = None
    deductee_count: Optional[int] = None
    validation_errors: Optional[list[str]] = None


class UpdateReturnStatusRequest(BaseModel):
    status: str
    ca_approved: bool = False
    # Government proof-of-filing — required to actually transition to "filed"
    # (migration 037: tds_returns.prn/ack_number/filed_at). Previously this
    # endpoint only ever wrote `status`, so a CA could mark a return "filed"
    # with no PRN/acknowledgement captured anywhere server-side.
    prn: Optional[str] = None
    ack_number: Optional[str] = None
    #: The day the CA filed the statement on the portal: YYYY-MM-DD, a real date, not in the future (IST). REQUIRED to mark
    #: a return filed and never defaulted: a date nobody stated would be the day it was recorded here. It used to be free
    #: text that reached `filed_at` unread, so "2999-01-01" was stored as the day of filing. The DOOR judges it
    #: (`_the_filing_date`) and answers in the door's own way, `success: false` with a sentence the screen shows; a
    #: validation error here would reach the screen as a bare "Failed to mark as filed".
    filing_date: Optional[str] = None
    # Approving/filing a return with no deductees, or before its own quarter
    # has ended, is refused by default (see update_return_status). This is the
    # deliberate override — the same shape as gst_workspace.py's
    # `acknowledge_stale` — never defaulted true and never settable by
    # omission, because the whole point is that the refusal is seen first. The
    # web app sends it only from the "Record it anyway" step it offers after
    # that refusal (the answer carries `can_record_anyway`), and the audit log
    # keeps what the statement was recorded over (POST-A-402).
    acknowledge_incomplete: bool = False

    @field_validator("prn", "ack_number")
    @classmethod
    def _trimmed(cls, v: Optional[str]) -> Optional[str]:
        text = (v or "").strip()
        return text or None

    @field_validator("filing_date")
    @classmethod
    def _blank_is_not_said(cls, v: Optional[str]) -> Optional[str]:
        text = (v or "").strip()
        return text or None


#: What the CHECK on tds_certificates.certificate_type accepts (migration 037),
#: keyed by every label a caller has ever sent. The screen sent "Form 16A" and
#: the constraint wanted "16A", so EVERY certificate insert was rejected by the
#: database — and the handler's `except Exception` turned that into an HTTP 200
#: carrying {success: false} that the screen never inspected (TDS-04).
#:
#: Normalising here rather than only fixing the screen, because the value is
#: what a HUMAN calls the form and there are several right spellings of it. The
#: 2025 Act numbers are accepted and map to the SAME stored key: CLAUDE.md's
#: rule is translate at the boundary and never rekey a store, so a certificate
#: for FY 2026-27 is stored '16A' and DISPLAYED as Form 131.
_CERTIFICATE_TYPES = {
    "16": "16", "form 16": "16", "130": "16", "form 130": "16",
    "16a": "16A", "form 16a": "16A", "131": "16A", "form 131": "16A",
    "16b": "16B", "form 16b": "16B",
    "16c": "16C", "form 16c": "16C",
}

#: The certificate KIND each stored key is, for domain/tds/vocabulary.py — the
#: single module that knows the 2025 Act renumbering. 16B and 16C (s. 194-IA
#: and s. 194-IB property deductions) belong to a payer's own statement
#: (`domain/tds/challan_statement`) and have no kind there; a row naming one is
#: displayed under the name it was stored with.
_CERTIFICATE_KIND = {"16": "salary_certificate", "16A": "non_salary_certificate"}


class CreateCertificateRequest(BaseModel):
    client_id: str
    deductee_pan: str
    deductee_name: str
    financial_year: FYLabel
    certificate_type: str = Field(
        ..., description="16, 16A, 16B or 16C — 'Form 16A' and the 2025 Act's "
                         "130/131 are accepted and normalised")
    tds_amount_paise: int = Field(default=0, description="Integer paise only")
    section: str
    quarter: Optional[Literal["Q1", "Q2", "Q3", "Q4"]] = Field(
        None, description="The quarter's statement a non-salary certificate is for (required for 16A / 131); none for any other")

    @field_validator("certificate_type")
    @classmethod
    def _known_certificate(cls, v: str) -> str:
        key = _CERTIFICATE_TYPES.get((v or "").strip().lower())
        if key is None:
            raise ValueError(
                f"{v!r} is not a certificate this register holds. It holds 16 (salary), "
                "16A (non-salary), 16B and 16C. 'Form 16A' and the 2025 Act's 130/131 are "
                "accepted too and stored under the 1961-Act key.")
        return key

    @model_validator(mode="after")
    def _quarter_when_the_form_has_one(self) -> "CreateCertificateRequest":
        # A non-salary certificate is furnished for each quarter's statement: Form 16A within fifteen days of that statement's due
        # date (Rule 31(3) of the Income-tax Rules 1962, its table's Sl. 2, "Quarterly"), and Form 131 the same (Rule 215(1) of
        # the 2026 Rules, Sl. 2), both read from docs/compliance/sources/income-tax on 8-12-2026. A row with no quarter could not
        # say which of the year's four it is (POST-A-691). Form 16 / 130 is annual (Sl. 1 of both), and 16B / 16C follow a
        # transaction's own statement, so a quarter on any of them would be a fact the form does not have.
        if self.certificate_type == "16A" and not self.quarter:
            raise ValueError("Form 16A (Form 131 from FY 2026-27) is issued for each quarter's statement: say which quarter "
                             "this certificate is for.")
        if self.certificate_type != "16A" and self.quarter:
            raise ValueError("Only a non-salary certificate (Form 16A, or Form 131) is issued quarterly; Form 16 (Form 130) "
                             "is issued once for the year, and Form 16B and 16C follow their own statement. Leave the quarter "
                             "empty.")
        return self


class Form26ASUploadRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    file_url: Optional[str] = None
    raw_data: dict = Field(default_factory=dict)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/")
def tds_dashboard(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """The four figures at the top of the client's TDS tab: how many challans and their total, how many returns and how many
    certificates. They are counted over ALL of the client's rows by the database's own paging, in narrow columns, and nothing else
    is returned (POST-A-293): this used to answer with the client's challans, returns and certificates in full, unordered and
    unwindowed, and nothing called it while the tab counted the same three tables itself in the browser."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            challans = [c for c in _MOCK_CHALLANS.values() if c["client_id"] == client_id]
            returns = [r for r in _MOCK_RETURNS.values() if r["client_id"] == client_id]
            certs = [c for c in _MOCK_CERTIFICATES.values() if c["client_id"] == client_id]
        else:
            from core.supabase_client import get_supabase
            sb = get_supabase()
            challans = fetch_all(lambda: sb.table("tds_challans").select("id, total_paise")
                                 .eq("firm_id", firm_id).eq("client_id", client_id), label="tds.dashboard.challans")
            returns = fetch_all(lambda: sb.table("tds_returns").select("id")
                                .eq("firm_id", firm_id).eq("client_id", client_id), label="tds.dashboard.returns")
            certs = fetch_all(lambda: sb.table("tds_certificates").select("id")
                              .eq("firm_id", firm_id).eq("client_id", client_id), label="tds.dashboard.certificates")

        # tds_challans has no amount_paise column (migration 037) — total_paise is the real grand-total column.
        challan_figures = screen_counts.challan_totals(challans)
        return api_response(True, {
            "summary": {
                "total_challans": challan_figures["count"],
                "total_returns": len(returns),
                "total_certificates": len(certs),
                "total_deposited_paise": challan_figures["total_paise"],
            },
        })
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("tds_dashboard error")
        return _could_not(e, "load the TDS dashboard")


@router.get("/deductions")
def list_deductions(
    client_id: str = Query(...),
    quarter: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=TDS_LIST_MAX),
    offset: int = Query(0, ge=0),
    financial_year: Annotated[OptionalFYLabel, Query(description="Only the deductions of this financial year, e.g. 2026-27")] = None,
    current_user: dict = Depends(rbac("tds", "read")),
):
    """A client's TDS deductions, latest payment first (IT Act §192-194Q), as a window: `{deductions, has_more, limit, max_limit,
    totals}`. `totals` (how many, the gross column and the tax column) are over ALL of the client's deductions in the quarter and the
    financial year asked for, not over the window. A client with more deductions than the ceiling reaches the older ones by asking
    for their year (POST-A-294)."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            out = lists.deductions_in_memory([d for d in _MOCK_DEDUCTIONS.values() if d["client_id"] == client_id],
                                             quarter=quarter, limit=limit, offset=offset, financial_year=financial_year)
        else:
            from core.supabase_client import get_supabase
            db = get_supabase()
            out = lists.deductions(db, firm_id, client_id, quarter=quarter, limit=limit, offset=offset,
                                   financial_year=financial_year)
            # POST-A-409: a row whose payment was reversed, or whose bill left the books, after a sync that failed is named so the screen can offer to remove
            # it. A read that fails is said (`left_behind_checked` false), not taken for "none were left behind".
            try:
                _mark_left_behind(db, firm_id, client_id, out["deductions"])
                out["left_behind_checked"] = True
            except Exception as exc:                                  # noqa: BLE001
                _logger.warning("tds.register.left_behind_unread: %s", exc)
                out["left_behind_checked"] = False
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the TDS deductions")


# ── Deductions a CA types in ─────────────────────────────────────────────────
#
# TDS-05. Until these existed there was NO endpoint anywhere in apps/api that
# created a tds_deductions row — the only writer was sync_for_bill, off the
# purchase-bill path. So the /tds screen did the only thing left to it: it
# computed the tax in the browser from a hardcoded table and inserted straight
# over PostgREST, where rbac() does not run and the engine is never consulted.
#
# The engine decides everything here. The request carries facts (who, how much,
# which section, what date); the rate, the threshold test, the s.206AA floor and
# the FY aggregate are all resolve_tds's answers.


def _not_typed_here(rec: dict, *, removing: bool) -> str:
    """The refusal for a register row a document wrote, in the words of the document that did (`manual_register.written_by_a_document`).

    A row a purchase bill wrote is rebuilt on every receive, and one a vendor advance wrote follows the payment (a reversed payment loses its row): changing or
    removing either here would look like it worked and be put back, or would leave the register short of a payment the books hold. A row whose document no longer
    carries it (a failed sync after a reversal or a cancellation) is not refused: `_remove_what_its_document_left_behind` removes it by the document's own sync (POST-A-409).
    """
    if rec.get("purchase_bill_id"):
        return ("This deduction came from a purchase bill. Cancel or edit the bill instead." if removing
                else "This deduction came from a purchase bill. Edit the bill instead — the register is rebuilt from it on every receive.")
    return ("This deduction came from a vendor payment (an advance). It follows the payment and cannot be removed here."  if removing
            else "This deduction came from a vendor payment (an advance). It follows the payment and cannot be changed here.")


#: POST-A-409. The two sentences a register row left behind by its document is named with, on the list and in the remove door's answer.
LEFT_BEHIND_BY_A_REVERSED_PAYMENT = "The vendor payment this deduction recorded has been reversed, so it no longer belongs on the register."
LEFT_BEHIND_BY_A_BILL_OFF_THE_BOOKS = "The purchase bill this deduction recorded is no longer in the books, so it no longer belongs on the register."


def left_behind_sentence(rec: dict, document: Optional[dict]) -> Optional[str]:
    """POST-A-409. Why a register row a document wrote no longer belongs on the register, or None (it does, or its document could not be read).

    `tds_register_service` removes an advance's row when the payment is reversed and a bill's row when the bill leaves the books (`IN_THE_BOOKS`, or a soft delete),
    and neither sync raises into the document's path, so a sync that failed leaves a row for a document that no longer carries it: a deduction the deposit worksheet,
    the hub's "deducted and not yet deposited" and FORM 3CD clause 34 would still count. `document` is the payment or the bill the row names, read under the ROW's
    firm and client; None (not found) is not "gone": the payment link deletes with its payment, so a missing one is not a state the database allows.
    """
    from services.tds_register_service import IN_THE_BOOKS
    if document is None:
        return None
    if rec.get("purchase_payment_id"):
        return LEFT_BEHIND_BY_A_REVERSED_PAYMENT if document.get("is_reversed") else None
    if rec.get("purchase_bill_id"):
        off_the_books = (document.get("status") or "").lower() not in IN_THE_BOOKS or bool(document.get("deleted_at"))
        return LEFT_BEHIND_BY_A_BILL_OFF_THE_BOOKS if off_the_books else None
    return None


def _document_of(db, firm_id: str, rec: dict) -> Optional[dict]:
    """The payment or the bill a register row names (the whole row: its own sync is handed it), read with the privileged client under the
    row's own firm and client, or None."""
    # Each table and its columns are written where they are read, so the firm-scope and column guards can see both chains.
    if rec.get("purchase_payment_id"):
        found = (privileged_for(db).table("purchase_payments").select("*").eq("id", rec["purchase_payment_id"])
                 .eq("firm_id", firm_id).eq("client_id", rec.get("client_id")).limit(1).execute().data) or []
    elif rec.get("purchase_bill_id"):
        found = (privileged_for(db).table("purchase_bills").select("*").eq("id", rec["purchase_bill_id"])
                 .eq("firm_id", firm_id).eq("client_id", rec.get("client_id")).limit(1).execute().data) or []
    else:
        return None
    return found[0] if found else None


def _mark_left_behind(db, firm_id: str, client_id: str, rows: list) -> None:
    """Put `left_behind_by_its_document` (the sentence, or None) on every row of a register window, reading the window's payments and bills in chunks."""
    payment_ids = sorted({r["purchase_payment_id"] for r in rows if r.get("purchase_payment_id")})
    bill_ids = sorted({r["purchase_bill_id"] for r in rows if r.get("purchase_bill_id")})
    found: dict = {}
    reader = privileged_for(db)
    # Each table is named where it is read, so the firm-scope guard can see both chains.
    for start in range(0, len(payment_ids), 100):
        for doc in (reader.table("purchase_payments").select("id, is_reversed").eq("firm_id", firm_id).eq("client_id", client_id)
                    .in_("id", payment_ids[start:start + 100]).execute().data) or []:
            found[("purchase_payments", doc["id"])] = doc
    for start in range(0, len(bill_ids), 100):
        for doc in (reader.table("purchase_bills").select("id, status, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                    .in_("id", bill_ids[start:start + 100]).execute().data) or []:
            found[("purchase_bills", doc["id"])] = doc
    for r in rows:
        key = (("purchase_payments", r.get("purchase_payment_id")) if r.get("purchase_payment_id")
               else ("purchase_bills", r.get("purchase_bill_id")))
        r["left_behind_by_its_document"] = left_behind_sentence(r, found.get(key)) if key[1] else None


def _remove_what_its_document_left_behind(db, firm_id: str, rec: dict) -> Optional[str]:
    """POST-A-409. Remove a register row its document no longer carries, by the document's OWN sync rather than a delete written here, so the one rule that writes
    the row decides that a reversed payment or a bill off the books has none. Returns the sentence, or None to refuse the row as before (its document still carries
    it, or cannot be read). A sync that fails again is a 409 that says so, and the row stays."""
    from services import tds_register_service
    document = _document_of(db, firm_id, rec)
    why = left_behind_sentence(rec, document)
    if why is None or document is None:
        return None
    client_id = rec.get("client_id")
    done = (tds_register_service.sync_for_payment(db, firm_id, client_id, document) if rec.get("purchase_payment_id")
            else tds_register_service.sync_for_bill(db, firm_id, client_id, document))
    if not (done or {}).get("synced") or (done or {}).get("action") != "removed":
        raise HTTPException(status_code=409, detail="This deduction's document no longer carries it, and it could not be removed just now. Try again.")
    return why


def _supplier_of_the_deduction(db, firm_id: str, client_id: str, body: dict) -> tuple[Optional[dict], Optional[str]]:
    """The supplier a typed deduction was paid to, and a sentence where none could be named (POST-A-078).

    A supplier the request NAMES (`vendor_id`, the form's picker) must be one of this client's, or the request is refused in words. Where it
    names none, the PAN decides, and only when it can: the one supplier `vendor_tds.sole_holder` names among the client's suppliers holding
    that PAN (active, not non-resident), which is the same rule the supplier's year counts a typed row by (the CSV import sends a name and a
    PAN). Two such suppliers is normal (a supplier registered in two states has a record per GSTIN), so neither is chosen and the sentence
    asks for the pick; a PAN held only by a supplier marked inactive, or only by a non-resident one, is said as such. With no database (mock
    mode) there is no supplier to read, and nothing is said."""
    if db is None:
        return None, None
    vendor_id = (body.get("vendor_id") or "").strip() if isinstance(body.get("vendor_id"), str) else body.get("vendor_id")
    if vendor_id:
        got = (db.table("vendors").select("*").eq("id", str(vendor_id)).eq("firm_id", firm_id).eq("client_id", client_id)
               .limit(1).execute().data) or []
        if not got:
            raise HTTPException(status_code=404, detail="That supplier is not one of this client's suppliers.")
        return got[0], None
    pan = manual_register.usable_pan_key(body.get("deductee_pan"))
    if not pan:
        return None, None
    from services.vendor_tds import sole_holder
    holders = fetch_all(lambda: (db.table("vendors").select("*")
                                 .eq("firm_id", firm_id).eq("client_id", client_id).eq("pan", pan)))
    one = sole_holder(holders)
    if one is not None:
        return one, None
    active = [h for h in holders if h.get("is_active") is not False]
    resident = [h for h in active if h.get("residential_status") != "non_resident"]
    if len(resident) > 1:
        return None, (f"{len(resident)} suppliers of this client hold PAN {pan} (a supplier registered in more than one state has a record for "
                      "each), so this payment is not counted in either's year. Pick the supplier to count it in that supplier's year.")
    if active:
        return None, (f"The supplier of this client holding PAN {pan} is recorded as non-resident, so this payment is not counted in its year: "
                      f"a payment to a non-resident is withheld under {both('non_resident_payment')}, on a purchase bill.")
    if holders:
        return None, (f"{'The only supplier' if len(holders) == 1 else 'Every supplier'} of this client holding PAN {pan} is marked inactive, so "
                      "this payment is not counted in its year. Mark the supplier active again if the payment was made to it.")
    return None, None


def _mirrors_a_document(db, firm_id: str, client_id: str, vendor_id: str, when: str, taxable: int) -> bool:
    """Whether a live purchase bill or a live vendor advance of the same supplier carries the same day and the same amount: a typed
    deduction that records the same payment as a document would count twice in the supplier's year, which is said, never guessed away. The
    amount typed is meant to be the taxable value, and the box has long been labelled the gross payment, so a bill matches on its taxable
    value or its total, and an advance on the base it was charged on or the sum paid."""
    bills = (db.table("purchase_bills").select("id, taxable_amount_paise, total_paise, status, deleted_at")
             .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id).eq("bill_date", when)
             .execute().data) or []
    if any(taxable in (int(b.get("taxable_amount_paise") or 0), int(b.get("total_paise") or 0))
           and b.get("status") != "cancelled" and not b.get("deleted_at") for b in bills):
        return True
    advances = (db.table("purchase_payments").select("id, tds_base_paise, amount_paise, is_reversed")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id).eq("payment_date", when)
                .execute().data) or []
    return any(taxable in (int(a.get("tds_base_paise") or 0), int(a.get("amount_paise") or 0)) and not a.get("is_reversed")
               for a in advances)


def _filed_quarter_gaps(db, *, ask: bool, firm_id: str, client_id: str, fy: str, quarter: str) -> list[str]:
    """A new deduction in a quarter whose 26Q is recorded as filed (POST-B-170): said before it is saved, and refused nowhere. A typed row
    is always a resident section's, so its statement is the 26Q."""
    filed = ask and tds_filed_statement.is_filed(db, firm_id=firm_id, client_id=client_id, financial_year=fy, quarter=quarter, return_type="26Q")
    return [manual_register.GAP_STATEMENT_ALREADY_FILED] if filed else []


def _rate_gaps(rates_confirmed: bool, section_rule, two_rates: Optional[str] = None) -> list[str]:
    """What the typed deduction's charge does not know about the year's rates and the section. An unconfirmed year is said, and so is
    what the engine does not know about who pays or who is paid under the section (POST-A-591: 194R's specified person, 194O's small
    participant, 194S's smaller payer), beside the deduction rather than guessed."""
    out = [] if rates_confirmed else [manual_register.GAP_RESIDENT_RATES_UNVERIFIED]
    if section_rule is not None and section_rule.register_note:
        out.append(section_rule.register_note)
    if two_rates:
        out.append(two_rates)   # a year that charged the section at two rates, by the day of credit or payment (POST-A-721)
    return out


def _typed_prior_before_a_rate_change(db, asked: bool, section, fy, pan, when, exclude_id, firm_id, client_id):
    """How much of the payee's typed year so far fell before the day the year changed the section's rate (POST-A-721), or None for a
    section and year with one rate. 0 where the register was not asked, as the year's own figure is."""
    from domain.tds.section_rates import split_for
    split = split_for(section, fy)
    if split is None:
        return None
    if not asked:
        return 0
    return manual_register.prior_manual_before(db, firm_id=firm_id, client_id=client_id, section=section, deductee_pan=pan, on=when,
                                               before=split[0], exclude_id=exclude_id)


def _charge_without_a_supplier(section, taxable, prior_taxable, prior_tds, pan, fy, when, firm_id, client_id, threshold_class=None,
                               prior_before_split=None, prior_by_key=None) -> tuple:
    """The charge on a deduction typed with no supplier named: (tax, applies, rate in basis points, why, the engine's reason).

    THE s.194Q BUYER TEST IS A FACT ABOUT THE CLIENT, so it is asked here too (the review of 18-12-2026): a client whose preceding
    year's turnover is recorded at or under ten crore rupees is not a buyer, and the deduction a bill or a named supplier would
    withhold nothing on was charged at the section's rate on this door alone."""
    from domain.tds.tds_computer import TDSComputer, has_pan, is_company_pan, pan_is_a_companys
    from services import vendor_tds
    buyer = vendor_tds.buyer_test_reading(section, when.isoformat(), firm_id, client_id)
    if buyer is not None and buyer.is_buyer is False:
        return 0, False, 0, buyer.sentence, None
    try:
        res = TDSComputer().resolve_tds(
            section=section,
            taxable_paise=taxable,
            # BOTH limbs or neither. CLAUDE.md: a caller passing the first
            # without the second re-charges the growing aggregate on every
            # later entry.
            fy_prior_taxable_paise=prior_taxable,
            fy_prior_tds_paise=prior_tds,
            is_company=is_company_pan(pan),
            # The FY the PAYMENT falls in, not today's — a deduction entered
            # late for a prior year must use that year's law.
            fy=fy,
            # IT Act s.206AA — no PAN floors the rate at 20%.
            has_pan=has_pan(pan),
            # s.194A(3)(i)'s limit, where the CA said who pays the interest (POST-B-133).
            threshold_class=threshold_class,
            # The day, for a year that charged the section at two rates, with how the year so far divides (POST-A-721); and whether
            # the payee is a company, for s.194D's second rate.
            on=when, fy_prior_taxable_before_split_paise=prior_before_split, payee_is_a_company=pan_is_a_companys(pan),
            # A sum typed under another clause of the section bears that clause's rate (POST-A-874).
            fy_prior_by_key=prior_by_key,
        )
    except ValueError as ve:
        # The registry's own words, for what the question above does not name (section 195 is not in the resident registry and has
        # its own module).
        raise HTTPException(status_code=422, detail=str(ve)) from ve
    return (res.tds_paise, res.applies, res.rate_bps, buyer.sentence if buyer is not None else None,
            getattr(res, "reason", None))


def _resolve_manual_deduction(db, firm_id: str, client_id: str, body: dict,
                              exclude_id: Optional[str] = None, current_user: Optional[dict] = None) -> dict:
    """Run one hand-entered deduction through the engine and return the row to
    store, plus what the CA needs told about it.

    A DEDUCTION THAT NAMES ITS SUPPLIER (POST-A-078) is charged by the bill path's own resolver
    (`services/vendor_tds.resolve_resident_tds`), on that supplier's year of bills, advances and typed deductions, with the supplier's
    s.197 certificate and s.194A class; one that names none is charged as before, on the typed deductions for its PAN that name none.
    Either way the tax is capped at the payment typed, as a bill's is at the bill.

    Raises HTTPException(422) with the engine's own words when the section is
    one it does not hold — s.194IA is the live example, which the payer files
    with a statement of its own (`routers/challan_statements`), so it is absent from
    domain/tds/section_rates.py and a row here would be a number no path reproduces.
    """
    from datetime import date as _date
    from domain.tds.tds_computer import is_company_pan
    from domain.tds.residency import deduction_section_refusal, is_non_resident
    from domain.tds.section_rates import (aggregate_note, is_monthly, rule_on, split_note, tds_rates_for,
                                         rates_are_verified as resident_rates_are_verified)
    from services.tds_register_service import fy_quarter

    section = (body.get("section") or "").upper().strip()
    try:
        when = _date.fromisoformat(str(body.get("transaction_date"))[:10])
    except ValueError as _cause:
        raise HTTPException(status_code=422,
                            detail="transaction_date must be YYYY-MM-DD") from _cause
    taxable = int(body.get("payment_amount_paise") or 0)

    # ASKED BEFORE THE ENGINE, NOT AFTER IT FAILS. This question used to be put only when `resolve_tds` raised, and two of the
    # sections it refuses do not raise: section 192 is in the registry as a sentinel and computes a nil (a row recorded at nothing,
    # with no word that nothing was withheld), and section 206C is tax collected and not deducted, which computes 0.1% of every
    # rupee and files it on the wrong statement. The deduction form does not offer either (`vendor_eligible` on `GET /api/tds/sections`
    # is this same function), so the save refuses what the form hides.
    refusal = deduction_section_refusal(section, manual_register.fy_label(when), on="register")
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)

    # What the payment is, where the section asks (POST-B-133): refused in words where the section has no such kind.
    kind = str(body.get("payment_kind") or "").strip().lower() or None
    wrong_kind = payment_kind.problem(section, kind)
    if wrong_kind:
        raise HTTPException(status_code=422, detail=wrong_kind)

    supplier, supplier_note = _supplier_of_the_deduction(db, firm_id, client_id, body)
    if supplier is not None and is_non_resident(supplier.get("residential_status")):
        raise HTTPException(status_code=422, detail=(
            f"This supplier is recorded as non-resident, so a payment to it is withheld under {both('non_resident_payment')}, by the nature of the income and any "
            "treaty, which is worked on a purchase bill and not on this form."))
    # The name and the PAN on the row are the supplier's where one is named (a snapshot when the deduction is recorded); otherwise what was typed.
    pan = ((supplier.get("pan") if supplier is not None else body.get("deductee_pan")) or "").upper().strip() or None
    name = ((supplier.get("name") if supplier is not None else body.get("deductee_name")) or "").strip()

    fy = manual_register.fy_label(when)
    # s.194-I adds up a MONTH's rent to the payee and not a year's (POST-A-723), so every sentence below that names the period names it.
    period = "month" if is_monthly(section, fy) else "year"
    rates_confirmed = resident_rates_are_verified(fy)
    section_rule = tds_rates_for(fy).sections.get(section)
    register_asked = bool(not _USE_MOCK and db is not None and firm_id and client_id and section)
    gaps: list[str] = []

    if supplier is not None:
        from services import vendor_tds
        w = vendor_tds.resolve_resident_tds(
            supplier, section, taxable, when.isoformat(), firm_id, db,
            client_id=client_id, exclude_deduction_id=exclude_id, event_noun="payment",
            threshold_class=payment_kind.limit_class(section, kind))
        due, applies, rate_bps = w.tds_paise, w.applies, w.rate_bps
        prior_taxable, prior_tds, why, reason = w.fy_prior_paise, w.fy_prior_tds_paise, w.why, None
        is_lower, cert_no = w.is_lower_deduction, w.certificate_no
        if supplier.get("tds_applicable") is False:
            gaps.append(manual_register.GAP_SUPPLIER_NOT_SUBJECT_TO_TDS)
        if register_asked and _mirrors_a_document(db, firm_id, client_id, supplier.get("id"), when.isoformat(), taxable):
            gaps.append(manual_register.GAP_MIRRORS_A_DOCUMENT)
        has_key = True   # the supplier is the key: its year is read whether or not it has a PAN
    else:
        prior_taxable, prior_tds = (0, 0)
        # Asked means the read RAN: `prior_manual_aggregate` returns at once, without a query, for a blank firm, client or section.
        if register_asked:
            prior_taxable, prior_tds = manual_register.prior_manual_aggregate(
                db, firm_id=firm_id, client_id=client_id, section=section,
                deductee_pan=pan, on=when, exclude_id=exclude_id)
        due, applies, rate_bps, why, reason = _charge_without_a_supplier(
            section, taxable, prior_taxable, prior_tds, pan, fy, when, firm_id, client_id, payment_kind.limit_class(section, kind),
            _typed_prior_before_a_rate_change(db, register_asked, section, fy, pan, when, exclude_id, firm_id, client_id),
            # Read only where there is an earlier sum to divide: the rows are the ones the figure above added up.
            manual_register.prior_manual_by_key(db, firm_id=firm_id, client_id=client_id, section=section, deductee_pan=pan,
                                                on=when, exclude_id=exclude_id) if prior_taxable else None)
        is_lower, cert_no = False, None
        # WHOSE YEAR IT WAS: the typed deductions for its PAN that name no supplier (said with the pick it lacks), or, with no usable PAN
        # (blank, a placeholder, not a PAN), nobody's: the aggregate above is 0 because nothing was read, not because nothing was paid, and
        # the two sentences are not said together because the first would say a year was added up that the second says was not looked for.
        has_key = manual_register.usable_pan_key(pan) is not None
        gaps.append(manual_register.GAP_NO_SUPPLIER if has_key else manual_register.GAP_AGGREGATE_NOT_READ_WITHOUT_A_PAN)

    # A payee with no key is never added up by its NAME (POST-A-078): the year's earlier payments typed under the same name are NAMED with
    # their figures, and the charge stays the first-payment charge above. `extra_gap_messages` are sentences that carry figures.
    same_name_gaps, extra_gap_messages = _same_name_payments(
        db, ask=register_asked and supplier is None and not has_key, firm_id=firm_id, client_id=client_id, section=section,
        name=name, when=when, exclude_id=exclude_id, period=period)
    gaps.extend(same_name_gaps)

    # THE DEDUCTION IS BOUNDED BY THE PAYMENT, as a bill's is by the bill (routers/purchase_bills.py): the year's tax falls on the payment that
    # crosses a threshold and can be many times its size. The shortfall is not lost: the next payment or bill to this payee credits what was
    # actually withheld (s.200) and charges the rest. The typed amount is the taxable value, so the cap can only be smaller than a bill's.
    tds_paise = min(due, taxable)
    shortfall = due - tds_paise
    if shortfall > 0:
        gaps.append(manual_register.GAP_CAPPED_AT_THE_PAYMENT)

    # THE RATES OF A YEAR NOBODY HAS CONFIRMED. The bill and advance paths raise this gap (services/tds_register_service.py) and this door never did: the registry
    # substitutes its latest verified year for one it does not hold, and Finance Act 2025 raised most thresholds, so s.194J at Rs 40,000 typed for FY 2024-25 comes
    # back nil where Rs 4,000 was due (domain/tds/residency.py). The typed form answered it as confidently as any other.
    gaps.extend(_rate_gaps(rates_confirmed, rule_on(section, fy, when) or section_rule, split_note(section, fy)) + _filed_quarter_gaps(
        db, ask=register_asked and exclude_id is None and tds_paise > 0, firm_id=firm_id, client_id=client_id, fy=fy, quarter=fy_quarter(when)))
    # `aggregate_tested` is the one fact the screen's sentence "…and with the payments already counted for this payee in the year it is below the section's yearly
    # threshold too" rests on: the register WAS asked and the read ran, for a payee who HAS a key (a supplier, or a usable PAN), in a year whose rates are
    # confirmed, and the section HAS an aggregate limb to add them up against: a year's, or for s.194I a month's (POST-A-723, said by `aggregate_period`).
    # Three sections deliberately have none (s.194B a single transaction, s.192 and s.206C are not computed here: domain/tds/section_rates.py), and for
    # them nothing was ever compared with anything, whatever was read.
    aggregate_tested = bool(register_asked and has_key and rates_confirmed and section_rule is not None and section_rule.aggregate_threshold_paise is not None)

    # WHICH limb of the section's rate was applied, and why — stated on every
    # row, not only where a CA happens to ask, because a silently-applied
    # non-individual rate on a freshly-typed vendor with no matching record
    # looks identical to a correctly-applied individual rate on the figure
    # alone. Mirrors is_company_pan()'s own reasoning (domain/tds/tds_computer.py):
    # the 4th character of the PAN decides, and no usable PAN defaults to the
    # higher, non-individual rate.
    limb = "non-individual" if is_company_pan(pan) else "individual/HUF"
    if is_lower:
        # IT Act s.197: the certificate's rate replaces the section's limb, so the PAN's 4th character did not choose it.
        rate_basis = f"Charged at the rate on the supplier's {certificate(cert_no, fy_label=fy)}, not at the rate the PAN's 4th character picks."
    elif manual_register.usable_pan_key(pan) is not None:
        rate_basis = f"Charged at the {limb} rate: PAN 4th character {str(pan)[3].upper()}."
    elif pan and str(pan).strip().upper() not in ("PANNOTAVBL", "PANAPPLIED"):
        # Text in the PAN box that is not a PAN, which is not one of the two placeholders either. The 1961 Act's s. 206AA(6) deems a PAN that is
        # invalid not furnished (read 7-12-2026, POST-A-638), so the engine charges it as a payee with no PAN, and the sentence says why.
        rate_basis = ("Charged as for a payee with no PAN: what was typed in the PAN box is not a PAN, "
                      f"and {provision('pan_not_valid', fy_label=fy)} treats a PAN that is invalid as not furnished. Correct it and the rate is read again.")
    else:
        rate_basis = (
            "Charged at the non-individual rate: no PAN is on file to read the "
            "payee's type from, so the higher rate applies by default."
        )

    # WHAT A PERSON WHO MAY NOT SEE PURCHASE DOCUMENTS IS TOLD (POST-A-078). A supplier's year includes its purchase bills, and the
    # explanation's figures and sentence state that year; a member the Team grid keeps out of purchase documents (`accounting` read) gets
    # the tax and the rate, which are this row's own, and a sentence that the year was added up. The year's figures, its sentence and the
    # shortfall are hidden (the shortfall with the rate gives the year back exactly). Two things are not: the tax, where the payment does not
    # cap it, can be worked back with the rate (it is this row's own and is stored on it), and the gap that a bill or an advance of the same
    # day and amount exists says yes or no about an amount the person typed themselves; both are a decision, recorded in the design record.
    year_hidden = supplier is not None and current_user is not None and not can_user(current_user, "accounting", "read")
    if year_hidden:
        # The shortfall too: it is the year's tax less this payment, and with the rate it gives the year's billed total back exactly.
        prior_taxable_shown, prior_tds_shown, shortfall = None, None, None
        why = (f"The {period}'s earlier payments to this supplier were added up, its purchase bills and advances included; the figures are "
               "not shown, because purchase documents are not open to you.")
    else:
        prior_taxable_shown, prior_tds_shown = prior_taxable, prior_tds

    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "vendor_id": supplier.get("id") if supplier is not None else None,
        "deductee_name": name,
        "deductee_pan": pan,
        "section": section,
        "nature_of_payment": body.get("nature_of_payment") or None,
        "payment_kind": kind,
        "transaction_date": when.isoformat(),
        # The TAXABLE amount, excluding GST (CBDT Circular 23/2017) — the same
        # meaning tds_register_service gives this column on the bill path.
        "payment_amount_paise": taxable,
        # The rate ACTUALLY applied: 0 when below the threshold, so a s.203
        # certificate cannot later claim a rate was used when nothing was
        # deducted. Same rule as routers/purchase_bills.py.
        "tds_rate_pct": (rate_bps / 100) if applies else 0,
        "tds_paise": tds_paise,
        # A resident section deducts at the bare rate and carries neither.
        # s.195 is not reachable here: it needs chargeability, a treaty and a
        # nature of income, which is the purchase-bill path's job.
        "surcharge_paise": 0,
        "cess_paise": 0,
        # IT Act s.197: the certificate that lowered the rate, as the bill path stores it (migration 037's columns), so a certified rate
        # never reaches the register without its number.
        "is_lower_deduction": bool(is_lower),
        "lower_deduction_cert": cert_no,
        # ONE quarter vocabulary, and it is now the schema's own:
        # services/tds_register_service.fy_quarter returns the bare "Q3" and
        # the year goes in financial_year, matching tds_returns, tds_challans
        # and tds_certificates and the CHECK migration 347 adds. It is imported
        # rather than spelt again here. The /tds screen used to write
        # "Q1 (Apr-Jun)" and the bill path "Q3 2025-26" — three spellings on a
        # column that had no CHECK, which is why no reader matched any of them.
        "quarter": fy_quarter(when),
        "financial_year": fy,
        "challan_no": body.get("challan_no") or None,
        "notes": body.get("notes") or None,
    }
    explain = {
        "applies": applies,
        "reason": reason,
        # The rate applied, as on the row: 0 where nothing was deducted, on either path.
        "rate_pct": (rate_bps / 100) if applies else 0,
        "tds_paise": tds_paise,
        "rate_basis": rate_basis,
        "fy_prior_taxable_paise": prior_taxable_shown,
        "fy_prior_tds_paise": prior_tds_shown,
        "aggregate_tested": aggregate_tested,
        # "year", or "month" for s.194I's rent (POST-A-723): what the prior figures above and the screen's sentences were added up over.
        "aggregate_period": period,
        # What the bill path's resolver says about this charge (the certificate, the class, the year), or None where no supplier was named.
        "why": why,
        # How a s.194J year was counted for a payee with no supplier but a PAN (POST-A-722); a supplier's `why` already says it.
        "aggregate_note": (aggregate_note(section, fy) if supplier is None and has_key and aggregate_tested else None),
        "shortfall_paise": shortfall,
        # The payment code this row takes on a 2025-Act statement, or why it has none yet (POST-B-133). All None before 01-04-2026.
        "payment_code": _payment_code_of(fy, section, pan, kind, supplier),
        "supplier": ({"id": supplier.get("id"), "name": supplier.get("name")} if supplier is not None else None),
        "supplier_note": supplier_note,
        "gaps": gaps,
        "gap_messages": [manual_register.GAP_MESSAGES[g] for g in gaps
                         if g in manual_register.GAP_MESSAGES] + extra_gap_messages,
    }
    return {"row": row, "explain": explain}


def _payment_code_of(fy: str, section: str, pan: Optional[str], kind: Optional[str], supplier: Optional[dict]) -> dict:
    """The code the statement will put on this row, from the same function the statement asks (`deductee_payment_code.for_line`)."""
    from domain.tds import deductee_payment_code
    line = deductee_payment_code.for_line(fy, section, deductee_pan=pan, kind=payment_kind.recorded_for(section, kind, supplier))
    return {"code": line.code, "gap": line.gap, "assumption": line.assumption}


def _same_name_payments(db, *, ask: bool, firm_id: str, client_id: str, section: str, name: str, when: date,
                        exclude_id: Optional[str], period: str = "year") -> tuple[list[str], list[str]]:
    """(gaps, sentences) for the year's earlier typed payments under the same name, for a payee with no supplier and no usable PAN
    (`ask`); nothing otherwise, and nothing when there are none (POST-A-078, `manual_register.same_name_without_a_pan`)."""
    if not ask:
        return [], []
    count, taxable, tds = manual_register.same_name_without_a_pan(
        db, firm_id=firm_id, client_id=client_id, section=section, deductee_name=name, on=when, exclude_id=exclude_id)
    if not count:
        return [], []
    return [manual_register.GAP_SAME_NAME_WITHOUT_A_PAN], [manual_register.same_name_sentence(count, taxable, tds, period=period)]


@router.post("/deductions")
def create_deduction(
    body: CreateDeductionRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Record a deduction, with the ENGINE deciding the tax.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here reaches TRACES or
    # any portal; this is the firm's own register.
    """
    assert_client_access(current_user, body.client_id)
    firm_id = current_user["firm_id"]
    payload = body.model_dump()
    try:
        if _USE_MOCK:
            resolved = _resolve_manual_deduction(None, firm_id, body.client_id, payload, current_user=current_user)
            rec = {"id": str(uuid.uuid4()), **resolved["row"]}
            _MOCK_DEDUCTIONS[rec["id"]] = rec
            return api_response(True, {**rec, "explain": resolved["explain"]})

        from core.supabase_client import get_supabase
        db = get_supabase()
        resolved = _resolve_manual_deduction(db, firm_id, body.client_id, payload, current_user=current_user)
        row = resolved["row"]
        # Keys spelt INLINE. tests/test_backend_columns_exist_pg.py can only
        # read a payload whose keys are string constants; .insert(a_variable) is
        # counted as an unreadable reference and its columns stop being checked
        # against the real schema. Same reason the year-end and compliance
        # writes are spelt out.
        # THE PRIVILEGED CLIENT WRITES THE REGISTER (POST-A-443): the route has asked the role tier and the client above, and the row names
        # the firm and the client it was asked for. The read that follows a write, and every read here, stays on the caller's own client.
        ins = privileged_for(db).table("tds_deductions").insert({
            "firm_id": row["firm_id"],
            "client_id": row["client_id"],
            "vendor_id": row["vendor_id"],
            "deductee_name": row["deductee_name"],
            "deductee_pan": row["deductee_pan"],
            "section": row["section"],
            "nature_of_payment": row["nature_of_payment"],
            "payment_kind": row["payment_kind"],
            "transaction_date": row["transaction_date"],
            "payment_amount_paise": row["payment_amount_paise"],
            "tds_rate_pct": row["tds_rate_pct"],
            "tds_paise": row["tds_paise"],
            "surcharge_paise": row["surcharge_paise"],
            "cess_paise": row["cess_paise"],
            "is_lower_deduction": row["is_lower_deduction"],
            "lower_deduction_cert": row["lower_deduction_cert"],
            "quarter": row["quarter"],
            "financial_year": row["financial_year"],
            "challan_no": row["challan_no"],
            "notes": row["notes"],
        }).execute().data or []
        rec = ins[0] if ins else row
        log_event(firm_id, "tds_deduction", rec.get("id", ""), "create",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"section": row["section"],
                            "tds_paise": row["tds_paise"]})
        return api_response(True, {**rec, "explain": resolved["explain"]})
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        _logger.error("create_deduction failed: %s", e)
        raise HTTPException(status_code=500, detail="Could not record the deduction.") from e


@router.post("/deductions/preview")
def preview_deduction(
    body: CreateDeductionRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """What WOULD be deducted, without recording anything.

    THE SAME FUNCTION AS THE SAVE, deliberately. A preview computed by a
    different route than the write is the defect TDS-14 describes on the
    purchase-bill side — the editor shows a browser-side rate x base and the
    server then applies a threshold, a s.206AA floor and an FY aggregate, so
    the figure a CA approved is not the figure that lands.

    POST /api/tds/compute-amount is close but NOT sufficient here: its request
    model has no fy_prior_taxable_paise / fy_prior_tds_paise, so it always
    answers as though this were the payee's first payment of the year. On the
    bill that crosses an aggregate threshold that is the whole difference.
    """
    assert_client_access(current_user, body.client_id)
    firm_id = current_user["firm_id"]
    db = None
    if not _USE_MOCK:
        from core.supabase_client import get_supabase
        db = get_supabase()
    resolved = _resolve_manual_deduction(db, firm_id, body.client_id, body.model_dump(), current_user=current_user)
    return api_response(True, {
        # Everything the CA needs to see BEFORE committing, and nothing stored.
        "section": resolved["row"]["section"],
        "payment_amount_paise": resolved["row"]["payment_amount_paise"],
        "tds_rate_pct": resolved["row"]["tds_rate_pct"],
        "tds_paise": resolved["row"]["tds_paise"],
        "quarter": resolved["row"]["quarter"],
        "financial_year": resolved["row"]["financial_year"],
        "explain": resolved["explain"],
    })


def _correction_of(rec: dict, sent: dict) -> dict:
    """The deduction a correction describes: the stored row with what the request sent laid over it, and the supplier resolved from the
    REQUEST where it changes the payee (POST-A-078). A supplier picked is that supplier. A PAN that differs from the stored one (compared in
    capitals without spaces) means the payee was retyped, so the stored supplier is NOT kept and the new PAN decides: a stored supplier
    carried over a corrected PAN would charge the payment in the wrong supplier's year. Anything else keeps the stored supplier, a name
    included: on a row that names a supplier the name is the supplier's own (`_resolve_manual_deduction` takes it from the record), so a
    name sent, or the stored name sent back unchanged, is not a different payee. What the payment is belongs to the section it was stated
    under (POST-B-133), so a section moved without a new one drops it."""
    merged = {**rec, **sent}
    if "payment_kind" not in sent and str(sent.get("section") or rec.get("section") or "").upper() != str(rec.get("section") or "").upper():
        merged["payment_kind"] = None
    if not sent.get("vendor_id") and "deductee_pan" in sent and _pan_text(sent["deductee_pan"]) != _pan_text(rec.get("deductee_pan")):
        merged["vendor_id"] = None
    return merged


def _pan_text(value) -> str:
    return str(value or "").strip().upper()


@router.patch("/deductions/{deduction_id}")
def update_deduction(
    deduction_id: str,
    body: UpdateDeductionRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Correct a hand-entered deduction. Re-resolved through the engine.

    A row that came from a purchase bill is REFUSED: it is owned by
    sync_for_bill and would be overwritten on the next receive, so editing it
    here would look like it worked and silently revert.
    """
    firm_id = current_user["firm_id"]
    # A field left out, or sent as null, is not changed (this door cannot clear one: patch_handlers_that_cannot_clear.txt).
    sent = body.model_dump(exclude_none=True)
    try:
        if _USE_MOCK:
            rec = _visible_or_none(current_user, _MOCK_DEDUCTIONS.get(deduction_id))
            if rec is None:
                raise HTTPException(status_code=404, detail="Not found")
            merged = _correction_of(rec, sent)
            resolved = _resolve_manual_deduction(None, firm_id, rec["client_id"], merged,
                                                 exclude_id=deduction_id, current_user=current_user)
            rec.update(resolved["row"])
            return api_response(True, {**rec, "explain": resolved["explain"]})

        from core.supabase_client import get_supabase
        db = get_supabase()
        got = (db.table("tds_deductions").select("*")
               .eq("id", deduction_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        rec = _visible_or_none(current_user, got[0] if got else None)
        if rec is None:
            raise HTTPException(status_code=404, detail="Not found")
        # The firm's own practice is a Partner's (G1, migration 074's `_internal_partner_only` policy on this table): the router's guard reads a
        # client id off the request, and this one names a row, so the row's client is asked here before the privileged client writes (POST-A-443).
        assert_partner_for_internal_id(rec.get("client_id"), current_user)
        if manual_register.written_by_a_document(rec):
            raise HTTPException(status_code=409, detail=_not_typed_here(rec, removing=False))
        merged = _correction_of(rec, sent)
        resolved = _resolve_manual_deduction(db, firm_id, rec["client_id"], merged,
                                             exclude_id=deduction_id, current_user=current_user)
        row = resolved["row"]
        # Inline again, and only the columns an edit may move — firm_id and
        # client_id are the row's identity, not its content.
        upd = (privileged_for(db).table("tds_deductions").update({
            "vendor_id": row["vendor_id"],
            "deductee_name": row["deductee_name"],
            "deductee_pan": row["deductee_pan"],
            "section": row["section"],
            "nature_of_payment": row["nature_of_payment"],
            "payment_kind": row["payment_kind"],
            "transaction_date": row["transaction_date"],
            "payment_amount_paise": row["payment_amount_paise"],
            "tds_rate_pct": row["tds_rate_pct"],
            "tds_paise": row["tds_paise"],
            "surcharge_paise": row["surcharge_paise"],
            "cess_paise": row["cess_paise"],
            "is_lower_deduction": row["is_lower_deduction"],
            "lower_deduction_cert": row["lower_deduction_cert"],
            "quarter": row["quarter"],
            "financial_year": row["financial_year"],
            "challan_no": row["challan_no"],
            "notes": row["notes"],
        }).eq("id", deduction_id).eq("firm_id", firm_id).eq("client_id", rec["client_id"]).execute().data) or []
        log_event(firm_id, "tds_deduction", deduction_id, "update",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"tds_paise": row["tds_paise"]})
        return api_response(True, {**(upd[0] if upd else row),
                                   "explain": resolved["explain"]})
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        _logger.error("update_deduction failed: %s", e)
        raise HTTPException(status_code=500, detail="Could not update the deduction.") from e


@router.delete("/deductions/{deduction_id}")
def delete_deduction(
    deduction_id: str,
    current_user: dict = Depends(rbac("tds", "write")),
):
    """Remove a hand-entered deduction.

    tds:write (Manager+), NOT tds:compute — the same tier migration 345 gives
    DELETE on this table, because removing a statutory register row is not data
    entry. A row a bill or an advance wrote is refused for the same reason as the edit,
    unless its document no longer carries it (a reversed payment, a bill off the books,
    after a sync that failed): that row is removed by the document's own sync (POST-A-409).
    """
    firm_id = current_user["firm_id"]
    try:
        if _USE_MOCK:
            rec = _visible_or_none(current_user, _MOCK_DEDUCTIONS.get(deduction_id))
            if rec is None:
                raise HTTPException(status_code=404, detail="Not found")
            _MOCK_DEDUCTIONS.pop(deduction_id, None)
            return api_response(True, {"deleted": deduction_id})

        from core.supabase_client import get_supabase
        db = get_supabase()
        got = (db.table("tds_deductions").select("*")
               .eq("id", deduction_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        rec = _visible_or_none(current_user, got[0] if got else None)
        if rec is None:
            raise HTTPException(status_code=404, detail="Not found")
        assert_partner_for_internal_id(rec.get("client_id"), current_user)   # G1, as on the correction above (POST-A-443)
        if manual_register.written_by_a_document(rec):
            why = _remove_what_its_document_left_behind(db, firm_id, rec)
            if why is None:
                raise HTTPException(status_code=409, detail=_not_typed_here(rec, removing=True))
            log_event(firm_id, "tds_deduction", deduction_id, "delete",
                      actor_id=current_user.get("auth_user_id"),
                      actor_email=current_user.get("email"), new_data={**dict(rec), "removed_because": why})
            return api_response(True, {"deleted": deduction_id, "removed_because": why})
        (privileged_for(db).table("tds_deductions").delete()
         .eq("id", deduction_id).eq("firm_id", firm_id).eq("client_id", rec["client_id"]).execute())
        log_event(firm_id, "tds_deduction", deduction_id, "delete",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"), new_data=dict(rec))
        return api_response(True, {"deleted": deduction_id})
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        _logger.error("delete_deduction failed: %s", e)
        raise HTTPException(status_code=500, detail="Could not delete the deduction.") from e


# ── What is due for deposit this month ───────────────────────────────────────
#
# TDS-30. Every deduction is already a row in tds_deductions and nothing added
# them up, so on the 5th of the month the CA exported to Excel to work out what
# to pay by the 7th. domain/tds/deposit_due.py is the rule; this endpoint is the
# read. The interest it carries is domain/tds/interest.py's §201(1A)(ii), and
# the due date is services/compliance_engine.py's Rule 30(2) — neither is
# restated here.


@router.get("/statement-pack")
def statement_pack(
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    quarter: Literal["Q1", "Q2", "Q3", "Q4"] = Query(...),
    routing_key: Literal["24Q", "26Q", "27Q", "27EQ"] = Query(..., description="the statement kind, as the register stores it"),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """The upload pack for one quarterly statement (POST-A-476): the steps to furnish it on the department's side, the due date in
    force, the fee, who must furnish electronically and the correction route, each from a text read, and what no source confirms.
    No client and no figure: it is the same for every deductor, and the figures are on the statement screen beside it.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits."""
    from domain.tds.statement_pack import statement_pack as build
    return api_response(True, build(financial_year=financial_year, quarter=quarter, routing_key=routing_key))


@router.get("/deposit-due")
def deposit_due(
    client_id: str = Query(...),
    month: str = Query(..., description="YYYY-MM — the month tax was DEDUCTED in"),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """The challan-281 worksheet for one deduction month. Rule 30(2)."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        try:
            year, mon = (int(part) for part in month.split("-", 1))
            date(year, mon, 1)                  # a month that does not exist is a ValueError
        except (ValueError, TypeError) as _cause:
            raise HTTPException(
                status_code=422,
                detail=(f"{month!r} is not a month. Expected YYYY-MM — the "
                        "month the tax was DEDUCTED in, which is what the seventh "
                        "of the following month runs from.")) from _cause

        # What was deposited is the challan register's answer for the quarter the month is in; the reads and the match are
        # `services/tds_deposit_worksheet_service`, which the obligation closer asks as well.
        from services import tds_deposit_worksheet_service as worksheet
        window = worksheet.month_window(year, mon)
        from core.supabase_client import get_supabase
        if _USE_MOCK:
            fy, quarter = window["fy"], window["quarter"]
            quarter_rows = [d for d in _MOCK_DEDUCTIONS.values()
                            if d.get("client_id") == client_id
                            and window["quarter_start"] <= str(d.get("transaction_date") or "")[:10]
                            <= window["month_end"].isoformat()]
            challans = [c for c in _MOCK_CHALLANS.values() if c.get("client_id") == client_id
                        and c.get("financial_year") == fy and c.get("quarter") == quarter]
        else:
            quarter_rows, challans = worksheet.read_register(get_supabase(), firm_id, client_id, window)
        entity = None if _USE_MOCK else worksheet.entity_type_for(get_supabase(), firm_id, client_id, quarter_rows)
        sheet, _mapping, _rows = worksheet.build_sheet(year, mon, window, quarter_rows, challans, entity_type=entity)
        note = None if _USE_MOCK else worksheet.old_books_note(get_supabase(), firm_id, client_id, window)
        return api_response(True, {"client_id": client_id, **sheet.as_dict(), "old_books_note": note})
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("caflow.tds.deposit_due failed")
        return _could_not(e, "build the TDS deposit worksheet")


@router.get("/deposit-state")
def deposit_state(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """What became of one client's tax deductions, from the CHALLAN REGISTER, for the TDS screen: the deposit position (tax
    deducted and not yet deposited, and, apart, tax deducted in quarters with no challan recorded) and each deduction's state."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        from services import tds_deposit_state_service as state
        if _USE_MOCK:
            from domain.tds import undeposited
            deductions = [d for d in _MOCK_DEDUCTIONS.values() if d.get("client_id") == client_id]
            challans = [c for c in _MOCK_CHALLANS.values() if c.get("client_id") == client_id]
            got = undeposited.position(deductions, challans, client_ids=[client_id])
            return api_response(True, state.assemble(client_id, deductions, challans, (got[0], got[1])))
        from core.supabase_client import get_supabase
        return api_response(True, state.read(get_supabase(), firm_id, client_id))
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("caflow.tds.deposit_state failed")
        return _could_not(e, "read the TDS deposit position")


@router.get("/challans")
def list_challans(
    client_id: str = Query(...),
    from_date: Optional[str] = Query(None, description="Filter by payment_date >= from_date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter by payment_date <= to_date (YYYY-MM-DD)"),
    limit: int = Query(50, ge=1, le=TDS_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """A client's TDS challans, latest payment first, as a window: `{challans, has_more, limit, max_limit}`."""
    assert_client_access(current_user, client_id)
    from_date = query_day(from_date, "from_date")
    to_date = query_day(to_date, "to_date")
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            out = lists.challans_in_memory([c for c in _MOCK_CHALLANS.values() if c["client_id"] == client_id],
                                           from_date=from_date, to_date=to_date, limit=limit, offset=offset)
        else:
            from core.supabase_client import get_supabase
            # tds_challans has no challan_date column (migration 037) — payment_date is the real date column.
            out = lists.challans(get_supabase(), firm_id, client_id, from_date=from_date, to_date=to_date,
                                 limit=limit, offset=offset)
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the TDS challans")


@router.get("/challans/unlinked")
def list_unlinked_challans(
    client_id: Optional[str] = Query(None, description="Narrow to one client of the caller's"),
    limit: int = Query(50, ge=1, le=TDS_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """Challans recorded in the register that are tied to no ledger entry, across the caller's clients, oldest payment first (POST-A-272).

    A Partner sees the whole firm; anyone else the clients assigned to them. A `client_id` outside the caller's scope (or another firm's)
    answers the same 404 "Not found" as a missing client, at the door; the service also answers an empty list for it, a second layer
    that is reached only if the caller's assignments change between the door's read and the service's. The population is the client picker's: soft-deleted, archived and internal clients are not counted or listed. It is a worklist (`{challans, total_unlinked, total_unlinked_paise, has_more, limit, max_limit}`): a recorded challan nobody has tied to the
    entry that paid it is a liability the ledger may still show as owing, and nothing is posted or changed by reading it."""
    if client_id:
        assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        scope = effective_client_ids(current_user)
        if _USE_MOCK:
            out = lists.unlinked_challans_in_memory(list(_MOCK_CHALLANS.values()), client_ids=scope, client_id=client_id,
                                                    limit=limit, offset=offset)
        else:
            from core.supabase_client import get_supabase
            out = lists.unlinked_challans(get_supabase(), firm_id, client_ids=scope, client_id=client_id, limit=limit, offset=offset)
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the TDS challans that are tied to no ledger entry")


def _close_the_deposit_obligations(current_user: dict, challan: dict) -> list[dict]:
    """Close the monthly deposit obligations the challan just recorded paid in full, and say what became of each month it paid
    in. NEVER FAILS THE RECORDING: the challan is stored. Whatever stops an obligation closing comes back in the answer for the
    screen to show and goes to the error reporter. In-memory mock mode has no calendar and answers nothing."""
    if _USE_MOCK:
        return []
    from core.observability import capture_soft_failure
    from core.supabase_client import get_supabase
    from services import tds_deposit_closes_obligation as closes
    from services import tds_salary_deposit_closes_obligation as salary
    from domain.tds.deposit_due import is_salary
    firm_id = current_user["firm_id"]
    try:
        if is_salary(str(challan.get("section") or "")):
            # A salary challan closes the month it names, against what payroll deducted (POST-A-267). The closer reads payroll's
            # figures with the privileged client and names them, so a person blocked from READING payroll is not shown them.
            return salary.close_for_recorded_challan(
                db=get_supabase(), firm_id=firm_id, client_id=challan.get("client_id") or "", challan=challan, actor=current_user,
                may_write_compliance=can_user(current_user, "compliance", "write"),
                may_read_payroll=can_user(current_user, "payroll", "read"))
        return closes.close_for_recorded_challan(
            db=get_supabase(), firm_id=firm_id, client_id=challan.get("client_id") or "",
            financial_year=challan.get("financial_year"), quarter=challan.get("quarter"), challan_id=challan.get("id") or "",
            section=challan.get("section"), actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="tds_workspace.close_the_deposit_obligations", firm_id=firm_id,
                             client_id=challan.get("client_id"))
        return [{"state": "not_closed", "closed": False, "obligation_id": None, "month": None,
                 "message": "The challan is recorded, but the compliance calendar could not be updated just now. "
                            "Mark the monthly deposit obligations filed from Compliance."}]


@router.post("/challans")
def create_challan(
    body: CreateChallanRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Create TDS challan record. IT Act §200."""
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        # The components are part OF the total, not additions to it — the
        # counterfoil shows one figure. A request whose components exceed it
        # would store a negative tax, which every downstream sum would then
        # quietly absorb, so it is refused with the arithmetic spelled out.
        if body.tds_paise() < 0:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"The surcharge, interest and penalty on this challan come "
                    f"to {rupee_text(body.surcharge_paise + body.interest_paise + body.penalty_paise)}, "
                    f"more than the {rupee_text(body.amount_paise)} total. "
                    "amount_paise is what left the bank — tax plus the three "
                    "components — not the tax alone."))
        # Period validation — prevent posting to locked financial years (migration 020)
        period_validation_service.validate_posting_date(firm_id or "", body.challan_date)
        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "bsr_code": body.bsr_code,
            # tds_challans has no challan_date/amount_paise columns (migration
            # 037) — payment_date is the real date column, and with no
            # surcharge/interest/penalty breakout on this quick-create form
            # the full amount is booked as pure TDS (tds_paise == total_paise).
            "payment_date": body.challan_date,
            # THE SPLIT, which used to be "the whole amount is tax". A challan
            # that paid §201(1A) interest or a §234E fee booked all of it as
            # TDS, so the section read as over-deposited and the deductee
            # annexure could not foot. tds_paise is the REMAINDER precisely so
            # a caller sending none of the three components gets exactly the
            # old behaviour.
            "tds_paise": body.tds_paise(),
            "surcharge_paise": body.surcharge_paise,
            "interest_paise": body.interest_paise,
            "penalty_paise": body.penalty_paise,
            "total_paise": body.amount_paise,
            "minor_head": body.minor_head,
            "challan_no": body.challan_no,
            "section": body.section,
            "financial_year": body.financial_year,
            "quarter": body.quarter,
            "status": "deposited",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        # Only when stated, so a challan recorded without a month is written exactly as before even in the minutes the API is live
        # before migration 695 is.
        if body.deduction_month:
            record["deduction_month"] = body.deduction_month

        if _USE_MOCK:
            _MOCK_CHALLANS[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            # The privileged client writes (POST-A-443); `record` names the firm and the client the route asked for.
            privileged_for(get_supabase()).table("tds_challans").insert(record).execute()

        log_event(firm_id, "tds_challan", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        timeline_service.log_timeline_event(
            client_id=body.client_id, firm_id=firm_id,
            financial_year=body.financial_year, category="tds",
            event_type="tds_challan_deposited",
            title=f"TDS Challan deposited: {rupee_text(body.amount_paise)} under {body.section}",
        )
        _bank_proposals_may_have_changed(firm_id, body.client_id)
        return api_response(True, {**record, "compliance_obligations": _close_the_deposit_obligations(current_user, record)})
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "record the TDS challan")


class RetractChallanRequest(BaseModel):
    """Why a challan recorded in error is being taken out of the register. Required: it is kept with the challan in the audit log."""
    reason: str


@router.post("/challans/{challan_id}/retract")
def retract_challan(
    challan_id: str,
    body: RetractChallanRequest,
    current_user: dict = Depends(rbac("tds", "write")),
):
    """Take a challan recorded in error out of the register (POST-A-362).

    tds:write (Manager and above), the tier migration 345 gives DELETE on this table: removing a statutory register row is not
    data entry. A reason is required and kept, with the whole challan, in the audit log BEFORE the row goes, and a failure to write
    that entry refuses the retraction (`services/tds_challan_retraction_service`). A year the firm has locked is refused, as
    recording a challan in it is. It REOPENS the monthly deposit obligations the challan closed (the closer records which challans
    closed a month) when the caller may approve Compliance, and only NAMES them otherwise; a filed month with no record of what closed
    it is named and left. The answer says which, and says so when the quarter's statement is recorded as filed. To correct a
    challan, retract it and record it again.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this edits the practice's own register and transmits nothing."""
    firm_id = current_user["firm_id"]
    try:
        if _USE_MOCK:
            rec = _visible_or_none(current_user, _MOCK_CHALLANS.get(challan_id))
        else:
            from core.supabase_client import get_supabase
            rows = (get_supabase().table("tds_challans").select("*")
                    .eq("id", challan_id).eq("firm_id", firm_id).limit(1).execute().data) or []
            rec = _visible_or_none(current_user, rows[0] if rows else None)
        if rec is None:
            raise HTTPException(status_code=404, detail="Not found")
        challan_retraction.clean_reason(body.reason)               # a refusal in words before anything else is touched
        # The same lock that stops a challan being recorded in a closed year stops one being taken out of it.
        period_validation_service.validate_posting_date(firm_id or "", str(rec.get("payment_date") or "")[:10])
        if _USE_MOCK:
            # In-memory mock mode has no audit log and no calendar: the row goes and the answer carries no calendar sentence.
            _MOCK_CHALLANS.pop(challan_id, None)
            answer = {"retracted": challan_id, "challan_no": rec.get("challan_no"), "payment_date": rec.get("payment_date"),
                      "total_paise": rec.get("total_paise"), "reopened_obligation_ids": [], "calendar_note": None,
                      "statement_note": None}
        else:
            from core.supabase_client import get_supabase
            answer = challan_retraction.retract(get_supabase(), firm_id=firm_id, client_id=rec["client_id"], challan=rec,
                                                reason=body.reason, actor=current_user,
                                                may_reopen=can_user(current_user, "compliance", "approve"))
        timeline_service.log_timeline_event(
            client_id=rec["client_id"], firm_id=firm_id, financial_year=rec.get("financial_year"), category="tds",
            event_type="tds_challan_retracted",
            title=f"TDS challan {rec.get('challan_no') or ''} retracted: {rupee_text(int(rec.get('total_paise') or 0))}".replace("  ", " "),
        )
        _bank_proposals_may_have_changed(firm_id, rec["client_id"])
        return api_response(True, answer)
    except challan_retraction.RetractionRefused as refusal:
        raise HTTPException(status_code=refusal.status, detail=refusal.sentence) from refusal
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        return _could_not(e, "retract the TDS challan")


def _challan_row(firm_id: str, challan_id: str) -> Optional[dict]:
    """The challan as the firm holds it, with NO client check: every caller passes it through `_visible_or_none`, which is what makes a
    row in a client the caller may not see read as a missing one. Mock mode has no ledger to tie it to and answers 409."""
    if _USE_MOCK:
        raise HTTPException(status_code=409, detail="Mock mode keeps no ledger, so a challan cannot be tied to an entry.")
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("tds_challans").select("*").eq("id", challan_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    return rows[0] if rows else None


@router.get("/challans/{challan_id}/ledger-candidates")
def challan_ledger_candidates(
    challan_id: uuid.UUID,
    current_user: dict = Depends(rbac("tds", "read")),
    _ledger_reader: dict = Depends(rbac("accounting", "read")),
):
    """The ledger entries that could have paid this challan, best first, each with a sentence saying why (POST-A-272). READS ONLY:
    nothing is tied here. The figure matched is what left the bank (the entry's total), because a challan can carry interest the
    liability does not. A challan that is already tied says so in `journal_entry_id`.

    THIS READS THE LEDGER (reference, narration and amount of the client's entries), so it asks for the Accounting read tier as well as the
    TDS one: a member the Team grid has blocked from Accounting but allowed TDS must not read journal narrations through a TDS screen."""
    try:
        rec = _visible_or_none(current_user, _challan_row(current_user["firm_id"], str(challan_id)))
        if rec is None:
            raise HTTPException(status_code=404, detail="Not found")
        from core.supabase_client import get_supabase
        return api_response(True, challan_ledger.payment_candidates(
            get_supabase(), firm_id=current_user["firm_id"], client_id=rec["client_id"], challan=rec))
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        return _could_not(e, "look for the ledger entry that paid the challan")


class LinkChallanPaymentRequest(BaseModel):
    """The ledger entry the CA says paid the challan."""
    journal_entry_id: uuid.UUID


@router.post("/challans/{challan_id}/link-payment")
def link_challan_payment(
    challan_id: uuid.UUID,
    body: LinkChallanPaymentRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
    _ledger_reader: dict = Depends(rbac("accounting", "read")),
):
    """Tie a recorded challan to the ledger entry that paid it (POST-A-272). A LINK, NEVER A POSTING: the bank line the CA passes
    already writes Dr TDS Payable / Cr Bank, and posting from the challan as well would debit it twice. tds:compute (Executive and
    above): editing a register row is the tier of recording one, and the tier migration 345 gives UPDATE on this table; removing a row
    (retract) is a tier higher. Refused in words unless the
    entry is a live entry of this client that debits the TDS Payable account the challan's section belongs to, and is not already the
    payment of another challan. Audited as the person who tied it, BEFORE it is tied (a link nobody can account for is refused with a 503).
    It reads the ledger, so it also asks the Accounting read tier, as the candidates do.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this edits the practice's own register and transmits nothing."""
    firm_id = current_user["firm_id"]
    try:
        rec = _visible_or_none(current_user, _challan_row(firm_id, str(challan_id)))
        if rec is None:
            raise HTTPException(status_code=404, detail="Not found")
        from core.supabase_client import get_supabase
        done = challan_ledger.link_payment(get_supabase(), firm_id=firm_id, client_id=rec["client_id"], challan=rec,
                                           journal_entry_id=str(body.journal_entry_id), actor=current_user)
        _bank_proposals_may_have_changed(firm_id, rec["client_id"])
        return api_response(True, done)
    except challan_ledger.LinkRefused as refusal:
        raise HTTPException(status_code=refusal.status, detail=refusal.sentence) from refusal
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        return _could_not(e, "tie the challan to the ledger entry")


@router.post("/challans/{challan_id}/unlink-payment")
def unlink_challan_payment(challan_id: uuid.UUID, current_user: dict = Depends(rbac("tds", "compute"))):
    """Take back the link between a challan and a ledger entry (POST-A-272). The challan and the entry are untouched; the challan
    reads "not tied to an entry" again. Audited as the person who took it back, before it is taken back."""
    firm_id = current_user["firm_id"]
    try:
        rec = _visible_or_none(current_user, _challan_row(firm_id, str(challan_id)))
        if rec is None:
            raise HTTPException(status_code=404, detail="Not found")
        from core.supabase_client import get_supabase
        done = challan_ledger.unlink_payment(get_supabase(), firm_id=firm_id, client_id=rec["client_id"], challan=rec, actor=current_user)
        _bank_proposals_may_have_changed(firm_id, rec["client_id"])
        return api_response(True, done)
    except challan_ledger.LinkRefused as refusal:
        raise HTTPException(status_code=refusal.status, detail=refusal.sentence) from refusal
    except HTTPException:
        raise
    except Exception as e:                                        # noqa: BLE001
        return _could_not(e, "take back the challan's ledger link")


@router.get("/challans/{challan_id}")
def get_challan(challan_id: str, current_user: dict = Depends(rbac("tds", "read"))):
    """Get TDS challan by ID."""
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            rec = _MOCK_CHALLANS.get(challan_id)
        else:
            from core.supabase_client import get_supabase
            rows = get_supabase().table("tds_challans").select("*").eq("id", challan_id).eq("firm_id", firm_id).execute().data
            rec = rows[0] if rows else None
        rec = _visible_or_none(current_user, rec)
        if not rec:
            raise HTTPException(status_code=404, detail="Not found")
        return api_response(True, rec)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the TDS challan")


@router.get("/returns")
def list_returns(
    client_id: str = Query(...),
    limit: int = Query(50, ge=1, le=TDS_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """A client's TDS returns, latest due date first, as a window: `{returns, has_more, limit, max_limit, counts}`. `counts` (Not
    filed, Filed, Overdue, and the total) are over ALL of the client's returns, and Overdue is derived (a return not filed whose
    Rule 31A due date has passed, on the Indian day) because `tds_returns` stores no such status."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            out = lists.returns_in_memory([r for r in _MOCK_RETURNS.values() if r["client_id"] == client_id],
                                          limit=limit, offset=offset)
        else:
            from core.supabase_client import get_supabase
            out = lists.returns(get_supabase(), firm_id, client_id, limit=limit, offset=offset)
        # `return_type`/`financial_year` are the 1961-Act ROUTING KEY, stored
        # permanently on both sides of the 2026 vocabulary fork (see
        # domain/tds/vocabulary.py). `_statement_label` is the translator that
        # already exists for exactly this — a caller reading the raw column
        # sees "26Q" for a FY 2026-27 quarter that the Act itself calls
        # Form 140, with no way to tell the two vocabularies apart. Added
        # rather than translated in place, because `return_type` is also what
        # `update_return_status`/`_existing_tds_return` key on.
        for r in out["returns"]:
            r["statement_form"] = _statement_label(
                r.get("return_type") or "", r.get("financial_year") or "")
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the TDS returns")


#: The statement KIND each stored routing key is, so a sentence about a return
#: can name the form the period's own Act uses (Form 140 for a FY 2026-27 26Q)
#: rather than the routing key — translate at the boundary, never rekey a store.
_KIND_BY_ROUTING_KEY = {"24Q": "salary", "26Q": "resident_non_salary",
                        "27Q": "non_resident", "27EQ": "tcs"}

#: A return in one of these states has been furnished. Recomputing it would
#: overwrite the figures a filed statement was accepted on; the only lawful
#: change after filing is a correction statement, which is a TRACES process
#: this product does not prepare.
_TDS_RETURN_FURNISHED = tds_filed_statement.FILED_STATEMENT_STATUSES


def _statement_label(return_type: str, financial_year: str) -> str:
    """'Form 140 (26Q)' for a FY 2026-27 26Q, 'Form 26Q' for FY 2025-26."""
    from domain.tds import vocabulary
    kind = _KIND_BY_ROUTING_KEY.get(return_type)
    form = return_type
    if kind:
        try:
            form = vocabulary.statement_form(kind, fy_label=financial_year)
        except (ValueError, KeyError):
            # A label the vocabulary cannot place — the stored key is still a
            # true name for the statement, just not the period's own number.
            form = return_type
    return f"Form {form}" if form == return_type else f"Form {form} ({return_type})"


def _existing_tds_return(firm_id: str, body: CreateReturnRequest) -> Optional[dict]:
    """The row already saved for this client, statement and quarter, or None.

    `tds_returns` is UNIQUE (client_id, return_type, financial_year, quarter)
    (migration 037) — one statement per quarter, which is what the Act asks
    for. So "save" on a period that already has a row must REVISE that row,
    and this is how create_return finds it.
    """
    if _USE_MOCK:
        for rec in _MOCK_RETURNS.values():
            if (rec.get("firm_id") == firm_id
                    and rec.get("client_id") == body.client_id
                    and rec.get("return_type") == body.return_type
                    and rec.get("financial_year") == body.financial_year
                    and rec.get("quarter") == body.quarter):
                return rec
        return None
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("tds_returns")
            .select("id, firm_id, client_id, return_type, financial_year, "
                    "quarter, status, prn, ack_number, filed_at, "
                    "ca_approved_by, ca_approved_at, total_deductions_paise, "
                    "total_deposits_paise, deductee_count, validation_errors")
            .eq("firm_id", firm_id).eq("client_id", body.client_id)
            .eq("return_type", body.return_type)
            .eq("financial_year", body.financial_year)
            .eq("quarter", body.quarter)
            .limit(1).execute().data) or []
    return rows[0] if rows else None


def _carries_computed_figures(body: CreateReturnRequest) -> bool:
    """Whether the request is a "Compute from Books" save rather than the
    quick-create form, which sends only the client, statement and quarter."""
    return bool(body.deductee_details) or any(
        v is not None for v in (body.total_deductions_paise,
                                body.total_deposits_paise,
                                body.deductee_count,
                                body.validation_errors))


def _revise_tds_return(existing: dict, body: CreateReturnRequest,
                       firm_id: str, current_user: dict) -> dict:
    """Recompute a saved-but-unfiled return IN PLACE, keeping its id.

    WHAT WAS WRONG. create_return always INSERTed a new id, so the second
    "Compute from Books" save for a quarter hit the table's unique key and the
    handler handed the raw 23505 payload back as an HTTP 200 — while the older
    version (lib/data/tds.ts: saveTDSReturn "upserted tds_returns") had revised
    the row. The GST saves already work this way
    (`gst_workspace._existing_return`: revise a draft, refuse once filed).

    WHY THE SAME ID. `tds_deductions.tds_return_id` references this row
    (migration 037), and the screen holds the id it was given; a new row would
    orphan both.

    A FURNISHED RETURN IS REFUSED. Once filed, the figures are what TRACES
    accepted; a correction is a correction statement there, not a recompute
    here.

    A RECOMPUTE RESETS THE APPROVAL (owner decision, 27-09-2026). Changed
    figures under a `ca_approved` flag would say a CA approved numbers they
    never saw — the one outcome that is wrong whichever way the rest is
    decided. So the row goes back to `pending` with the approver cleared, and
    is approved again through /returns/{id}/status like any other.

    A REQUEST WITH NO FIGURES CHANGES NOTHING. The quick-create form sends
    only the period; on a period that already has a return it is "open this
    quarter's return", and answering with the row as it stands neither erases
    a computed statement nor resets an approval over figures that did not
    move.
    """
    status = existing.get("status")
    if status in _TDS_RETURN_FURNISHED:
        prn = existing.get("prn")
        raise HTTPException(status_code=409, detail=(
            f"{_statement_label(body.return_type, body.financial_year)} for "
            f"{body.quarter} FY {body.financial_year} has already been filed"
            + (f" (PRN {prn})" if prn else "")
            + ". A correction is a correction statement on TRACES, not a "
              "recompute here."))

    if not _carries_computed_figures(body):
        return existing

    # Every column the revision writes, resolved ONCE. A figure the request
    # does not carry keeps the row's own value, the same "only what was sent"
    # rule the insert applies. `fvu_json` is the exception and is ALWAYS
    # written, empty list included: a quarter that now has no deductees must
    # not keep the last computation's lines beside this computation's totals.
    # The quarter end and due date are re-derived exactly as on create, so a
    # row saved before a fix to either rule is corrected by the next recompute.
    def _sent_or_kept(sent, column, default):
        return sent if sent is not None else existing.get(column, default)

    quarter_end = _tds_quarter_end(body.quarter, body.financial_year)
    due_date = _tds_return_due_date(body.quarter, body.financial_year, body.return_type)
    fvu_json = {"deductees": body.deductee_details}
    deductions = _sent_or_kept(body.total_deductions_paise, "total_deductions_paise", 0)
    deposits = _sent_or_kept(body.total_deposits_paise, "total_deposits_paise", 0)
    deductees = _sent_or_kept(body.deductee_count, "deductee_count", 0)
    errors = _sent_or_kept(body.validation_errors, "validation_errors", [])
    # An aware UTC instant: a naive one only reads as UTC by convention.
    now_iso = datetime.now(timezone.utc).isoformat()

    return_id = existing["id"]
    # The payload is written out as a LITERAL at the database call rather than
    # passed by name: tests/test_backend_columns_exist_pg.py checks every
    # column an .update() names against the real schema, and a dict reached
    # through a variable is invisible to it. The mock branch mirrors it.
    if _USE_MOCK:
        _MOCK_RETURNS[return_id].update({
            "status": "pending", "ca_approved_by": None, "ca_approved_at": None,
            "quarter_end": quarter_end, "due_date": due_date,
            "fvu_json": fvu_json, "total_deductions_paise": deductions,
            "total_deposits_paise": deposits, "deductee_count": deductees,
            "validation_errors": errors, "updated_at": now_iso,
        })
        rec = dict(_MOCK_RETURNS[return_id])
    else:
        from core.supabase_client import get_supabase
        # The privileged client writes (POST-A-443), naming the firm and the client of the row the route read.
        rows = (privileged_for(get_supabase()).table("tds_returns").update({
            # Back to pending with the approver cleared: see the docstring.
            "status": "pending",
            "ca_approved_by": None,
            "ca_approved_at": None,
            "quarter_end": quarter_end,
            "due_date": due_date,
            "fvu_json": fvu_json,
            "total_deductions_paise": deductions,
            "total_deposits_paise": deposits,
            "deductee_count": deductees,
            "validation_errors": errors,
            "updated_at": now_iso,
        }).eq("id", return_id).eq("firm_id", firm_id).eq("client_id", existing["client_id"]).execute().data) or []
        if not rows:
            # The row was read a moment ago in this request; an update that
            # matched nothing means it is gone (the privileged client writes it,
            # POST-A-443, so no row security can be what refused it).
            # Answering success with the OLD figures would report a revision
            # that did not happen.
            raise HTTPException(status_code=404, detail=(
                f"{_statement_label(body.return_type, body.financial_year)} "
                f"for {body.quarter} FY {body.financial_year} could not be "
                f"revised — it is no longer on file. Reload the returns."))
        rec = rows[0]

    log_event(firm_id, "tds_return", return_id, "revise",
              actor_id=current_user.get("auth_user_id"),
              old_data={k: existing.get(k) for k in (
                  "status", "ca_approved_by", "total_deductions_paise",
                  "total_deposits_paise", "deductee_count")},
              new_data={"status": "pending", "ca_approved_by": None,
                        "total_deductions_paise": deductions,
                        "total_deposits_paise": deposits,
                        "deductee_count": deductees})
    return rec


@router.post("/returns")
def create_return(
    body: CreateReturnRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Create, or revise in place, the quarter's TDS return (24Q/26Q/27Q/27EQ).
    IT Act §200. One row per client, statement and quarter — see
    `_revise_tds_return` for what a second save does."""
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        # Validate that the FY is not locked — use April 1 of the FY start year
        fy_str = body.financial_year or ""
        if fy_str and len(fy_str) >= 4:
            fy_start_year = int(fy_str[:4])
            fy_start_date = f"{fy_start_year}-04-01"
            period_validation_service.validate_posting_date(firm_id or "", fy_start_date)
        # IT Act §206AA: PAN sentinels ("PANNOTAVBL"/"PANAPPLIED") are valid —
        # same rule domain/tds/tds_computer.py enforces for return computation.
        for d in body.deductee_details:
            pan = d.get("deductee_pan")
            if pan and not TDSValidator.validate_pan(str(pan).strip().upper()):
                raise HTTPException(status_code=422, detail=_deductee_pan_refusal(str(pan)))
        existing = _existing_tds_return(firm_id, body)
        if existing:
            return api_response(True, _revise_tds_return(
                existing, body, firm_id, current_user))
        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "return_type": body.return_type,
            "quarter": body.quarter,
            "financial_year": body.financial_year,
            "status": "pending",
            # quarter_end is DATE NOT NULL with no default (migration 037) and
            # nothing ever supplied it, so this insert failed outright on any
            # real database while every mock-mode test passed — the dict store
            # has no NOT NULL. Same source as the due date, so the two cannot
            # disagree about which quarter this is.
            "quarter_end": _tds_quarter_end(body.quarter, body.financial_year),
            "due_date": _tds_return_due_date(body.quarter, body.financial_year, body.return_type),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        # tds_returns has no deductee_details column (migration 037) — fvu_json
        # is the real holder for deductee-level detail. Only set it when the
        # caller actually supplied rows (this quick-create form never does).
        if body.deductee_details:
            record["fvu_json"] = {"deductees": body.deductee_details}
        # Only ever set by the "Compute from Books" flow (services/
        # tds_return_service.py) — the quick-create form leaves these columns
        # at their DB default (0/NULL) since it has no computed figures yet.
        if body.total_deductions_paise is not None:
            record["total_deductions_paise"] = body.total_deductions_paise
        if body.total_deposits_paise is not None:
            record["total_deposits_paise"] = body.total_deposits_paise
        if body.deductee_count is not None:
            record["deductee_count"] = body.deductee_count
        if body.validation_errors is not None:
            record["validation_errors"] = body.validation_errors

        if _USE_MOCK:
            _MOCK_RETURNS[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            # The privileged client writes (POST-A-443); `record` names the firm and the client the route asked for.
            privileged_for(get_supabase()).table("tds_returns").insert(record).execute()

        log_event(firm_id, "tds_return", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        return api_response(True, record)
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("Failed to save TDS return")
        # The unique key is (client_id, return_type, financial_year, quarter).
        # The lookup above revises an existing row, so reaching this means a
        # second save for the same quarter landed between the read and the
        # insert — a backstop, worded for the CA rather than as the index.
        # It used to come back as str(e): a PostgREST dict in an HTTP 200.
        from core.exceptions import _sqlstate, unhandled_failure
        label = _statement_label(body.return_type, body.financial_year)
        if _sqlstate(e) == "23505":
            raise HTTPException(status_code=409, detail=(
                f"{label} for {body.quarter} FY {body.financial_year} was saved "
                f"by another request at the same moment. Reload the returns "
                f"and save again to revise it.")) from e
        spoken = unhandled_failure(e)
        raise HTTPException(status_code=spoken[0] if spoken else 500, detail=spoken[1] if spoken else (
            f"Could not save {label} for {body.quarter} FY "
            f"{body.financial_year}. The cause has been logged; please try "
            f"again, and report it if it keeps failing.")) from e


class BuildReturnRequest(FromBooksRequest):
    """The quarter to build and, only where the CA types one, who the statement is filed under (`FromBooksRequest`: read from the client's
    own record otherwise, and refused by name where it is not recorded)."""
    #: The three the books can answer. A statement of tax COLLECTED (27EQ) is not built from them.
    return_type: Literal["24Q", "26Q", "27Q"]


@router.post("/returns/build")
def build_and_keep_return(req: BuildReturnRequest, current_user: dict = Depends(rbac("tds", "compute"))):
    """Build the quarter's statement from the books and keep it, in one request (POST-B-328), as the GST returns have been since POST-A-619: nothing
    the browser sends becomes a figure. The build is the one `/api/tds/{form}/from-books` answers and the save is `create_return` itself, so a statement
    recorded as filed is refused and an approval of earlier figures is taken back by the same rules. The answer is the build, plus `saved`.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or any government portal.
    """
    # Asked here as well as inside both doors, so this one states its own client scope.
    assert_client_access(current_user, req.client_id)
    if req.return_type == "24Q":
        # The salary statement reads payroll, so it asks payroll's permission as its own door does: without it the statement would be built from no rows.
        if not can_user(current_user, "payroll", "read"):
            raise HTTPException(status_code=403, detail=f"The salary statement lists every employee's pay. {refused_sentence('payroll', 'read')}")
    from core.supabase_client import get_supabase
    db = get_supabase()
    try:
        who = tds_deductor_service.deductor_for(db, current_user["firm_id"], req.client_id, tan=req.tan, name=req.deductor_name, pan=req.deductor_pan, address=req.deductor_address)
        data = tds_return_service.statement_from_books(db, current_user["firm_id"], req.client_id, req.return_type, req.financial_year, req.quarter, who)
    except ValidationError as refusal:
        raise HTTPException(status_code=422, detail=refusal.message) from None
    except ValueError as refusal:
        raise HTTPException(status_code=422, detail=str(refusal)) from None
    kept = create_return(CreateReturnRequest(
        client_id=req.client_id, return_type=req.return_type, quarter=req.quarter, financial_year=req.financial_year, deductee_details=data.get("deductees") or [],
        total_deductions_paise=int(data.get("total_tds_deducted_paise") or 0), total_deposits_paise=int(data.get("total_tds_deposited_paise") or 0),
        deductee_count=int(data.get("deductee_count") or 0), validation_errors=data.get("validation_errors") or []), current_user)["data"]
    return api_response(True, {**data, "saved": {"id": kept.get("id"), "status": kept.get("status")}})


def _the_filing_date(body: UpdateReturnStatusRequest) -> tuple[Optional[str], Optional[str]]:
    """(the date to store, the sentence refusing it). Only a request to mark the statement filed has one to judge.

    Required and never defaulted; a real date not in the future (IST), by `clean_filed_date`, the rule the GST and ITR doors
    apply."""
    if body.status != "filed":
        return None, None
    if not body.filing_date:
        return None, ("Enter the date the statement was filed on the portal (the date on its receipt). It is never "
                      "defaulted: the day it is recorded here is not the day it was filed.")
    from domain.compliance_record_service import clean_filed_date
    try:
        return clean_filed_date(body.filing_date, "The filing date"), None
    except ValueError as refusal:
        return None, f"{refusal} Enter the date on the portal's receipt."


@dataclass(frozen=True)
class _Refusal:
    """Why a status change is not recorded: the sentence for the CA, and, when the CA may knowingly record the statement over it
    (`acknowledge_incomplete`), what is incomplete about it. An empty `incomplete` is a refusal nothing may be recorded over."""
    sentence: str
    incomplete: tuple[str, ...] = ()

    def marker(self) -> Optional[dict]:
        """What the answer carries beside the sentence so a screen can offer the CA's own second confirmation (POST-A-402), or
        None for a refusal that offers none. The flag itself is never sent for the CA."""
        return {"can_record_anyway": True, "incomplete": list(self.incomplete)} if self.incomplete else None

    def detail(self) -> "str | dict":
        """The 409's `detail` (POST-A-033): the sentence alone, or, where the CA may record over it, `{message, can_record_anyway,
        incomplete}`, which the browser's error reader says as the message and the two TDS fetch readers hand back as `data`."""
        marker = self.marker()
        return {"message": self.sentence, **marker} if marker else self.sentence


def _the_quarter_has_not_ended(current: dict) -> Optional[str]:
    """The day the statement's quarter ends, when that day is still to come (the Indian day), else None."""
    quarter_end = str(current.get("quarter_end") or "")[:10]
    return quarter_end if quarter_end and quarter_end > ist_today().isoformat() else None


def _what_is_incomplete(current: dict) -> list[str]:
    """What is incomplete about the stored statement, as phrases a sentence joins: no deductees recorded, its quarter not over."""
    problems = []
    if (current.get("deductee_count") or 0) == 0:
        problems.append("it has no deductees recorded")
    still_to_come = _the_quarter_has_not_ended(current)
    if still_to_come:
        problems.append(f"its quarter has not ended yet (ends {still_to_come})")
    return problems


def _why_this_status_cannot_be_recorded(body: UpdateReturnStatusRequest, current: dict,
                                        filed_on: Optional[str]) -> Optional[str]:
    """The sentence for why this request cannot be recorded against the statement as it stands, or None (`_the_refusal` has the rest)."""
    refusal = _the_refusal(body, current, filed_on)
    return refusal.sentence if refusal else None


def _the_refusal(body: UpdateReturnStatusRequest, current: dict, filed_on: Optional[str]) -> Optional[_Refusal]:
    """Why this request cannot be recorded against the statement as it stands, or None.

    It reads the request, the stored row, the date already judged by `_the_filing_date` and the clock (the quarter has to
    have ended), and decides nothing else, so every refusal is testable without a store.
    """
    current_status = current.get("status")
    # A return can only be filed once — a repeated/duplicate "mark filed"
    # request (double-click, retry) must not silently overwrite the
    # original PRN/acknowledgement with a second one.
    if body.status == "filed" and current_status == "filed":
        return _Refusal("This return has already been filed.")
    # AND A FILED STATEMENT DOES NOT GO BACK. `_revise_tds_return` already says so for a recompute ("a correction is
    # a correction statement on TRACES, not a recompute here"); this door let the same row be moved to pending or
    # prepared, which left a PRN and a filing date on a statement the screen then called unfiled.
    if current_status in _TDS_RETURN_FURNISHED:
        prn = current.get("prn")
        return _Refusal(f"This return was filed{f' (PRN {prn})' if prn else ''} and its status cannot be changed here. A "
                        "correction is a correction statement on TRACES, not a status change.")
    # AND A STATEMENT IS FILED FROM CA APPROVED. The screen offers "Mark as Filed" only there, but the door took a
    # pending or prepared statement straight to filed on the strength of the request's own `ca_approved` flag, so a
    # filed statement could carry no approver and no approval time at all.
    if body.status == "filed" and current_status != "ca_approved":
        return _Refusal(f"This return is {str(current_status or 'pending').replace('_', ' ')}. A statement is marked filed "
                        "from CA approved, so that the approval is on record: approve it first.")

    # A STATEMENT CANNOT HAVE BEEN FILED BEFORE THE QUARTER IT REPORTS ON HAD ENDED: the rule the calendar applies to the obligation
    # (`mark_filed` refuses a date earlier than the period's end), applied to the date the CA typed BEFORE it is stored, so the two cannot
    # disagree about it. It is asked of every filing whose quarter HAS ended, ahead of the question below and whatever the flag says (found
    # by the independent read of POST-A-402): the CA's confirmation is for the statement the product holds back, and it was also waiving
    # this, so two presses on a statement with no deductees recorded a filing dated before its quarter ended, which cannot be moved back. The
    # flag waives it for ONE case only, a quarter that has not ended: then every date is before its end, and that is exactly what the CA
    # has been told and has confirmed.
    quarter_end = str(current.get("quarter_end") or "")[:10]
    if (body.status == "filed" and quarter_end and filed_on and filed_on < quarter_end
            and not _the_quarter_has_not_ended(current)):
        return _Refusal(f"A statement for {current.get('quarter')} FY {current.get('financial_year')} cannot have been "
                        f"filed before the quarter ended on {day_text(quarter_end)}. Check the date on the receipt.")

    # A statement with no deductees, or whose own quarter has not yet
    # ended, is approved or filed on facts that cannot be right — a Q2
    # return cannot be settled before Q2 is over, and an empty statement
    # is not one an employer or deductor "prepared". Same shape as
    # save_gstr3b's staleness check in gst_workspace.py: refused unless
    # the CA explicitly names the override, rather than silently allowed
    # or unconditionally blocked.
    #
    # THE SENTENCE IS FOR A PERSON, AND THE WAY ON IS A SECOND CONFIRMATION THEY GIVE (POST-A-402). It used to end "Resubmit
    # with acknowledge_incomplete=true to record it anyway", an instruction no screen could follow: nothing in the web app
    # sent the flag, so a CA who had filed a statement on the portal that this product held no deductees for (a shell made
    # with "New Return", or a quarter whose books are kept elsewhere) could not record that it was filed. The answer now
    # carries `marker()` and the screen offers "Record it anyway", which sends the flag once the CA has pressed it, never by
    # itself and never on a first press.
    if body.status in ("ca_approved", "filed") and not body.acknowledge_incomplete:
        problems = _what_is_incomplete(current)
        if problems:
            what = "CA approved" if body.status == "ca_approved" else "filed"
            return _Refusal(f"This return cannot be recorded as {what} because " + " and ".join(problems) + ".",
                            tuple(problems))
    return None


def _close_the_obligation(current_user: dict, row: dict, body: UpdateReturnStatusRequest) -> dict:
    """Close the calendar's obligation for the statement just recorded as filed, and say what became of it. NEVER FAILS THE
    RECORDING: the PRN is stored and the CA has said the statement is filed. Whatever stops the obligation closing comes
    back in the answer for the screen to show and goes to the error reporter."""
    from core.observability import capture_soft_failure
    from services import tds_return_closes_obligation as closes
    firm_id = current_user["firm_id"]
    try:
        return closes.close_for_filed_return(
            firm_id=firm_id, client_id=row.get("client_id") or "", return_type=row.get("return_type"),
            quarter=row.get("quarter"), financial_year=row.get("financial_year"), filed_date=body.filing_date,
            prn=body.prn, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="tds_workspace.close_the_obligation", firm_id=firm_id,
                             client_id=row.get("client_id"))
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "The PRN is recorded, but the compliance calendar could not be updated just now. "
                           "Mark the obligation filed from Compliance."}


def _status_request_refusal(body: "UpdateReturnStatusRequest", current_user: dict) -> Optional[tuple[int, str]]:
    """What is wrong with a status request on its face, before any row is read, as (status, sentence), or None: 403 for a person
    who may not approve, 422 for anything else (POST-A-033). Moved out of `update_return_status` unchanged when that route gained
    its own refusal for the firm's own practice (POST-A-443), which took it past the complexity limit."""
    allowed = {"pending", "prepared", "ca_approved", "filed"}
    if body.status not in allowed:
        return 422, f"Invalid status. Allowed: {allowed}"

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    if body.status in ("ca_approved", "filed") and not body.ca_approved:
        return 422, "Explicit ca_approved=true required for ca_approved/filed status. CA must confirm."

    # IT Act §200/§203: only Manager+ can approve/file a TDS return —
    # ca_approved=true alone is a caller-supplied flag, not proof of role.
    # Asked of the PERSON (`can_user`: a per-person row wins, the role decides where there is none), not of the role template: a Manager whose
    # approval of TDS the Team grid switched off still approved, filed and could record over a refusal, and an Executive it had granted it to could not.
    if body.status in ("ca_approved", "filed") and not can_user(current_user, "tds", "approve"):
        return 403, "Only someone who may approve TDS can approve or file a TDS return."

    if body.status == "filed" and not (body.prn or "").strip():
        return 422, "PRN (Provisional Receipt Number) is required to mark a return as filed."
    return None


@router.patch("/returns/{return_id}/status")
def update_return_status(
    return_id: str,
    body: UpdateReturnStatusRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """
    Update TDS return status: pending → prepared → ca_approved → filed.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES.
    """
    try:
        firm_id = current_user["firm_id"]
        why_not = _status_request_refusal(body, current_user)
        if why_not:
            raise HTTPException(status_code=why_not[0], detail=why_not[1])
        filed_on, why_not_this_date = _the_filing_date(body)
        if why_not_this_date:
            raise HTTPException(status_code=422, detail=why_not_this_date)

        if _USE_MOCK:
            current = _MOCK_RETURNS.get(return_id)
        else:
            from core.supabase_client import get_supabase
            existing = (
                # deductee_count and quarter_end are read here too, for the
                # ca_approved/filed guard just below — client_id is selected
                # purely so the scope check has something to check.
                get_supabase().table("tds_returns")
                .select("status, client_id, deductee_count, quarter_end, return_type, quarter, "
                        "financial_year, prn")
                .eq("id", return_id).eq("firm_id", firm_id).limit(1).execute().data
            )
            current = existing[0] if existing else None
        # Before the update, not after: this endpoint writes the PRN that marks a
        # statutory return FILED. A refusal that arrives afterwards is not one.
        current = _visible_or_none(current_user, current)
        if current is None:
            raise HTTPException(status_code=404, detail="Not found")
        assert_partner_for_internal_id(current.get("client_id"), current_user)   # G1: the request names a return, not a client (POST-A-443)
        refusal = _the_refusal(body, current, filed_on)
        if refusal:
            raise HTTPException(status_code=409, detail=refusal.detail())

        now_iso = datetime.now(timezone.utc).isoformat()
        update_payload: dict = {"status": body.status}
        if body.status == "ca_approved":
            update_payload["ca_approved_by"] = current_user.get("id")
            update_payload["ca_approved_at"] = now_iso
        if body.status == "filed":
            update_payload["prn"] = body.prn
            update_payload["ack_number"] = body.ack_number
            # `filed_at` is a timestamptz and the CA stated a DAY. Written as midnight UTC, spelled out, so the stored
            # instant is 05:30 IST on the same calendar day and its UTC date and its Indian date agree, whatever time zone
            # a session happens to run in.
            update_payload["filed_at"] = f"{filed_on}T00:00:00+00:00"

        if _USE_MOCK:
            _MOCK_RETURNS[return_id].update(update_payload)
            rec = _MOCK_RETURNS[return_id]
        else:
            from core.supabase_client import get_supabase
            # Conditional on the status that was READ: two requests to mark the same statement filed (a double click) both
            # read ca_approved and both pass the checks above, and without this the second would overwrite the first's PRN.
            # The privileged client writes (POST-A-443), naming the firm and the client of the row read and checked above.
            rows = (privileged_for(get_supabase()).table("tds_returns").update(update_payload)
                    .eq("id", return_id).eq("firm_id", firm_id).eq("client_id", current["client_id"])
                    .eq("status", current.get("status")).execute().data)
            if not rows:
                # The row was removed or changed between the read and the write: PostgREST answers both with an empty list (the
                # privileged client writes it since POST-A-443, so row security is no longer a third reason). It used to be answered
                # `{}` as a success, with the audit row and the timeline entry written for a change that never happened.
                raise HTTPException(status_code=409, detail=(
                    "Could not update this TDS return: it was removed or changed by someone else in the meantime. "
                    "Nothing was changed. Reload the returns and try again."))
            rec = rows[0]

        # THE OVERRIDE IS WRITTEN TO THE AUDIT LOG (POST-A-402): a statement recorded over what was incomplete about it says so, with what it
        # was, so "approved" is never read as "approved complete". `log_event` never raises (a failed insert is logged at error level, not
        # reported to the person), as for every other audited change.
        recorded_over = (_what_is_incomplete(current)
                         if body.acknowledge_incomplete and body.status in ("ca_approved", "filed") else [])
        log_event(firm_id, "tds_return", return_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  new_data={"status": body.status, **({"recorded_over": recorded_over} if recorded_over else {})})
        if body.status == "filed":
            timeline_service.log_timeline_event(
                client_id=rec.get("client_id", ""), firm_id=firm_id,
                financial_year=rec.get("financial_year", ""), category="tds",
                event_type="tds_return_filed",
                title=f"TDS Return {rec.get('return_type', '')} filed for {rec.get('quarter', '')} {rec.get('financial_year', '')}",
                description=f"PRN: {body.prn}" + (f" | Ack: {body.ack_number}" if body.ack_number else ""),
            )
            return api_response(True, {**rec, "compliance_obligation": _close_the_obligation(current_user, rec, body)})
        return api_response(True, rec)
    except HTTPException:
        # A refusal this route means (the firm's own practice is a Partner's, POST-A-443) is its answer, not a failure to word.
        raise
    except Exception as e:
        return _could_not(e, "update the TDS return status")


@router.get("/certificates")
def list_certificates(
    client_id: str = Query(...),
    limit: int = Query(50, ge=1, le=TDS_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """A client's TDS certificates (Form 16/16A, IT Act §203), newest first, as a window: `{certificates, has_more, limit,
    max_limit, counts}`. `counts` (how many are still to be issued, and the total) are over ALL of the client's certificates."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            out = lists.certificates_in_memory([c for c in _MOCK_CERTIFICATES.values() if c["client_id"] == client_id],
                                               limit=limit, offset=offset)
        else:
            from core.supabase_client import get_supabase
            out = lists.certificates(get_supabase(), firm_id, client_id, limit=limit, offset=offset)
        # Every row labelled in ITS OWN period's vocabulary, not the current
        # one: a register holds certificates from several years at once, and
        # the same stored '16A' is Form 16A for FY 2025-26 and Form 131 for
        # 2026-27. Derived per row for that reason.
        out["certificates"] = [{**r, **_certificate_display(str(r.get("certificate_type") or ""),
                                                            str(r.get("financial_year") or ""))}
                               for r in out["certificates"]]
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the TDS certificates")


@router.post("/certificates")
def create_certificate(
    body: CreateCertificateRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """
    Record a Form 16/16A certificate in the client's register. IT Act §203.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or deductee.

    THIS INSERTS A REGISTER ROW AND PRODUCES NO DOCUMENT (TDS-INCOME-TAX-33).
    The certificate itself — Form 16 / 16A, Form 130 / 131 from FY 2026-27 — is
    generated and downloaded from TRACES; nothing here renders one. The route and
    the `tds_certificates` table keep their names, but the screen must not say
    "generate" or "draft" over a row that holds a PAN, a section and an amount.
    """
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        deductee_pan = body.deductee_pan.strip().upper()
        # IT Act §206AA: PAN sentinels ("PANNOTAVBL"/"PANAPPLIED") are valid —
        # same rule domain/tds/tds_computer.py enforces for return computation.
        if not TDSValidator.validate_pan(deductee_pan):
            raise HTTPException(status_code=422, detail=_deductee_pan_refusal(deductee_pan))
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "deductee_pan": deductee_pan,
            "deductee_name": body.deductee_name,
            "financial_year": body.financial_year,
            "certificate_type": body.certificate_type,
            # tds_certificates has no tds_amount_paise/ca_review_required
            # columns (migration 037) — tds_deducted_paise is the real amount
            # column. status must be one of the real CHECK values ('pending',
            # 'generated', 'issued', 'downloaded') — "pending" is also the
            # column's own DEFAULT and matches "freshly generated, CA review
            # required before issuance" (the frontend badge that already
            # renders regardless of the stored value). section is genuinely
            # missing (migration 232).
            "tds_deducted_paise": body.tds_amount_paise,
            "section": body.section,
            "quarter": body.quarter,
            "status": "pending",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        # THE FORM'S NAME IN ITS OWN PERIOD, derived rather than stored — the
        # same posture the register takes with return_type. From 01-04-2026
        # Form 16 is 130 and Form 16A is 131 (CBDT Notification 22/2026); both
        # non-salary forms are one certificate per quarter's statement (Rule
        # 31(3) of the 1962 Rules, Rule 215(1) of the 2026 Rules), which is why
        # the request carries the quarter. domain/tds/vocabulary.py is the one
        # module that knows the numbers.
        display = _certificate_display(record["certificate_type"], body.financial_year)

        if _USE_MOCK:
            _MOCK_CERTIFICATES[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            # The privileged client writes (POST-A-443); `record` names the firm and the client the route asked for.
            privileged_for(get_supabase()).table("tds_certificates").insert(record).execute()

        log_event(firm_id, "tds_certificate", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        return api_response(True, {**record, **display})
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "record the TDS certificate")


@router.get("/lower-deduction-certificates")
def list_lower_deduction_certificates(
    client_id: str = Query(...),
    limit: int = Query(50, ge=1, le=TDS_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("tds", "read")),
):
    """A client's IT Act §197 lower-deduction certificates, the latest validity first, as a window:
    `{lower_deduction_certificates, has_more, limit, max_limit, vendors}`; `vendors` is every active supplier of the client, which
    the certificate form offers (POST-A-293)."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            from routers.vendors import MOCK_VENDORS
            out = lists.lower_deduction_certificates_in_memory(
                [r for r in _MOCK_LOWER_DEDUCTION.values() if r["client_id"] == client_id and r["firm_id"] == firm_id],
                limit=limit, offset=offset,
                vendors=[v for v in MOCK_VENDORS if v.get("client_id") == client_id and v.get("firm_id") == firm_id
                         and v.get("is_active", True)])
        else:
            from core.supabase_client import get_supabase
            out = lists.lower_deduction_certificates(get_supabase(), firm_id, client_id, limit=limit, offset=offset)
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the §197 certificates")


@router.post("/lower-deduction-certificates")
def record_lower_deduction_certificate(
    body: LowerDeductionCertificateRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Record a §197 lower-deduction certificate held on one of the client's suppliers. A certificate lowers what is withheld from a
    real supplier, so the tier is Executive and above (as the table's own policy always said) and the section, the supplier and the
    figures are judged here and refused in words (`services/lower_deduction_certificate_service`). Bills and advances to that
    supplier withhold at the certified rate until the amount the certificate states is used up (Rule 213(8)(a) of the 2026 Rules; the
    printed figure on a 1962 certificate), within its one year's period (Rule 28AA(3); Rule 213(7) of the 2026 Rules)."""
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        fields: dict[str, Any] = dict(vendor_id=body.vendor_id, section=body.section, certificate_no=body.certificate_no, rate_bps=body.rate_bps,
                      valid_from=body.valid_from, valid_to=body.valid_to, ceiling_paise=body.ceiling_paise, notes=body.notes)
        if _USE_MOCK:
            row = ldc_service.record(None, firm_id=firm_id, client_id=body.client_id, actor=current_user,
                                     store=_MOCK_LOWER_DEDUCTION, **fields)
        else:
            from core.supabase_client import get_supabase
            row = ldc_service.record(get_supabase(), firm_id=firm_id, client_id=body.client_id, actor=current_user, **fields)
        log_event(firm_id, "tds_lower_deduction_certificate", row["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=row)
        return api_response(True, row)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "record the §197 certificate")


def _declaration_fields(body: NoDeductionDeclarationIn) -> dict:
    return body.model_dump(exclude={"client_id"})


@router.get("/declarations")
def list_no_deduction_declarations(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='The tax year, e.g. "2026-27".')],
    current_user: dict = Depends(rbac("tds", "read")),
):
    """The client's no-deduction declarations (Forms 15G, 15H and 121, and a transporter's) for one tax year, each with the quarter whose statement
    reports it, the day its copy to the Commissioner is due, and the exemption-limit reading on the regime the CA recorded
    (POST-A-724; POST-A-726 point (1))."""
    assert_client_access(current_user, client_id)
    try:
        return api_response(True, ndd_service.listing(current_user["firm_id"], client_id, financial_year))
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "list the no-deduction declarations")


@router.post("/declarations")
def record_no_deduction_declaration(
    body: NoDeductionDeclarationIn,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Record a declaration the client received (s.197A with rule 29C; s.393(6) with rule 211)."""
    assert_client_access(current_user, body.client_id)
    try:
        row = ndd_service.record(current_user["firm_id"], body.client_id, current_user.get("id"), _declaration_fields(body))
        log_event(current_user["firm_id"], "no_deduction_declaration", row["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=row)
        return api_response(True, row)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "record the declaration")


@router.put("/declarations/{declaration_id}")
def correct_no_deduction_declaration(
    declaration_id: str,
    body: NoDeductionDeclarationIn,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Correct a declaration as recorded (a typing slip, the regime, the copy's delivery, the statement it went on)."""
    assert_client_access(current_user, body.client_id)
    try:
        row = ndd_service.correct(current_user["firm_id"], body.client_id, declaration_id, _declaration_fields(body))
        log_event(current_user["firm_id"], "no_deduction_declaration", declaration_id, "update",
                  actor_id=current_user.get("auth_user_id"), new_data=row)
        return api_response(True, row)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "correct the declaration")


@router.post("/declarations/{declaration_id}/withdraw")
def withdraw_no_deduction_declaration(
    declaration_id: str,
    body: WithdrawDeclarationIn,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Withdraw a declaration recorded in error or taken back. It is kept, never deleted: the payer must produce it for seven
    years (rule 29C(6); rule 211(5))."""
    assert_client_access(current_user, body.client_id)
    try:
        row = ndd_service.withdraw(current_user["firm_id"], body.client_id, declaration_id)
        log_event(current_user["firm_id"], "no_deduction_declaration", declaration_id, "withdraw",
                  actor_id=current_user.get("auth_user_id"), new_data={"withdrawn_at": row.get("withdrawn_at")})
        return api_response(True, row)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "withdraw the declaration")


@router.get("/buyer-turnover")
def list_buyer_turnover(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='The year a purchase is in, e.g. "2026-27".')],
    current_user: dict = Depends(rbac("tds", "read")),
):
    """The turnover recorded for the client, by year, and whether it is a buyer under s.194Q in the year asked (POST-A-612)."""
    assert_client_access(current_user, client_id)
    try:
        from domain.tds.buyer_test import buyer_reading, preceding_year, NOTIFIED_EXCLUSION, BUYER_LIMIT_PAISE
        firm_id = current_user["firm_id"]
        reading = buyer_reading(financial_year, buyer_turnover_service.turnover_for(firm_id, client_id, preceding_year(financial_year)))
        return api_response(True, {
            "financial_year": financial_year, "preceding_year": reading.preceding_year, "is_buyer": reading.is_buyer,
            "turnover_paise": reading.turnover_paise, "limit_paise": BUYER_LIMIT_PAISE, "sentence": reading.sentence,
            "notified_exclusion": NOTIFIED_EXCLUSION, "years": buyer_turnover_service.years_for(firm_id, client_id),
        })
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the client's turnover")


@router.put("/buyer-turnover")
def save_buyer_turnover(
    body: BuyerTurnoverIn,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """Record the client's turnover for a year (POST-A-612). It is the CA's statement of the year's total sales, gross receipts or
    turnover from the business; a later save for the same year replaces it."""
    assert_client_access(current_user, body.client_id)
    try:
        row = buyer_turnover_service.save(current_user["firm_id"], body.client_id, body.financial_year, body.turnover_paise,
                                          body.note, current_user.get("id"))
        log_event(current_user["firm_id"], "client_business_turnover", f"{body.client_id}:{body.financial_year}", "update",
                  actor_id=current_user.get("auth_user_id"), new_data=row)
        return api_response(True, row)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "record the client's turnover")


def _register_rows_for_fy(firm_id: str, client_id: str, fy: str) -> list[dict]:
    """The client's own TDS register for one financial year.

    Firm- AND client-scoped: the service-role key bypasses RLS, so the
    app-layer filter is the isolation control (CLAUDE.md).

    `financial_year` is migration 263's column, backfilled from
    `transaction_date` for every row that existed when it landed, and set by
    all three writers today (`tds_register_service.sync_for_bill` on the bill
    and the advance paths, and `create_deduction` here). So the fallback below
    guards no live path — and it stays, because of the DIRECTION it fails in.
    A row this filter drops does not raise; it makes the register look shorter
    than it is, and a reconciliation over a short register reports a CLEAN
    result. A row with no `financial_year` is therefore placed by its own
    `transaction_date`, which is NOT NULL on this table.
    """
    if _USE_MOCK:
        rows = [d for d in _MOCK_DEDUCTIONS.values()
                if d.get("client_id") == client_id and d.get("firm_id") == firm_id]
    else:
        from core.supabase_client import get_supabase
        rows = _paginate_deductions(get_supabase(), firm_id, client_id)
    start, end = fy_bounds(fy)
    out = []
    for r in rows:
        row_fy = (r.get("financial_year") or "").strip()
        if row_fy:
            if row_fy == fy:
                out.append(r)
            continue
        on = str(r.get("transaction_date") or "")[:10]
        if on and str(start) <= on <= str(end):
            out.append(r)
    return out


def _paginate_deductions(db, firm_id: str, client_id: str) -> list[dict]:
    """Every register row for the client, a page at a time.

    PostgREST caps a response; a client with a year of contractor bills passes
    the default limit easily, and a truncated register is the same false clean
    result as a filtered one.
    """
    return fetch_all(
        lambda: (db.table("tds_deductions")
                 .select("id, deductee_pan, deductee_name, section, tds_paise, "
                         "transaction_date, financial_year")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        label="tds_deductions.register")


def _o26(o) -> dict:
    """A 26AS-side outcome as the screen reads it. `key` is kept as the [PAN,
    section] pair the tab already renders."""
    return {
        "key": [o.deductee_pan, o.section],
        "status": o.status,
        "entry_id": o.entry_id,
        "deduction_id": o.matched_deduction_id,
        "form26as_paise": o.form26as_paise,
        "book_paise": o.book_paise,
        "diff_paise": abs(o.diff_paise),
        # Signed, because "the portal shows more" and "the register shows more"
        # are opposite problems and the absolute value above cannot say which.
        "net_diff_paise": o.diff_paise,
        "reason": o.reason,
    }


def _d26(o) -> dict:
    return {
        "key": [o.deductee_pan, o.section],
        "status": o.status,
        "deduction_id": o.deduction_id,
        "book_paise": o.book_paise,
        "form26as_paise": 0,
        "diff_paise": o.book_paise,
        "net_diff_paise": -o.book_paise,
        "reason": o.reason,
    }


@router.post("/form26as/upload")
def upload_form26as(
    body: Form26ASUploadRequest,
    current_user: dict = Depends(rbac("tds", "compute")),
):
    """
    Reconcile a Form 26AS extract against the client's own TDS register.
    IT Act s.285BB with Rule 114-I (s.203AA, cited here until now, was omitted
    by the Finance Act 2020 w.e.f. 01-06-2020).

    This is the CLIENT-AS-DEDUCTOR direction — a self-check on the TDS the
    client withheld from its own vendors, which appears in each vendor's 26AS
    under this client's TAN. The client's OWN 26AS, listing tax others withheld
    from IT, is reconciled by domain/income_tax/form26as_service.py.

    THE BOOK SIDE IS READ HERE, NOT ASKED FOR (TDS-21). Both sides used to
    arrive in `raw_data` — `tds_entries` AND `book_deductions` — and the tab
    was a textarea telling the CA to paste both. Asking a screen to supply the
    register it is reconciling is asking it to supply the answer, which is the
    same defect the GSTR-2B reconciliation had and shed (CLAUDE.md). This now
    reads `tds_deductions` for the financial year itself; a `book_deductions`
    key still sent by an older caller is IGNORED and said so in
    `ignored_request_keys`, because silently answering a different question
    than the caller asked is worse than the original bug.

    The matching is `domain/tds/deductor_26as.reconcile` — one-to-one on
    (deductee PAN, section), exact amount before variance, every pass
    consuming, and BOTH leftovers reported. It used to be a dict comprehension
    that kept one 26AS row per identity, matched it against any number of book
    rows, and never reported a portal row the register was missing at all.
    """
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        raw = body.raw_data
        entries = [
            D26.PortalEntry(
                entry_id=str(e.get("entry_id") or e.get("id") or f"e{i}"),
                deductee_pan=str(e.get("pan") or e.get("deductee_pan") or ""),
                section=str(e.get("section") or ""),
                tds_paise=int(e.get("amount_paise") or e.get("tds_paise") or 0),
                deductee_name=str(e.get("deductee_name") or e.get("name") or ""),
                transaction_date=(str(e.get("transaction_date"))[:10]
                                  if e.get("transaction_date") else None),
            )
            for i, e in enumerate(raw.get("tds_entries") or [])
        ]

        book_rows = _register_rows_for_fy(firm_id, body.client_id, body.financial_year)
        deductions = [
            D26.BookDeduction(
                deduction_id=str(r.get("id") or ""),
                deductee_pan=str(r.get("deductee_pan") or ""),
                section=str(r.get("section") or ""),
                tds_paise=int(r.get("tds_paise") or 0),
                deductee_name=str(r.get("deductee_name") or ""),
                transaction_date=(str(r.get("transaction_date"))[:10]
                                  if r.get("transaction_date") else None),
            )
            for r in book_rows
        ]

        result = D26.reconcile(entries, deductions)
        reconciliation_result = {
            "source": "tds_deductions",
            "matched": [_o26(o) for o in result.entry_outcomes
                        if o.status == D26.STATUS_MATCHED],
            "mismatched": [_o26(o) for o in result.entry_outcomes
                           if o.status == D26.STATUS_VARIANCE],
            # The portal shows it and the register does not — the direction the
            # dict comprehension could not express at all.
            "missing_in_books": [_o26(o) for o in result.entry_outcomes
                                 if o.status == D26.STATUS_MISSING_IN_BOOKS],
            # The register carries it and the portal does not show it.
            "missing_in_26as": [_d26(o) for o in result.deduction_outcomes
                                if o.status == D26.STATUS_MISSING_IN_26AS],
            "no_pan": [_d26(o) for o in result.deduction_outcomes
                       if o.status == D26.STATUS_NO_PAN],
            "summary": {
                "total_26as": len(entries),
                "total_book": len(deductions),
                "matched_count": result.matched_count,
                "mismatch_count": result.mismatch_count,
                "missing_in_books_count": result.missing_in_books_count,
                # Kept under its original name as well: the tab reads
                # `missing_count`, and renaming it here would blank the figure
                # on a frontend that has not redeployed yet.
                "missing_count": result.missing_in_26as_count,
                "missing_in_26as_count": result.missing_in_26as_count,
                "no_pan_count": result.no_pan_count,
                "total_26as_paise": result.total_26as_paise,
                "total_books_paise": result.total_books_paise,
                "net_variance_paise": result.net_variance_paise,
            },
        }
        if "book_deductions" in raw:
            reconciliation_result["ignored_request_keys"] = {
                "book_deductions": (
                    "The register is read from tds_deductions for this "
                    "financial year. A book side supplied by the caller is not "
                    "used — see TDS-21."),
            }

        # form_26as_uploads' shape diverged between migration 052 and the live
        # database (see migration 291): 052 declares created_by and no
        # uploaded_by, production has uploaded_by NOT NULL and none of
        # status/file_url/raw_data/reconciliation_result. This record named only
        # the 052 side, so on the live database every insert here failed — first
        # on the missing columns, then on that NOT NULL. 291 adds whichever
        # column each side lacks; naming both identity keys satisfies both.
        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "financial_year": body.financial_year,
            "file_url": body.file_url,
            "raw_data": body.raw_data,
            "reconciliation_result": reconciliation_result,
            "status": "reconciled",
            "created_by": current_user.get("id"),
            "uploaded_by": current_user.get("id"),
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            # Shared table, different feature (migration 291). Without this the
            # row lands in the 26AS page's Upload History as a spinner that
            # never resolves — parse_status defaults to 'pending' and this path
            # has no parse step to move it on.
            "source": "tds_workspace",
        }

        if _USE_MOCK:
            _MOCK_FORM26AS[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            get_supabase().table("form_26as_uploads").insert(record).execute()

        log_event(firm_id, "form_26as_upload", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"))
        return api_response(True, record)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "reconcile the Form 26AS upload")


# `GET /form26as/{upload_id}` (read one Form 26AS upload) was deleted on 21-11-2026 (POST-A-547): no screen opened it. An upload answers
# with its own reconciliation when it is made, which is what the TDS screen shows.

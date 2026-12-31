"""
MCA Workspace router — company master, director management, annual and event filings.

Companies Act 2013:
  §92  — MGT-7 annual return
  §137 — AOC-4 financial statements
  §139 — ADT-1 auditor appointment
  §165 — DIR-12 director changes

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to MCA21 or any government portal.
#
# TODO(compliance): docs/compliance/04-mca-epfo-esic.md
#   There is no MCA filing API, no developer portal and no partner programme.
#   Claims otherwise in vendor blogs describe MCA's INBOUND integrations
#   (SPICe+ calling PAN/TAN, GSTN, EPFO at incorporation) — MCA calling them,
#   not the other way round. The ceiling is prepare-and-hand-over.
#
#   Two operational notes for anything built here: MCA21 V3 has a documented
#   record of instability during filing season (session timeouts, lost drafts,
#   a data-centre fire in June 2026), so never infer a filing outcome from a
#   failed interaction; and the DSC belongs to the CLIENT's director, not the
#   CA, so the UX is handoff and evidence-of-handoff, never automation.
"""
from __future__ import annotations

import os
import uuid
import logging
from datetime import datetime, date
from core.ist_clock import ist_today
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from domain.day_text import day_text
from models.common import api_response
from core.permissions import can_user, rbac
from core.authz import assert_client_access, can_access_client, effective_client_ids
from core.validators import validate_cin, validate_din, validate_pan
from domain.compliance_record_service import clean_filed_date
from services.audit_service import log_event
from services.timeline_service import timeline_service
from services.compliance_engine import MCA_AGM_OFFSET_DAYS, OPC_FINANCIAL_STATEMENTS_DAYS
from services.compliance_obligation_service import company_kinds_for, financial_year_of_agm, fy_end_year
# The ROC dates in force, a recorded extension included (POST-A-624).
from domain.compliance.dates_in_force import mca_for_agm, opc_financial_statements
from models.fy import FYLabel, OptionalFYLabel
from models.iso_date import OptionalIsoDate, PatchIsoDate, a_real_date

router = APIRouter(prefix="/api/mca-workspace", tags=["mca_workspace"])
_logger = logging.getLogger("caflow.mca_workspace")

_USE_MOCK = not os.environ.get("SUPABASE_URL")

# ── Mock stores ───────────────────────────────────────────────────────────────
_MOCK_COMPANIES: dict[str, dict] = {}
_MOCK_DIRECTORS: dict[str, dict] = {}
_MOCK_FILINGS: dict[str, dict] = {}


def _optional_day(value: Optional[str], name: str, *, already_happened: bool = False) -> Optional[str]:
    """A date an MCA form leaves optional (PRE-A-015, fourteenth slice): blank is the same as absent, anything else is a real day, and a day that has not
    come yet is refused for the date of a thing ALREADY DONE (a company that has a CIN has been incorporated).

    WHAT WAS WRONG: `incorporation_date` was a bare string handed to a DATE column. The client's MCA tab sends "" for a box left empty, the insert failed
    (22007), this module's broad handler answered "Unable to complete MCA operation" and the screen, which ignored the answer, closed the form: a company
    with no date typed was NOT created, with no word said (`mca_companies.incorp_date` is nullable, so a company with no date is a real thing). A date typed
    as 12/06/2019 failed the same way. The screen now sends null for a blank and a date it has read; this is the same rule for every other caller, and the
    sentence names the field the caller sent (`models/iso_date.a_real_date`). The filing's due date is NOT optional (`mca_filings.due_date` is NOT NULL) and
    is judged by `a_real_date` directly."""
    if value is None or str(value).strip() == "":
        return None
    day = a_real_date(value, name)
    if already_happened and date.fromisoformat(day) > ist_today():
        raise ValueError(f"{name} cannot be in the future: a company that has a CIN has already been incorporated.")
    return day


# ── Request Models ─────────────────────────────────────────────────────────────

class CreateCompanyRequest(BaseModel):
    client_id: str
    cin: str = Field(..., description="Corporate Identification Number")
    company_name: str
    incorporation_date: Optional[str] = None
    registered_address: Optional[str] = None
    authorized_capital_paise: int = Field(default=0, description="Integer paise only")
    paid_up_capital_paise: int = Field(default=0, description="Integer paise only")
    company_type: Optional[str] = None  # PVT, PUB, OPC, LLP

    @field_validator("incorporation_date")
    @classmethod
    def _incorporation_is_a_day_that_has_come(cls, v):
        return _optional_day(v, "incorporation_date", already_happened=True)


class UpdateCompanyRequest(BaseModel):
    """What may be recorded or corrected on a company after it is created (POST-A-664). Each field is optional and one left out
    is unchanged. The AGM is the one the ROC deadlines are counted from (ADT-1, AOC-4 and MGT-7), and nothing could record it
    before this; the incorporation date is the day before which the calendar owes nothing (POST-A-663). The CIN and the name
    are not here: they are the company's identity, and a wrong one is a company entered again."""
    incorporation_date: OptionalIsoDate = None
    last_agm_date: OptionalIsoDate = None
    registered_address: Optional[str] = Field(None, max_length=500)
    authorized_capital_paise: Optional[int] = Field(None, ge=0)
    paid_up_capital_paise: Optional[int] = Field(None, ge=0)


class CreateDirectorRequest(BaseModel):
    client_id: str
    company_id: Optional[str] = None
    din: str = Field(..., description="8-digit Director Identification Number")
    name: str
    designation: str
    # OPTIONAL, and a DATE rather than a string. `mca_directors.date_of_appointment`
    # is a nullable DATE (migration 038), and the Add Director form sends ""
    # when the box is left empty. As a required `str` that "" was accepted
    # here and refused by Postgres (22007, invalid date), which this handler
    # then swallowed into "Unable to complete MCA operation" — so leaving an
    # optional field blank made the whole director impossible to add, and a
    # date typed as DD/MM/YYYY failed the same way with the same sentence.
    # As a `date`, a malformed value is a 422 naming this field.
    date_of_appointment: Optional[date] = Field(None, description="YYYY-MM-DD")
    pan: Optional[str] = None
    email: Optional[str] = None
    kyc_status: str = Field(default="pending", description="active, pending, expired")
    #: The day this director's next DIR-3 KYC falls due, as the CA records it (POST-A-735). Nothing computes it: Rule 12A as
    #: substituted by G.S.R. 943(E) (in force 31-03-2026) asks for Form No. DIR-3 KYC Web by 30 June after every third consecutive
    #: financial year, and within thirty days of a change in mobile number, email or residential address, and the notification has
    #: no transition provision saying from which year the three are counted. `mca_directors.kyc_due_date` is a nullable DATE (038).
    kyc_due_date: OptionalIsoDate = None

    @field_validator("date_of_appointment", mode="before")
    @classmethod
    def _blank_date_is_no_date(cls, value):
        """An empty box is the absence of a date, not a date to parse."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


class UpdateDirectorRequest(BaseModel):
    kyc_status: Optional[str] = None
    date_of_cessation: Optional[str] = None
    designation: Optional[str] = None
    #: The next DIR-3 KYC due date the CA records (POST-A-735, see CreateDirectorRequest.kyc_due_date). An edit that leaves it out keeps it.
    kyc_due_date: PatchIsoDate = None

    @field_validator("date_of_cessation")
    @classmethod
    def _cessation_is_a_day(cls, v):
        # A cessation can be dated ahead (a resignation effective from a later day), so only the shape is judged. This is a PATCH body that the route
        # reads without the fields that were not sent (`if v is not None`), so a blank date turned into "absent" would be dropped and reported as a
        # success: it is refused instead, in a sentence, and an omitted date stays omitted.
        return None if v is None else a_real_date(v, "date_of_cessation")


class CreateFilingRequest(BaseModel):
    client_id: str
    company_id: Optional[str] = None
    form_type: str = Field(..., description="AOC-4, MGT-7, MGT-7A, ADT-1, LLP-8, LLP-11, DIR-12, INC-22, SH-7, CHG-1, CHG-4")
    #: The CIN as the CA typed it, read only where no company of the client's is named or the one named holds no CIN of its own
    #: (POST-A-442: the firm-level form types one when the Company Master holds none). A named company's own CIN always wins.
    cin: Optional[str] = Field(None, max_length=40)
    #: A filing is CREATED not started, or overdue where the CA says so (the firm-level form offers both). Never filed: recording a
    #: filing as filed is the status route's, which asks `mca:approve` and the CA's confirmation (POST-A-225).
    status: Literal["not_started", "overdue"] = "not_started"
    financial_year: OptionalFYLabel = None  # e.g. 2025-26
    period: Optional[str] = None
    # REQUIRED: `mca_filings.due_date` is `DATE NOT NULL` (migration 012, unchanged since), so a filing without one can never be stored. It was an
    # `Optional[str]` that the client's MCA tab filled with "" (a text the column cannot read) and, once the screen sent null instead, with a value the
    # column refuses; either way the insert failed under the broad handler below and the filing was not created (PRE-A-015, fourteenth slice).
    due_date: str = Field(..., description="YYYY-MM-DD, the date the form is due")
    description: Optional[str] = None

    @field_validator("due_date")
    @classmethod
    def _due_date_is_a_day(cls, v):
        # A due date is a plan, so only the shape is judged: it may be any day. A blank one is refused here, in a sentence naming the field.
        return a_real_date(v, "due_date")


class UpdateFilingStatusRequest(BaseModel):
    status: str
    ca_approved: bool = False
    srn: Optional[str] = None
    #: judged by `_judged_filing_date` (`clean_filed_date` and the year-end floor), which answers a sentence that ends "Nothing was changed." (POST-A-380: bare on purpose)
    filing_date: Optional[str] = None
    acknowledgement_url: Optional[str] = None


# Annual filing forms. MGT-7A is the annual return of a One Person Company or a small company from FY 2020-21 (Rule 11(1) of the
# Management and Administration Rules as substituted in 2021), so it closes the annual return's obligation as MGT-7 does and is
# asked for its year like it (POST-A-734, `mca_filing_closes_obligation.mgt7a_year_problem`).
_ANNUAL_FORMS = {"AOC-4", "MGT-7", "MGT-7A", "ADT-1", "LLP-8", "LLP-11"}
# Event filing forms
_EVENT_FORMS = {"DIR-12", "INC-22", "SH-7", "CHG-1", "CHG-4"}

# CompaniesTab's <select> sends the short form (frontend); mca_companies.company_category's
# CHECK constraint (migration 038) requires the full Companies Act 2013 term. Anything not
# in this map (e.g. "Section 8", "Nidhi" sent directly) passes through unchanged.
_COMPANY_TYPE_MAP = {"PVT": "Private Limited", "PUB": "Public Limited"}


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# The third router in a row with this shape: assert_client_access on the POST
# bodies (create_company / create_director / create_filing) and nothing on the
# endpoints that take their client from a QUERY PARAMETER or address a row by
# id. Any member of the firm could read any client's company master, its
# directors and DINs, and every MCA filing with its SRN.
#
# Same two answers as tds_workspace and gst_workspace:
#   * NAMED client  → assert_client_access (404), placed BEFORE the `try`; every
#     broad handler here also lets an HTTPException through (POST-A-033).
#   * ROW id → `_load_or_none`, so a row of another client and a missing row are
#     the same 404 with the same sentence ("... not found"): the status code is
#     no oracle for which ids are real, because both answers are identical.

def _could_not(exc: Exception, action: str):
    """The answer for a handler whose body raised something nobody anticipated (POST-A-392).

    Every handler here ended in a broad handler that answered "Unable to complete MCA operation. Please try again.":
    one sentence for every failure, naming neither what was being done nor, for a database refusal a
    CA can act on (a value the schema forbids), what to correct, and most of them logged nothing. This is the TDS
    workspace's rule (`routers/tds_workspace._could_not`): log with the traceback, and answer with the sentence
    `core.exceptions.unhandled_failure` has for it (the speaker `main.py` applies to every uncaught exception) or, where it
    has none, one that names the action. There is deliberately no second wording table here."""
    _logger.error("caflow.mca_workspace: could not %s", action, exc_info=exc)
    from core.exceptions import unhandled_failure
    spoken = unhandled_failure(exc)
    spoken_detail = spoken[1] if spoken else (
        f"Could not {action}. The cause has been logged; please try again, and report it if it keeps failing.")
    raise HTTPException(status_code=spoken[0] if spoken else 500, detail=spoken_detail)


def _visible_or_none(current_user: dict, rec: Optional[dict]) -> Optional[dict]:
    """`rec` if the caller may see its client, otherwise None."""
    if rec is None:
        return None
    if not can_access_client(current_user, rec.get("client_id")):
        return None
    return rec


def _load_or_none(current_user: dict, table: str, mock_store: dict,
                  row_id: str) -> Optional[dict]:
    """Read a row the caller may see, or None.

    Both PATCH endpoints had NO read at all — they fired the UPDATE and used
    whatever came back, which cannot check a client: by then the director's KYC
    status or the filing's SRN has already been written. The read is added so
    the refusal happens first.
    """
    if _USE_MOCK:
        rec = mock_store.get(row_id)
    else:
        from core.supabase_client import get_supabase
        rows = (get_supabase().table(table).select("*")
                .eq("id", row_id).eq("firm_id", current_user.get("firm_id"))
                .execute().data)
        rec = rows[0] if rows else None
    return _visible_or_none(current_user, rec)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/annual-filing-pack")
def annual_filing_pack(
    financial_year: Annotated[FYLabel, Query(description="the year whose accounts or return is filed, e.g. 2025-26")],
    form: Literal["AOC-4", "MGT-7", "MGT-7A"] = Query(...),
    agm_date: Optional[date] = Query(None, description="the company's last AGM, as its record holds it"),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """The upload pack for one annual form (POST-A-476, POST-A-734 (3)): what it files, its period and, where the AGM recorded adopts
    this year's accounts, its date, the fee and the penalties, who signs and certifies, the steps and the Registrar's windows, each
    from a text read (`domain/mca/annual_filing_pack`). No client: the AGM date comes from the company record the screen shows, and an
    AGM that adopts another year's accounts dates nothing (`financial_year_of_agm`), which is said.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits."""
    from domain.mca.annual_filing_pack import annual_filing_pack as build
    from services.compliance_obligation_service import financial_year_of_agm
    adopts = agm_date is not None and financial_year_of_agm(agm_date) == financial_year
    pack = build(form=form, financial_year=financial_year, agm_date=agm_date if adopts else None)
    if agm_date is not None and not adopts:
        pack["due_date_basis"] = (f"the AGM recorded on the company, {day_text(agm_date)}, adopts another year's accounts, so no date "
                                  f"is given for FY {financial_year}")
    return api_response(True, pack)


@router.get("/companies")
def list_companies(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """List MCA companies for a client."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            rows = [c for c in _MOCK_COMPANIES.values() if c["client_id"] == client_id]
        else:
            from core.supabase_client import get_supabase
            rows = get_supabase().table("mca_companies").select("*").eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the client's companies")


@router.post("/companies")
def create_company(
    body: CreateCompanyRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """Create or register company master record."""
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        cin = body.cin.strip().upper()
        err = validate_cin(cin)
        if err:
            raise HTTPException(status_code=422, detail=err)
        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "cin": cin,
            "company_name": body.company_name,
            # Real columns are incorp_date/registered_office/company_category
            # (migration 038) — the request model keeps the frontend's field
            # names, mapped here (task #219 schema-drift fix).
            "incorp_date": body.incorporation_date,
            "registered_office": body.registered_address,
            "authorized_capital_paise": body.authorized_capital_paise,
            "paid_up_capital_paise": body.paid_up_capital_paise,
            "company_category": (_COMPANY_TYPE_MAP.get(body.company_type, body.company_type)
                                  if body.company_type else "Private Limited"),
            "created_at": datetime.utcnow().isoformat(),
        }

        if _USE_MOCK:
            _MOCK_COMPANIES[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            get_supabase().table("mca_companies").insert(record).execute()

        log_event(firm_id, "mca_company", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        if record["company_category"] == "OPC":
            # An obligation generated before the company was recorded was dated as for an AGM (POST-A-734).
            from services import compliance_obligation_service as obligations
            obligations.redate_opc_financial_statements(firm_id, body.client_id)
        return api_response(True, record)
    except HTTPException:
        # A CIN-format rejection carries a real, actionable message — collapsing
        # it into "Please try again" would hide exactly what needs to change.
        raise
    except Exception as e:
        return _could_not(e, "save the company")


@router.patch("/companies/{company_id}")
def update_company(
    company_id: str,
    body: UpdateCompanyRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """Record or correct a company's incorporation date, last AGM, registered office or capital (POST-A-664).

    A recorded AGM moves the open AOC-4 and MGT-7 of the year it adopts to the days it sets (a filed one keeps its own). A day
    that has not come is refused for either date, as is an AGM before the company was incorporated."""
    company = _load_or_none(current_user, "mca_companies", _MOCK_COMPANIES, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    today = ist_today().isoformat()
    updates: dict = {}
    for field, column, words in (("incorporation_date", "incorp_date", "The incorporation date"),
                                 ("last_agm_date", "last_agm_date", "The AGM date")):
        value = getattr(body, field)
        if value is not None:
            if value > today:
                raise HTTPException(status_code=422, detail=f"{words} {value} is a day that has not come. Nothing was changed.")
            updates[column] = value
    incorporated = updates.get("incorp_date") or company.get("incorp_date")
    agm = updates.get("last_agm_date")
    if agm and incorporated and agm < str(incorporated)[:10]:
        raise HTTPException(status_code=422, detail=(
            f"The AGM date {agm} is before the company was incorporated ({day_text(incorporated)}). Nothing was changed."))
    if body.registered_address is not None:
        updates["registered_office"] = body.registered_address.strip() or None
    if body.authorized_capital_paise is not None:
        updates["authorized_capital_paise"] = body.authorized_capital_paise
    if body.paid_up_capital_paise is not None:
        updates["paid_up_capital_paise"] = body.paid_up_capital_paise
    if not updates:
        raise HTTPException(status_code=422, detail="Say what to record: a date, the registered office or the capital.")
    firm_id = current_user["firm_id"]
    if _USE_MOCK:
        _MOCK_COMPANIES[company_id] = {**company, **updates}
    else:
        from core.supabase_client import get_supabase
        # Every column is named in a literal (the column check reads only those); a field the request left out keeps its value.
        done = (get_supabase().table("mca_companies").update({
                    "incorp_date": updates.get("incorp_date", company.get("incorp_date")),
                    "last_agm_date": updates.get("last_agm_date", company.get("last_agm_date")),
                    "registered_office": updates.get("registered_office", company.get("registered_office")),
                    "authorized_capital_paise": updates.get("authorized_capital_paise", company.get("authorized_capital_paise")),
                    "paid_up_capital_paise": updates.get("paid_up_capital_paise", company.get("paid_up_capital_paise")),
                })
                .eq("id", company_id).eq("firm_id", firm_id).execute().data) or []
        if not done:
            raise HTTPException(status_code=409, detail="The company was not changed. Read it again and retry.")
    log_event(firm_id, "mca_company", company_id, "update", actor_id=current_user.get("auth_user_id"),
              old_data={k: company.get(k) for k in updates}, new_data=updates)
    moved: list[dict] = []
    if agm:
        from services import compliance_obligation_service as obligations
        moved = obligations.redate_roc_obligations(firm_id, str(company["client_id"]), date.fromisoformat(agm))
    return api_response(True, {**company, **updates, "deadlines_moved": moved})


@router.get("/companies/{company_id}")
def get_company(company_id: str, current_user: dict = Depends(rbac("mca", "read"))):
    """Get company with its directors."""
    try:
        firm_id = current_user["firm_id"]
        company = _load_or_none(current_user, "mca_companies", _MOCK_COMPANIES,
                                company_id)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        # The directors ride along on the company's own check — same client by
        # construction, and the query is scoped to this company and this firm.
        if _USE_MOCK:
            directors = [d for d in _MOCK_DIRECTORS.values()
                         if d.get("company_id") == company_id]
        else:
            from core.supabase_client import get_supabase
            directors = get_supabase().table("mca_directors").select("*").eq("company_id", company_id).eq("firm_id", firm_id).execute().data or []

        return api_response(True, {**company, "directors": directors})
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the company")


@router.get("/directors")
def list_directors(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """List directors/DINs for a client."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            rows = [d for d in _MOCK_DIRECTORS.values() if d["client_id"] == client_id]
        else:
            from core.supabase_client import get_supabase
            rows = get_supabase().table("mca_directors").select("*").eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the directors")


@router.post("/directors")
def create_director(
    body: CreateDirectorRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """Add director with DIN. Companies Act 2013 §165."""
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        if not _USE_MOCK:
            # `company_id` is a plain foreign key to `mca_companies`, which any company in the database satisfies (POST-A-353).
            from core.supabase_client import get_supabase
            from services import named_row_ownership
            named_row_ownership.mca_company_is_the_clients(get_supabase(), firm_id, body.client_id, body.company_id)
        din = body.din.strip()
        err = validate_din(din)
        if err:
            raise HTTPException(status_code=422, detail=err)
        pan = body.pan.strip().upper() if body.pan else body.pan
        if pan:
            err = validate_pan(pan)
            if err:
                raise HTTPException(status_code=422, detail=err)
        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "company_id": body.company_id,
            "din": din,
            # Real column is director_name (migration 038); request model
            # keeps the frontend's "name" field (task #219 schema-drift fix).
            "director_name": body.name,
            "designation": body.designation,
            # ISO text for PostgREST — the JSON body cannot carry a date object.
            "date_of_appointment": (body.date_of_appointment.isoformat()
                                    if body.date_of_appointment else None),
            "pan": pan,
            "email": body.email,
            "kyc_status": body.kyc_status,
            "kyc_due_date": body.kyc_due_date,
            "date_of_cessation": None,
            "created_at": datetime.utcnow().isoformat(),
        }

        if _USE_MOCK:
            _MOCK_DIRECTORS[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            get_supabase().table("mca_directors").insert(record).execute()

        log_event(firm_id, "mca_director", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        return api_response(True, record)
    except HTTPException:
        # A DIN/PAN-format rejection carries a real, actionable message —
        # collapsing it into "Please try again" would hide exactly what needs
        # to change.
        raise
    except Exception as e:
        # mca_directors is UNIQUE (client_id, din) (migration 038) — the one
        # refusal a CA meets in the ordinary course, adding a director twice.
        # It is the only unique key besides the primary key, so a 23505 here
        # always means this DIN.
        from core.exceptions import _sqlstate
        if _sqlstate(e) == "23505":
            raise HTTPException(status_code=409, detail="This DIN is already recorded for this client.") from e
        # Anything else is logged, and said as the database's own sentence where it names one (a CHECK on kyc_status, say),
        # rather than as "please try again", which cannot fix a value the database refuses.
        return _could_not(e, "save the director")


@router.patch("/directors/{director_id}")
def update_director(
    director_id: str,
    body: UpdateDirectorRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """Update a director's KYC status, next KYC due date, designation or cessation date."""
    try:
        firm_id = current_user["firm_id"]
        updates = {k: v for k, v in body.model_dump().items() if v is not None}
        if not updates:
            raise HTTPException(status_code=422, detail="No update fields provided")

        # Read first: this writes KYC status and cessation dates onto a named
        # director (Companies Act §164/§167). A check after the write is none.
        if _load_or_none(current_user, "mca_directors", _MOCK_DIRECTORS,
                         director_id) is None:
            raise HTTPException(status_code=404, detail="Director not found")

        if _USE_MOCK:
            _MOCK_DIRECTORS[director_id].update(updates)
            rec = _MOCK_DIRECTORS[director_id]
        else:
            from core.supabase_client import get_supabase
            rows = get_supabase().table("mca_directors").update(updates).eq("id", director_id).eq("firm_id", firm_id).execute().data
            rec = rows[0] if rows else {}

        log_event(firm_id, "mca_director", director_id, "update",
                  actor_id=current_user.get("auth_user_id"), new_data=updates)
        return api_response(True, rec)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "update the director")


@router.get("/filings")
def list_filings(
    client_id: str = Query(...),
    company_id: Optional[str] = Query(None),
    form_type: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """List MCA filings. Filter by company, form type, or status."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            rows = [f for f in _MOCK_FILINGS.values() if f["client_id"] == client_id]
            if company_id:
                rows = [f for f in rows if f.get("company_id") == company_id]
            if form_type:
                rows = [f for f in rows if f.get("form_type") == form_type]
            if status:
                rows = [f for f in rows if f.get("status") == status]
            rows = rows[offset:offset + limit]
        else:
            from core.supabase_client import get_supabase
            sb = get_supabase()
            q = sb.table("mca_filings").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
            if company_id:
                q = q.eq("company_id", company_id)
            if form_type:
                q = q.eq("form_type", form_type)
            if status:
                q = q.eq("status", status)
            rows = q.range(offset, offset + limit - 1).execute().data or []

        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the MCA filings")


def _client_name(firm_id: str, client_id: str) -> Optional[str]:
    """The client's name as the firm-level list shows it, read under the firm; None in mock mode or when the row is not found."""
    if _USE_MOCK:
        return None
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("clients").select("client_name").eq("id", client_id).eq("firm_id", firm_id).limit(1)
            .execute().data) or []
    return (rows[0].get("client_name") if rows else None) or None


def _client_companies(firm_id: str, client_id: str) -> list[dict]:
    """The client's companies (`id`, `company_name`, `cin`, `is_active`), in name order; every one, active or not."""
    if _USE_MOCK:
        rows = [c for c in _MOCK_COMPANIES.values() if c.get("firm_id") == firm_id and c.get("client_id") == client_id]
    else:
        from core.supabase_client import get_supabase
        from core.db_paging import fetch_all
        rows = fetch_all(lambda: get_supabase().table("mca_companies").select("id,company_name,cin,is_active")
                         .eq("firm_id", firm_id).eq("client_id", client_id), label="mca_workspace.client_companies")
    return sorted(rows, key=lambda c: (str(c.get("company_name") or "").casefold(), str(c.get("id"))))


def _is_active(company: dict) -> bool:
    """The closer's own test (`_company_facts`): `is_active` is NOT NULL DEFAULT true in the database, and a mock row without it is active."""
    return bool(company.get("is_active", True))


def _active(companies: list[dict]) -> list[dict]:
    return [c for c in companies if _is_active(c)]


@router.get("/filing-choices")
def filing_choices(
    client_id: str = Query(...),
    form_type: str = Query(..., max_length=20),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """What a screen offers when a filing is created for this client and form (POST-A-291): the client's ACTIVE companies
    and the financial years the compliance calendar holds this form's obligation open in.

    WHY. An AOC-4 or MGT-7 obligation is the client's while the filings are its companies' (`mca_companies` allows several),
    so the closer places a filing by its company and declines one that names none; and neither screen offered a company.
    The firm-level form also offered the CURRENT financial year as the period, while a form filed in season is for the year
    that has just ended, so the commonest first click filed it under a year the calendar does not hold open.

    `companies` is `[{id, company_name, cin}]`, in name order; `company_required` is true when there is more than one, and a
    filing created through the API is then refused unless it names one. `periods` is `[{financial_year, due_date, status}]`,
    newest first, or None with `periods_note` saying why no year is offered (the form has no obligation on the calendar, or
    the caller's access does not include Compliance). An empty list carries a note too: the calendar holds none open.
    """
    assert_client_access(current_user, client_id)
    try:
        from services import mca_filing_closes_obligation as closes
        firm_id = current_user["firm_id"]
        companies = [{"id": c.get("id"), "company_name": c.get("company_name"), "cin": c.get("cin")}
                     for c in _active(_client_companies(firm_id, client_id))]
        periods = None
        if not closes.has_an_obligation(form_type):
            note = (f"The compliance calendar holds no obligation for {form_type}, so no year is offered. "
                    "Type the year this filing is for.")
        elif not can_user(current_user, "compliance", "read"):
            note = ("Your access does not include Compliance, so the years the calendar holds open are not shown. "
                    "Type the year this filing is for.")
        else:
            periods = closes.open_years_for(firm_id, client_id, form_type)
            note = None if periods else (f"The compliance calendar holds no open {form_type} for this client, so no year is "
                                         "offered. Type the year this filing is for.")
        return api_response(True, {"companies": companies, "company_required": len(companies) > 1,
                                   "has_obligation": closes.has_an_obligation(form_type),
                                   "periods": periods, "periods_note": note})
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("filing choices could not be read")
        raise HTTPException(status_code=500, detail="The client's companies and open years could not be read. Please try again.") from exc


@router.post("/filings")
def create_filing(
    body: CreateFilingRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """
    Create an MCA filing record.
    Annual: AOC-4 (§137), MGT-7 (§92), MGT-7A, ADT-1 (§139); an LLP's Form 8 and Form 11 (LLP Act §34, §35).
    Event: DIR-12 (§165), INC-22, SH-7, CHG-1, CHG-4.
    """
    try:
        assert_client_access(current_user, body.client_id)
        firm_id = current_user["firm_id"]
        if not _USE_MOCK:
            from core.supabase_client import get_supabase
            from services import named_row_ownership
            named_row_ownership.mca_company_is_the_clients(get_supabase(), firm_id, body.client_id, body.company_id)
        valid_forms = _ANNUAL_FORMS | _EVENT_FORMS
        if body.form_type not in valid_forms:
            raise HTTPException(status_code=422, detail=f"Invalid form_type. Must be one of: {sorted(valid_forms)}")

        # WHICH COMPANY (POST-A-291). A filing on MCA21 is one company's, and the calendar's obligation is the client's: with
        # several active companies a filing that names none can never be placed, so it is refused here rather than accepted
        # and declined when it is marked filed. The company's CIN is stored from its own row, never typed.
        companies = _client_companies(firm_id, body.client_id)
        named = str(body.company_id or "").strip().lower()
        # A uuid compares without case in Postgres, so it does here too: an id the ownership check above found is found again.
        company = next((c for c in companies if str(c.get("id")).lower() == named), None) if named else None
        if named and company is None:
            raise HTTPException(status_code=404, detail="That company was not found.")
        if company is not None and not _is_active(company):
            # The closer counts only ACTIVE companies, so a filing for an inactive one could never be placed among several, and
            # with one active company it would close the client's obligation although that company has not filed.
            raise HTTPException(status_code=422, detail=f"{company.get('company_name') or 'That company'} is not an active company of this "
                                             f"client. Choose one of its active companies.")
        active = _active(companies)
        if company is None and len(active) > 1:
            raise HTTPException(status_code=422, detail=f"This client has {len(active)} active companies. Choose the company this "
                                             f"filing is for.")
        from services import mca_filing_closes_obligation as closes
        if closes.has_an_obligation(body.form_type) and closes.filing_year(
                {"financial_year": body.financial_year, "period": body.period}) is None:
            # A filing of a form that stands for an obligation, with no year, can never close it (`filing_year` answers None).
            raise HTTPException(status_code=422, detail=f"{body.form_type}: say the financial year this filing is for. Without a year it "
                                             f"can never close its obligation on the compliance calendar.")
        too_early = closes.mgt7a_year_problem(body.form_type, closes.filing_year(
            {"financial_year": body.financial_year, "period": body.period}))
        if too_early:
            # Rule 11(1): MGT-7A from FY 2020-21 (POST-A-734).
            raise HTTPException(status_code=422, detail=too_early)
        cin = (str(company.get("cin") or "").strip().upper() or None) if company else None
        if cin is None and body.cin and body.cin.strip():
            # A CIN typed where the company named holds none, or no company is named (POST-A-442). Its shape is judged here, the
            # Company Master's rule (`validate_cin`); which company it is, is matched when the filing is marked filed (`company_of`).
            typed = body.cin.strip().upper()
            problem = validate_cin(typed)
            if problem:
                raise HTTPException(status_code=422, detail=problem)
            cin = typed
        client_name = _client_name(firm_id, body.client_id)

        category = "annual" if body.form_type in _ANNUAL_FORMS else "event"

        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            # The firm-level list shows the name this row carries (the browser's own insert wrote it, the API did not until POST-A-442).
            "client_name": client_name,
            # The company's own id as its row holds it (the request may spell a uuid in another case).
            "company_id": company.get("id") if company else None,
            # The firm-level list shows `company_cin`, and the browser's own insert writes both columns.
            "company_cin": cin,
            "cin": cin,
            "form_type": body.form_type,
            "category": category,
            "financial_year": body.financial_year,
            "period": body.period,
            "due_date": body.due_date,
            # mca_filings has no "description" column; reuses the existing
            # free-text "notes" column instead of adding a duplicate one
            # (task #219 schema-drift fix).
            "notes": body.description,
            "status": body.status,
            "srn": None,
            # Real column is filed_date (migration 012); request/response
            # keep "filing_date" as the API field name, mapped below.
            "filed_date": None,
            "acknowledgement_url": None,
            "created_at": datetime.utcnow().isoformat(),
        }

        if _USE_MOCK:
            _MOCK_FILINGS[record["id"]] = record
        else:
            # The privileged client (POST-A-442): the signed-in role's write on `mca_filings` is taken away by the migration that
            # follows, and every check its policies made is this route's, made above: `mca:write`, the client and the company.
            from core.supabase_client import get_supabase
            from core.db_provider import privileged_for
            privileged_for(get_supabase()).table("mca_filings").insert(record).execute()

        log_event(firm_id, "mca_filing", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        return api_response(True, record)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "save the filing")


def _company_facts(firm_id: str, filing: dict) -> tuple[list[dict], set[str]]:
    """The client's ACTIVE companies, and the ids of those with this filing's form recorded as filed for its year (the
    filing just recorded included). The obligation is the client's and the filings are the companies', so closing it
    needs both."""
    from services import mca_filing_closes_obligation as closes
    client_id, form = filing.get("client_id"), filing.get("form_type")
    if not client_id:
        # A legacy row can carry no client (the base table's column is nullable): nothing is read for nobody, and the
        # closer answers that the filing names no client. `.eq("client_id", None)` is not a null test to PostgREST.
        return [], set()
    if _USE_MOCK:
        companies = [c for c in _MOCK_COMPANIES.values()
                     if c.get("firm_id") == firm_id and c.get("client_id") == client_id and c.get("is_active", True)]
        forms = set(closes.forms_for_obligation(form)) or {form}
        filed = [f for f in _MOCK_FILINGS.values()
                 if f.get("firm_id") == firm_id and f.get("client_id") == client_id and f.get("form_type") in forms
                 and f.get("status") == "filed"]
    else:
        from core.supabase_client import get_supabase
        db = get_supabase()
        companies = (db.table("mca_companies").select("id,company_name,cin").eq("firm_id", firm_id)
                     .eq("client_id", client_id).eq("is_active", True).execute().data) or []
        # MGT-7 and MGT-7A discharge one obligation, so a company that filed either has filed it (POST-A-734).
        filed = (db.table("mca_filings").select("company_id,company_cin,cin,financial_year,period").eq("firm_id", firm_id)
                 .eq("client_id", client_id).in_("form_type", list(closes.forms_for_obligation(form)) or [form])
                 .eq("status", "filed").execute().data) or []
    return companies, closes.companies_that_filed(filed, closes.filing_year(filing), companies)


def _close_the_obligation(current_user: dict, filing: dict) -> Optional[dict]:
    """Close the calendar's obligation for the filing just recorded as filed, and say what became of it (POST-A-267), or
    None for an event form, which has none to close. NEVER FAILS THE RECORDING: the filing is stored and the CA has said
    it is filed. Whatever stops the obligation closing comes back in the answer for the screen to show and goes to the
    error reporter."""
    from core.observability import capture_soft_failure
    from services import mca_filing_closes_obligation as closes
    if not closes.is_asked_about(filing.get("form_type")):
        return None
    firm_id = current_user["firm_id"]
    try:
        companies, filed_company_ids = _company_facts(firm_id, filing)
        return closes.close_for_filed_filing(
            firm_id=firm_id, client_id=filing.get("client_id") or "", form_type=filing.get("form_type"),
            financial_year=closes.filing_year(filing), company_id=closes.company_of(filing, companies),
            filed_date=filing.get("filed_date"), srn=filing.get("srn"), actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"),
            companies=companies, filed_company_ids=filed_company_ids)
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="mca_workspace.close_the_obligation",
                             firm_id=firm_id, client_id=filing.get("client_id"))
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "The filing is recorded as filed, but the compliance calendar could not be updated just now. "
                           "Mark the obligation filed from Compliance."}


def _answered_with_the_obligation(current_user: dict, filing: dict) -> dict:
    """`filing`, plus what became of its compliance obligation when it has one (an event form answers as it always did)."""
    obligation = _close_the_obligation(current_user, filing)
    return filing if obligation is None else {**filing, "compliance_obligation": obligation}


#: The annual forms that describe a financial year, and so cannot have been filed before it ended. ADT-1 is filed within days of an
#: appointment and an event form has no year to wait for, so neither is judged.
_FILED_ONLY_AFTER_THE_YEAR_ENDS = frozenset({"AOC-4", "MGT-7", "MGT-7A"})


def _filed_before_the_year_it_declares_ended(filing: dict, filing_date: str) -> Optional[str]:
    """The sentence refusing `filing_date` for this filing when its year had not ended on that day, or None (POST-A-290).

    The calendar refuses such a date when the filing closes the obligation (`mark_filed`), so a filing that kept the date and an
    obligation left open with the reason in the answer disagreed with each other; the date is judged BEFORE it is stored, by the same
    rule as the ITR acknowledgement (`compliance_record_service.year_end_not_yet_reached_on`). A filing whose year is not a year is
    not judged: nothing is known to compare."""
    if filing.get("form_type") not in _FILED_ONLY_AFTER_THE_YEAR_ENDS:
        return None
    from domain.compliance_record_service import year_end_not_yet_reached_on
    from services import mca_filing_closes_obligation as closes
    year = closes.filing_year(filing)
    year_end = year_end_not_yet_reached_on(year, filing_date)
    if not year_end:
        return None
    return (f"An {filing['form_type']} for FY {year} cannot have been filed before the year ended on {day_text(year_end)}. "
            "Check the filing date. Nothing was changed.")


def _judged_filing_date(filing: dict, raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(the date to store, None) for a stated filing date that is acceptable, (None, None) for none stated, or (None, the sentence).

    A real date, not in the future (IST): free text reached the DATE column and came back as "Unable to complete MCA operation" with
    no reason, and a day ahead was stored on the filing while the calendar refused it (POST-A-290). `clean_filed_date` is the rule the
    ITR acknowledgement and the GST status door apply; the year-end floor is `_filed_before_the_year_it_declares_ended`."""
    if not raw:
        return None, None
    try:
        day = clean_filed_date(raw, "The filing date")
    except ValueError as refusal:
        return None, f"{refusal} Nothing was changed."
    too_early = _filed_before_the_year_it_declares_ended(filing, day)
    return (None, too_early) if too_early else (day, None)


def _status_updates(body: "UpdateFilingStatusRequest", filing_date: Optional[str]) -> dict:
    """The columns a status change writes. Real column is filed_date (migration 012); the request field keeps the frontend's
    "filing_date" name, mapped here."""
    updates: dict = {"status": body.status}
    if body.srn:
        updates["srn"] = body.srn
    if filing_date:
        updates["filed_date"] = filing_date
    if body.acknowledgement_url:
        updates["acknowledgement_url"] = body.acknowledgement_url
    return updates


@router.patch("/filings/{filing_id}/status")
def update_filing_status(
    filing_id: str,
    body: UpdateFilingStatusRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """
    Update MCA filing status: not_started → in_progress → filed.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to MCA21.
    """
    try:
        firm_id = current_user["firm_id"]
        allowed = {"not_started", "in_progress", "filed", "overdue"}
        if body.status not in allowed:
            raise HTTPException(status_code=422, detail=f"Invalid status. Allowed: {allowed}")

        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        if body.status == "filed" and not body.ca_approved:
            raise HTTPException(status_code=422, detail="Explicit ca_approved=true required for filed status. CA must confirm.")

        # # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        # Companies Act §92/137/139: Only Manager+ can mark filing as filed.
        # PER PERSON (`can_user`), not per role: migration 493 asks the database the same pair through
        # `my_permission`, so a Partner's grid decision has to be the answer in both places.
        if body.status == "filed":
            if not can_user(current_user, "mca", "approve"):
                raise HTTPException(status_code=403, detail="Only someone who may approve MCA filings can mark filings as filed")

        # Read first: marking a filing "filed" writes the MCA21 SRN and
        # acknowledgement onto it (Companies Act §92/§137/§139).
        existing = _load_or_none(current_user, "mca_filings", _MOCK_FILINGS, filing_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Filing not found")
        filing_date, refusal = _judged_filing_date(existing, body.filing_date)
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)
        updates = _status_updates(body, filing_date)
        # A filing recorded as filed is reopened or rewritten only by someone who may approve MCA filings
        # (migration 493 says the same to the database), whatever status it is being moved to.
        if existing.get("status") == "filed" and not can_user(current_user, "mca", "approve"):
            raise HTTPException(status_code=403, detail="This filing is recorded as filed, so only someone who may approve MCA filings can change or reopen it.")

        if _USE_MOCK:
            _MOCK_FILINGS[filing_id].update(updates)
            rec = _MOCK_FILINGS[filing_id]
        else:
            # The privileged client (POST-A-442), naming the firm and the client: the route asked `mca:write`, `mca:approve` for a
            # filed filing and the client (`_load_or_none`), which is what migration 493's policies asked of a signed-in write. A legacy
            # row can carry no client (the base column is nullable), and `.eq("client_id", None)` is not a null test to PostgREST.
            from core.supabase_client import get_supabase
            from core.db_provider import privileged_for
            db = privileged_for(get_supabase())
            if existing.get("client_id"):
                rows = (db.table("mca_filings").update(updates).eq("id", filing_id).eq("firm_id", firm_id)
                        .eq("client_id", existing["client_id"]).execute().data)
            else:
                rows = (db.table("mca_filings").update(updates).eq("id", filing_id).eq("firm_id", firm_id)
                        .is_("client_id", "null").execute().data)
            if not rows:
                # A refused UPDATE affects zero rows without an error; reading that as success would tell the CA a
                # filing was recorded when the database declined to move it.
                raise HTTPException(status_code=409, detail="The filing was not changed. Check that you may approve MCA filings.")
            rec = rows[0]

        log_event(firm_id, "mca_filing", filing_id, "status_change",
                  actor_id=current_user.get("auth_user_id"), new_data=updates)
        if body.status == "filed":
            timeline_service.log_timeline_event(
                client_id=rec.get("client_id", ""), firm_id=firm_id,
                financial_year=rec.get("financial_year", ""), category="mca",
                event_type="mca_filing_done",
                title=f"MCA {rec.get('form_type', '')} filed — SRN: {body.srn or 'N/A'}",
            )
            return api_response(True, _answered_with_the_obligation(current_user, rec))
        return api_response(True, rec)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "record the filing's status")


@router.get("/filings/{filing_id}")
def get_filing(filing_id: str, current_user: dict = Depends(rbac("mca", "read"))):
    """Get MCA filing details."""
    try:
        rec = _load_or_none(current_user, "mca_filings", _MOCK_FILINGS, filing_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Filing not found")
        return api_response(True, rec)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the filing")


@router.put("/filings/{filing_id}/complete")
def complete_filing(
    filing_id: str,
    body: UpdateFilingStatusRequest,
    current_user: dict = Depends(rbac("mca", "write")),
):
    """
    Mark a filing as complete with SRN and acknowledgement.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to MCA21 or any government portal.
    Companies Act §92/137/139/165: CA must explicitly confirm before marking filed.
    """
    # # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    body_with_filed = UpdateFilingStatusRequest(
        status="filed",
        ca_approved=body.ca_approved,
        srn=body.srn,
        filing_date=body.filing_date or ist_today().isoformat(),
        acknowledgement_url=body.acknowledgement_url,
    )
    return update_filing_status(filing_id, body_with_filed, current_user)


@router.get("/calendar/firm")
def mca_calendar_firmwide(current_user: dict = Depends(rbac("mca", "read"))):
    """Every MCA annual deadline across the caller's clients, from the REAL AGM.

    WHY THIS EXISTS (D1)

    apps/web/app/calendar/page.tsx built fourteen deadlines in the browser, and
    the three MCA ones were the worst of them: it assumed an AGM on
    **30 September for every client**, then counted the offsets inclusively and
    got both dates a day early — AOC-4 on 29 October where §137 gives 30, MGT-7
    on 28 November where §92 gives 29.

    Two mistakes, and the second is the serious one. A day early is merely
    wrong; a FABRICATED AGM date is wrong for every company whose AGM was not on
    30 September, which is most of them once a year-end differs or an extension
    is granted — and a CA reading a firm-wide calendar has no way to tell which
    rows were computed and which were assumed.

    `mca_companies.last_agm_date` has held the real date since migration 038,
    whose own comment says "AGM date drives AOC-4/MGT-7 deadline". The browser
    copy never read it.

    A COMPANY WITH NO AGM DATE RECORDED IS NAMED, NOT DEFAULTED. That is the
    whole point: 30 September is a plausible guess and a plausible guess on a
    statutory deadline is how a filing is missed. The caller gets the company
    back in `without_agm_date` and can record it.

    Scoped to the caller's clients, not the firm's: "all clients" is right only
    for a Partner (core.authz._FIRMWIDE_ROLES).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to MCA21.
    """
    firm_id = current_user["firm_id"]
    allowed = effective_client_ids(current_user)

    if _USE_MOCK:
        rows = list(_MOCK_COMPANIES.values())
    else:
        from core.supabase_client import get_supabase
        q = (get_supabase().table("mca_companies")
             .select("id, client_id, cin, company_name, company_category, last_agm_date, is_active")
             .eq("firm_id", firm_id))
        # An EMPTY set means no clients, never "no filter".
        if allowed is not None:
            if not allowed:
                return api_response(True, {"deadlines": [], "without_agm_date": []})
            q = q.in_("client_id", sorted(allowed))
        rows = q.execute().data or []

    if allowed is not None:
        rows = [r for r in rows if r.get("client_id") in allowed]
    rows = [r for r in rows if r.get("is_active", True)]

    deadlines: list[dict] = []
    without: list[dict] = []
    for c in rows:
        agm = c.get("last_agm_date")
        if not agm:
            without.append({
                "client_id": c.get("client_id"),
                "cin": c.get("cin"),
                "company_name": c.get("company_name"),
                "what_it_means": (
                    "No AGM date is recorded, and ADT-1, AOC-4 and MGT-7 are all "
                    "counted from it — so these deadlines cannot be computed for "
                    "this company. Record the AGM date on the company in the "
                    "client's MCA tab rather than assuming one."),
            })
            continue
        try:
            agm_dt = date.fromisoformat(str(agm)[:10])
        except ValueError:
            without.append({
                "client_id": c.get("client_id"),
                "cin": c.get("cin"),
                "company_name": c.get("company_name"),
                "what_it_means": f"The recorded AGM date {agm!r} is not a date.",
            })
            continue
        opc = c.get("company_category") == "OPC"
        counted_from = "member's resolution" if opc else "AGM"
        for form, section in (("ADT-1", "§139"), ("AOC-4", "§137"), ("MGT-7", "§92")):
            if opc and form == "AOC-4":
                # Counted from the close of the year, not from the member's resolution (s.137(1), third proviso; POST-A-734). The
                # resolution still says which year: one dated January to March names none, so no date is given for it.
                adopts = financial_year_of_agm(agm_dt)
                if adopts is None:
                    without.append({
                        "client_id": c.get("client_id"), "cin": c.get("cin"), "company_name": c.get("company_name"),
                        "what_it_means": (
                            f"The member's resolution recorded, {day_text(agm_dt)}, does not say which year's accounts it adopts, so "
                            "AOC-4 is not dated: a One Person Company files it within 180 days of the close of the year."),
                    })
                    continue
                deadlines.append({
                    "client_id": c.get("client_id"), "company_name": c.get("company_name"), "cin": c.get("cin"), "form_type": form,
                    "agm_date": agm_dt.isoformat(),
                    "due_date": opc_financial_statements(fy_end_year(adopts)).isoformat(),
                    "description": (f"Companies Act 2013 §137(1), third proviso — AOC-4 of a One Person Company, "
                                    f"{OPC_FINANCIAL_STATEMENTS_DAYS} days from the close of FY {adopts}"),
                })
                continue
            deadlines.append({
                "client_id": c.get("client_id"),
                "company_name": c.get("company_name"),
                "cin": c.get("cin"),
                "form_type": form,
                "agm_date": agm_dt.isoformat(),
                "due_date": mca_for_agm(agm_dt, form).isoformat(),
                "description": f"Companies Act 2013 {section} — {form}, "
                               f"{counted_from} + {MCA_AGM_OFFSET_DAYS[form]} days",
            })

    deadlines.sort(key=lambda d: (d["due_date"], d["company_name"] or "", d["form_type"]))
    return api_response(True, {
        "deadlines": deadlines,
        # Reported beside the answer, never folded into it — the same shape the
        # payroll run uses for statutory_gaps.
        "without_agm_date": without,
    })


@router.get("/calendar")
def mca_calendar(
    client_id: str = Query(...),
    agm_date: str = Query(..., description="AGM date in YYYY-MM-DD format"),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """
    Generate upcoming MCA deadlines based on AGM date.
    Companies Act 2013:
      §92  — MGT-7: AGM + 60 days
      §137 — AOC-4: AGM + 30 days (a One Person Company: 180 days from the close of the year)
      §139 — ADT-1: AGM + 15 days

    Returns filing calendar with form, due date, days remaining, and status.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to MCA21.
    """
    # The arithmetic here needs no database — but the caller is asking for a
    # named client's statutory calendar, and the id is echoed through the
    # response. Guarded on the same reasoning as the TDS /compute pair: the
    # field is required by the signature, so an exemption would be true today
    # and silently false the first time somebody reads stored data here.
    assert_client_access(current_user, client_id)
    try:
        try:
            # The shared rule (POST-A-380): a real day, its canonical form kept, refused in the shared sentence (POST-A-033).
            agm_date = a_real_date(agm_date, "agm_date")
            agm_dt = date.fromisoformat(agm_date)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        today = ist_today()

        # Companies Act §92/137/139 — deadline computation from AGM date.
        # R3.1: offsets sourced from compliance_engine.MCA_AGM_OFFSET_DAYS,
        # the same constants services/compliance_obligation_service.py's
        # _roc_obligations uses — previously hardcoded independently here.
        annual_forms: list[dict[str, Any]] = [
            {
                "form_type": "ADT-1",
                "description": "Auditor Appointment — Companies Act 2013 §139",
                "due_date": mca_for_agm(agm_dt, "ADT-1").isoformat(),
                "days_from_agm": 15,
            },
            {
                "form_type": "AOC-4",
                "description": "Financial Statements — Companies Act 2013 §137",
                "due_date": mca_for_agm(agm_dt, "AOC-4").isoformat(),
                "days_from_agm": 30,
            },
            {
                "form_type": "MGT-7",
                "description": "Annual Return — Companies Act 2013 §92",
                "due_date": mca_for_agm(agm_dt, "MGT-7").isoformat(),
                "days_from_agm": 60,
            },
        ]
        # A client whose companies are all One Person Companies: AOC-4 is counted from the close of the year its member's resolution
        # adopts (s.137(1), third proviso; POST-A-734), and is left out where the resolution names no year.
        has_opc, has_other = company_kinds_for(client_id, current_user["firm_id"])
        if has_opc and not has_other:
            adopts = financial_year_of_agm(agm_dt)
            annual_forms = [f for f in annual_forms if f["form_type"] != "AOC-4"] + ([{
                "form_type": "AOC-4",
                "description": "Financial Statements of a One Person Company — Companies Act 2013 §137(1), third proviso",
                "due_date": opc_financial_statements(fy_end_year(adopts)).isoformat(),
                "days_from_agm": None,
            }] if adopts else [])
            annual_forms.sort(key=lambda f: f["due_date"])

        # Enrich with days_remaining and status
        calendar = []
        for entry in annual_forms:
            due_dt = date.fromisoformat(entry["due_date"])
            days_remaining = (due_dt - today).days
            status = "overdue" if days_remaining < 0 else ("due_soon" if days_remaining <= 30 else "upcoming")
            calendar.append({
                **entry,
                "client_id": client_id,
                "agm_date": agm_date,
                "days_remaining": days_remaining,
                "status": status,
            })

        return api_response(True, {
            "agm_date": agm_date,
            "client_id": client_id,
            "calendar": calendar,
        })
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("mca_calendar error")
        raise HTTPException(status_code=500, detail="Unable to compute MCA calendar. Please try again.") from exc


@router.get("/filing-history")
def filing_history(
    client_id: str = Query(...),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("mca", "read")),
):
    """List filed MCA records with SRN and acknowledgement."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            rows = [f for f in _MOCK_FILINGS.values()
                    if f["client_id"] == client_id and f.get("status") == "filed"]
            rows = rows[offset:offset + limit]
        else:
            from core.supabase_client import get_supabase
            rows = get_supabase().table("mca_filings").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "filed").range(offset, offset + limit - 1).execute().data or []
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        return _could_not(e, "read the filing history")

"""One return for every client, with where each stands (POST-B-328). Reads, and a pasted list of reference numbers read against them.

NOTHING HERE CHANGES A RETURN. A return is prepared, approved and recorded as filed through its own module's door, one return per request: `/api/gst-workspace`, `/api/tds-workspace`
and `/api/mca-workspace`. A door here that took several would be the batch filing this product does not have.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.exceptions import ValidationError
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel
from models.gst_period import PeriodMMYYYY
from services import returns_desk_service as desk

router = APIRouter(prefix="/api/returns-desk", tags=["returns-desk"])

GstForm = Literal["gstr1", "gstr3b"]
Quarter = Literal["Q1", "Q2", "Q3", "Q4"]
_NO_BOOKS = "This needs the live books, which could not be reached just now."


class _Asked:
    """The part of a page a screen asks for."""

    def __init__(self, state: Optional[str] = Query(None, max_length=20, description="Only the returns in this state"),
                 search: Optional[str] = Query(None, max_length=100, description="Only the rows holding these words: a client's name, a registration number"),
                 limit: int = Query(desk.DEFAULT_PAGE, ge=1, le=desk.MAX_PAGE), offset: int = Query(0, ge=0)):
        self.kwargs = {"state": state, "search": search, "limit": limit, "offset": offset}


def _answered(ask):
    try:
        return api_response(True, ask(db_provider.service_db_or_503(_NO_BOOKS)))
    except ValidationError as refusal:
        raise HTTPException(422, detail=refusal.message) from None


@router.get("/gst")
def gst_returns(form: Annotated[GstForm, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)], asked: _Asked = Depends(),
                current_user: dict = Depends(rbac("gst", "read"))):
    """GSTR-1 or GSTR-3B of one month, a row for each registration of each client that files it."""
    return _answered(lambda db: desk.gst(db, current_user, form, period, **asked.kwargs))


@router.get("/tds")
def tds_statements(financial_year: Annotated[FYLabel, Query(...)], quarter: Annotated[Quarter, Query(...)], asked: _Asked = Depends(),
                   current_user: dict = Depends(rbac("tds", "read"))):
    """The TDS and TCS statements of one quarter, a row for each statement a client owes, has saved or has deducted tax for."""
    return _answered(lambda db: desk.tds(db, current_user, financial_year, quarter, **asked.kwargs))


@router.get("/mca")
def company_forms(financial_year: Annotated[FYLabel, Query(...)], asked: _Asked = Depends(), current_user: dict = Depends(rbac("mca", "read"))):
    """The yearly forms of the clients' companies and LLPs for one financial year."""
    return _answered(lambda db: desk.mca_forms(db, current_user, financial_year, **asked.kwargs))


class _Pasted(BaseModel):
    text: str = Field(..., min_length=1, max_length=200_000)


class GstReferencesIn(_Pasted):
    form: GstForm
    period: PeriodMMYYYY


class TdsReferencesIn(_Pasted):
    financial_year: FYLabel
    quarter: Quarter


class McaReferencesIn(_Pasted):
    financial_year: FYLabel


@router.post("/gst/references")
def read_gst_references(req: GstReferencesIn, current_user: dict = Depends(rbac("gst", "read"))):
    """What each line of a pasted list would record: which return, which acknowledgement number, which day. Records nothing."""
    return _answered(lambda db: desk.references(desk.gst_rows(db, current_user, req.form, req.period)[0], req.text))


@router.post("/tds/references")
def read_tds_references(req: TdsReferencesIn, current_user: dict = Depends(rbac("tds", "read"))):
    """The same for a quarter's statements and their token numbers. Records nothing."""
    return _answered(lambda db: desk.references(desk.tds_rows(db, current_user, req.financial_year, req.quarter)[0], req.text))


@router.post("/mca/references")
def read_mca_references(req: McaReferencesIn, current_user: dict = Depends(rbac("mca", "read"))):
    """The same for a year's company forms and their service request numbers. Records nothing."""
    return _answered(lambda db: desk.references(desk.mca_rows(db, current_user, req.financial_year)[0], req.text))

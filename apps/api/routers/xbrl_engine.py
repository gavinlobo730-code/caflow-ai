"""
A company's XBRL file: made from its year-end statements, checked, and downloaded for the CA to use (Companies Act 2013, s.137 and Schedule III).

# CA REVIEW REQUIRED — DO NOT AUTO-FILE XBRL to MCA portal
#
# TODO(compliance): docs/compliance/04-mca-epfo-esic.md
#   MCA has NO filing API and no programme to join — unlike GST, there is
#   nothing here that could be bought or applied for. But the XBRL instance
#   document is the one genuinely machine-facing artefact in the whole MCA /
#   EPFO / ESIC landscape: MCA publishes taxonomies and Business Rules, ships a
#   validator, and addresses software vendors directly about schema URLs.
#
#   The names are MCA's 2016 taxonomy's, read from its own files. What is still
#   open is one file run through MCA's Windows tool, which is what promotes the
#   version to verified (domain/income_tax/xbrl_taxonomy, ledger POST-C-910).
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from core.authz import assert_client_access, can_access_client
from core.permissions import rbac
from domain.income_tax.xbrl_taxonomy import DEFAULT_TAXONOMY, UnknownTaxonomy, taxonomy_for
from models.common import api_response
from models.fy import FYLabel
from services import xbrl_class_service
from services import xbrl_package_service as xbrl
from services.audit_service import audited
from services.timeline_service import timeline_service

router = APIRouter(prefix="/api/xbrl", tags=["xbrl_engine"])

Paise = Annotated[int, Field(ge=0, le=10**17)]


class CreatePackageRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    taxonomy_version: str = DEFAULT_TAXONOMY
    year_end_engagement_id: Optional[str] = None

    @field_validator("taxonomy_version")
    @classmethod
    def _a_taxonomy_this_product_holds(cls, value: str) -> str:
        """Refused at the door (a 422 naming the versions held) and stored under its canonical name."""
        return taxonomy_for(value).version


class StatedFigure(BaseModel):
    """What the CA states for one question, in paise. A year left out is not stated."""
    current: Optional[Paise] = None
    previous: Optional[Paise] = None


class AnswersRequest(BaseModel):
    answers: dict[str, StatedFigure]


#: The names held are for Schedule III Division I (`domain/income_tax/xbrl_taxonomy`), so an Ind AS company's figures have none here.
NO_IND_AS_TAGS = ("This company is recorded as following Ind AS for this year, and the MCA names held here are for the Accounting Standards "
                  "statements (Schedule III, Division I). A package made with them would be wrong, so none is made. Prepare this year's XBRL "
                  "from the Division II statements in MCA's own Ind AS taxonomy.")


def _refuse_where_the_tags_are_not_the_companys(firm_id: str, client_id: str, financial_year: str) -> None:
    from services import ind_as_service
    framework = ind_as_service.for_return(firm_id, client_id, financial_year)
    if framework and framework["applies"]:
        raise HTTPException(422, detail=NO_IND_AS_TAGS)


class FilingClassIn(BaseModel):
    """What the CA says of the facts no ledger holds. One left out is "nobody has said"."""
    client_id: str
    financial_year: FYLabel
    listed_or_subsidiary: Optional[bool] = None
    business: Optional[Literal["nbfc", "housing_finance", "banking", "insurance", "none"]] = None
    ind_as_by_choice: Optional[bool] = None


@router.get("/filing-class")
def read_filing_class(
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("year_end", "read")),
):
    """Whether this company files Form AOC-4 XBRL for the year, by which limb of the rule, and what is still not known (POST-B-256)."""
    from core import db_provider
    assert_client_access(current_user, client_id)
    return api_response(True, xbrl_class_service.filing_class_of(db_provider.service_db(), firm_id=current_user["firm_id"], client_id=client_id, financial_year=financial_year))


@router.put("/filing-class")
def record_filing_class(
    req: FilingClassIn,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Keep what the CA says of the company, and answer with what the rule then gives."""
    from core import db_provider
    assert_client_access(current_user, req.client_id)
    return api_response(True, xbrl_class_service.record_filing_class(
        db_provider.service_db(), firm_id=current_user["firm_id"], client_id=req.client_id, financial_year=req.financial_year,
        answers=req.model_dump(include={"listed_or_subsidiary", "business", "ind_as_by_choice"}), user=current_user))


@router.post("/packages")
@audited("xbrl_package", "create")
def create_package(
    req: CreatePackageRequest,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """A package for one client and year, with the figures of its year-end statements."""
    assert_client_access(current_user, req.client_id)
    # `xbrl_packages.year_end_engagement_id` is a global foreign key (POST-A-353).
    from core import db_provider
    from services import named_row_ownership
    named_row_ownership.year_end_engagement_is_the_clients(
        db_provider.request_db_or_none(), current_user["firm_id"], req.client_id, req.year_end_engagement_id)
    _refuse_where_the_tags_are_not_the_companys(current_user["firm_id"], req.client_id, req.financial_year)
    return api_response(True, xbrl.create(
        firm_id=current_user["firm_id"], client_id=req.client_id, financial_year=req.financial_year, created_by=current_user["id"],
        year_end_engagement_id=req.year_end_engagement_id, taxonomy_version=req.taxonomy_version))


@router.get("/packages")
def list_packages(
    client_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    assert_client_access(current_user, client_id)
    return api_response(True, xbrl.packages(current_user["firm_id"], client_id))


def _assert_package_scope(current_user: dict, package_id: str) -> dict:
    """The package, once the caller may reach its client. ONE fixed message covers missing and hidden alike."""
    package = xbrl.find(current_user["firm_id"], package_id)
    if not package or not can_access_client(current_user, package.get("client_id")):
        raise HTTPException(404, detail=xbrl.NOT_FOUND)
    try:
        taxonomy_for(package.get("taxonomy_version"))
    except UnknownTaxonomy as exc:
        raise HTTPException(422, detail=str(exc)) from None
    return package


@router.get("/packages/{package_id}")
def read_package(
    package_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    """One package: its lines for both years, what is asked, and what the last check found."""
    return api_response(True, xbrl.view(_assert_package_scope(current_user, package_id)))


@router.put("/packages/{package_id}/data")
@audited("xbrl_package", "update")
def update_package_data(
    package_id: str,
    req: AnswersRequest,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """What the CA states because the books do not hold it. The figures themselves are the books' and are not typed over."""
    package = _assert_package_scope(current_user, package_id)
    return api_response(True, xbrl.answer(package, {k: v.model_dump() for k, v in req.answers.items()}))


@router.post("/packages/{package_id}/validate")
@audited("xbrl_package", "validate")
def validate_package(
    package_id: str,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Read the books again and say what the file lacks and what is wrong. This product's own check, never MCA's."""
    package = _assert_package_scope(current_user, package_id)
    result = xbrl.check(package)
    if result["may_make_file"]:
        timeline_service.log(
            client_id=package["client_id"],
            firm_id=current_user["firm_id"],
            category="tax",
            title="XBRL package checked",
            description=f"The XBRL package for FY {package['financial_year']} passed the product's own check",
            severity="success",
            entity_type="xbrl_package",
            entity_id=package_id,
        )
    return api_response(True, result)


@router.post("/packages/{package_id}/generate-xml")
@audited("xbrl_package", "generate")
def generate_xml(
    package_id: str,
    current_user: dict = Depends(rbac("year_end", "approve")),
):
    """
    The XBRL file of a package that has passed the check, for the CA to download.
    # CA REVIEW REQUIRED — DO NOT AUTO-FILE to MCA portal
    """
    package = _assert_package_scope(current_user, package_id)
    # A package made before the company's standards were recorded does not become a file afterwards.
    _refuse_where_the_tags_are_not_the_companys(current_user["firm_id"], str(package["client_id"]), str(package.get("financial_year") or ""))
    return api_response(True, xbrl.make_file(package))


@router.post("/packages/{package_id}/review")
@audited("xbrl_package", "review")
def review_package(
    package_id: str,
    current_user: dict = Depends(rbac("year_end", "approve")),
):
    """Mark a package that has passed the check as read by a partner."""
    package = _assert_package_scope(current_user, package_id)
    result = xbrl.review(package, current_user["id"])
    timeline_service.log(
        client_id=package["client_id"],
        firm_id=current_user["firm_id"],
        category="tax",
        title="XBRL package reviewed",
        description="XBRL package reviewed by partner",
        severity="success",
        entity_type="xbrl_package",
        entity_id=package_id,
    )
    return api_response(True, result)

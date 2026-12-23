"""
XBRL Generation Engine — MCA taxonomy mapping, validation, XML generation.
Companies Act 2013, Schedule III. MCA XBRL taxonomy MCA_2023.

# CA REVIEW REQUIRED — DO NOT AUTO-FILE XBRL to MCA portal
#
# TODO(compliance): docs/compliance/04-mca-epfo-esic.md
#   MCA has NO filing API and no programme to join — unlike GST, there is
#   nothing here that could be bought or applied for. But the XBRL instance
#   document is the one genuinely machine-facing artefact in the whole MCA /
#   EPFO / ESIC landscape: MCA publishes taxonomies and Business Rules, ships a
#   validator, and addresses software vendors directly about schema URLs.
#   So this rail is right, and the leverage is here.
#
#   The taxonomy/schema URL MOVES with the validation tool version, and MCA's
#   own vendor note exists because of it. It is versioned the way the rate
#   registries are (domain/income_tax/xbrl_taxonomy: a registry and a
#   LATEST_VERIFIED marker), and the hand-download step that would promote a
#   version to verified is still open: it cannot be inferred, somebody
#   downloads it.
"""
from __future__ import annotations
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from core.permissions import rbac
from services.audit_service import audited
from core.authz import assert_client_access, can_access_client
from models.common import api_response
from services.timeline_service import timeline_service
from models.fy import FYLabel
from domain.income_tax.xbrl_taxonomy import (
    DEFAULT_TAXONOMY, UnknownTaxonomy, taxonomy_for, taxonomy_notice,
)

router = APIRouter(prefix="/api/xbrl", tags=["xbrl_engine"])
_logger = logging.getLogger("caflow.xbrl.router")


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


class UpdatePackageDataRequest(BaseModel):
    balance_sheet_json: Optional[dict] = None
    pnl_json: Optional[dict] = None
    notes_json: Optional[dict] = None


class GenerateXMLRequest(BaseModel):
    client_name: str
    cin: str  # Corporate Identification Number


#: The tags held are for Schedule III Division I (`domain/income_tax/xbrl_taxonomy`), so an Ind AS company's figures have none here.
NO_IND_AS_TAGS = ("This company is recorded as following Ind AS for this year, and the MCA tags held here are for the Accounting Standards "
                  "statements (Schedule III, Division I). A package made with them would be wrong, so none is made. Prepare this year's XBRL "
                  "from the Division II statements in MCA's own Ind AS taxonomy.")


def _refuse_where_the_tags_are_not_the_companys(firm_id: str, client_id: str, financial_year: str) -> None:
    from services import ind_as_service
    framework = ind_as_service.for_return(firm_id, client_id, financial_year)
    if framework and framework["applies"]:
        raise HTTPException(422, detail=NO_IND_AS_TAGS)


@router.post("/packages")
@audited("xbrl_package", "create")
def create_package(
    req: CreatePackageRequest,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Create XBRL package for a client financial year."""
    assert_client_access(current_user, req.client_id)
    # `xbrl_packages.year_end_engagement_id` is a global foreign key (POST-A-353).
    from core import db_provider
    from services import named_row_ownership
    named_row_ownership.year_end_engagement_is_the_clients(
        db_provider.request_db_or_none(), current_user["firm_id"], req.client_id, req.year_end_engagement_id)
    _refuse_where_the_tags_are_not_the_companys(current_user["firm_id"], req.client_id, req.financial_year)
    from domain.income_tax.xbrl_service import create_xbrl_package
    try:
        pkg = create_xbrl_package(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            financial_year=req.financial_year,
            created_by=current_user["id"],
            year_end_engagement_id=req.year_end_engagement_id,
            taxonomy_version=req.taxonomy_version,
        )
        return api_response(True, pkg)
    except UnknownTaxonomy as e:
        raise HTTPException(422, detail=str(e)) from None
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.get("/packages")
def list_packages(
    client_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    assert_client_access(current_user, client_id)
    from domain.income_tax.xbrl_service import list_xbrl_packages
    return api_response(True, list_xbrl_packages(current_user["firm_id"], client_id))


def _assert_package_scope(current_user: dict, package_id: str) -> dict:
    """Resolve an XBRL package and check the caller may reach its client.

    xbrl_packages.client_id is NOT NULL (migration 156) — every package
    belongs to exactly one client. ONE fixed message covers missing and
    hidden alike (year_end.py's `_assert_engagement_scope` shape), in both
    mock and live mode.
    """
    from domain.income_tax.xbrl_service import _USE_MOCK, _MOCK_PACKAGES, _supabase
    if _USE_MOCK:
        pkg = _MOCK_PACKAGES.get(package_id)
    else:
        res = (_supabase().table("xbrl_packages").select("id, client_id, taxonomy_version, financial_year")
               .eq("id", package_id).eq("firm_id", current_user["firm_id"])
               .limit(1).execute())
        pkg = (res.data or [None])[0]
    if not pkg or not can_access_client(current_user, pkg.get("client_id")):
        raise HTTPException(404, detail="XBRL package not found.")
    return pkg


@router.put("/packages/{package_id}/data")
@audited("xbrl_package", "update")
def update_package_data(
    package_id: str,
    req: UpdatePackageDataRequest,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Update Schedule III data in XBRL package. Amounts must be in integer paise."""
    _assert_package_scope(current_user, package_id)
    from domain.income_tax.xbrl_service import update_xbrl_data
    try:
        result = update_xbrl_data(
            firm_id=current_user["firm_id"],
            package_id=package_id,
            balance_sheet_json=req.balance_sheet_json,
            pnl_json=req.pnl_json,
            notes_json=req.notes_json,
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/packages/{package_id}/validate")
@audited("xbrl_package", "validate")
def validate_package(
    package_id: str,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """
    Validate XBRL package against MCA taxonomy.
    Checks mandatory tags, data types, and balancing equations.
    """
    pkg = _assert_package_scope(current_user, package_id)
    from domain.income_tax.xbrl_service import validate_xbrl_package
    try:
        result = validate_xbrl_package(current_user["firm_id"], package_id)
        has_errors = bool(result.get("validation_errors") or result.get("missing_tags"))
        if not has_errors:
            # Was `action=..., metadata=...` — parameters log() does not have —
            # so a CLEAN package raised TypeError here and came back as a 500,
            # i.e. only a package WITH errors could be validated. The client is
            # the scope-checked package's (NOT NULL, migration 156), and firm_id
            # is passed because client_timeline_events.firm_id is NOT NULL.
            timeline_service.log(
                client_id=pkg["client_id"],
                firm_id=current_user["firm_id"],
                category="tax",
                title="XBRL package validated",
                description=f"XBRL package validated for FY {result.get('financial_year')}",
                severity="success",
                entity_type="xbrl_package",
                entity_id=package_id,
            )
        return api_response(True, result)
    except UnknownTaxonomy as e:
        raise HTTPException(422, detail=str(e)) from None
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/packages/{package_id}/generate-xml")
@audited("xbrl_package", "generate")
def generate_xml(
    package_id: str,
    req: GenerateXMLRequest,
    current_user: dict = Depends(rbac("year_end", "approve")),
):
    """
    Generate XBRL XML from validated package.
    # CA REVIEW REQUIRED — DO NOT AUTO-FILE to MCA portal
    """
    pkg = _assert_package_scope(current_user, package_id)
    # A package made before the company's standards were recorded does not become a file afterwards.
    _refuse_where_the_tags_are_not_the_companys(current_user["firm_id"], str(pkg["client_id"]), str(pkg.get("financial_year") or ""))
    from domain.income_tax.xbrl_service import generate_xbrl_xml
    try:
        xml = generate_xbrl_xml(
            firm_id=current_user["firm_id"],
            package_id=package_id,
            client_name=req.client_name,
            cin=req.cin,
        )
        return api_response(True, {
            "xbrl_xml": xml,
            "ca_review_required": True,
            "warning": "CA REVIEW REQUIRED — DO NOT AUTO-FILE to MCA portal",
            "taxonomy_notice": taxonomy_notice(pkg.get("taxonomy_version")),
        })
    except UnknownTaxonomy as e:
        raise HTTPException(422, detail=str(e)) from None
    except ValueError as e:
        raise HTTPException(400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/packages/{package_id}/review")
@audited("xbrl_package", "review")
def review_package(
    package_id: str,
    current_user: dict = Depends(rbac("year_end", "approve")),
):
    """Mark XBRL package as CA-reviewed."""
    pkg = _assert_package_scope(current_user, package_id)
    from domain.income_tax.xbrl_service import _supabase, _USE_MOCK, _MOCK_PACKAGES
    from datetime import datetime, timezone
    update = {
        "status": "reviewed",
        "reviewed_by": current_user["id"],
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if _USE_MOCK:
        if package_id in _MOCK_PACKAGES:
            _MOCK_PACKAGES[package_id].update(update)
        result = _MOCK_PACKAGES.get(package_id, {})
    else:
        sb = _supabase()
        res = sb.table("xbrl_packages").update(update).eq(
            "id", package_id
        ).eq("firm_id", current_user["firm_id"]).execute()
        result = res.data[0] if res.data else {}

    # Was `action=..., metadata=...`: the review had already been written by
    # the UPDATE above, and this line then raised TypeError, so every review
    # SUCCEEDED and was reported to the CA as a 500.
    timeline_service.log(
        client_id=pkg["client_id"],
        firm_id=current_user["firm_id"],
        category="tax",
        title="XBRL package reviewed",
        description="XBRL package reviewed by partner",
        severity="success",
        entity_type="xbrl_package",
        entity_id=package_id,
    )
    return api_response(True, result)


@router.get("/tag-mappings")
def get_tag_mappings(
    taxonomy_version: str = DEFAULT_TAXONOMY,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    """Get default Schedule III → XBRL tag mappings for the given taxonomy. A version this product does not hold is a 422."""
    from domain.income_tax.xbrl_service import get_default_tag_mappings
    try:
        taxonomy = taxonomy_for(taxonomy_version)
    except UnknownTaxonomy as e:
        raise HTTPException(422, detail=str(e)) from None
    return api_response(True, {
        "taxonomy_version": taxonomy.version,
        "verified": taxonomy.verified,
        "taxonomy_notice": taxonomy_notice(taxonomy.version),
        "mappings": get_default_tag_mappings(taxonomy.version),
    })

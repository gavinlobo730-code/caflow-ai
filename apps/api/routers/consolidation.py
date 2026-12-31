"""A group's own statements: its members, what is stated for each year, what is taken out between them, and the result (POST-B-191).

Thin surface over `services/consolidation`. Nothing here posts to a ledger or changes a client's own statements.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from core.query_day import query_day
from domain.consolidation.lines import the_lines
from models import consolidation_answers as said
from models.answers import a_file, answers
from models.common import api_response
from models.consolidation import AdjustmentIn, MemberIn, MemberYearIn
from models.fy import FYLabel
from services.consolidation import between, records, working
from services.consolidation.export import export_group

router = APIRouter(prefix="/api/consolidation", tags=["consolidation"])

_db = db_provider.request_db


@router.get("/members", responses=answers(said.GroupOf))
def list_group_members(client_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The subsidiaries and branches of a client, what is stated for each year of each, and what the forms are drawn from."""
    assert_client_access(current_user, client_id)
    db, firm_id = _db(), current_user["firm_id"]
    return api_response(True, {"members": records.members(db, firm_id, client_id), "years": list(records.years(db, firm_id, client_id).values()),
                               "lines": the_lines(), "currencies": records.currencies(db)})


@router.post("/members", responses=answers(said.GroupMember))
def add_group_member(data: MemberIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, data.client_id)
    return api_response(True, records.add_member(_db(), data=data, current_user=current_user))


@router.put("/members/{member_id}", responses=answers(said.GroupMember))
def change_group_member(member_id: str, data: MemberIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, data.client_id)
    return api_response(True, records.change_member(_db(), member_id=member_id, data=data, current_user=current_user))


@router.delete("/members/{member_id}", responses=answers(said.Removed))
def remove_group_member(member_id: str, client_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, client_id)
    return api_response(True, records.remove_member(_db(), member_id=member_id, client_id=client_id, current_user=current_user))


@router.put("/members/{member_id}/year", responses=answers(said.MemberYear))
def state_a_members_year(member_id: str, data: MemberYearIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """What is stated for one member for one year, whole."""
    assert_client_access(current_user, data.client_id)
    return api_response(True, records.state_a_year(_db(), member_id=member_id, data=data, current_user=current_user))


@router.get("/interest-at-control", responses=answers(said.InterestAtControl))
def interest_at_control(client_id: str, member_client_id: str, control_from: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """What a company whose books are kept here had as capital and reserves on the day before control began."""
    assert_client_access(current_user, client_id)
    return api_response(True, working.interest_on(_db(), client_id=client_id, member_client_id=member_client_id,
                                                  control_from=query_day(control_from, "control_from", required=True), current_user=current_user))


@router.get("/between", responses=answers(said.Between))
def what_is_between_the_companies(client_id: str, financial_year: Annotated[FYLabel, Query()], current_user: dict = Depends(rbac("accounting", "read"))):
    """What the companies of the group sold and owe each other, from both sides' books."""
    assert_client_access(current_user, client_id)
    return api_response(True, between.what_is_between(_db(), client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.post("/adjustments", responses=answers(said.GroupAdjustment))
def add_group_adjustment(data: AdjustmentIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, data.client_id)
    return api_response(True, records.add_adjustment(_db(), data=data, current_user=current_user))


@router.put("/adjustments/{adjustment_id}", responses=answers(said.GroupAdjustment))
def change_group_adjustment(adjustment_id: str, data: AdjustmentIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, data.client_id)
    return api_response(True, records.change_adjustment(_db(), adjustment_id=adjustment_id, data=data, current_user=current_user))


@router.delete("/adjustments/{adjustment_id}", responses=answers(said.Removed))
def remove_group_adjustment(adjustment_id: str, client_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, client_id)
    return api_response(True, records.remove_adjustment(_db(), adjustment_id=adjustment_id, client_id=client_id, current_user=current_user))


@router.get("/statements", responses=answers(said.GroupYear))
def group_statements(client_id: str, financial_year: Annotated[FYLabel, Query()], current_user: dict = Depends(rbac("accounting", "read"))):
    """The group's balance sheet and statement of profit and loss with a column for each member, or what is missing before there can be one."""
    assert_client_access(current_user, client_id)
    return api_response(True, working.for_the_year(_db(), client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.get("/statements/export", responses=a_file("application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
def export_group_statements(client_id: str, financial_year: Annotated[FYLabel, Query()], format: Literal["pdf", "xlsx"] = Query("xlsx"),
                            current_user: dict = Depends(rbac("accounting", "read"))):
    """The same working as a file, headed by the practice and the client."""
    assert_client_access(current_user, client_id)
    db = _db()
    out = export_group(db, working.for_the_year(db, client_id=client_id, financial_year=financial_year, current_user=current_user), format,
                       firm_id=current_user["firm_id"], client_id=client_id)
    return Response(content=out.content, media_type=out.media_type, headers={"Content-Disposition": f'attachment; filename="{out.filename}"'})

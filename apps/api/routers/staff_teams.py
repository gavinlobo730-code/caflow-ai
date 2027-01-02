"""The practice's teams (POST-B-043, migration 1001; the owner's decision of 1-12-2026).

    GET    /api/staff-teams                              the teams the caller may see (assignment:read)
    POST   /api/staff-teams                              make one (assignment:write)
    PUT    /api/staff-teams/{team_id}                    its name, its lead and who is in it, whole (assignment:write)
    DELETE /api/staff-teams/{team_id}                    end it (assignment:write)
    POST   /api/staff-teams/{team_id}/clients            give it, or one member of it, a client (assignment:delegate, and the lead or whoever may assign)
    DELETE /api/staff-teams/{team_id}/clients/{client}   take the client back (the same)

A client is given only by somebody who reaches it and may change it: `assert_client_access` asks both (`rbac` marks the caller as acting to change), so a
Manager who leads a team gives clients of their own list and not one they may only look at. Whether they lead THIS team is `services/staff_team_service`'s.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from models.iso_date import OptionalIsoDate
from models.said import fact
from services import named_row_ownership, staff_team_service

router = APIRouter(prefix="/api/staff-teams", tags=["staff-teams"])


class TeamBody(BaseModel):
    name: str = Field(max_length=200)
    #: The Manager or Partner who runs it; none is allowed.
    led_by: Optional[str] = None
    member_ids: list[str] = Field(default_factory=list, max_length=500)


class GiveBody(BaseModel):
    client_id: str
    #: 'read_only': to look at and change nothing in it, as on an assignment (POST-B-345).
    access: Literal["full", "read_only"] = fact("full")
    #: The last day, included; none is no end (migration 1000).
    ends_on: OptionalIsoDate = None
    #: One member of the team, where it is for them alone; left out, it is for the team.
    user_id: Optional[str] = None


@router.get("")
def list_teams(current_user: dict = Depends(rbac("assignment", "read"))):
    """The teams of the firm for whoever may assign clients, and for anybody else the ones they lead or are in. A client the caller does not have
    themselves is counted and not named."""
    return api_response(True, staff_team_service.teams_for(current_user["firm_id"], current_user))


@router.post("")
def create_team(body: TeamBody, current_user: dict = Depends(rbac("assignment", "write"))):
    return api_response(True, staff_team_service.make_team(current_user["firm_id"], body.name, body.led_by, body.member_ids, current_user))


@router.put("/{team_id}")
def replace_team(team_id: str, body: TeamBody, current_user: dict = Depends(rbac("assignment", "write"))):
    return api_response(True, staff_team_service.change_team(current_user["firm_id"], team_id, body.name, body.led_by, body.member_ids, current_user))


@router.delete("/{team_id}")
def delete_team(team_id: str, current_user: dict = Depends(rbac("assignment", "write"))):
    return api_response(True, staff_team_service.remove_team(current_user["firm_id"], team_id, current_user))


@router.post("/{team_id}/clients")
def give_team_a_client(team_id: str, body: GiveBody, current_user: dict = Depends(rbac("assignment", "delegate"))):
    assert_client_access(current_user, body.client_id, detail="Client not found")
    named_row_ownership.member_is_the_firms(db_provider.service_db(), current_user["firm_id"], body.user_id)
    return api_response(True, staff_team_service.give_client(current_user["firm_id"], team_id, body.client_id, body.access, body.ends_on, body.user_id, current_user))


@router.delete("/{team_id}/clients/{client_id}")
def take_a_client_back(team_id: str, client_id: str, user_id: Optional[str] = Query(None), current_user: dict = Depends(rbac("assignment", "delegate"))):
    assert_client_access(current_user, client_id, detail="Client not found")
    named_row_ownership.member_is_the_firms(db_provider.service_db(), current_user["firm_id"], user_id)
    return api_response(True, staff_team_service.take_client_back(current_user["firm_id"], team_id, client_id, user_id, current_user))

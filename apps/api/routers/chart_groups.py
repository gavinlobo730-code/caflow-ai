"""A client's own groups of accounts, and the trial balance, profit and loss and balance sheet added up by them (POST-B-189).

Thin surface over `services/chart_group_service.py`. A group changes no entry, no account and no statement the law sets.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from typing import Annotated, Any, Callable, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from core.query_day import query_day
from domain.reporting import chart_groups as rule
from models.common import api_response
from services import chart_group_service as svc
from services.audit_service import log_event
from services.reporting_engine import scoped_reporting_service

router = APIRouter(prefix="/api/chart-groups", tags=["chart-groups"])

_db = db_provider.request_db_or_none
Kind = Literal["Asset", "Liability", "Equity", "Revenue", "Expense"]


class ChartGroupIn(BaseModel):
    client_id: str
    name: str = Field(min_length=1, max_length=rule.NAME_MAX)
    kind: Kind
    #: None is a group at the top.
    parent_id: Optional[str] = None


class ChartGroupChangeIn(BaseModel):
    client_id: str
    name: str = Field(min_length=1, max_length=rule.NAME_MAX)
    parent_id: Optional[str] = None


class AccountsInGroupIn(BaseModel):
    client_id: str
    account_ids: list[str] = Field(min_length=1, max_length=2000)
    #: None takes them out of any group.
    group_id: Optional[str] = None


class HeadingsIn(BaseModel):
    client_id: str


def _done(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except svc.GroupNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except svc.NotPossible as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


def _said(current_user: dict, client_id: str, entity_id: str, action: str, *, old: Optional[dict] = None, new: Optional[dict] = None) -> None:
    log_event(current_user["firm_id"], "chart_group", entity_id, action, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), old_data=old, new_data=new,
              metadata={"client_id": client_id})


@router.get("")
def list_chart_groups(client_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The groups from the top down, and every account of the chart with the group it is in."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        return api_response(True, {"groups": [], "accounts": [], "kinds": rule.KIND_WORDS, "from_headings": 0})
    return api_response(True, svc.for_the_screen(db, current_user["firm_id"], client_id))


@router.post("")
def add_chart_group(body: ChartGroupIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"id": "mock"})
    made = _done(lambda: svc.add_a_group(db, firm_id=current_user["firm_id"], client_id=body.client_id, name=body.name, kind=body.kind, parent_id=body.parent_id, user_id=current_user.get("id")))
    _said(current_user, body.client_id, str(made["id"]), "create", new={"name": made["name"], "kind": body.kind, "parent_id": body.parent_id})
    return api_response(True, {"id": str(made["id"])})


@router.put("/accounts")
def put_accounts_in_a_group(body: AccountsInGroupIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Put accounts in a group, or take them out of any."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"accounts": len(body.account_ids)})
    n = _done(lambda: svc.put_accounts_in(db, firm_id=current_user["firm_id"], client_id=body.client_id, account_ids=body.account_ids, group_id=body.group_id, user_id=current_user.get("id")))
    _said(current_user, body.client_id, body.group_id or "none", "place_accounts", new={"account_ids": body.account_ids, "group_id": body.group_id})
    return api_response(True, {"accounts": n})


@router.post("/from-headings")
def start_from_the_charts_headings(body: HeadingsIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """A first set of groups from the headings the chart already carries. An account in a group is left there."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"groups": 0, "accounts": 0})
    made = _done(lambda: svc.start_from_the_headings(db, firm_id=current_user["firm_id"], client_id=body.client_id, user_id=current_user.get("id")))
    _said(current_user, body.client_id, "headings", "create", new=made)
    return api_response(True, made)


@router.get("/statement")
def read_statement_by_group(
    client_id: str,
    statement: Annotated[Literal["trial-balance", "profit-loss", "balance-sheet"], Query()],
    columns: Annotated[list[str], Query(description="start:end of each column, either side may be empty", max_length=svc.MOST_COLUMNS)],
    basis: Annotated[str, Query(pattern="^(accrual|cash)$")] = "accrual",
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The statement the reporting engine gives for these dates, as rows by group with each group's total."""
    assert_client_access(current_user, client_id)
    windows = [_window(c) for c in (columns[:1] if statement == svc.TRIAL_BALANCE else columns)]
    return api_response(True, svc.grouped_statement(scoped_reporting_service(current_user), _db(), firm_id=current_user["firm_id"], client_id=client_id, what=statement, windows=windows, basis=basis))


def _window(said: str) -> tuple[Optional[str], Optional[str]]:
    start, _colon, end = said.partition(":")
    return query_day(start or None, "columns"), query_day(end or None, "columns")


@router.put("/{group_id}")
def rename_or_move_a_chart_group(group_id: str, body: ChartGroupChangeIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"id": group_id})
    was, now = _done(lambda: svc.rename_or_move(db, firm_id=current_user["firm_id"], client_id=body.client_id, group_id=group_id, name=body.name, parent_id=body.parent_id, user_id=current_user.get("id")))
    _said(current_user, body.client_id, group_id, "update", old=was, new=now)
    return api_response(True, {"id": group_id})


@router.delete("/{group_id}")
def remove_a_chart_group(group_id: str, client_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Remove a group. What was in it goes to the group above it; no account and no entry is touched."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        return api_response(True, {"id": group_id})
    was = _done(lambda: svc.take_away_a_group(db, firm_id=current_user["firm_id"], client_id=client_id, group_id=group_id, user_id=current_user.get("id")))
    _said(current_user, client_id, group_id, "delete", old=was)
    return api_response(True, {"id": group_id})

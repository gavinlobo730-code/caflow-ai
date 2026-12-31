"""Cost centres — the master, and income and expenditure by department.

Thin surface over `services/cost_centre_service.py`, which fetches and writes
over `domain/accounting/cost_centre.py`. Nothing here decides that an asset
line is dropped or that the unallocated balance is its own row. Sub-centres,
shared costs, budgets and balance sheets (POST-B-182) are
`services/cost_centre_report_service.py` over `cost_centre_split.py`.

WHY IT IS ITS OWN ROUTER RATHER THAN PART OF /api/accounting
    `routers/accounting.py` is the LEDGER — the trial balance, the statements,
    the journal. A cost centre changes none of them, and mounting it there
    would put a management-reporting dimension beside the statutory engines
    and invite the next reader to add it to one. It is also what makes the
    guard below easy to state: a test asserts no return builder mentions the
    column at all.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from datetime import date
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from core.authz import assert_client_access
from core.permissions import rbac
from domain.accounting import cost_centre as rule
from models.calendar_month import MonthLabel
from models.common import api_response
from services.audit_service import log_event
from models.fy import FYLabel
from services import cost_centre_report_service as reports
from services import cost_centre_service as svc
from core import db_provider

router = APIRouter(prefix="/api/cost-centres", tags=["cost-centres"])


_db = db_provider.request_db_or_none


class CostCentreIn(BaseModel):
    client_id: str
    code: str = Field(..., max_length=rule.CODE_MAX)
    name: str
    description: Optional[str] = None
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        # The DOOR normalises and refuses, so `factory` and `FACTORY ` cannot
        # become two centres that look identical on every screen and split one
        # department's cost in two. The service normalises again, because a
        # caller reaching it another way must not be able to.
        problem = rule.problem_with_code(v)
        if problem:
            raise ValueError(problem)
        return rule.normalise_code(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        problem = rule.problem_with_name(v)
        if problem:
            raise ValueError(problem)
        return v.strip()


class CostCentreUpdateIn(BaseModel):
    """A PATCH. `None` means unchanged — a validator on the create door only is
    one PATCH from being none, so both carry the same rule."""
    code: Optional[str] = Field(None, max_length=rule.CODE_MAX)
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("code")
    @classmethod
    def _code(cls, v):
        if v is None:
            return v
        problem = rule.problem_with_code(v)
        if problem:
            raise ValueError(problem)
        return rule.normalise_code(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if v is None:
            return v
        problem = rule.problem_with_name(v)
        if problem:
            raise ValueError(problem)
        return v.strip()


@router.get("")
def list_cost_centres(
    client_id: str,
    include_retired: bool = False,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """This client's cost centres. Retired ones are excluded unless asked for.

    RETIRED, NEVER DELETED: posted lines point at them and migration 251 makes
    a posted line immutable, so closing a department does not un-spend last
    year's money. The master row stays and stops being offered — which is also
    why the FK is ON DELETE RESTRICT rather than CASCADE or SET NULL.
    """
    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, client_id)
    rows = svc.list_centres(_db(), firm_id, client_id, include_retired=include_retired)
    return api_response(True, {
        "cost_centres": rows,
        "a_dimension_not_a_ledger": rule.A_DIMENSION_NOT_A_LEDGER,
    })


@router.post("")
def create_cost_centre(
    body: CostCentreIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, body.client_id)
    try:
        row = svc.create_centre(_db(), firm_id, body.client_id, body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    log_event(firm_id, "cost_centre", str((row or {}).get("id") or ""), "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"client_id": body.client_id, **{k: v for k, v in body.model_dump().items() if k != "client_id"}})
    return api_response(True, row)


@router.patch("/{centre_id}")
def update_cost_centre(
    centre_id: str,
    body: CostCentreUpdateIn,
    client_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, client_id)
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        row = svc.update_centre(_db(), firm_id, client_id, centre_id, patch)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    log_event(firm_id, "cost_centre", centre_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"client_id": client_id, **patch})
    return api_response(True, row)


@router.get("/allocation")
def cost_centre_allocation(
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Income and expenditure by cost centre for one financial year.

    `tree` is the answer a screen draws (POST-B-182): every centre from the top
    down with its own lines, its share of the costs a rule divides, its budget
    and the total with the centres under it. `centres` and `unallocated` are
    the ledger's own lines alone, with nothing shared out.

    ⚠️ INCOME AND EXPENDITURE ONLY. Asset and liability lines are dropped even
    where a CA has tagged them: they are the centre's balance sheet, below.

    ⚠️ THE UNALLOCATED ROW IS PART OF THE ANSWER, not a gap. Most lines carry
    no cost centre by design — a bank leg, a GST leg and a TDS leg belong to no
    department — so it is expected to be large, and dropping it would stop the
    departments summing to the account.
    """
    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, client_id)
    db = _db()
    tree: dict[str, Any] = {"rows": [], "no_centre": None, "said": []}
    if db is None:
        out = svc.allocation(None, firm_id, client_id, financial_year)
    else:
        tree = reports.year_by_centre(db, firm_id, client_id, financial_year)
        out = tree.pop("own")          # the same shape as `allocation`'s answer

    def centre(c) -> dict:
        return {
            "cost_centre_id": c.cost_centre_id,
            "name": c.name,
            "income_paise": c.income_paise,
            "expense_paise": c.expense_paise,
            "result_paise": c.result_paise,
            "accounts": [
                {"account_id": a.account_id, "account_name": a.account_name,
                 "account_kind": a.account_kind, "amount_paise": a.amount_paise}
                for a in c.accounts
            ],
        }

    return api_response(True, {
        "financial_year": financial_year,
        "centres": [centre(c) for c in out.centres],
        "unallocated": centre(out.unallocated) if out.unallocated else None,
        "centres_with_no_activity": list(out.centres_with_no_activity),
        "notes": list(out.notes),
        "tree": tree,
    })


# ── Sub-centres, shared costs, budgets and balance sheets (POST-B-182) ───────

class CentreParentIn(BaseModel):
    client_id: str
    #: None puts the centre back at the top.
    parent_id: Optional[str] = None


class CentreShareIn(BaseModel):
    cost_centre_id: str
    #: Basis points. Read for a rule by percentages alone.
    share_bps: int = Field(0, ge=0, le=10_000)


class SharedCostIn(BaseModel):
    client_id: str
    account_id: str
    from_month: MonthLabel
    basis: Literal["percent", "equal", "income"]
    shares: list[CentreShareIn] = Field(min_length=1, max_length=100)


class CentreBudgetIn(BaseModel):
    client_id: str
    account_id: str
    financial_year: FYLabel
    #: None takes the budget away, which is not a budget of nil.
    budget_paise: Optional[int] = Field(None, ge=-(10**15), le=10**15)


def _done(change):
    """What a change answers, or its refusal in the service's own words."""
    try:
        return change()
    except reports.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except reports.NotPossible as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def _logged(current_user: dict, entity_type: str, entity_id: str, action: str, client_id: str, data: dict) -> None:
    log_event(current_user.get("firm_id"), entity_type, entity_id, action, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"client_id": client_id, **data})


@router.put("/{centre_id}/parent")
def put_a_centre_under_another(centre_id: str, body: CentreParentIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"cost_centre_id": centre_id, "parent_id": body.parent_id})
    done = _done(lambda: reports.put_under(db, firm_id=current_user["firm_id"], client_id=body.client_id, centre_id=centre_id, parent_id=body.parent_id, user_id=current_user.get("id")))
    _logged(current_user, "cost_centre", centre_id, "put_under", body.client_id, done)
    return api_response(True, done)


@router.get("/shared-costs")
def list_shared_costs(client_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The rules that share a cost, and the accounts and centres a new one can name."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        return api_response(True, {"rules": [], "accounts": [], "bases": reports.split.BASES})
    accounts = reports.income_and_expense_accounts(db, current_user["firm_id"], client_id)
    rules = [{**r, "account_name": (accounts.get(str(r["account_id"])) or {}).get("account_name")} for r in reports.split_rules(db, current_user["firm_id"], client_id)]
    return api_response(True, {"rules": rules, "accounts": sorted(accounts.values(), key=lambda a: str(a.get("account_name") or "").lower()), "bases": reports.split.BASES})


@router.post("/shared-costs")
def share_a_cost(body: SharedCostIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Say how the part of an account that carries no centre is shared, from a month. Nothing is posted."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"saved": 1})
    kept = _done(lambda: reports.share_a_cost(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, account_id=body.account_id, from_month=body.from_month, basis=body.basis,
        shares={s.cost_centre_id: s.share_bps for s in body.shares}, user_id=current_user.get("id")))
    _logged(current_user, "cost_centre_rule", str(kept.get("id") or ""), "create", body.client_id, {k: v for k, v in body.model_dump().items() if k != "client_id"})
    return api_response(True, kept)


@router.delete("/shared-costs/{rule_id}")
def stop_sharing_a_cost(rule_id: str, client_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        return api_response(True, {"removed": 0})
    was = _done(lambda: reports.stop_sharing(db, firm_id=current_user["firm_id"], client_id=client_id, rule_id=rule_id))
    _logged(current_user, "cost_centre_rule", rule_id, "delete", client_id, was)
    return api_response(True, {"removed": 1})


@router.put("/{centre_id}/budget")
def set_a_centres_budget(centre_id: str, body: CentreBudgetIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if db is None:
        return api_response(True, {"saved": 1})
    done = _done(lambda: reports.set_centre_budget(db, firm_id=current_user["firm_id"], client_id=body.client_id, centre_id=centre_id, account_id=body.account_id,
                                                   fy=body.financial_year, budget_paise=body.budget_paise, user_id=current_user.get("id")))
    _logged(current_user, "cost_centre_budget", centre_id, "update", body.client_id, done)
    return api_response(True, done)


@router.get("/balance-sheet")
def balance_sheet_by_centre(client_id: str, as_at: Annotated[date, Query()], under: Optional[str] = None, current_user: dict = Depends(rbac("accounting", "read"))):
    """What the lines tagged with each centre say it owns, owes and has earned, up to a day."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        return api_response(True, {"as_at": as_at.isoformat(), "under": under, "note": reports.split.BALANCE_NOTE, "lines": [], "columns": []})
    return api_response(True, _done(lambda: reports.balance_sheet_of_the_centres(db, current_user["firm_id"], client_id, as_at, under)))

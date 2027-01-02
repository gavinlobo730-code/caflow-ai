"""The income-tax worksheets — house property and salary, IT Act §§22-27 and
§§15-17 (TDS-INCOME-TAX-14, -15), and the credit for tax paid abroad with the
register of foreign assets, §§90 to 91 and §139(1) (POST-C-103), a charitable
trust's income, §§11 to 13, and a co-operative society's §80P (POST-C-104).

A SEPARATE ROUTER FROM `routers/income_tax.py`, deliberately. That file is the
computation's door; these are the WORKING PAPERS that feed it, kept per client
and per year, and a screen asking "what does the engine take" should not have to
read past them.

PREPARE-ONLY. Both verbs work a head of income out for a CA to look at. Neither
touches the computation, posts anything or files anything: the screen puts the
result in the computation's own boxes when the CA presses the button.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal

`GET` is `income_tax:read` and the write is `income_tax:compute` — preparation
work, the tier that already uploads an AIS statement and records a
carried-forward loss. Every route names its client in the query or the body, so
the mount-level guard fires, and each also asks `assert_client_access` itself.
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ValidationError

from core.authz import assert_client_access
from core.permissions import rbac
from domain.income_tax import act_2025_places
from models.common import api_response
from services.audit_service import log_event
from models.fy import FYLabel
from models.income_tax_worksheets import PAYLOADS
from models.said import fact
from services import income_tax_worksheet_service as svc

router = APIRouter(prefix="/api/income-tax/worksheets", tags=["income-tax"])
_logger = logging.getLogger("caflow.income_tax_worksheets.router")


class SaveWorksheetRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    #: The regime the computation is on. NOT stored: it is a property of the
    #: computation and the working is recomputed for whichever is asked.
    use_new_regime: bool = fact(True)
    #: The CA's inputs. Validated against the kind's own model in the service,
    #: which is also where an unknown kind is refused.
    payload: dict


def _unprocessable(exc: Exception) -> HTTPException:
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}"
                 for e in exc.errors(include_url=False)]
        return HTTPException(status_code=422, detail="; ".join(parts))
    return HTTPException(status_code=422, detail=str(exc))


#: Boxes that hold a number identifying a person's account or their tax file abroad. The edit log says who saved the worksheet and what the figures were; it is not
#: another place to keep these.
_IDENTIFIERS = frozenset({"tax_id", "ForeignAccountNumber", "AccountNumber", "InstitutionAccountNumber"})


def _for_the_log(value):
    if isinstance(value, dict):
        return {k: ("[redacted]" if k in _IDENTIFIERS and v else _for_the_log(v)) for k, v in value.items()}
    return [_for_the_log(v) for v in value] if isinstance(value, list) else value


@router.get("/{kind}")
def read_worksheet(
    kind: str,
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    use_new_regime: bool = True,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The saved inputs (or an empty worksheet) with the result worked out for
    the regime and year asked."""
    assert_client_access(current_user, client_id)
    try:
        return api_response(True, act_2025_places.say(svc.get(
            firm_id=current_user["firm_id"], client_id=client_id,
            fy=financial_year, kind=kind, use_new_regime=use_new_regime), financial_year))
    except svc.UnknownKind as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (ValidationError, *svc.Refused) as e:
        # A row written under an older vocabulary, or one the domain now
        # refuses. A sentence, never a 500.
        raise _unprocessable(e) from e


@router.put("/{kind}")
def save_worksheet(
    kind: str,
    req: SaveWorksheetRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Work the inputs out, and keep them only if the domain accepts them."""
    assert_client_access(current_user, req.client_id)
    try:
        saved = svc.save(
            firm_id=current_user["firm_id"], client_id=req.client_id,
            fy=req.financial_year, kind=kind, payload=req.payload,
            use_new_regime=req.use_new_regime, user_id=current_user["id"])
        # Who kept which inputs for which year (POST-A-167): `income_tax_worksheets` carries no row-level audit trigger. The inputs are the
        # CA's own working that feeds a box on the return, so they are recorded as saved, less a foreign account or taxpayer number.
        log_event(current_user["firm_id"], "income_tax_worksheet", f"{req.client_id}:{req.financial_year}:{kind}", "save",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"client_id": req.client_id, "financial_year": req.financial_year, "kind": kind,
                            "use_new_regime": req.use_new_regime, "payload": _for_the_log(req.payload)})
        return api_response(True, act_2025_places.say(saved, req.financial_year))
    except svc.UnknownKind as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (ValidationError, *svc.Refused) as e:
        raise _unprocessable(e) from e


#: The kinds this router serves, for a guard that asserts the migration's CHECK
#: and the service agree about them.
KINDS = tuple(PAYLOADS)

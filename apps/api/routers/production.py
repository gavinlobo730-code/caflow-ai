"""Production runs: goods made from their components (POST-B-217, migration 813).

THIN, BY DESIGN. The rule is `domain/inventory/production.py` and the keeping and posting are `services/production_service.py`;
this module decides only who may ask and what shape the request has. A run moves stock and posts a journal, so it takes the
permissions the rest of the inventory takes (`accounting`): read to see runs, write to save, delete a draft or post.

`client_id` IS REQUIRED on every route: a run belongs to one client, because a catalogue item does.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from core import db_provider
from core.authz import assert_client_access
from core.list_window import DEFAULT_LIST_LIMIT
from core.permissions import rbac
from models.common import api_response
from models.production import ProductionRunActionIn, ProductionRunIn, ProductionRunReverseIn
from services import production_service as service

router = APIRouter(prefix="/api/production-runs", tags=["inventory"])


def _db():
    """The privileged client labelled with the person of the request, or a 503 with no database. Every route is rbac()-gated and
    checks the client scope first; the service carries `firm_id` and `client_id` on every read and write, the tables are the
    service role's alone by grant (migration 813), and the label lets the change-log triggers name who saved and who posted."""
    return db_provider.privileged_for(db_provider.service_db_or_503(
        "Production runs are kept in the database and are unavailable without it."))


@router.get("")
def list_production_runs(
    client_id: str = Query(...),
    limit: int = Query(DEFAULT_LIST_LIMIT, ge=1, le=service.RUN_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The client's runs, latest first, a window at a time."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.list_runs(_db(), current_user["firm_id"], client_id, limit=limit, offset=offset))


@router.get("/recipe-lines")
def production_recipe_lines(
    client_id: str = Query(...),
    bill_of_materials_id: str = Query(...),
    quantity_produced: str = Query(..., description="The quantity the run makes, in the finished item's stock unit"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """A recipe's components scaled to the quantity the run makes, for the form to fill in. Reads only."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.recipe_lines(_db(), current_user["firm_id"], client_id, bill_of_materials_id,
                                                   quantity_produced))


@router.get("/{run_id}")
def get_production_run(
    run_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """One run with its components, conversion costs and, once posted, what each cost."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.get_run(_db(), current_user["firm_id"], client_id, run_id))


@router.post("")
def create_production_run(
    body: ProductionRunIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Save a new run as a draft. It moves no stock until it is posted."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.save_draft(
        _db(), current_user["firm_id"], body.client_id, body.model_dump(mode="json"), current_user))


@router.put("/{run_id}")
def update_production_run(
    run_id: str,
    body: ProductionRunIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Replace a draft run's particulars and lines. A run that began posting is not edited."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.save_draft(
        _db(), current_user["firm_id"], body.client_id, body.model_dump(mode="json"), current_user, run_id=run_id))


@router.delete("/{run_id}")
def delete_production_run(
    run_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Delete a draft run. A run that began posting is never deleted."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.delete_draft(_db(), current_user["firm_id"], client_id, run_id))


@router.post("/{run_id}/post")
def post_production_run(
    run_id: str,
    body: ProductionRunActionIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Post a draft run, or finish one whose posting stopped: components out at the client's cost formula, the finished goods in
    at their value plus the conversion recorded, and the conversion journal. Nothing already recorded is recorded again."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.post_run(_db(), current_user["firm_id"], body.client_id, run_id, current_user))


@router.post("/{run_id}/reverse")
def reverse_production_run(
    run_id: str,
    body: ProductionRunReverseIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Undo a posted run on its own date, with the reason: the finished goods out and the components back at exactly the values
    they moved at, and the conversion journal reversed. Refused while the goods the run made are no longer in stock."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.reverse_run(_db(), current_user["firm_id"], body.client_id, run_id, body.reason,
                                                  current_user))

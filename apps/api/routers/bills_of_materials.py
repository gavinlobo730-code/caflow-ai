"""Bills of materials: what a client's finished goods are made of (POST-B-217, migration 812).

THIN, BY DESIGN. The rule is `domain/inventory/bill_of_materials.py` and the keeping is `services/bill_of_materials_service.py`;
this module decides only who may ask and what shape the request has. A recipe values nothing and posts nothing, so it takes the
permissions the rest of the inventory takes (`accounting`), read to see one and write to make, change or archive one.

`client_id` IS REQUIRED on every route: a recipe belongs to one client, because a catalogue item does.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query

from core import db_provider
from core.authz import assert_client_access
from core.list_window import DEFAULT_LIST_LIMIT
from core.permissions import rbac
from models.bill_of_materials import BillOfMaterialsArchiveIn, BillOfMaterialsIn
from models.common import api_response
from services import bill_of_materials_service as service

router = APIRouter(prefix="/api/bills-of-materials", tags=["inventory"])


def _db():
    """The privileged client labelled with the person of the request, or a 503 with no database. Every route is rbac()-gated and
    checks the client scope first; the service carries `firm_id` and `client_id` on every read and write, the tables are the service
    role's alone by grant (migration 812), and the label is what lets the change-log trigger name who changed a recipe."""
    return db_provider.privileged_for(db_provider.service_db_or_503(
        "Recipes are kept in the database and are unavailable without it."))


@router.get("")
def list_bills_of_materials(
    client_id: str = Query(...),
    finished_item_id: Optional[str] = Query(None, description="Only the recipes that make this item"),
    include_archived: bool = Query(False),
    limit: int = Query(DEFAULT_LIST_LIMIT, ge=1, le=service.RECIPE_LIST_MAX),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The client's recipes in name order, a window at a time, each with its finished item and how many components it has."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.list_recipes(
        _db(), current_user["firm_id"], client_id, finished_item_id=finished_item_id,
        include_archived=include_archived, limit=limit, offset=offset))


@router.get("/{recipe_id}")
def get_bill_of_materials(
    recipe_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """One recipe with its components in the order written."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.get_recipe(_db(), current_user["firm_id"], client_id, recipe_id))


@router.post("")
def create_bill_of_materials(
    body: BillOfMaterialsIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Make a recipe for one of the client's goods."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.save_recipe(
        _db(), current_user["firm_id"], body.client_id, body.model_dump(mode="json"), current_user))


@router.put("/{recipe_id}")
def update_bill_of_materials(
    recipe_id: str,
    body: BillOfMaterialsIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Replace a live recipe's name, quantity, notes and components. What it makes cannot change."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.save_recipe(
        _db(), current_user["firm_id"], body.client_id, body.model_dump(mode="json"), current_user, recipe_id=recipe_id))


@router.post("/{recipe_id}/archive")
def archive_bill_of_materials(
    recipe_id: str,
    body: BillOfMaterialsArchiveIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Archive a recipe: it is offered for nothing new and stays readable. A recipe is never deleted."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, service.archive_recipe(
        _db(), current_user["firm_id"], body.client_id, recipe_id, current_user,
        datetime.now(timezone.utc).isoformat()))

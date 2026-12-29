"""Fixed assets revalued or impaired, an impairment undone, and the surplus moved to retained earnings (POST-B-222). See `services/fixed_asset_valuation_service`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from core import db_provider
from core.authz import can_access_client
from core.permissions import rbac
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text
from models.common import api_response
from models.fixed_asset_valuation import ValuationIn
from services import fixed_asset_valuation_service as valuations
from services.audit_service import log_event
from services.timeline_service import timeline_service

router = APIRouter(prefix="/api/fixed-assets/valuations", tags=["fixed_assets"])

_NO_DATABASE = "The database is not configured, so fixed assets cannot be revalued or impaired."


def _of_a_client_in_reach(client_id: str, current_user: dict):
    """The database, once the caller may reach the client."""
    if not can_access_client(current_user, client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    return db_provider.service_db_or_503(_NO_DATABASE)


def _entry_in_reach(valuation_id: str, current_user: dict) -> tuple:
    """The database and the entry, once the caller may reach the client it is of; the same 404 for one that is not there and one that is not theirs."""
    db = db_provider.service_db_or_503(_NO_DATABASE)
    header = valuations.value_change_of_firm(db, current_user["firm_id"], valuation_id)
    if not can_access_client(current_user, header["client_id"]):
        raise HTTPException(status_code=404, detail=valuations.NOT_FOUND)
    return db, header


@router.get("")
def list_valuations(client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """Every revaluation, impairment, reversal and transfer of surplus recorded for a client, the latest first, the ones taken back included."""
    db = _of_a_client_in_reach(client_id, current_user)
    return api_response(True, {"entries": valuations.value_changes_of_client(db, current_user["firm_id"], client_id)})


@router.get("/{valuation_id}")
def one_valuation(valuation_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """One entry, with what it did to each asset."""
    db, header = _entry_in_reach(valuation_id, current_user)
    return api_response(True, valuations.value_change_in_full(db, header))


@router.post("/preview")
def preview_valuation(body: ValuationIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """What the entry would do to each asset, to its depreciation and to the ledgers. Writes nothing."""
    db = _of_a_client_in_reach(body.client_id, current_user)
    return api_response(True, valuations.preview_value_change(db, current_user["firm_id"], body))


@router.post("")
def record_valuation(body: ValuationIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Record it: the register, the entry and its journal, or none of them."""
    db = _of_a_client_in_reach(body.client_id, current_user)
    firm_id = current_user["firm_id"]
    done = valuations.record_value_change(db, firm_id, body, current_user.get("id"))
    totals = done["totals"]
    log_event(firm_id, "fixed_asset_valuation", done["id"], "create", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={k: done[k] for k in ("valuation_no", "kind", "valued_on", "charges_from", "totals")}, metadata={"client_id": body.client_id, "journal_entry_id": done["journal_entry_id"]})
    timeline_service.log(body.client_id, "accounting", valuations.WORDS[done["kind"]],
                         f"{done['valuation_no']}, as on {day_text(done['valued_on'])}: {totals['assets']} asset{'' if totals['assets'] == 1 else 's'} from "
                         f"{rupee_whole_text(totals['stood_at_paise'])} to {rupee_whole_text(totals['stands_at_paise'])}", "info", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))
    return api_response(True, done)


@router.post("/{valuation_id}/take-back")
def take_back_valuation(valuation_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Put each asset back to how it stood before the entry and reverse its journal, while nothing has been charged or recorded on them since."""
    db, header = _entry_in_reach(valuation_id, current_user)
    firm_id = current_user["firm_id"]
    done = valuations.take_back_value_change(db, header, current_user.get("id"))
    log_event(firm_id, "fixed_asset_valuation", valuation_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"valuation_no": header["valuation_no"], "taken_back": False}, new_data={"taken_back": True}, metadata={"client_id": header["client_id"], "action": "taken_back"})
    timeline_service.log(header["client_id"], "accounting", f"{valuations.WORDS[header['kind']]}: taken back", f"{header['valuation_no']} of {day_text(header['valued_on'])}", "warning",
                         firm_id=firm_id, actor_id=current_user.get("auth_user_id"))
    return api_response(True, done)

"""Filing-demo endpoints — one walk-through per statutory flow, and the step that ends one by recording it.

WHAT THIS ROUTER IS AND IS NOT
    It serves the portal-faithful walk-throughs (services/filing_demo/) that
    show what each filing WILL look like once real transmission exists. The
    PREVIEW performs no write of any kind and contacts no government system.

    THE RECORD STEP (POST-A-649, the owner's decision of the night of 6 to 7
    December 2026, IST). Finishing a walk-through may record the return as
    filed IN PRACTICESYNC: the period locks and the deadline closes, as a
    filing recorded after the portal does. It is written through the SAME
    door the genuine "I filed this on the portal" record uses (the module's
    own status route), never a second path, and the acknowledgement it stores
    is the honest SIM-NOT-FILED reference, so every screen that shows the
    filing shows on its face that nothing reached the authority. It transmits
    nothing. It exists because no real client's data is in the product until
    real filing does (the go-to-market order of the same night); the
    filing-simulation switch turns it off with the rest.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Nothing here can submit to any portal. When real filing is built it is a
    new endpoint behind explicit CA confirmation, and these demos and their
    record step are deleted rather than repointed — everything that makes them
    safe is that they cannot file.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fastapi import HTTPException

from core.authz import assert_client_access
from core.ist_clock import ist_today
from core.permissions import can_user, rbac
from models.common import api_response
from models.iso_date import OptionalIsoDate
from services import filing_demo
from services.filing_demo.common import filing_simulation_enabled, honest_reference

router = APIRouter(prefix="/api/filing-demo", tags=["filing_demo"])
_logger = logging.getLogger("caflow.filing_demo")


class PreviewRequest(BaseModel):
    client_id: str
    # Flow-specific addressing, as built: {"return_id": ...} for gstr1, gstr3b,
    # gstr9 and tds, {"filing_id": ...} for itr and mca, {"run_id": ...} for pf
    # and esi. Each flow module documents and validates what it needs.
    ref: dict = Field(default_factory=dict)


@router.get("/capabilities")
def capabilities(current_user: dict = Depends(rbac("compliance_record", "read"))):
    """What this build can demo, so screens never offer a button that errors.

    The dead-control rule, learned twice on this feature already: a capability
    the server does not have must not be offered by the screen, and only the
    server knows. Flows are filtered to the caller's role so a button never
    appears that the preview endpoint would then refuse.
    """
    enabled = filing_simulation_enabled()
    return api_response(True, {
        "enabled": enabled,
        "flows": ([k for k, (_b, resource) in filing_demo.FLOWS.items()
                   if can_user(current_user, resource, "read")] if enabled else []),
        # The flows whose walk-through can end by recording the return as filed (POST-A-649), for this person.
        "recordable": ([k for k in RECORDABLE if _may_record(current_user, k)] if enabled else []),
        # Stated so no screen ever has to infer it: real transmission does not
        # exist in this build, for any filing.
        "real_filing": False,
    })


@router.post("/{flow}/preview")
def preview(flow: str, body: PreviewRequest,
            current_user: dict = Depends(rbac("compliance_record", "read"))):
    """Build one flow's walk-through script. Read-only — see the module header.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    # Before the database is touched at all, let alone the client's figures.
    assert_client_access(current_user, body.client_id)

    if not filing_simulation_enabled():
        return api_response(False, None,
            "Filing demos are switched off on this deployment "
            "(ENABLE_FILING_SIMULATION=false).")

    entry = filing_demo.FLOWS.get(flow)
    if entry is None:
        return api_response(False, None,
            f"Unknown filing demo '{flow}'. Available: "
            f"{', '.join(sorted(filing_demo.FLOWS))}.")
    builder, resource = entry

    # The demo shows the module's real figures, so it is gated like the
    # module: a person without payroll read does not get the PF walk-through.
    # `can_user`, not `can`: since migration 403 a firm may block one person
    # from a module whatever their role, and since 485 the database refuses
    # the payroll rows to that person too, so a role-only check would pass and
    # the walk-through would then be built from nothing.
    if not can_user(current_user, resource, "read"):
        return api_response(False, None,
            "You do not have access to this module's figures.")

    from core.supabase_client import get_supabase
    try:
        # The salary-TDS (24Q) walk-through can compute its figures from the
        # payroll runs when the saved return has none, and that read is the
        # caller's own: tell it whether they may read payroll so it can say so
        # instead of showing an empty quarter as a true one.
        extra = ({"payroll_readable": can_user(current_user, "payroll", "read")}
                 if flow == "tds" else {})
        script = builder(get_supabase(), current_user["firm_id"],
                         body.client_id, body.ref or {}, **extra)
    except ValueError as ve:
        # A flow's own refusal (bad ref, record not found, not built yet) is
        # an answer, not an incident.
        return api_response(False, None, str(ve))
    except Exception:
        _logger.exception("filing demo %s failed", flow)
        return api_response(False, None,
            "Couldn't build this walk-through. Please try again.")
    # Whether this walk-through may end by recording the return (POST-A-649). The server says so; a screen never infers it.
    if isinstance(script, dict):
        script = {**script, "recordable": _may_record(current_user, flow)}
    return api_response(True, script)


#: The flows whose walk-through can end by recording the return as filed, and the table each return is kept in. GSTR-1 and
#: GSTR-3B first (POST-A-649, slice 1); the other flows say they cannot record yet rather than pretending to.
RECORDABLE = {"gstr1": "gstr1_returns", "gstr3b": "gstr3b_returns"}


def _may_record(current_user: dict, flow: str) -> bool:
    """Recording a filing is the approval-level act the genuine record is: the module's compute and approve, per person."""
    entry = filing_demo.FLOWS.get(flow)
    if flow not in RECORDABLE or entry is None:
        return False
    resource = entry[1]
    return can_user(current_user, resource, "compute") and can_user(current_user, resource, "approve")


class RecordRequest(BaseModel):
    client_id: str
    #: {"return_id": ...}, as the preview takes it.
    ref: dict = Field(default_factory=dict)
    #: The day the walk-through was finished. Left out, today in India. Judged by the genuine door: not before the period ends
    #: and not a day that has not come.
    filed_date: OptionalIsoDate = None


def _the_return(flow: str, return_id: str, firm_id: str) -> dict:
    """The return's client and status, under the firm. Each table is named where it is read, so the firm-scope reader sees it."""
    from core.supabase_client import get_supabase
    db = get_supabase()
    if flow == "gstr1":
        rows = (db.table("gstr1_returns").select("id, client_id, status")
                .eq("id", return_id).eq("firm_id", firm_id).limit(1).execute().data or [])
    else:
        rows = (db.table("gstr3b_returns").select("id, client_id, status")
                .eq("id", return_id).eq("firm_id", firm_id).limit(1).execute().data or [])
    return rows[0] if rows else {}


@router.post("/{flow}/record")
def record(flow: str, body: RecordRequest,
           current_user: dict = Depends(rbac("compliance_record", "write"))):
    """End a walk-through by recording the return as filed in PracticeSync, as a simulation (POST-A-649).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Transmits nothing. Writes through the module's own status door, with the SIM-NOT-FILED reference as the acknowledgement.
    """
    assert_client_access(current_user, body.client_id)
    if not filing_simulation_enabled():
        raise HTTPException(status_code=409, detail=(
            "Filing demos are switched off on this deployment (ENABLE_FILING_SIMULATION=false)."))
    if flow not in RECORDABLE:
        raise HTTPException(status_code=422, detail=(
            f"The {flow} walk-through cannot record a filing yet. Record it from the module's own screen once it is filed "
            "on the portal."))
    if not _may_record(current_user, flow):
        raise HTTPException(status_code=403, detail="Recording a filing needs the permission to approve this module's returns.")
    return_id = str((body.ref or {}).get("return_id") or "")
    if not return_id:
        raise HTTPException(status_code=422, detail="Say which return the walk-through was for.")
    row = _the_return(flow, return_id, current_user["firm_id"])
    if not row or str(row.get("client_id")) != body.client_id:
        raise HTTPException(status_code=404, detail="Return not found")
    if row.get("status") != "ca_approved":
        raise HTTPException(status_code=409, detail=(
            "Only a return a CA has approved is walked through and recorded. Approve it first."))
    reference = honest_reference(flow, return_id)
    from routers import gst_workspace
    door = gst_workspace.update_gstr1_status if flow == "gstr1" else gst_workspace.update_gstr3b_status
    answer = door(return_id=return_id, current_user=current_user, body=gst_workspace.UpdateStatusRequest(
        status="submitted", ca_approved=True, arn=reference, filed_date=body.filed_date or ist_today().isoformat()))
    if isinstance(answer, dict) and answer.get("success") is False:
        return answer
    data = answer.get("data") if isinstance(answer, dict) else None
    return api_response(True, {
        **(data if isinstance(data, dict) else {}),
        "simulated": True, "transmitted": False, "reference": reference,
        "recorded": ("Recorded in PracticeSync as filed, as a simulation: the month is locked and its deadline closed. "
                     "Nothing was sent to the GST portal."),
    })

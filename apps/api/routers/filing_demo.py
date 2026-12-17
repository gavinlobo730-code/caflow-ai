"""Filing-demo endpoints — one walk-through per statutory flow, and the step that ends one by recording it.

WHAT THIS ROUTER IS AND IS NOT
    It serves the portal-faithful walk-throughs (services/filing_demo/) that
    show what each filing WILL look like once real transmission exists. The
    PREVIEW performs no write of any kind and contacts no government system.
    Only a return with a route by which software could file it has one (the
    GST returns and the return of income); the TDS, PF, ESI and MCA
    walk-throughs were retired on 17-12-2026 (POST-A-476, the owner's
    decision of 16-12-2026), because no software can file those.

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
from core.brand import PRODUCT_NAME

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fastapi import HTTPException

from core.authz import assert_client_access
from core.ist_clock import ist_today
from core.permissions import can_user, rbac
from models.common import api_response
from models.iso_date import OptionalIsoDate
from domain.income_tax.itr_workflow import MAY_BECOME_FILED as _ITR_MAY_BECOME_FILED
from services import filing_demo
from services.filing_demo.common import filing_simulation_enabled, honest_reference

router = APIRouter(prefix="/api/filing-demo", tags=["filing_demo"])
_logger = logging.getLogger("caflow.filing_demo")


class PreviewRequest(BaseModel):
    client_id: str
    # Flow-specific addressing, as built: {"return_id": ...} for gstr1, gstr3b
    # and gstr9, {"filing_id": ...} for itr. Each flow module documents and
    # validates what it needs.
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
        # The flows whose walk-through can end by recording the filing (POST-A-649), for this person.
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
    # module: a person blocked from GST does not get a GST walk-through.
    # `can_user`, not `can`: since migration 403 a firm may block one person
    # from a module whatever their role, so a role-only check would let them in.
    if not can_user(current_user, resource, "read"):
        return api_response(False, None,
            "You do not have access to this module's figures.")

    from core.supabase_client import get_supabase
    try:
        script = builder(get_supabase(), current_user["firm_id"],
                         body.client_id, body.ref or {})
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


#: The flows whose walk-through can end by recording the filing, what the walk-through is addressed by, the statuses its record
#: may be recorded from, and the permissions the genuine record asks of a person. Every return's walk-through can record
#: (POST-A-649); the e-invoice and e-way bill walk-throughs cannot, because what they end in is the authority's number (POST-A-739).
#: The TDS statement, the PF return, the ESI payment and the MCA forms recorded through theirs until 17-12-2026 (POST-A-476):
#: each is recorded now only through its own screen, after the CA files it on the portal.
RECORDABLE = {
    "gstr1": {"ref": "return_id", "from": ("ca_approved",), "needs": (("gst", "compute"), ("gst", "approve"))},
    "gstr3b": {"ref": "return_id", "from": ("ca_approved",), "needs": (("gst", "compute"), ("gst", "approve"))},
    "gstr9": {"ref": "return_id", "from": ("ca_approved",), "needs": (("gst", "compute"), ("gst", "approve"))},
    # The statuses the return's own state machine lets become filed (the review and the partner's review come first).
    "itr": {"ref": "filing_id", "from": tuple(sorted(_ITR_MAY_BECOME_FILED)), "needs": (("income_tax", "approve"),)},
}

#: What each record tells the person, in the authority's own name.
_RECORDED = {
    "gstr1": "the month is locked and its deadline closed. Nothing was sent to the GST portal.",
    "gstr3b": "the month is locked and its deadline closed. Nothing was sent to the GST portal.",
    "gstr9": "the year's annual return is recorded as furnished and its deadline closed. Nothing was sent to the GST portal.",
    "itr": "the return is recorded as filed and its deadline closed. Nothing was sent to the income-tax portal.",
}


def _may_record(current_user: dict, flow: str) -> bool:
    """Recording a filing is the act the genuine record is, so it asks what that record asks of a person, per person."""
    spec = RECORDABLE.get(flow)
    if spec is None or flow not in filing_demo.FLOWS:
        return False
    return all(can_user(current_user, resource, action) for resource, action in spec["needs"])


class RecordRequest(BaseModel):
    client_id: str
    #: {"return_id": ...} or {"filing_id": ...}, as the preview takes it.
    ref: dict = Field(default_factory=dict)
    #: The day the walk-through was finished. Left out, today in India. Judged by the genuine door: not before the period ends
    #: and not a day that has not come.
    filed_date: OptionalIsoDate = None


def _the_record(flow: str, record_id: str, firm_id: str) -> dict:
    """The return's client and status, under the firm. Each table is named where it is read, so the firm-scope reader sees it."""
    from core.supabase_client import get_supabase
    db = get_supabase()
    if flow in ("gstr1", "gstr9"):
        rows = (db.table("gstr1_returns").select("id, client_id, status, return_type")
                .eq("id", record_id).eq("firm_id", firm_id).limit(1).execute().data or [])
        # One table holds both returns: a GSTR-9 is recorded only through its own walk-through, and a GSTR-1 through its own.
        rows = [r for r in rows if ((r.get("return_type") or "gstr1") == "gstr9") == (flow == "gstr9")]
    elif flow == "gstr3b":
        rows = (db.table("gstr3b_returns").select("id, client_id, status")
                .eq("id", record_id).eq("firm_id", firm_id).limit(1).execute().data or [])
    else:
        rows = (db.table("itr_filings").select("id, client_id, status")
                .eq("id", record_id).eq("firm_id", firm_id).limit(1).execute().data or [])
    return rows[0] if rows else {}


def _through_the_door(flow: str, record_id: str, reference: str, filed_on: str, current_user: dict):
    """The genuine record for each flow: the route a CA uses after filing on the portal, never a second path."""
    if flow in ("gstr1", "gstr3b", "gstr9"):
        from routers import gst_workspace
        # GSTR-9 is a row of gstr1_returns, recorded through the same status door (its furnishing date is what shuts the
        # section 37(3) correction window, read from that row).
        door = gst_workspace.update_gstr3b_status if flow == "gstr3b" else gst_workspace.update_gstr1_status
        return door(return_id=record_id, current_user=current_user, body=gst_workspace.UpdateStatusRequest(
            status="submitted", ca_approved=True, arn=reference, filed_date=filed_on))
    from routers import itr_workspace
    return itr_workspace.record_acknowledgement(filing_id=record_id, current_user=current_user,
                                                req=itr_workspace.AcknowledgementRequest(
        acknowledgement_number=reference, filing_date=filed_on))


@router.post("/{flow}/record")
def record(flow: str, body: RecordRequest,
           current_user: dict = Depends(rbac("compliance_record", "write"))):
    """End a walk-through by recording the filing in PracticeSync, as a simulation (POST-A-649).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Transmits nothing. Writes through the module's own record door, with the SIM-NOT-FILED reference as the acknowledgement.
    """
    assert_client_access(current_user, body.client_id)
    if not filing_simulation_enabled():
        raise HTTPException(status_code=409, detail=(
            "Filing demos are switched off on this deployment (ENABLE_FILING_SIMULATION=false)."))
    if flow in filing_demo.FLOWS and flow not in RECORDABLE:
        # The e-invoice and the e-way bill (POST-A-739): what they end in is the authority's number, an IRN or an e-way bill
        # number, and an invented one on the record would leave an invoice looking e-invoiced or a consignment looking covered.
        raise HTTPException(status_code=422, detail=(
            f"The {flow} walk-through ends at its result and records nothing: an IRN or an e-way bill number is the "
            "authority's, so it is recorded here only when it is real, with Record IRN or Record E-Way Bill."))
    if flow not in RECORDABLE:
        raise HTTPException(status_code=422, detail=(
            f"There is no {flow} walk-through, so it cannot record a filing."))
    if not _may_record(current_user, flow):
        raise HTTPException(status_code=403, detail="Recording this filing needs the permissions the module's own record asks.")
    spec = RECORDABLE[flow]
    record_id = str((body.ref or {}).get(spec["ref"]) or "")
    if not record_id:
        raise HTTPException(status_code=422, detail="Say which return the walk-through was for.")
    row = _the_record(flow, record_id, current_user["firm_id"])
    if not row or str(row.get("client_id")) != body.client_id:
        raise HTTPException(status_code=404, detail="Return not found")
    if row.get("status") not in spec["from"]:
        raise HTTPException(status_code=409, detail=(
            "Only a return a CA has approved (a return of income after its reviews) is walked through and recorded. "
            "Approve it first."))
    reference = honest_reference(flow, record_id)
    answer = _through_the_door(flow, record_id, reference, body.filed_date or ist_today().isoformat(), current_user)
    if isinstance(answer, dict) and answer.get("success") is False:
        return answer
    data = answer.get("data") if isinstance(answer, dict) else None
    return api_response(True, {
        **(data if isinstance(data, dict) else {}),
        "simulated": True, "transmitted": False, "reference": reference,
        "recorded": f"Recorded in {PRODUCT_NAME} as a simulation: " + _RECORDED[flow],
    })

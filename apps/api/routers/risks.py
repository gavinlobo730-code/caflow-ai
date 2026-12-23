"""The firm-wide statutory risk register.

FIVE ROUTES WERE HERE AND ARE RETIRED (POST-A-548, 22-11-2026): a list of the risks recorded against documents, their
counts, one client's, the firm's score, and a route to mark one resolved or dismissed. No screen called any of them, so a
risk recorded there could be neither seen nor closed by a person, and nothing recorded one. The readers of the empty table
went as well on 24-12-2026 (POST-B-303), with the document store it belonged to; the counts the copilot's firm context
reads (`domain/risk_engine.get_risk_dashboard_stats`) are derived from the compliance records.
"""
from fastapi import APIRouter, Depends
from models.common import api_response
from core.permissions import rbac
from core.authz import effective_client_ids

router = APIRouter(prefix="/api/risks", tags=["risks"])


@router.get("/register")
def risk_register(current_user: dict = Depends(rbac("risk", "read"))):
    """The firm-wide statutory risk register.

    It derives nine kinds from the compliance CALENDAR, the client master, the
    DSC register, loans and fixed deposits.

    `apps/web/app/risks/page.tsx` used to derive all nine in the browser from
    six PostgREST reads, so `rbac()` ran on none of them and neither did
    `core.authz`'s assignment scope. `effective_client_ids` supplies that scope
    here: None means firm-wide, and an EMPTY set means nothing rather than
    everything.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Reports only; writes nothing.
    """
    from core.supabase_client import get_supabase
    from services.risk_register_service import build_register

    firm_id = current_user.get("firm_id")
    return api_response(
        True,
        build_register(get_supabase(), firm_id, effective_client_ids(current_user)),
    )

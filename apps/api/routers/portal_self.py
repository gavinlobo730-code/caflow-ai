"""
Portal Self (client-facing) router — Phase 4.5.1.

Client-authenticated via get_current_portal_client (Supabase JWT → portal contact).
Foundation only: identity (/me) and the dashboard SHELL (/dashboard) that declares
which sections exist. It exposes NO invoice / statement / compliance / reminder data
yet — those land in Phase 4.5.2+. Strict client isolation; no staff privilege.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.ist_clock import ist_today
from domain.dpdp import rights_notice
from services import data_rights_service

from middleware.public_rate_limit import public_limit
from models.common import api_response
from core.auth import get_jwt_user
from core.portal_auth import get_current_portal_client
from services import portal_access_service, employee_portal_service
from services.payments import availability as online_payment

router = APIRouter(prefix="/api/portal", tags=["portal_self"])


@router.get("/memberships")
def portal_memberships(jwt_user: dict = Depends(get_jwt_user)):
    """All ALREADY-ACTIVE client memberships for the authenticated identity (the
    client switcher source). Unlike /me and /dashboard, this never forces a
    selection. Read-only — accepting a new invite is a separate, explicit,
    token-gated action (see POST /accept-invite, F22 fix)."""
    ms = portal_access_service.list_portal_memberships(
        jwt_user.get("auth_user_id"), jwt_user.get("email"))
    if not ms:
        raise HTTPException(status_code=403, detail="Not a portal user.")
    # Each choice names the company and its firm, never the contact's own name (POST-A-702).
    return api_response(True, {"memberships": portal_access_service.membership_labels(ms)})


class AcceptPortalInviteBody(BaseModel):
    token: str


@router.post("/accept-invite", dependencies=[Depends(public_limit("invite"))])
def accept_portal_invite(body: AcceptPortalInviteBody, jwt_user: dict = Depends(get_jwt_user)):
    """Accept ONE portal invite by its single-use token (F22 fix). Must be called
    once per client relationship before that client appears in /memberships."""
    membership = portal_access_service.accept_portal_invite(
        body.token, jwt_user.get("auth_user_id"), jwt_user.get("email"))
    return api_response(True, {"client_id": membership["client_id"], "name": membership.get("name")})


@router.get("/me")
def portal_me(portal: dict = Depends(get_current_portal_client)):
    """The authenticated portal contact's own identity (their single client)."""
    return api_response(True, {
        "client_id": portal["client_id"],
        "firm_id": portal["firm_id"],
        "contact_id": portal["portal_contact_id"],
        "email": portal["email"],
        "name": portal["name"],
    })


# THE SECTIONS THIS PORTAL HAS, AND WHAT EACH ONE CANNOT DO.
#
# ⚠️ ALL SEVEN WERE `available: True` AND THE DASHBOARD RENDERED FOUR. The
# browser kept its own `DATA_SECTIONS = new Set([...])` of the four it knew how
# to load and filtered the other three out of its own tab row, so the API told
# a client Documents, Document Requests and Messages existed and the screen
# silently disagreed — on the one surface the outside world sees, with the API
# making the claim. The three are served now (`portal_data`) and the browser
# keeps no list: it renders what this sends, which is the Schedule III caption
# rule applied to the portal.
#
# `note` is the THIRD STATE this list needed and did not have. A section can be
# present and complete, absent, or present with something a client has to be
# told — and the one that matters is Document Requests, where fulfilling means
# writing into the firm's own document store and migration 005's storage
# policies admit no portal principal. Saying so beat a button that 403s, and
# beat hiding the section, which is what the browser used to do. Since POST-B-327
# the server takes the file itself (`portal_upload_service`), so the note says
# where a file goes instead of that it cannot be sent.
_DASHBOARD_SECTIONS = [
    {"key": "documents",  "label": "Documents",          "available": True,
     "note": None},
    {"key": "requests",   "label": "Document Requests",  "available": True,
     # The upload is built (POST-B-327): the limits are served with the list itself (`upload`), so this note says only where a file goes.
     "note": ("Send what your accountant has asked for against each request: a PDF, a photo or an "
              "Excel file. It goes into your folder with them, and they are told it has arrived.")},
    {"key": "messages",   "label": "Messages",           "available": True,
     "note": None},
    {"key": "invoices",   "label": "Invoices",           "available": True,
     "note": None},
    {"key": "statements", "label": "Statements",         "available": True,
     "note": None},
    {"key": "reminders",  "label": "Payment Reminders",  "available": True,
     "note": None},
    {"key": "compliance", "label": "Compliance Status",  "available": True,
     "note": None},
    # POST-B-261: what the firm publishes about a person's data rights (DPDP Rules 2025, rules 9 and 14), and a request about the
    # person's own data into the firm's register. Served by `/data-rights` below.
    {"key": "data",       "label": "Your data",          "available": True,
     "note": None},
]


@router.get("/dashboard")
def portal_dashboard(portal: dict = Depends(get_current_portal_client)):
    """Dashboard SHELL — section scaffold only, no business data (4.5.1 foundation).

    `online_payment` is the SERVER's answer to "may a client pay online?" with the words to show when not
    (PRE-B-002 part 2): the portal renders it and decides nothing. It is on the shell and not on `/invoices` or
    `/dues`, whose payloads are pinned exactly."""
    return api_response(True, {
        "client_id": portal["client_id"],
        "contact": {"email": portal["email"], "name": portal["name"]},
        "sections": _DASHBOARD_SECTIONS,
        "online_payment": online_payment.portal_block(),
    })


# ─── Employee portal activation ──────────────────────────────────────────────

class MintEmployeeActivationSessionBody(BaseModel):
    token: str


@router.post("/employee/activation-session", dependencies=[Depends(public_limit("invite"))])
def mint_employee_activation_session(body: MintEmployeeActivationSessionBody):
    """Turn a bare invite token into a real Supabase session — no Authorization
    header, no prior session. This is deliberately the one endpoint in this
    router with NO auth dependency at all: before it succeeds there is no
    session to require one from, and the invite token itself is what
    authorises the call, exactly as it authorises accept-invite below.

    See employee_portal_service.mint_activation_session for why this exists:
    neither the emailed activation link nor its "share this another way"
    fallback ever carried a real Supabase session, so the activation page's
    documented "wait for the magic-link session" step had nothing to wait
    for. The browser redeems the result with `supabase.auth.verifyOtp({
    token_hash, type})` — the same operation Supabase's own client performs
    automatically when a genuine magic-link URL is opened — and only THEN
    calls accept-invite below with the session that produces.
    """
    result = employee_portal_service.mint_activation_session(body.token)
    return api_response(True, result)


class AcceptEmployeeInviteBody(BaseModel):
    token: str


@router.post("/employee/accept-invite", dependencies=[Depends(public_limit("invite"))])
def accept_employee_invite(body: AcceptEmployeeInviteBody,
                           jwt_user: dict = Depends(get_jwt_user)):
    """Bind the caller's Supabase identity to the employee they were invited as.

    Deliberately guarded by get_jwt_user ONLY — not rbac, and not
    get_current_portal_client. An employee is neither firm staff nor a client
    portal contact: before this call succeeds they have no row in `users` and no
    client_portal_users membership, so every other dependency in this codebase
    would reject them. The invite token is what authorises the bind; the JWT
    only says which identity to bind it to.

    Runs through the backend's service-role client because RLS cannot help here:
    migration 262 scopes an employee's own row on auth_user_id AND
    portal_enabled, and at this moment neither is set yet.
    """
    result = employee_portal_service.accept_employee_invite(
        body.token, jwt_user.get("auth_user_id"), jwt_user.get("email"))
    # ONE SIGN-IN MAY BE BOTH A MEMBER OF STAFF AND A PORTAL EMPLOYEE (POST-A-549, decided 22-11-2026). A practice that
    # runs its own payroll here invites its own staff, at the address they already sign in with. The two doors read two
    # principals off the one sign-in and each reads only its own rows, so nothing is widened; what the page must NOT do
    # is ask such a person to "set a password", which would replace the one they sign in to the practice with. So the
    # answer says whether this sign-in is already a member of staff, read from the caller's own verified sign-in.
    result["staff_sign_in"] = _is_a_staff_sign_in(jwt_user.get("auth_user_id"))
    return api_response(True, result)


def _is_a_staff_sign_in(auth_user_id) -> bool:
    """Whether the sign-in is linked to a member of staff, in any practice. A read that fails is answered as "no" and
    reported: the page then offers the password step, which is what it always did, and the binding is already made."""
    if not auth_user_id:
        return False
    try:
        from repositories.user_repository import user_repo
        return bool(user_repo.find_linked_member(str(auth_user_id)))
    except Exception as swallowed:                      # noqa: BLE001 — reported; the fallback is the older behaviour
        from core.observability import capture_soft_failure
        capture_soft_failure(swallowed, operation="employee_portal.staff_sign_in_read")
        return False


# ── a person's rights over their data (DPDP Rules 2025, rules 9 and 14; POST-B-261) ────────────────────────────────────

PortalRequestKind = Literal["access", "correction", "erasure", "grievance", "consent_withdrawn", "nomination"]


class PortalDataRequestIn(BaseModel):
    kind: PortalRequestKind
    about: str = Field(..., min_length=1, max_length=2000)


@router.get("/data-rights")
def portal_data_rights(portal: dict = Depends(get_current_portal_client)):
    """What the firm publishes about a person's rights over their data, in the firm's own words, or that it has published nothing.
    The firm comes from the principal; nothing in the request names it."""
    return api_response(True, rights_notice.portal_view(data_rights_service.read_notice(portal["firm_id"]), ist_today()))


@router.post("/data-rights/requests")
def portal_data_request(body: PortalDataRequestIn, portal: dict = Depends(get_current_portal_client)):
    """Send the firm a request about the caller's own data: it lands in the firm's register, received today, against the caller's
    company, answered at the address the caller signs in with. Who is asking comes from the principal alone."""
    return api_response(True, data_rights_service.record_portal_request(portal, door="client_portal", kind=body.kind, about=body.about))

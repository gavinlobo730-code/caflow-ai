"""The GST registrations a client holds (GST-20).

CGST Act s.25(1) requires registration in every State or Union territory from
which a taxable supply is made, and s.25(2)'s proviso allows a separate
registration per place of business inside one state — so one legal person may
hold several GSTINs. `clients.gstin` holds the PRIMARY and this manages the
rest; `domain/gst/registrations.py` presents the union and decides everything.

WRITES ARE `client.write`, NOT a GST action, and the reason is where the
PRIMARY lives: `clients.gstin` is written under `client.write` by onboarding and
the client edit screen, and an additional registration is the same kind of fact
about the same entity. Giving it a GST action would mean an Executive who may
COMPUTE a return could also add the registration it is filed under, while being
unable to correct the primary sitting beside it. READS stay `gst.read`, because
every GST screen needs the list to render its selector and `_ALL_STAFF` already
reach those screens.

Nothing here transmits anything to any portal.
"""
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel
from domain.gst import hsn_digits, registrations as reg
from services import client_gst_registration_service as svc
from services import client_gst_turnover_service as turnover_svc
from models.iso_date import IsoDate, OptionalIsoDate

router = APIRouter(prefix="/api/client-gst-registrations",
                   tags=["client_gst_registrations"])


class RegistrationIn(BaseModel):
    """An additional registration.

    `state_code` is OPTIONAL and is derived from the GSTIN when omitted — a
    registration is state-wise, so the number already says which state. Sending
    one that disagrees is refused rather than silently overridden, because one
    of the two is then wrong and guessing which puts every supply under this
    registration in the wrong state.
    """
    client_id: str
    gstin: str
    state_code: Optional[str] = None
    registration_type: str = reg.REGULAR
    filing_frequency: str = reg.MONTHLY
    # Which s.10 rate a COMPOSITION registration pays (GST-25, migration 420).
    # Meaningless for any other registration_type; unrecorded is allowed (a
    # named gap on the CMP-08 statement, not a reason to refuse the row) but an
    # unrecognised value is refused — domain/gst/registrations.problem_with_new.
    composition_category: Optional[str] = None
    trade_name: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = None
    effective_from: OptionalIsoDate = None
    effective_to: OptionalIsoDate = None
    notes: Optional[str] = None


class CloseRegistrationIn(BaseModel):
    client_id: str
    effective_to: IsoDate


def _mock_enabled() -> bool:
    return not os.environ.get("SUPABASE_URL")


@router.get("/kinds")
def list_kinds(current_user: dict = Depends(rbac("gst", "read"))):
    """The registration types and filing frequencies, with which of them file
    GSTR-1 and GSTR-3B at all — so a screen holds labels and no statute.

    A composition dealer, an ISD, a s.51 deductor and a s.52 collector each owe
    a DIFFERENT form, and `other_return_form` names it. Offering them a GSTR-3B
    screen offers a return they must not file.

    `composition_categories` is served here rather than left for a screen to
    hardcode — a picker with its own copy of s.10's three categories is a
    second vocabulary of the exact kind this module exists to retire. Rates
    are read for the central half and, for the State half, in Maharashtra alone:
    `domain/gst/composition`'s header says what each rests on.
    """
    from domain.gst import composition as cmp
    return api_response(True, {
        "registration_types": [
            {
                "value": t,
                "files_gstr1_and_3b": t in reg.FILES_GSTR1_AND_3B,
                # Same boolean shape as files_gstr1_and_3b, so a screen never
                # has to hardcode the word "composition" to offer CMP-08.
                "files_cmp08": t == reg.COMPOSITION,
                # Same shape again, for GSTR-8 — never a "tcs_collector"
                # string comparison in the browser.
                "files_gstr8": t == reg.TCS_COLLECTOR,
                # Same shape again, for GSTR-5 (POST-A-966), GSTR-6 and GSTR-7 (POST-B-102).
                "files_gstr5": t == reg.NON_RESIDENT, "files_gstr6": t == reg.ISD, "files_gstr7": t == reg.TDS_DEDUCTOR,
                # Same shape again, for GSTR-4 Annual — the same COMPOSITION
                # registrations that file CMP-08 also file this annually.
                "files_gstr4_annual": t == reg.COMPOSITION,
                "other_return_form": reg.OTHER_RETURN_FORMS.get(t),
            }
            for t in reg.REGISTRATION_TYPES
        ],
        "filing_frequencies": list(reg.FILING_FREQUENCIES),
        # Every value a stored row may hold, each with its Rule 7 label; `offered` is false for the old single
        # manufacturer-or-trader value, which a screen shows only on a registration already holding it (POST-A-742).
        "composition_categories": [
            {"value": c, "rate_bps": cmp.COMPOSITION_RATE_BPS[c], "label": cmp.CATEGORY_LABELS[c],
             "offered": c in cmp.OFFERED_CATEGORIES,
             "taxable_supplies_only": c in cmp.TAXABLE_SUPPLIES_ONLY}
            for c in cmp.COMPOSITION_CATEGORIES
        ],
        # No State is chosen yet on this form, and only one State's own rate is held.
        "composition_rates_verified": False,
        "composition_rates_note": cmp.RATE_NOTE_ANY_STATE,
    })


@router.get("")
def list_registrations(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Every GSTIN this client holds, primary first."""
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, [])
    from core.supabase_client import get_supabase
    return api_response(True, svc.listing(
        get_supabase(), current_user.get("firm_id"), client_id))


@router.post("")
def add_registration(
    data: RegistrationIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    assert_client_access(current_user, data.client_id)
    if _mock_enabled():
        return api_response(True, {"id": "mock-registration", **data.model_dump()})
    # THE SERVICE ROLE, for all three writes (add, close, withdraw). Under
    # USE_USER_JWT the request runs as `authenticated`, which holds only SELECT
    # on client_gst_registrations and whose one permissive policy is a SELECT —
    # so every write here failed as 42501. The authorisation is the two lines
    # above, not RLS: rbac("client", "write") and assert_client_access. The
    # service stamps firm_id on the insert and filters on firm_id AND client_id
    # on every update, which is what stands in for the policy that is bypassed.
    # Same shape as routers/bills_of_entry.py and routers/fixed_assets.py.
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    row = svc.create(
        get_service_supabase(), current_user.get("firm_id"), data.client_id,
        gstin=data.gstin, state_code=data.state_code,
        registration_type=data.registration_type,
        filing_frequency=data.filing_frequency, trade_name=data.trade_name,
        address_line1=data.address_line1, address_line2=data.address_line2,
        city=data.city, pincode=data.pincode,
        effective_from=data.effective_from, effective_to=data.effective_to,
        notes=data.notes, composition_category=data.composition_category,
        actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "client_gst_registration",
              row.get("id") or "", "create",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=row)
    return api_response(True, row)


@router.post("/{registration_id}/close")
def close_registration(
    registration_id: str,
    data: CloseRegistrationIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    """Record a CGST Act s.29 cancellation or surrender.

    Not a delete: the returns for every period the registration was live are
    still owed, and the rows already prepared are keyed on its GSTIN.
    """
    assert_client_access(current_user, data.client_id)
    if _mock_enabled():
        return api_response(True, {"id": registration_id,
                                   "effective_to": data.effective_to})
    # The service role — see add_registration. And the CLIENT the caller was
    # just authorised for travels into the update: under the service role the
    # row is found by id and firm alone otherwise, so an Executive assigned to
    # one client could close a registration belonging to another in the firm
    # by sending their own client_id beside somebody else's registration id.
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    row = svc.close(get_service_supabase(), current_user.get("firm_id"),
                    registration_id, client_id=data.client_id,
                    effective_to=data.effective_to)
    log_event(current_user.get("firm_id") or "", "client_gst_registration",
              registration_id, "close",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              new_data={"effective_to": data.effective_to})
    return api_response(True, row)


@router.delete("/{registration_id}")
def withdraw_registration(
    registration_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("client", "write")),
):
    """Remove a registration recorded in error. Refused once a return has been
    prepared under it — a registration that ENDED is closed, not withdrawn."""
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": registration_id, "deleted": True})
    # The service role and the asserted client, for close_registration's
    # reasons.
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    row = svc.withdraw(get_service_supabase(), current_user.get("firm_id"),
                       registration_id, client_id=client_id)
    log_event(current_user.get("firm_id") or "", "client_gst_registration",
              registration_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data=row)
    return api_response(True, {"id": registration_id, "deleted": True})


# ── Aggregate turnover (GST-17) ──────────────────────────────────────────────
#
# WHY IT LIVES BESIDE THE REGISTRATIONS rather than on a GST-workspace route:
# it is the same KIND of fact — something about the client's own registration
# status that no book of theirs can answer — and it takes the same permission
# split for the same reason. Reading it is `gst.read`, because every GSTR-1
# screen needs it to say which HSN requirement applies; writing it is
# `client.write`, because it is a fact about the entity and not a return.


class TurnoverIn(BaseModel):
    """One financial year's CGST s.2(6) aggregate turnover.

    `financial_year` is the year the figure MEASURES. The preceding-year hop
    that Notification 78/2020 requires is done when the return is built
    (`hsn_digits.governing_financial_year`), so a CA records what happened in a
    year rather than working out which return it will govern.
    """
    client_id: str
    financial_year: FYLabel
    aggregate_turnover_paise: int
    source_note: Optional[str] = None


@router.get("/turnover")
def list_turnover(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Every aggregate turnover recorded for this client, newest year first.

    Also says which year governs a return being prepared NOW and whether that
    one is recorded — the question a CA opening the GSTR-1 screen actually has,
    and one a bare list makes them work out.
    """
    assert_client_access(current_user, client_id)
    from core.ist_clock import ist_today
    governing_fy = hsn_digits.governing_financial_year(ist_today().isoformat())
    if _mock_enabled():
        return api_response(True, {
            "years": [], "governing_financial_year": governing_fy,
            "governing_turnover_paise": None,
            "note": hsn_digits.TURNOVER_NOT_RECORDED,
        })
    from core.supabase_client import get_supabase
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    years = turnover_svc.list_for_client(db, firm_id, client_id)
    governing = turnover_svc.turnover_for_fy(db, firm_id, client_id, governing_fy)
    return api_response(True, {
        "years": years,
        "governing_financial_year": governing_fy,
        # None means NO ROW — never 0, which is a client who turned over
        # nothing. The screen renders the two differently.
        "governing_turnover_paise": governing,
        "note": None if governing is not None else hsn_digits.TURNOVER_NOT_RECORDED,
    })


@router.put("/turnover")
def record_turnover(
    data: TurnoverIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    """Record or correct one year's aggregate turnover.

    PUT rather than POST: (client, financial_year) is migration 401's unique
    key, so recording 2025-26 twice is a correction and not a second figure.
    """
    assert_client_access(current_user, data.client_id)
    if data.aggregate_turnover_paise < 0:
        raise HTTPException(status_code=422, detail="Aggregate turnover cannot be negative.")
    if _mock_enabled():
        return api_response(True, {"id": "mock-turnover", **data.model_dump()})
    from core.supabase_client import get_supabase
    from services.audit_service import log_event
    row = turnover_svc.record(
        get_supabase(), current_user.get("firm_id"), data.client_id,
        data.financial_year, data.aggregate_turnover_paise,
        source_note=data.source_note, recorded_by=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "client_gst_turnover",
              row.get("id") or "", "record",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=row)
    return api_response(True, row)

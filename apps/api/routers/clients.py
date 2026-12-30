from typing import Any
import logging

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from models.client import ClientCreate, ClientUpdate
from models.common import api_response
from core.permissions import rbac
from repositories.client_repository import client_repo
from repositories.compliance_records_repository import compliance_records_repo
from repositories.task_repository import task_repo
from repositories.ai_insights_repository import ai_insights_repo
from repositories.engagement_repository import engagement_repo
from repositories.invoice_repository import invoice_repo
from mock_data import MOCK_ACTIVITY_LOGS
from core import db_provider
from services import client_document_store, workflow_events
from services.audit_service import log_event
from services.internal_client_service import assert_can_view_client
from core.authz import effective_client_ids, can_access_client
from core.ist_clock import ist_today
from domain.day_text import day_text
from domain.gst.registrations import number_problem
from domain.practice.compliance_overdue import is_filed, is_settled, overdue_records

router = APIRouter(prefix="/api/clients", tags=["clients"])
_logger = logging.getLogger("caflow.clients")


def _supabase_enabled() -> bool:
    """True when a real Supabase backend is configured (i.e. not mock mode).
    Mirrors the _db() guard used elsewhere so DB-only blocker checks are skipped
    in mock mode and never crash on a missing client."""
    import os
    return bool(os.environ.get("SUPABASE_URL"))


def _assert_firm(client: dict, current_user: dict) -> None:
    """Raise 404 if client belongs to a different firm, or is outside the
    caller's client-assignment scope (M2 — Executive/Reviewer/Manager only
    see clients assigned to them; only Partner is firm-wide, per
    core.authz._FIRMWIDE_ROLES). Both branches share the same message so a
    caller cannot distinguish "hidden" from "missing" (message-oracle)."""
    firm_id = current_user.get("firm_id")
    if client.get("firm_id") and client["firm_id"] != firm_id:
        raise HTTPException(status_code=404, detail="Client not found")
    if not can_access_client(current_user, client.get("id")):
        raise HTTPException(status_code=404, detail="Client not found")


def _could_not_check(what: str) -> HTTPException:
    """The refusal for a delete blocker that could not be READ. Called inside the `except` that caught the failure.

    A blocker that cannot be checked is not an absent blocker: answering "nothing blocks this" because a table did not
    answer is how a client with live fees or a live engagement letter got deleted behind a bare `except: pass`
    (POST-A-231). The delete is refused in words, and nothing is changed, so the person can simply try again."""
    _logger.exception("client delete: could not check %s", what)
    return HTTPException(
        status_code=503,
        detail=f"Could not check whether this client has {what}, so it has not been deleted. "
               "Please try again in a moment; nothing was changed.",
    )


def _document_count(firm_id: str, client_id: str) -> int:
    """How many live documents the client has in the one store."""
    return client_document_store.live_count(db_provider.request_db() if _supabase_enabled() else None, firm_id, client_id)


def _document_blocker(firm_id: str, client_id: str) -> list[str]:
    try:
        n = _document_count(firm_id, client_id)
    except Exception as exc:
        raise _could_not_check("documents kept for the client") from exc
    return [f"{n} document(s) attached"] if n else []


def _check_delete_blockers(client_id: str, firm_id: str, client_pan: str | None = None) -> list[str]:
    """
    Return human-readable blockers that prevent permanent deletion.
    Historical records must be fully resolved before a client can be deleted.
    IT Act Section 139 / CGST Act Section 37 — obligations persist until filed.

    client_pan (optional) lets the DSC check match firm-scoped DSC records by PAN.
    A lookup that FAILS refuses the delete (503, `_could_not_check`) and never reads as "no blocker": the delete is
    the irreversible-looking act, so doubt goes the safe way. The two fee blockers are COUNTS read with the privileged
    client after the route has authorised the caller, because `client:delete` can be granted to someone who may not
    read the practice's fees and their own sign-in would see none (POST-A-231, migration 495).
    """
    blockers: list[str] = []

    active_records = [
        r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id)
        if not is_settled(r.get("status"))
    ]
    if active_records:
        blockers.append(
            f"{len(active_records)} active compliance record(s) not yet filed"
        )

    active_work = [
        t for t in task_repo.find_all(firm_id=firm_id, client_id=client_id)
        if t.get("status") != "completed"
    ]
    if active_work:
        blockers.append(f"{len(active_work)} active work item(s)")

    blockers += _document_blocker(firm_id, client_id)

    # ── Active fee engagements (fee_engagements table; DB-only, skip in mock) ──
    # Ongoing billing relationships must be closed before the client is removed. A COUNT, read with the privileged
    # client (see the docstring), so a caller who may delete a client but not read fees still meets this blocker.
    if _supabase_enabled():
        try:
            n = engagement_repo.count_active_for_client(firm_id, client_id)
        except Exception as exc:
            raise _could_not_check("active fee engagements") from exc
        if n > 0:
            blockers.append(f"{n} active fee engagement(s)")

    # ── Active engagement letters (engagements table) ──────────────────────────
    # CGST Act Section 31 — a live engagement letter documents an active mandate.
    _TERMINAL_LETTER_STATUSES = ("Rejected", "Expired")
    active_letters = 0
    if _supabase_enabled():
        try:
            from core.supabase_client import get_supabase
            res = (
                get_supabase()
                .table("engagements")
                .select("id, status")
                .eq("firm_id", firm_id)
                .eq("client_id", client_id)
                .execute()
            )
            active_letters = len([
                e for e in (res.data or [])
                if e.get("status") not in _TERMINAL_LETTER_STATUSES
            ])
        except Exception as exc:
            raise _could_not_check("active engagement letters") from exc
    else:
        try:
            from routers.engagement_letters import _MOCK_ENGAGEMENTS
            active_letters = len([
                e for e in _MOCK_ENGAGEMENTS
                if e.get("firm_id") == firm_id
                and e.get("client_id") == client_id
                and e.get("status") not in _TERMINAL_LETTER_STATUSES
            ])
        except Exception:
            active_letters = 0
    if active_letters > 0:
        blockers.append(f"{active_letters} active engagement letter(s)")

    # ── Fee invoices on record (financial history must not be orphaned) ────────
    # A COUNT of the live (not deleted) invoices, read with the privileged client, for the reason above.
    try:
        n_invoices = invoice_repo.count_live_for_client(firm_id, client_id)
    except Exception as exc:
        raise _could_not_check("fee invoices on record") from exc
    if n_invoices > 0:
        blockers.append(f"{n_invoices} fee invoice(s) on record")

    # ── DSC records registered to this client's PAN (firm-scoped, DB-only) ──────
    # dsc_records is firm-scoped (no client_id) but carries a pan column.
    if client_pan and _supabase_enabled():
        try:
            from core.supabase_client import get_supabase
            reader: Any = get_supabase()
            res = (
                reader
                .table("dsc_records")
                .select("id", count="exact")
                .eq("firm_id", firm_id)
                .eq("pan", client_pan)
                .execute()
            )
            n = res.count if res.count is not None else len(res.data or [])
            if n > 0:
                blockers.append(f"{n} DSC record(s) registered to this PAN")
        except Exception as exc:
            raise _could_not_check("digital signature certificates registered to this client") from exc

    return blockers


@router.get("")
def list_clients(
    include_archived: bool = Query(False, description="Include archived clients"),
    include_test: bool = Query(True, description="Include test clients"),
    current_user: dict = Depends(rbac("client", "read")),
):
    firm_id = current_user.get("firm_id")
    clients = client_repo.find_all(
        firm_id=firm_id,
        include_archived=include_archived,
        include_test=include_test,
    )
    # M2: assignment scope — Executive/Reviewer only see clients assigned to them
    # (Partner/Manager firm-wide ⇒ effective set is None ⇒ no filtering).
    eff = effective_client_ids(current_user)
    if eff is not None:
        clients = [c for c in clients if str(c.get("id")) in eff]
    return api_response(True, {"clients": clients, "total": len(clients)})


@router.get("/{client_id}")
def get_client_workspace(client_id: str = Path(...), current_user: dict = Depends(rbac("client", "read"))):
    firm_id = current_user.get("firm_id")
    client = client_repo.find_by_id(client_id, firm_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    _assert_firm(client, current_user)
    # Guardrail G1: the internal practice client is Partner-only (404 to non-partners).
    assert_can_view_client(client, current_user)

    # R3.13d: compliance_tasks (System B) is being retired — compliance_records
    # (System A) is the canonical obligation entity. Status vocabulary differs
    # (System A: Not Started/Awaiting Documents/In Progress/Ready For Review/
    # Ready To File/Filed/Completed/Overdue — capitalized, not System B's
    # lowercase pending/in_progress/filed/overdue/not_applicable).
    tasks = compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id)
    open_compliance = [t for t in tasks if not is_settled(t.get("status"))]
    insights = ai_insights_repo.find_all(firm_id=firm_id, client_id=client_id)
    client_tasks = task_repo.find_all(firm_id=firm_id, client_id=client_id)

    # activity_logs: no dedicated repo yet — filter mock by client_id as read-only fallback
    activity = [a for a in MOCK_ACTIVITY_LOGS if a.get("client_id") == client_id]

    open_tasks = [t for t in client_tasks if t.get("status") != "completed"]
    completed_tasks = [t for t in client_tasks if t.get("status") == "completed"]
    today_iso = ist_today().isoformat()

    upcoming = sorted(open_compliance, key=lambda t: t.get("due_date", ""))[:5]

    return api_response(True, {
        "profile": client,
        "compliance_tasks": tasks,
        "upcoming_deadlines": upcoming,
        "recent_activity": sorted(activity, key=lambda a: a.get("created_at", ""), reverse=True)[:10],
        "ai_insights": [i for i in insights if i.get("status") in ("open", "acknowledged")],
        "open_tasks": open_tasks,
        "completed_tasks": completed_tasks[:5],
        "task_summary": {
            "open": len(open_tasks),
            "completed": len(completed_tasks),
            "overdue": len([t for t in open_tasks if t.get("due_date") and t["due_date"] < today_iso]),
            "review_required": len([t for t in open_tasks if t.get("status") == "review_required"]),
        },
        "summary": {
            "total_tasks": len(tasks),
            # Derived by date: nothing writes the stored word "Overdue" when a due date passes (domain/practice/compliance_overdue).
            "overdue_count": len(overdue_records(tasks, ist_today())),
            "pending_count": sum(1 for t in tasks if t.get("status") == "Not Started"),
            "filed_count": sum(1 for t in tasks if is_filed(t.get("status"))),
            "document_count": _document_count(firm_id, client_id),
            "open_insights": sum(1 for i in insights if i.get("status") == "open"),
        }
    })


# Fields of ClientCreate that mean "not stated" when None and whose column is
# NOT NULL DEFAULT: PostgREST inserts exactly the keys it is sent, so a JSON null
# is written as NULL and the column's default never applies. The key is left
# out instead, and the database says what the default is.
_OMITTED_WHEN_NOT_STATED = ("gst_registration_type", "gst_advance_tax_applicable")

# The fields an edit may empty (POST-A-619): sent as null or "", the stored value is taken away. Every other field
# keeps its value when an edit sends nothing for it, because its column may not be empty.
_CLEARABLE = frozenset({"gstin", "state_code", "address_line1", "mobile", "email", "city", "state", "pincode",
                        "gst_registration_date", "gst_registration_end_date", "composition_category", "notes"})
_PRACTICE_IDENTITY = ("pan", "gstin", "state_code")


def _gst_profile(row: dict) -> tuple[str, ...]:
    """What of the client's main GST registration decides which returns it owes: how often it files, what kind it is, and the days it began and ended.
    A frequency may be the enum member or a plain string: the member is a real `str`, so .strip().lower() gives "quarterly" for either, where str() of the
    member would give "GSTFilingFrequency.QUARTERLY"."""
    return ((row.get("gst_filing_frequency") or "monthly").strip().lower(), (row.get("gst_registration_type") or "regular").strip().lower(),
            str(row.get("gst_registration_date") or "")[:10], str(row.get("gst_registration_end_date") or "")[:10])


def _refuse_a_registration_that_ends_before_it_begins(row: dict) -> None:
    began, ended = (str(row.get(c) or "")[:10] for c in ("gst_registration_date", "gst_registration_end_date"))
    if began and ended and ended < began:
        raise HTTPException(status_code=422, detail=(
            f"The GST registration cannot have ended on {day_text(ended)}, before it took effect on {day_text(began)}."))


def _refuse_a_number_of_another_kind(row: dict, sent: dict) -> None:
    """The number and the kind of registration it is for go together, whichever of the two an edit sends (POST-B-102)."""
    problem = number_problem(row.get("gst_registration_type"), row.get("gstin")) if {"gstin", "gst_registration_type"} & set(sent) else None
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _new_client_row(body: ClientCreate, firm_id: str) -> dict:
    """The row POST /api/clients inserts.

    ``gst_registration_type`` is None on a body that does not name one, and
    migration 420 made the column ``NOT NULL DEFAULT 'regular'`` -- so sending
    the null answered every create that did not state a registration type
    with 400 "A required value was missing" (found by driving the demo
    seeder, whose clients all omit it). The web inserts clients over
    PostgREST and never meets this door; only the API client and the seeder
    do. The class is "a model default of None over a NOT NULL DEFAULT column";
    this door has the one such field.
    """
    data = {**body.model_dump(), "firm_id": firm_id}
    for key in _OMITTED_WHEN_NOT_STATED:
        if data.get(key) is None:
            data.pop(key, None)
    return data


@router.post("")
def create_client(body: ClientCreate, current_user: dict = Depends(rbac("client", "write"))):
    firm_id = current_user.get("firm_id")
    data = _new_client_row(body, firm_id)
    _refuse_a_registration_that_ends_before_it_begins(data)
    client = client_repo.create(data)
    log_event(firm_id, "client", client.get("id",""), "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data=client)
    workflow_events.client_created(str(firm_id), client.get("id"))
    return api_response(True, {"client": client})


@router.patch("/{client_id}")
def update_client(client_id: str, body: ClientUpdate, current_user: dict = Depends(rbac("client", "write"))):
    firm_id = current_user.get("firm_id")
    existing = client_repo.find_by_id(client_id, firm_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Client not found")
    _assert_firm(existing, current_user)
    if body.status and body.status.value == "archived":
        raise HTTPException(
            status_code=400,
            detail="Use POST /api/clients/{id}/archive to archive a client"
        )
    sent = body.model_dump(exclude_unset=True)
    updates = {k: v for k, v in sent.items() if v is not None or k in _CLEARABLE}
    _refuse_a_registration_that_ends_before_it_begins({**existing, **updates})
    _refuse_a_number_of_another_kind({**existing, **updates}, updates)
    # The firm's own practice client keeps its tax identity on its own Partner-only door (PracticeIdentityUpdate).
    if existing.get("is_internal") and any(k in updates and updates[k] != existing.get(k) for k in _PRACTICE_IDENTITY):
        raise HTTPException(
            status_code=409,
            detail="The firm's own PAN, GSTIN and state are changed in the practice's identity settings, not here.")
    # Read BEFORE client_repo.update(): in mock mode CLIENT_INDEX hands back
    # the SAME mutable dict from both find_by_id and update, so capturing the
    # pre-change frequency after the write would silently read the value the
    # write just set (old == new always, every switch a no-op).
    before = dict(existing)
    updated = client_repo.update(client_id, updates, firm_id=firm_id)
    log_event(firm_id, "client", client_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={k: before.get(k) for k in updates}, new_data=updates)

    # apex-overview-practice-01: a GST filing-frequency switch (Rule 61A) was
    # written straight to clients.gst_filing_frequency with no reconciliation
    # of the compliance_records already generated at the OLD frequency — so
    # the sidebar correctly showed "quarterly" while the compliance calendar
    # kept the stale monthly GSTR-1/GSTR-3B rows (they were never regenerated
    # until the NEXT unrelated obligation-generation sweep, and even then the
    # narrow dedup key silently dropped every new quarterly row — see
    # compliance_obligation_service._reconcile_stale_gst_obligations).
    # Trigger the reconciliation on the write that actually changes the
    # frequency, so a switch takes effect on the calendar immediately rather
    # than waiting on an unrelated run. Best-effort: a failure here must not
    # fail the client update itself (the same posture as the audit/timeline
    # hooks above and generate_for_engagement's own _audit_timeline_generate).
    old_gst_profile, new_gst_profile = _gst_profile(before), _gst_profile({**before, **updates})
    if old_gst_profile != new_gst_profile:
        try:
            from services.compliance_obligation_service import generate_due
            generate_due(firm_id, client_id=client_id, actor=current_user)
        except Exception:
            _logger.exception(
                "GST registration details changed for client %s but the compliance "
                "calendar could not be reconciled — run POST "
                "/api/compliance/obligations/generate for this client.", client_id)
    return api_response(True, {"client": updated})


@router.post("/{client_id}/archive")
def archive_client(client_id: str, current_user: dict = Depends(rbac("client", "write"))):
    firm_id = current_user.get("firm_id")
    client = client_repo.find_by_id(client_id, firm_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    _assert_firm(client, current_user)
    if client.get("status") == "archived":
        raise HTTPException(status_code=409, detail="Client is already archived")
    actor_id = current_user.get("auth_user_id")
    updated = client_repo.archive(client_id, actor_id=actor_id, firm_id=firm_id)
    log_event(firm_id, "client", client_id, "archive",
              actor_id=actor_id, actor_email=current_user.get("email"),
              old_data={"status": client.get("status")},
              new_data={"status": "archived"})
    return api_response(True, {"client": updated})


@router.post("/{client_id}/restore")
def restore_client(client_id: str, current_user: dict = Depends(rbac("client", "write"))):
    firm_id = current_user.get("firm_id")
    client = client_repo.find_by_id(client_id, firm_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    _assert_firm(client, current_user)
    if client.get("status") != "archived":
        raise HTTPException(status_code=409, detail="Client is not archived")
    actor_id = current_user.get("auth_user_id")
    updated = client_repo.restore(client_id, actor_id=actor_id, firm_id=firm_id)
    log_event(firm_id, "client", client_id, "restore",
              actor_id=actor_id, actor_email=current_user.get("email"),
              old_data={"status": "archived"},
              new_data={"status": "active"})
    return api_response(True, {"client": updated})


@router.delete("/{client_id}")
def delete_client(client_id: str, current_user: dict = Depends(rbac("client", "delete"))):
    """
    Soft-delete a client (Partner only). Blocked when any historical records exist.
    Historical data is never hard-deleted — only the client row is hidden.
    Callers should archive the client instead when records are present.
    """
    firm_id = current_user.get("firm_id")
    client = client_repo.find_by_id(client_id, firm_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    _assert_firm(client, current_user)

    blockers = _check_delete_blockers(client_id, firm_id, client_pan=client.get("pan"))
    if blockers:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Client cannot be permanently deleted because historical records exist. Archive the client instead.",
                "blockers": blockers,
            },
        )

    actor_id = current_user.get("auth_user_id")
    success = client_repo.soft_delete(client_id, actor_id=actor_id, firm_id=firm_id)
    if not success:
        raise HTTPException(status_code=500, detail="Delete failed")
    log_event(firm_id, "client", client_id, "delete",
              actor_id=actor_id, actor_email=current_user.get("email"),
              old_data={"client_name": client.get("client_name"), "status": client.get("status")},
              new_data={"deleted": True})
    return api_response(True, {"message": "Client deleted", "client_id": client_id})

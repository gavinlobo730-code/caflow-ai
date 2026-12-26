"""Whose payroll a request may touch, asked by every payroll route: the employee is one of the client the caller named, and the firm runs payroll for that
client. Both stood in `routers/payroll` until 26-12-2026 and moved down when a second router needed them (POST-A-806); the router keeps their names."""
from __future__ import annotations

import logging

from fastapi import HTTPException

from core import db_provider

_logger = logging.getLogger("caflow.payroll")


def employee_of_client(db, current_user: dict, employee_id: str, client_id: str, columns: str = "id") -> dict:
    """The employee row, or the 404 "Employee not found" unless the employee belongs to THIS client of this firm.

    For a handler that takes the client from the request (a body field or a query parameter) and the employee from the path or
    the body. `assert_client_access` on the client the caller named proves only that THEY may act on that client; it says nothing
    about the employee, and these routes read and write with the privileged client, so an employee of another client of the
    same firm was reached by naming one's own client beside the other's employee id (and the settlement route then posted into
    the named client's books and resigned the other client's employee). The read is filtered by the firm AND the client, so a
    missing employee and one in another client answer with the same words. The caller has already asserted the client."""
    rows = (db_provider.privileged_for(db).table("payroll_employees").select(columns)
            .eq("id", employee_id).eq("firm_id", current_user["firm_id"])
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Employee not found")
    return rows[0]


def assert_payroll_enabled(db, firm_id: str, client_id: str) -> None:
    """Refuse a payroll WRITE for a client the firm has not switched payroll on for.

    WRITES ONLY, and that asymmetry is the point (migration 332). A client whose
    payroll the firm has stopped running still has Form 16s to issue, an ECR
    history somebody may be asked about, and payslips the employee portal serves.
    Blocking those would make switching payroll off destructive rather than
    administrative, and nobody would dare use the switch.

    NO ROW MEANS NOT ENABLED. client_payroll_settings is sparse — migration 326
    created it for the input cut-off, which most clients have never set — so
    absence is the ordinary state and it is the same answer as false. Migration
    332 backfilled a true row for every client that already had an employee or a
    run, so this cannot switch off a payroll somebody is already running.

    Mock mode has no database and no settings; the guard is a no-op there, the
    same way assert_practice_payroll_is_the_partners's lookup is.
    """
    if not db:
        return

    # Read directly rather than through _payroll_settings, which swallows a
    # failed read into {}. Here the two answers are not the same: "this client
    # is not a payroll client" is a settled fact and a 403, while "the settings
    # could not be read" is a transient failure and must not be reported as the
    # firm having made a decision it did not make. A CA told payroll is switched
    # off would go looking for a Partner to switch it on, and find it already on.
    try:
        # NOT `.maybe_single().execute().data` directly: on THIS deployed
        # postgrest-py version, zero matching rows makes execute() itself
        # return None (not a response object carrying data=None) — confirmed
        # live, 'NoneType' object has no attribute 'data', for exactly the
        # client that has never had a client_payroll_settings row (the
        # ordinary state for a brand-new payroll client per this function's
        # own comment above). Every other .maybe_single().execute().data call
        # in this codebase shares the same assumption and the same exposure;
        # this is the one confirmed live so it is the one fixed here — see the
        # audit tracker for the rest.
        resp = (db_provider.privileged_for(db).table("client_payroll_settings").select("payroll_enabled")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .maybe_single().execute())
        row = (resp.data if resp else None) or {}
    except Exception as exc:
        # document_failure_detail tells a caller-fault (a real DB refusal,
        # SQLSTATE-carrying) apart from an infrastructure fault apart from a
        # transient one — see core/exceptions.py. The bare "Try again" this
        # replaced said the same thing for all three, so a genuine permission
        # or schema fault here read exactly like a network blip and stayed
        # unactionable through two rounds of live testing.
        from core.exceptions import document_failure_detail
        _logger.exception("payroll enablement read failed for client=%s", client_id)
        raise HTTPException(
            status_code=503,
            detail=document_failure_detail(
                exc, action="check whether payroll is switched on for this client, so nothing was written")) from exc

    if not row.get("payroll_enabled"):
        raise HTTPException(
            status_code=403,
            # Names the control that exists: the "Switch on" beside the Payroll
            # heading on the client's own Payroll page. This used to say
            # "Payroll → Settings", a screen that has never existed.
            detail=("Payroll is not switched on for this client. Someone who may switch payroll on does it "
                    "from the client's Payroll page (Switch on, under the "
                    "Payroll heading); until then nothing payroll can be created "
                    "for them. Existing payroll records stay readable."))

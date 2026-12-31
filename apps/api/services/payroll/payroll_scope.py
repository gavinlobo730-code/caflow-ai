"""Who may reach a payroll run, an employee or a payslip, and which client it belongs to.

`core.authz` makes only the Partner firm-wide; a Manager, an Executive and a Reviewer see the clients in `user_client_assignments`.
"""

from fastapi import HTTPException
from typing import Optional
from datetime import date
from core.authz import assert_client_access, filter_by_client
from core.ist_clock import month_end_date
from services.internal_client_service import assert_practice_payroll_is_the_partners, get_internal_client_id
from domain.payroll import wage_base


def _the_firms_clients_only(current_user: dict, rows: list[dict]) -> list[dict]:
    """A payroll list that names no client is a list across the firm's CLIENTS: narrowed to the caller's own, and WITHOUT the
    practice's own staff.

    Guardrail G2 says the practice is not one of the firm's clients to list or count. That cost nothing here while the practice
    could have no payroll (G4 was a cap until 21-11-2026). Now that the firm runs its own staff's payroll on the practice client
    (POST-A-532), every list below that answers across clients (the roster with no client named, the runs, the attendance and
    declaration boards, the hub, the exceptions) would have put a Partner's own colleagues among their clients' employees, under
    a client name the screens cannot show because every client picker leaves the practice out. So the firm-wide answer leaves it
    out too, for everybody, and the practice's payroll is reached by NAMING the practice (from My practice), where the door asks
    whose it is. `filter_by_client` is the assignment narrowing, unchanged; this is that, and then G2."""
    rows = filter_by_client(current_user, rows)
    practice = get_internal_client_id(current_user.get("firm_id"))
    if not practice:
        return rows
    return [r for r in rows if str(r.get("client_id") or "") != str(practice)]


def _the_practice_when_named(current_user: dict, client_id: Optional[str]) -> Optional[str]:
    """The practice's client id when a firm-wide payroll list was opened FOR the practice, by a Partner; None otherwise.

    The firm-wide lists leave the practice out (`_the_firms_clients_only`, G2), and three of them are the only place a
    thing about the firm's own staff can be read at all: the attendance sheet, the leave ledger, and the line on a
    client's Payroll page that says whether payroll is switched on. Each takes the client its screen was opened for and
    adds that one client's rows when it is the practice. Any OTHER id is ignored here and never refused: on these
    lists it only preselects a picker, the list itself is already narrowed to the caller's clients, and a stale id in
    a bookmarked address must not turn the whole sheet into a 404. The practice named by somebody who is not a Partner
    IS refused, as not found (G1), by the same two checks every payroll door for one client makes."""
    if not client_id:
        return None
    practice = get_internal_client_id(current_user.get("firm_id"))
    if not practice or str(practice) != str(client_id):
        return None
    assert_client_access(current_user, client_id)
    assert_practice_payroll_is_the_partners(client_id, current_user)
    return str(practice)


def _month_label(fy: Optional[str], month: Optional[int]) -> str:
    """"YYYY-MM" for a calendar month of a financial year, or "" where the period is not known, which no rule that begins on a day reads as begun."""
    end = wage_base.month_end(fy, month)
    return end.isoformat()[:7] if end else ""


def _fy_for_month(month: str) -> Optional[str]:
    """Indian FY label for a "YYYY-MM" payroll month — April to March."""
    try:
        y, m = int(month[:4]), int(month[5:7])
    except (ValueError, IndexError):
        # Not a YYYY-MM month: None, no financial year, never a guessed one.
        return None
    start = y if m >= 4 else y - 1
    return f"{start}-{str(start + 1)[2:]}"


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router did not import core.authz at all, and
# it is the most sensitive surface the sweep has reached: individual salaries,
# PAN, PF/ESI numbers, employee bank details, and endpoints that finalize,
# DISBURSE and reverse a payroll run.
#
#   * `payroll_employees`, `payroll_runs`, `salary_structures` — client_id
#     NOT NULL. Guarded directly.
#   * `payroll_slips` — a `run_id` and an `employee_id` and NOTHING else: no
#     client_id, and no firm_id either. One person's payslip is stored in a
#     table with no tenant column at all, so it is scoped through its run.
#     (Tenant scoping for the PDF already lived in payslip_pdf_service; what
#     was missing is the client check on top of it.)
def _run_client_id(db, current_user: dict, run_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for a payroll run, firm-scoped."""
    rows = (db.table("payroll_runs").select("client_id")
            .eq("id", run_id).eq("firm_id", current_user["firm_id"])
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_run_scope(db, current_user: dict, run_id: str) -> Optional[str]:
    """404 unless the caller may act on this payroll run's client.

    404 rather than 403, and the same 404 as "no such run" — otherwise the
    status code becomes an oracle for which run ids are real.
    """
    found, client_id = _run_client_id(db, current_user, run_id)
    if not found:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    assert_client_access(current_user, client_id, detail="Payroll run not found")
    return client_id


def _assert_employee_scope(db, current_user: dict, employee_id: str) -> Optional[str]:
    rows = (db.table("payroll_employees").select("client_id")
            .eq("id", employee_id).eq("firm_id", current_user["firm_id"])
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Employee not found")
    assert_client_access(current_user, rows[0].get("client_id"), detail="Employee not found")
    return rows[0].get("client_id")


def _assert_slip_scope(db, current_user: dict, slip_id: str) -> Optional[str]:
    """A payslip has no tenant column of its own — resolve its run first.

    Two hops, and the FIRST one cannot be firm-scoped because payroll_slips has
    no firm_id: the run lookup is what establishes both the firm and the client,
    which is why it must not be skipped when the slip row is found.
    """
    rows = (db.table("payroll_slips").select("run_id")
            .eq("id", slip_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Salary slip not found")
    return _assert_run_scope(db, current_user, rows[0]["run_id"])


#: The financial year's calendar months in order — April (4) to March (3).
_FY_MONTH_ORDER = (4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3)


def _month_end_in_the_fy_of(on: Optional[date], month: int) -> Optional[date]:
    """The last day of `month` (1-12) in the financial year `on` falls in; no date stays no date (current law)."""
    if on is None:
        return None
    opening = on.year if on.month >= 4 else on.year - 1
    return date.fromisoformat(month_end_date(f"{opening if month >= 4 else opening + 1}-{month:02d}"))

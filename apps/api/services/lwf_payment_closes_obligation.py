"""A Labour Welfare Fund payment recorded on the payroll hand-off closes that State's period on the compliance calendar, by the ESI rule (POST-A-934).

THE RULE is `esi_deposit_closes_obligation.decide`, asked of one STATE's period: the payment is recorded as paid, payroll has a finalised run for the month
of the count day whose payslips carry the fund for employees of that State, the amount is at least both shares together, and it was paid by the Act's own
day. A late or a short payment is left open with its own sentence. An entry for a month with no count day closes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records a payment the CA has already made to the Board. It transmits nothing.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain import compliance_engine as ce
from domain.compliance import dates_in_force
from domain.payroll import lwf
from services import esi_deposit_closes_obligation as esi
from services import lwf_service

SCHEME = "lwf"


def _count_day_of(db: Any, firm_id: str, remittance: dict) -> Optional[tuple[lwf.Act, date]]:
    """(the State's Act as this firm holds it, the count day of the entry's month), or None when the entry is not one this module answers for."""
    state, month = str(remittance.get("state") or "").strip().upper(), str(remittance.get("wage_month") or "")[:7]
    if remittance.get("scheme") != SCHEME or len(month) != 7:
        return None
    held = lwf_service.acts(db, firm_id)
    on = lwf.count_day(state, int(month[:4]), int(month[5:7]), held)
    return (held[state], on) if on else None


def _what(act: lwf.Act, on: date) -> str:
    return f"{act.name} Labour Welfare Fund obligation for {lwf.period_words(act, on)}"


def lwf_owed(db: Any, firm_id: str, client_id: str, wage_month: str, state: str) -> Optional[tuple[int, int]]:
    """(the employees' share, the employer's share) the finalised run's payslips carry for this State's employees, or None when there is no finalised run."""
    reader = privileged_for(db)
    runs = (reader.table("payroll_runs").select("id, status").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("month", wage_month).execute().data) or []
    run = next((r for r in runs if r.get("status") in esi.FINAL_RUN_STATUSES), None)
    if run is None:
        return None
    staff = fetch_all(lambda: reader.table("payroll_employees").select("id, pt_state").eq("firm_id", firm_id).eq("client_id", client_id),
                      label="lwf_owed.employees")
    here = {e["id"] for e in staff if str(e.get("pt_state") or "").strip().upper() == state}
    slips = [s for s in fetch_all(lambda: reader.table("payroll_slips").select("id, employee_id, lwf_employee_paise, lwf_employer_paise").eq("run_id", run["id"]),
                                  label="lwf_owed.slips") if s.get("employee_id") in here]
    return sum(int(s.get("lwf_employee_paise") or 0) for s in slips), sum(int(s.get("lwf_employer_paise") or 0) for s in slips)


def close_for_recorded_remittance(*, db: Any, firm_id: str, client_id: str, remittance: dict, actor: Optional[dict], may_write_compliance: bool,
                                  may_read_payroll: bool = True) -> list[dict[str, Any]]:
    """What became of the State's period when this payment was recorded, in the shape `esi.close_for_recorded_remittance` answers in."""
    found = _count_day_of(db, firm_id, remittance) if remittance.get("status") == "paid" else None
    if found is None:
        return []
    act, on = found
    what, wage_month, starts = _what(act, on), on.isoformat()[:7], lwf.period_start(act, on)

    def rule() -> esi.Decision:
        owed = lwf_owed(db, firm_id, client_id, wage_month, act.state)
        employees, employer = owed or (0, 0)
        return esi.decide(
            today=ist_today(), due=dates_in_force.lwf_deposit(act.state, starts, act.paid_by(on)), month_start=on.replace(day=1), what=what,
            owed_paise=None if owed is None else employees + employer, employee_paise=employees, employer_paise=employer,
            paid_paise=int(remittance.get("amount_paise") or 0), paid_on=esi._as_date(remittance.get("paid_on")),
            challan_number=remittance.get("challan_number"), levy="Labour Welfare Fund")
    return esi.close_the_month(
        what=what, obligation_type=ce.LWF_OBLIGATION_TYPES[act.state], month_start=starts, wage_month=wage_month, judge=rule,
        operation="lwf_payment_closes_obligation.mark_filed", firm_id=firm_id, client_id=client_id, actor=actor,
        may_write_compliance=may_write_compliance, may_read_payroll=may_read_payroll)


def note_after_retraction(*, db: Any, firm_id: str, client_id: str, remittance: dict) -> Optional[str]:
    """A period this closed stays closed, and the person retracting the entry is told."""
    found = _count_day_of(db, firm_id, remittance)
    if found is None:
        return None
    act, on = found
    return esi.note_that_the_month_stays_closed(
        firm_id=firm_id, client_id=client_id, remittance={**remittance, "wage_month": lwf.period_start(act, on).isoformat()[:7]},
        obligation_type=ce.LWF_OBLIGATION_TYPES[act.state], what=lambda _month: _what(act, on))

"""A month's provident fund payment, recorded as paid, closes the EPF deposit on the compliance calendar, by the ESI rule (POST-A-267).

WHAT WAS WRONG
    A client with a payroll engagement carries an `EPF_DEPOSIT` obligation for every wage month (`compliance_engine.epf_deposit_due_date`: the
    Employees' Provident Funds Scheme, 2026, paragraph 20(1), "within fifteen days of the close of every month"). Nothing closed it, because
    what payroll recorded was the RETURN (`epfo_ecr_filings`), which holds no payment date and no amount: a return filed is not a contribution
    paid. The payment is a row of `statutory_remittances` now (migration 935), and this is what it closes.

THE RULE is `esi_deposit_closes_obligation.decide`: payroll has a finalised run for the month, the amount is at least what it computed, and
    it was paid on or before the due date in force for that month (September 2026's was moved to 31 October by EPFO's circular of 13-10-2026,
    which `dates_in_force` holds). A late or a short payment is left open with its own sentence.

WHAT IS OWED is everything on EPFO's challan: the employees' share and the employer's, off the slips, and the EDLI contribution and the
    administrative charge, off the run, where the charge's minimum for the establishment is settled.

THE TWO CHARGES MAY DIFFER BY A FEW RUPEES AND THAT IS NOT A SHORT PAYMENT. A payslip carries each employee's EDLI and administrative charge
    to the nearest rupee; the portal raises both on the establishment's wages. Rounding one employee moves a figure by at most half a
    rupee, so the two together can stand above the portal's by at most one rupee for each employee they were worked for. A payment short by
    no more than that closes the month, and the answer says so. The two shares are the file's own figures and are given no such room.

WHAT IT DOES NOT DO
    * It does not ask whether the return was filed: paragraphs 24(2)(ix) and 28(3) make the return and the payment two acts, and the calendar's
      line is the deposit. The return's own state is on the payroll screen.
    * A month paid on two challans (a supplementary return's) is one entry: the total, and the day the last of it was paid.
    * It does not reopen a month it closed (`esi.note_that_the_month_stays_closed`).
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records a payment the CA has already made at EPFO's portal. It transmits nothing.
"""
from __future__ import annotations

from datetime import date
from typing import Any, NamedTuple, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.compliance import dates_in_force
from domain.money_sentence import rupee_text
from services import esi_deposit_closes_obligation as esi

SCHEME = "epf"
OBLIGATION_TYPE = "EPF_DEPOSIT"


class Owed(NamedTuple):
    """What a finalised month's payroll says goes to EPFO, in paise. `charged` is how many employees the two charges were worked for."""
    employee: int
    employer: int
    edli: int
    admin: int
    charged: int

    @property
    def total(self) -> int:
        return self.employee + self.employer + self.edli + self.admin

    @property
    def rounding(self) -> int:
        """The most the two charges can stand above the portal's own for rounding alone: half a rupee each, for each employee."""
        return min(self.charged * 100, self.edli + self.admin)


def _what(wage_month: str) -> str:
    year, mon = int(wage_month[:4]), int(wage_month[5:7])
    return f"EPF deposit obligation for {esi._MONTH_NAMES[mon - 1]} {year}"


def epf_owed(db, firm_id: str, client_id: str, wage_month: str) -> Optional[Owed]:
    """What the client's FINALISED run for the month computed, or None when there is no finalised run."""
    reader = privileged_for(db)
    runs = (reader.table("payroll_runs").select("id, status, total_edli_paise, total_pf_admin_paise").eq("firm_id", firm_id)
            .eq("client_id", client_id).eq("month", wage_month).execute().data) or []
    run = next((r for r in runs if r.get("status") in esi.FINAL_RUN_STATUSES), None)
    if run is None:
        return None
    slips = fetch_all(lambda: reader.table("payroll_slips").select("id, pf_employee_paise, pf_employer_paise").eq("run_id", run["id"]),
                      label="epf_owed.slips")
    employee = [int(s.get("pf_employee_paise") or 0) for s in slips]
    employer = [int(s.get("pf_employer_paise") or 0) for s in slips]
    return Owed(employee=sum(employee), employer=sum(employer), edli=int(run.get("total_edli_paise") or 0),
                admin=int(run.get("total_pf_admin_paise") or 0), charged=sum(1 for a, b in zip(employee, employer, strict=True) if a or b))


def judge(*, today: date, due: date, month_start: date, what: str, owed: Optional[Owed], paid_paise: int, paid_on: Optional[date],
          challan_number: Optional[str]) -> esi.Decision:
    """The ESI rule, with room for the rounding of the two charges and a sentence where it was used."""
    short = (owed.total - paid_paise) if owed is not None else 0
    rounded = owed is not None and 0 < short <= owed.rounding
    made_of = None if owed is None else (
        f"the employees' {rupee_text(owed.employee)}, the employer's {rupee_text(owed.employer)}, EDLI {rupee_text(owed.edli)} and the "
        f"administrative charge {rupee_text(owed.admin)}")
    answer = esi.decide(today=today, due=due, month_start=month_start, what=what,
                        owed_paise=None if owed is None else (paid_paise if rounded else owed.total),
                        paid_paise=paid_paise, paid_on=paid_on, challan_number=challan_number, levy="EPF", made_of=made_of)
    if answer.filed_on is None or not rounded:
        return answer
    return esi.Decision(filed_on=answer.filed_on, reference=answer.reference, sentence=(
        f"The amount is {rupee_text(short)} less than payroll's own figure, which rounding explains: EDLI and the administrative charge are "
        "rounded for each employee here and on the whole wage at the portal."))


def close_for_recorded_remittance(*, db, firm_id: str, client_id: str, remittance: dict, actor: Optional[dict], may_write_compliance: bool,
                                  may_read_payroll: bool = True) -> list[dict[str, Any]]:
    """What became of the month's EPF deposit when this payment was recorded, in the shape `esi.close_for_recorded_remittance` answers in."""
    if remittance.get("scheme") != SCHEME or remittance.get("status") != "paid":
        return []
    wage_month = str(remittance.get("wage_month") or "")
    try:
        start = date.fromisoformat(f"{wage_month[:7]}-01")
    except ValueError as unreadable:
        capture_soft_failure(unreadable, operation="epf_payment_closes_obligation.wage_month_unreadable", wage_month=wage_month[:20])
        return []
    what = _what(wage_month)

    def rule() -> esi.Decision:
        return judge(today=ist_today(), due=dates_in_force.epf_deposit(start.year, start.month), month_start=start, what=what,
                     owed=epf_owed(db, firm_id, client_id, wage_month), paid_paise=int(remittance.get("amount_paise") or 0),
                     paid_on=esi._as_date(remittance.get("paid_on")), challan_number=remittance.get("challan_number"))
    return esi.close_the_month(what=what, obligation_type=OBLIGATION_TYPE, month_start=start, wage_month=wage_month, judge=rule,
                               operation="epf_payment_closes_obligation.mark_filed", firm_id=firm_id, client_id=client_id, actor=actor,
                               may_write_compliance=may_write_compliance, may_read_payroll=may_read_payroll)


def note_after_retraction(*, db, firm_id: str, client_id: str, remittance: dict) -> Optional[str]:
    """The same sentence for a provident fund entry: a month this closed stays closed, and the person retracting is told."""
    if remittance.get("scheme") != SCHEME:
        return None
    return esi.note_that_the_month_stays_closed(firm_id=firm_id, client_id=client_id, remittance=remittance, obligation_type=OBLIGATION_TYPE,
                                                what=_what)

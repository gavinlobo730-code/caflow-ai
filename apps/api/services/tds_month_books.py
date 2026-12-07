"""What the books hold for a monthly TDS deposit's month, asked before a CA records that no tax was deducted in it (POST-A-674).

WHAT WAS WRONG
    The compliance calendar carries a salary and a non-salary TDS deposit for every month of an engagement's year, and a recorded
    challan closes a month that was paid in full and on time (`services/tds_deposit_closes_obligation`,
    `services/tds_salary_deposit_closes_obligation`). A month in which no tax was deducted has nothing to deposit: Rule 30(2) of
    the Income-tax Rules 1962 (read in the stored copy, `docs/compliance/sources/income-tax/income-tax-rules-1962-part-4.txt`) has
    "all sums deducted" paid by the seventh of the next month, so nothing deducted is nothing owed. Nothing closed such a month,
    so it turned overdue on every screen: the robot CA's company showed seven deposits overdue that were not owed (7-12-2026).
    The only way off was "Mark Filed", which states a payment that was never made.

WHY THE PRODUCT DOES NOT CLOSE ONE BY ITSELF
    It cannot tell a month with nothing deducted from a month whose deductions were never recorded here: the register holds only
    what a person or the payroll put in it, and closing an empty month by itself would make a client whose deductions nobody
    keyed look compliant. So the CA records it, through the door that already takes an obligation off the calendar with a
    written reason (`compliance_record_service.mark_not_required`, migration 670), and this module is what that door asks first.

WHAT IT READS
    * Salary (`TDS_SALARY_DEPOSIT`): the client's payroll run for the wage month. A finalised or paid run's slips are summed by
      the salary closer's own function (`tax_deducted`). A run still in draft has deducted nothing yet and may: the door waits.
    * Non-salary (`TDS_NON_SALARY_DEPOSIT`): the TDS register's deductions dated in the month, whatever their state, summed.

THE ANSWER HAS THREE STATES AND THE DOOR ACCEPTS ONE
    NO_TAX  the books hold no tax deducted in the month, with a sentence naming which books said so (a run or register rows with
            none, or nothing recorded at all, which is the CA's to vouch for);
    TAX     the books hold tax deducted in the month, which is owed by its due date: the door refuses and says so;
    WAIT    the month is not over, its payroll run is still a draft, or the books could not be read: refused for now.

    "No tax deducted" says what the books hold. It does not say whether tax should have been deducted, and the screen says that.

`hints` answers the same question for a client's open deposit months in two reads, for the Compliance tab to say on the row what
the books hold; it reads the run's stored total rather than summing slips, and the door asks `read` again before anything is
recorded. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing here files, pays or records anything.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain.money_sentence import rupee_text
from domain.practice.compliance_overdue import is_settled

SALARY = "TDS_SALARY_DEPOSIT"
NON_SALARY = "TDS_NON_SALARY_DEPOSIT"
TYPES = frozenset({SALARY, NON_SALARY})

NO_TAX, TAX, WAIT = "no_tax", "tax", "wait"

#: The run statuses whose slips are final: the salary closer's own (`tds_salary_deposit_closes_obligation.FINAL_RUN_STATUSES`).
FINAL_RUN_STATUSES = ("finalized", "paid")

#: Said beside every "no tax deducted" record, on the screen and in the server's answer.
WHAT_IT_DOES_NOT_SAY = "This records that nothing was deducted. It does not say whether anything should have been."

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")


@dataclass(frozen=True)
class MonthBooks:
    state: str
    sentence: str
    deducted_paise: Optional[int] = None

    def as_dict(self) -> dict:
        return asdict(self)


def _month(period_start: Any) -> tuple[int, int]:
    d = date.fromisoformat(str(period_start)[:10])
    return d.year, d.month


def _month_end(year: int, mon: int) -> date:
    return date(year + (mon == 12), (mon % 12) + 1, 1) - timedelta(days=1)


def _name(year: int, mon: int) -> str:
    return f"{_MONTHS[mon - 1]} {year}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _salary(name: str, runs: list[dict], final_tax: Optional[int]) -> MonthBooks:
    """`final_tax` is the finalised run's tax (None when no run is final)."""
    if final_tax is not None:
        if final_tax > 0:
            return MonthBooks(TAX, f"The payroll run for {name} deducted {rupee_text(final_tax)} of tax from salaries. That is owed "
                                   "by its due date: record its challan, which closes the month.", final_tax)
        return MonthBooks(NO_TAX, f"The payroll run for {name} deducted no tax from salaries.", 0)
    if runs:
        return MonthBooks(WAIT, f"The payroll run for {name} is still a draft: it has deducted nothing yet, and it may. Finalise "
                                "it first.")
    return MonthBooks(NO_TAX, f"No payroll run is recorded here for {name}, so the books hold no tax deducted from salaries in "
                              "it: whether any was is yours to state.")


def _non_salary(name: str, rows: list[dict]) -> MonthBooks:
    tax = sum(int(r.get("tds_paise") or 0) for r in rows)
    if tax > 0:
        return MonthBooks(TAX, f"The TDS register holds {_plural(len(rows), 'deduction', 'deductions')} dated in {name}, with "
                               f"{rupee_text(tax)} of tax. That is owed by its due date: record the challan, which closes the "
                               "month.", tax)
    if rows:
        return MonthBooks(NO_TAX, f"The TDS register holds {_plural(len(rows), 'payment', 'payments')} dated in {name}, none with "
                                  "tax deducted.", 0)
    return MonthBooks(NO_TAX, f"The TDS register holds no deduction dated in {name}: whether any was made is yours to state.", 0)


def _not_over(name: str) -> MonthBooks:
    return MonthBooks(WAIT, f"{name} is not over yet: tax may still be deducted in it.")


def _runs(db, firm_id: str, client_id: str, months: list[str]) -> list[dict]:
    return (privileged_for(db).table("payroll_runs").select("id, month, status, total_tds_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("month", months).execute().data) or []


def _register(db, firm_id: str, client_id: str, start: date, end: date) -> list[dict]:
    return fetch_all(lambda: (db.table("tds_deductions").select("id, transaction_date, tds_paise")
                              .eq("firm_id", firm_id).eq("client_id", client_id)
                              .gte("transaction_date", start.isoformat()).lte("transaction_date", end.isoformat())),
                     label="tds.month_books")


def read(db, *, firm_id: str, record: dict, today: Optional[date] = None) -> MonthBooks:
    """What the books hold for one deposit obligation's month: the question the "no tax deducted" door asks before it records."""
    otype = str(record.get("obligation_type") or "")
    if otype not in TYPES:
        raise ValueError(f"{otype or 'this obligation'} is not a monthly TDS deposit")
    year, mon = _month(record["period_start"])
    name = _name(year, mon)
    if (today or ist_today()) <= _month_end(year, mon):
        return _not_over(name)
    if db is None:
        return MonthBooks(WAIT, f"The books for {name} could not be read here, so nothing can be recorded about it yet.")
    client_id = str(record["client_id"])
    if otype == SALARY:
        wage_month = f"{year:04d}-{mon:02d}"
        runs = _runs(db, firm_id, client_id, [wage_month])
        final_tax = None
        if any(r.get("status") in FINAL_RUN_STATUSES for r in runs):
            from services.tds_salary_deposit_closes_obligation import tax_deducted
            final_tax = tax_deducted(db, firm_id, client_id, wage_month) or 0
        return _salary(name, runs, final_tax)
    return _non_salary(name, _register(db, firm_id, client_id, date(year, mon, 1), _month_end(year, mon)))


def hints(db, *, firm_id: str, client_id: str, records: Iterable[dict], today: Optional[date] = None) -> dict[str, dict]:
    """What the books hold for each of a client's OPEN deposit months that have ended, keyed by obligation id, in two reads.

    For the Compliance tab to say on the row whether the books hold any tax for the month. A run's stored total stands in for
    its slips here; the door reads the slips again (`read`) before it records anything."""
    today = today or ist_today()
    wanted = [r for r in records if str(r.get("obligation_type") or "") in TYPES and not is_settled(r.get("status"))
              and r.get("period_start") and today > _month_end(*_month(r["period_start"]))]
    if not wanted or db is None:
        return {}
    salary = [r for r in wanted if r["obligation_type"] == SALARY]
    others = [r for r in wanted if r["obligation_type"] == NON_SALARY]
    out: dict[str, dict] = {}
    if salary:
        months = sorted({"%04d-%02d" % _month(r["period_start"]) for r in salary})
        runs = _runs(db, firm_id, client_id, months)
        for r in salary:
            year, mon = _month(r["period_start"])
            mine = [x for x in runs if x.get("month") == f"{year:04d}-{mon:02d}"]
            final = [x for x in mine if x.get("status") in FINAL_RUN_STATUSES]
            final_tax = sum(int(x.get("total_tds_paise") or 0) for x in final) if final else None
            out[str(r["id"])] = _salary(_name(year, mon), mine, final_tax).as_dict()
    if others:
        spans = [_month(r["period_start"]) for r in others]
        start = min(date(y, m, 1) for y, m in spans)
        end = max(_month_end(y, m) for y, m in spans)
        rows = _register(db, firm_id, client_id, start, end)
        for r in others:
            year, mon = _month(r["period_start"])
            lo, hi = date(year, mon, 1).isoformat(), _month_end(year, mon).isoformat()
            mine = [x for x in rows if lo <= str(x.get("transaction_date") or "")[:10] <= hi]
            out[str(r["id"])] = _non_salary(_name(year, mon), mine).as_dict()
    return out

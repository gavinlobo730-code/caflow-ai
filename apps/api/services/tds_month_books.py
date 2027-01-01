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
    WAIT    the month is not over, or its payroll run is still a draft: refused for now.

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
from services import tcs_service

SALARY = "TDS_SALARY_DEPOSIT"
NON_SALARY = "TDS_NON_SALARY_DEPOSIT"
COLLECTED = "TCS_DEPOSIT"
TYPES = frozenset({SALARY, NON_SALARY, COLLECTED})

#: The quarterly statements a CA may record as not required for a quarter in which no tax was deducted (POST-A-673), each with the
#: register's routing key. 27EQ reads the sales invoices that collect tax (POST-A-590), which are its books.
STATEMENT_KEYS = {"TDS24Q": "24Q", "TDS26Q": "26Q", "TDS27Q": "27Q", "TDS27EQ": "27EQ"}
STATEMENT_TYPES = frozenset(STATEMENT_KEYS)

#: Why a quarter with nothing deducted owes no statement, said beside every such record (POST-A-673; read 18-12-2026, IST, from the
#: stored texts). Section 200(3) of the 1961 Act asks the statement of "any person deducting any sum", prepared "after paying the tax
#: deducted"; section 397(3)(b) of the 2025 Act of every person responsible for deduction "after paying the tax"; and Rule 31A(1) of
#: "every person responsible for deduction of tax". Rule 29C(5), for the Form 15G and 15H statement, adds "irrespective of the fact
#: that no tax has been deducted in the said quarter": the statements do not, so nothing in the texts read asks one with no deductee.
STATEMENT_NOT_DUE_READING = (
    "A quarter in which no tax was deducted owes no statement on the texts read: section 200(3) of the 1961 Act asks it of a person "
    "\"deducting any sum\", prepared \"after paying the tax deducted\" (section 397(3)(b) of the 2025 Act: \"after paying the tax\"), "
    "while Rule 29C(5) asks the Form 15G and 15H statement \"irrespective of the fact that no tax has been deducted\" and the "
    "TDS statements carry no such words. How TRACES takes a declaration that no statement is due is portal behaviour not read here.")

#: The same for tax collected from buyers. Section 397(3)(b) of the 2025 Act asks the statement of the person responsible "after paying the tax".
COLLECTED_NOT_DUE_READING = (
    "A quarter in which no tax was collected owes no statement on the text read: section 397(3)(b) of the 2025 Act asks it \"after paying the tax\". How TRACES "
    "takes a declaration that no statement is due is portal behaviour not read here.")

NO_TAX, TAX, WAIT = "no_tax", "tax", "wait"

#: The run statuses whose slips are final: the salary closer's own (`tds_salary_deposit_closes_obligation.FINAL_RUN_STATUSES`).
FINAL_RUN_STATUSES = ("finalized", "paid")

#: Said beside every "no tax deducted" record, on the screen and in the server's answer.
WHAT_IT_DOES_NOT_SAY = "This records that nothing was deducted. It does not say whether anything should have been."


def what_was_taken(obligation_type: Any) -> str:
    """Tax is collected from a buyer and deducted from everybody else."""
    return "collected" if str(obligation_type) in (COLLECTED, "TDS27EQ") else "deducted"


def what_it_does_not_say(taken: str) -> str:
    return WHAT_IT_DOES_NOT_SAY.replace("deducted", taken)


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


def _not_over(name: str, collected: bool = False) -> MonthBooks:
    return MonthBooks(WAIT, f"{name} is not over yet: tax may still be {'collected' if collected else 'deducted'} in it.")


def _collected(name: str, rows: list[dict], *, quarter: bool = False) -> MonthBooks:
    """`rows` are the sales invoices of the period that tax is collected on (`tcs_service.collections`)."""
    tax = sum(int(r["tds_paise"]) for r in rows)
    if tax > 0:
        return MonthBooks(TAX, f"{_plural(len(rows), 'sales invoice', 'sales invoices')} of {name} collected {rupee_text(tax)} of tax from buyers. "
                               + ("So the statement is owed." if quarter else "That is owed by its due date: record the challan, which closes the month."), tax)
    return MonthBooks(NO_TAX, f"No sales invoice of {name} collected any tax from a buyer: whether any was collected outside these books is yours to state."
                              + (f" {COLLECTED_NOT_DUE_READING}" if quarter else ""), 0)


def _runs(db, firm_id: str, client_id: str, months: list[str]) -> list[dict]:
    return (privileged_for(db).table("payroll_runs").select("id, month, status, total_tds_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("month", months).execute().data) or []


def _register(db, firm_id: str, client_id: str, start: date, end: date) -> list[dict]:
    return fetch_all(lambda: (db.table("tds_deductions").select("id, transaction_date, tds_paise, return_type")
                              .eq("firm_id", firm_id).eq("client_id", client_id)
                              .gte("transaction_date", start.isoformat()).lte("transaction_date", end.isoformat())),
                     label="tds.month_books")


def _quarter_months(record: dict) -> list[tuple[int, int]]:
    """The three months of a quarterly statement's quarter, from its period start (the quarter's first day, as the generator writes it)."""
    year, mon = _month(record["period_start"])
    out = []
    for i in range(3):
        m = mon + i
        out.append((year + (m - 1) // 12, (m - 1) % 12 + 1))
    return out


def _statement(db, *, firm_id: str, record: dict, today: date) -> MonthBooks:
    """What the books hold for a quarterly statement's quarter (POST-A-673): any tax deducted in it means a statement is owed."""
    otype = str(record["obligation_type"])
    months = _quarter_months(record)
    (y0, m0), (y2, m2) = months[0], months[-1]
    label = f"the quarter {_name(y0, m0)} to {_name(y2, m2)}"
    if today <= _month_end(y2, m2):
        return _not_over(f"{label[0].upper()}{label[1:]}", otype == "TDS27EQ")
    client_id = str(record["client_id"])
    if otype == "TDS27EQ":
        return _collected(label, tcs_service.collections(db, firm_id, client_id, date(y0, m0, 1).isoformat(), _month_end(y2, m2).isoformat()), quarter=True)
    if otype == "TDS24Q":
        wage_months = [f"{y:04d}-{m:02d}" for y, m in months]
        runs = _runs(db, firm_id, client_id, wage_months)
        tax = 0
        for wm in wage_months:
            mine = [r for r in runs if str(r.get("month") or "")[:7] == wm]
            if mine and not any(r.get("status") in FINAL_RUN_STATUSES for r in mine):
                return MonthBooks(WAIT, f"The payroll run for {_name(int(wm[:4]), int(wm[5:]))} is still a draft: it has deducted "
                                        "nothing yet, and it may. Finalise it first.")
            if mine:
                from services.tds_salary_deposit_closes_obligation import tax_deducted
                tax += tax_deducted(db, firm_id, client_id, wm) or 0
        if tax > 0:
            return MonthBooks(TAX, f"The payroll runs of {label} deducted {rupee_text(tax)} of tax from salaries, so the salary "
                                   "statement is owed.", tax)
        held = "no finalised run deducted any tax" if runs else "no payroll run is recorded here"
        return MonthBooks(NO_TAX, f"In {label} {held}, so the books hold no tax deducted from salaries: whether any was is yours to "
                                  f"state. {STATEMENT_NOT_DUE_READING}", 0)
    key = STATEMENT_KEYS[otype]
    rows = _register(db, firm_id, client_id, date(y0, m0, 1), _month_end(y2, m2))
    # A row with no statement recorded is counted against every statement: it can only refuse, never let a quarter through wrongly.
    mine = [r for r in rows if (str(r.get("return_type") or "").strip() or key) == key]
    tax = sum(int(r.get("tds_paise") or 0) for r in mine)
    if tax > 0:
        return MonthBooks(TAX, f"The TDS register holds {_plural(len(mine), 'deduction', 'deductions')} for Form {key} dated in "
                               f"{label}, with {rupee_text(tax)} of tax, so the statement is owed.", tax)
    return MonthBooks(NO_TAX, f"The TDS register holds no tax deducted for Form {key} in {label}: whether any was is yours to state. "
                              f"{STATEMENT_NOT_DUE_READING}", 0)


def read(db, *, firm_id: str, record: dict, today: Optional[date] = None) -> MonthBooks:
    """What the books hold for one deposit obligation's month, or one quarterly statement's quarter: the question the "no tax
    deducted" door asks before it records."""
    otype = str(record.get("obligation_type") or "")
    if otype in STATEMENT_TYPES:
        return _statement(db, firm_id=firm_id, record=record, today=today or ist_today())
    if otype not in TYPES:
        raise ValueError(f"{otype or 'this obligation'} is not a monthly TDS deposit")
    year, mon = _month(record["period_start"])
    name = _name(year, mon)
    if (today or ist_today()) <= _month_end(year, mon):
        return _not_over(name, otype == COLLECTED)
    client_id = str(record["client_id"])
    if otype == COLLECTED:
        return _collected(name, tcs_service.collections(db, firm_id, client_id, date(year, mon, 1).isoformat(), _month_end(year, mon).isoformat()))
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
    if not wanted:
        return {}
    salary = [r for r in wanted if r["obligation_type"] == SALARY]
    others = [r for r in wanted if r["obligation_type"] == NON_SALARY]
    collected = [r for r in wanted if r["obligation_type"] == COLLECTED]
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
    if collected:
        spans = [_month(r["period_start"]) for r in collected]
        rows = tcs_service.collections(db, firm_id, client_id, min(date(y, m, 1) for y, m in spans).isoformat(), max(_month_end(y, m) for y, m in spans).isoformat())
        for r in collected:
            year, mon = _month(r["period_start"])
            out[str(r["id"])] = _collected(_name(year, mon), [x for x in rows if x["on_date"][:7] == f"{year:04d}-{mon:02d}"]).as_dict()
    return out

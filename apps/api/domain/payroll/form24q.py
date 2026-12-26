"""
TODO(compliance): docs/compliance/03-income-tax-and-tds.md
    THIS MODULE'S FORM NUMBER AND ITS SECTION CODE ARE RESOLVED FROM THE PERIOD,
    NOT STATED HERE. VERIFIED 2026-09-04, not speculation.

    The Income-tax Act 2025 and Income-tax Rules 2026 took effect 01-04-2026
    (CBDT Notification 22/2026 dated 20-03-2026, G.S.R. 198(E), plus a later
    corrigendum). 24Q -> Form 138 (Rule 219, ss. 392 and 393(1)); 26Q -> 140;
    27Q -> 144; 27EQ -> 143. Form 16 -> 130, and it now has THREE parts.

    The section code moved too: under the 2025 Act salary TDS is s. 392, the
    whole 194-series collapsed into s. 393(1) with a table, and s. 195 became
    s. 393(2), not s. 400, whatever one secondary source says. Rates and
    thresholds are UNCHANGED, so section_rates.py holds the right numbers under
    1961-Act keys, deliberately.

    TRANSITION IS BY EVENT, NOT BY FILING DATE: credit or payment, whichever is
    earlier. On or before 31-03-2026 -> 1961 Act and these forms, INDEFINITELY,
    including belated and revised returns. On or after 01-04-2026 -> the new
    ones. So both vocabularies are needed forever; this is not a migration.

    WHAT IS BUILT: domain/tds/vocabulary.py resolves the form number and the
    section code from the PERIOD, carrying both vocabularies permanently, and
    build_24q_from_payroll takes a REQUIRED financial_year (no default) so it
    can ask: it writes the period's section onto each row, and the working
    paper's banner names the period's form. The stored routing key stays "192".

    THE PAYMENT CODE of a salary row is 1002 for the employees of anyone but a government (Form 138's Annexure 2). The statement builder
    in services/tds_return_service.py puts it on each row; this working paper has no column for it, so its CSV says in the file which code
    every row takes and what that assumes (domain/tds/deductee_payment_code.py).

    Due dates are unchanged (31 Jul / 31 Oct / 31 Jan / 31 May) and
    services/compliance_engine.py remains their single source.

Form 24Q, built from payroll instead of typed in again.

WHAT WAS WRONG

routers/tds.py's compute_24q takes its deductees from the REQUEST BODY. Payroll
computes §192 TDS on every payslip, posts it to the ledger as "TDS Payable -
Salary", and then the CA opens the TDS workspace and keys in every employee's
name, PAN, gross and tax by hand, for every month of the quarter. The two
modules never spoke.

Beyond the labour, re-keying is where the figures diverge: the return stops
agreeing with the books, and the mismatch surfaces months later as a TRACES
default notice, by which time nobody remembers which number was right.

This assembles the deductee rows from the payslips that were finalised and
posted. It computes no tax — the TDS is what payroll deducted and what the
ledger was credited.

WHAT IT REFUSES

  * A deductee without a valid PAN. Not merely a form-filling problem: §206AA
    requires tax at the HIGHER of the specified rate or 20% where PAN is not
    furnished, so filing "PANNOTAVBL" against tax deducted at slab rates
    declares a short deduction. The employer, not the employee, carries that.
  * A quarter with no §192 challan recorded. TDS deducted is a trust; a return
    saying it was deducted with nothing showing it was deposited invites the
    demand it is meant to prevent.

WHAT IT DELIBERATELY LEAVES TO THE CA

Employees paid in the quarter with NIL tax are not written as deductee rows —
Annexure I is a break-up of TDS deducted, and there is nothing to break up — but
they are counted and returned, so the decision is visible rather than silently
made here.

WHICH QUARTER A MONTH'S TAX IS IN (POST-A-745)
Tax on salary is deducted "at the time of payment" (section 192(1); section
392(1) of the 2025 Act), and Rule 31A(1) of the 1962 Rules (rule 219(1) of the
2026 Rules) makes the quarterly statement a statement of the tax DEDUCTED, for
the quarter. So a wage month's rows are dated the day its salary was paid
(`services/salary_paid_on`, the run's disbursement entry) and belong to the
quarter that day falls in: November's salary paid on 1 December is a Q3 row
dated 1 December, and March's salary paid on 2 April is in Q1 of the next
year's statement, not Q4's. A run with no payment recorded keeps the wage
month's last day and the wage month's quarter, as before, and the statement
names those months. `build_24q_from_payroll` decides membership; its caller
hands it the quarter's own wage months and the three before, so a salary paid
up to three months late is found. Each month that moved in or out is said in
`notes`, and a March paid after March names the open reading of its deposit
date (POST-A-466) without deciding it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from domain.day_text import day_text
from domain.tds import deductee_payment_code, vocabulary
from domain.tds.provisions import provision

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")

#: The 1961-Act salary section. STILL the right key to hold internally — every
#: rate table and every stored challan is keyed by it, and periods up to
#: 31-03-2026 report under it indefinitely. What must not happen is emitting it
#: onto a statement for a 2026-27 event, where the section is s. 392 and the
#: form is 138. vocabulary.section_code() does that translation at the boundary;
#: this constant is what goes INTO it, never what comes out.
SECTION_192 = "192"

# Indian FY quarters, and the payroll months that fall in each.
QUARTER_MONTHS = {
    "Q1": (4, 5, 6),
    "Q2": (7, 8, 9),
    "Q3": (10, 11, 12),
    "Q4": (1, 2, 3),
}


@dataclass
class Form24QSource:
    """What payroll can supply for a quarter's return."""
    deductees: list = field(default_factory=list)      # TDSDeducteeRecord
    challans: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    employees_with_nil_tds: int = 0
    #: What the CA should know about which months are in the quarter and how each is dated (POST-A-745). Not problems: the
    #: statement is ready with them.
    notes: list[str] = field(default_factory=list)

    @property
    def is_ready(self) -> bool:
        return bool(self.deductees) and not self.problems

    def totals(self) -> dict:
        return {
            "deductees": len(self.deductees),
            "salary_paise": sum(d.payment_amount_paise for d in self.deductees),
            "tds_paise": sum(d.tds_deducted_paise for d in self.deductees),
            "challan_paise": sum(int(c.get("tds_paise") or 0) for c in self.challans),
        }


def months_in_quarter(financial_year: str, quarter: str) -> list[str]:
    """The "YYYY-MM" payroll months a 24Q quarter covers.

    Q4 is the awkward one: January to March of the SECOND calendar year of the
    financial year, so "2026-27" Q4 is 2027-01 to 2027-03.
    """
    start_year = int(financial_year.split("-")[0])
    out = []
    for m in QUARTER_MONTHS[quarter]:
        year = start_year if m >= 4 else start_year + 1
        out.append(f"{year}-{m:02d}")
    return out


def _last_day(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{month}-{calendar.monthrange(y, m)[1]:02d}"


_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")


def months_before(first_month: str, count: int) -> list[str]:
    """The `count` wage months before `first_month` ("YYYY-MM"), oldest first."""
    y, m = int(first_month[:4]), int(first_month[5:7])
    out = []
    for _ in range(count):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}-{m:02d}")
    return list(reversed(out))


def _month_words(month: str) -> str:
    return f"{_MONTH_NAMES[int(month[5:7]) - 1]} {month[:4]}"


def _quarter_and_year(day: date) -> str:
    quarter = {4: "Q1", 5: "Q1", 6: "Q1", 7: "Q2", 8: "Q2", 9: "Q2", 10: "Q3", 11: "Q3", 12: "Q3"}.get(day.month, "Q4")
    start = day.year if day.month >= 4 else day.year - 1
    return f"{quarter} of FY {start}-{str(start + 1)[2:]}"


def _iso_day(value) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        # Not a date: the settlement's leaving date is a DATE column and reads back as ISO text, so this is absent. The run's day,
        # or the month's last day, is then used, never a later one.
        return None


def _deduction_day(month: str, slip: dict, paid_on_by_month: dict) -> tuple[date, bool]:
    """The day a slip's tax was deducted, and whether that day is recorded rather than the wage month's last day.

    A slip may carry its own `paid_on` (a leaver's settlement, paid on the leaving date); otherwise the run's payment day;
    otherwise the wage month's last day, the earliest the law can set."""
    own = _iso_day(slip.get("paid_on"))
    if own is not None:
        return own, True
    if month in paid_on_by_month:
        return paid_on_by_month[month], True
    return date.fromisoformat(_last_day(month)), False


def _membership_notes(moved_in: dict, moved_out: dict, undated: set, quarter_label: str) -> list[str]:
    notes = []
    for month in sorted(moved_in):
        day = moved_in[month]
        note = (f"{_month_words(month)}'s salary was paid on {day_text(day)}, so its tax is in this statement, dated that day: "
                f"tax on salary is deducted at the time of payment (section 192(1); section 392(1) of the 2025 Act).")
        if month[5:7] == "03" and (day.year, day.month) > (int(month[:4]), 3):
            note += (" Whether its deposit was due on 30 April (Rule 30(2)(a), salary credited in March) or by the seventh of "
                     "the month after payment is a reading the Rules leave open; the deposit's own record names both.")
        notes.append(note)
    for month in sorted(moved_out):
        day = moved_out[month]
        notes.append(f"{_month_words(month)}'s salary was paid on {day_text(day)}, after {quarter_label}, so its tax is not in "
                     f"this statement: it belongs in the statement for {_quarter_and_year(day)}.")
    if undated:
        notes.append("No payment is recorded for the salary of " + ", ".join(_month_words(m) for m in sorted(undated))
                     + ", so its rows are dated the wage month's last day and kept in the wage month's quarter. Record each "
                     "run as paid to date its tax from the payment.")
    return notes


def _average_rate_pct(tds_paise: int, salary_paise: int) -> float:
    """§192(1) deducts at the AVERAGE rate of income-tax, not a prescribed one —
    the annual liability spread over the year — so the rate on a 24Q row is
    derived from what was actually deducted rather than looked up."""
    if salary_paise <= 0:
        return 0.0
    return round(tds_paise * 100 / salary_paise, 2)


def build_24q_from_payroll(
    *,
    slips_by_month: dict[str, list[dict]],
    employees_by_id: dict[str, dict],
    challans: list[dict],
    record_cls,
    financial_year: str,
    quarter: Optional[str] = None,
    paid_on_by_month: Optional[dict] = None,
) -> Form24QSource:
    """Assemble deductee rows from finalised payslips.

    `record_cls` is domain.tds.tds_computer.TDSDeducteeRecord, passed in so this
    module stays free of that import and can be tested on its own.

    `financial_year` is REQUIRED and has no default. The section written onto
    every deductee row depends on it — s. 192 for a 1961-Act period, s. 392 for
    a 2025-Act one — and a default would silently pick one, which is precisely
    how a belated FY 2025-26 statement ends up citing a section that did not
    exist when the salary was paid.

    `quarter` and `paid_on_by_month` decide WHICH slips are this quarter's
    (POST-A-745; see the module docstring): a slip is in when the day its tax
    was deducted falls in the quarter. Without `quarter` every slip handed in
    is taken, dated as before, which is what a caller that has already chosen
    the slips wants.
    """
    vocab = vocabulary.vocabulary_for(financial_year)
    section = vocab.section(SECTION_192)
    out = Form24QSource()

    # THE CHALLAN FILTER ACCEPTS BOTH VOCABULARIES, ALWAYS, whatever period this
    # is. A challan is a record of a deposit somebody typed in, and which label
    # they used depends on when they typed it and what the portal showed them —
    # not on which Act governs the quarter the challan is being matched to. A
    # 2026-27 deposit may sit in the table as "192" (keyed the way the rest of
    # this codebase keys it) or as "392" (copied off the challan). Accepting
    # only the period's own name would silently drop the deposit and raise "no
    # challan recorded" against a quarter that was paid on time.
    salary_sections = {SECTION_192, "192B", "", vocab.section(SECTION_192)}
    section_192_challans = [c for c in challans
                            if str(c.get("section") or "").strip() in salary_sections]
    out.challans = section_192_challans

    paid_on_by_month = paid_on_by_month or {}
    window = None
    own_months: set = set()
    if quarter is not None:
        own_months = set(months_in_quarter(financial_year, quarter))
        first, last = sorted(own_months)[0], sorted(own_months)[-1]
        window = (date.fromisoformat(f"{first}-01"), date.fromisoformat(_last_day(last)))
    moved_in: dict = {}
    moved_out: dict = {}
    undated: set = set()

    any_tds = False
    for month in sorted(slips_by_month):
        for slip in slips_by_month[month]:
            day, recorded = _deduction_day(month, slip, paid_on_by_month)
            if window is not None:
                inside = window[0] <= day <= window[1] if recorded else month in own_months
                if not inside:
                    if month in own_months and recorded and day > window[1] and not slip.get("paid_on"):
                        moved_out[month] = day
                    continue
                if month not in own_months and not slip.get("paid_on"):
                    moved_in[month] = day
                if not recorded:
                    undated.add(month)
            emp = employees_by_id.get(slip.get("employee_id")) or {}
            name = (emp.get("name") or "").strip()
            label = name or slip.get("employee_id") or "unknown employee"
            tds = int(slip.get("tds_paise") or 0)
            gross = int(slip.get("gross_paise") or 0)

            if tds <= 0:
                out.employees_with_nil_tds += 1
                continue
            any_tds = True

            pan = str(emp.get("pan") or "").strip().upper()
            if not PAN_RE.match(pan):
                out.problems.append(
                    f"{label} ({month}): PAN {pan or 'missing'!r} is not valid. "
                    f"{provision('no_pan', fy_label=financial_year)} requires tax at the higher of the specified rate or 20% "
                    f"where PAN is not furnished, so this cannot be filed as a normal "
                    f"deduction — fix the PAN or account for the shortfall."
                )
                continue

            # One challan per quarter is the normal case; where several exist the
            # CA maps them on the portal. The first is carried so the row is not
            # blank, and the mapping stays the CA's.
            challan = section_192_challans[0] if section_192_challans else {}

            out.deductees.append(record_cls(
                deductee_name=name.upper(),
                deductee_pan=pan,
                section=section,
                nature_of_payment="Salary",
                payment_date=day.isoformat(),
                payment_amount_paise=gross,
                tds_rate_pct=_average_rate_pct(tds, gross),
                tds_deducted_paise=tds,
                tds_deposited_paise=tds,
                challan_no=str(challan.get("challan_no") or ""),
                bsr_code=str(challan.get("bsr_code") or ""),
                challan_date=str(challan.get("payment_date") or ""),
            ))

    if window is not None:
        out.notes = _membership_notes(moved_in, moved_out, undated, str(quarter))

    if any_tds and not section_192_challans:
        out.problems.append(
            "No §192 challan is recorded for this quarter. The statement is prepared "
            "after the tax deducted has been paid over (§200(3); §397(3)(b) of the 2025 "
            "Act), and one declaring a deduction with no challan behind it invites the "
            "very demand it is meant to prevent. Record the challan first."
        )

    return out


# ─── The quarter as a file ──────────────────────────────────────────────────
#
# The frontend used to build this CSV itself — `generateTds24QData` in
# apps/web/app/payroll/page.tsx — from the payslips that screen happened to have
# loaded. It was a SECOND implementation of a statutory return, and it disagreed
# with this module on the thing that matters most:
#
#   * it wrote "PAN NOT AVAILABLE" into the PAN column and carried on. §206AA
#     requires tax at the HIGHER of the specified rate or 20% where PAN is not
#     furnished, so a row declaring tax deducted at slab rates against no PAN
#     declares a SHORT deduction — and the employer, not the employee, carries
#     it. This module refuses the row instead.
#   * it never looked for a §192 challan, so it would happily produce a quarter's
#     return with nothing showing the tax was deposited.
#   * it never checked whether the runs were FINALISED, so a draft month's
#     figures could be filed and then move.
#   * it divided paise by 100 in floating point.
#
# So the file is built here, from the same rows the refusals are computed on.

CSV_COLUMNS: list[tuple[str, str]] = [
    ("Employee Name",       "deductee_name"),
    ("PAN",                 "deductee_pan"),
    ("Section",             "section"),
    ("Payment Date",        "payment_date"),
    ("Gross Salary",        "payment_amount_paise"),
    ("TDS Deducted",        "tds_deducted_paise"),
    ("TDS Deposited",       "tds_deposited_paise"),
    ("Challan No",          "challan_no"),
    ("BSR Code",            "bsr_code"),
    ("Challan Date",        "challan_date"),
]

_CSV_MONEY = {key for _h, key in CSV_COLUMNS if key.endswith("_paise")}


def _rupees(paise) -> str:
    """Integer paise to a plain two-decimal rupee string.

    The same boundary rule domain/payroll/register.py and domain/gst/money.py
    follow: money is integer paise everywhere and becomes rupees only where a
    document is produced. No grouping — this file is read by a program as often
    as by a person, and parseFloat("1,25,000") is 1.
    """
    p = int(paise or 0)
    sign = "-" if p < 0 else ""
    p = abs(p)
    return f"{sign}{p // 100}.{p % 100:02d}"


def to_csv(src: "Form24QSource", *, financial_year: str, quarter: str) -> bytes:
    """The quarter's deductee rows, as a file a CA can check and keep.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This is a working paper, not a
    # return: the FVU-validated 24Q file is deliberately not built (see
    # docs/architecture/10-payroll.md, "Deferred with reasons"). Nothing here
    # transmits anything.

    The banner is part of the document. A CSV of names, PANs and tax deducted
    that does not say what it is and is not gets forwarded, and the next person
    to open it has no way to know it was never filed.
    """
    import csv as _csv
    import io as _io

    buf = _io.StringIO()
    writer = _csv.writer(buf)

    # THE BANNER NAMES THE PERIOD'S FORM AND SECTION, NOT A CONSTANT. A working
    # paper headed "Form 24Q" for a 2026-27 quarter is a document a CA would
    # take to the portal and have rejected, and the CSV outlives whatever screen
    # produced it — so the names are resolved here rather than assumed.
    vocab = vocabulary.vocabulary_for(financial_year)
    form_no = vocab.statement(vocabulary.SALARY)
    section_no = vocab.section(SECTION_192)
    writer.writerow([f"# Form {form_no} working paper — {financial_year} {quarter}"])
    writer.writerow([f"# {vocab.act_name} s.{section_no} — TDS on salary. "
                     f"Built from FINALISED payroll runs."])
    writer.writerow(["# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Not an FVU file; "
                     "not filed. File on the e-filing portal (incometax.gov.in)."])
    # A 2025-Act statement carries a payment code on every row and this working paper has no column for it, so the file says the one code
    # they all take, with what that assumes. A 1961-Act period has none and says nothing.
    code = deductee_payment_code.for_line(financial_year, SECTION_192)
    if code.code:
        writer.writerow([f"# PAYMENT CODE: every row takes {code.code}. {code.assumption or ''}".rstrip()])
    if src.problems:
        # The problems go IN the file, not only on the screen that produced it.
        # A file downloaded while a quarter was incomplete outlives the toast
        # that said so.
        for problem in src.problems:
            writer.writerow([f"# NOT READY: {problem}"])
    for note in src.notes:
        writer.writerow([f"# NOTE: {note}"])
    if src.employees_with_nil_tds:
        writer.writerow([f"# {src.employees_with_nil_tds} employee(s) paid this quarter had "
                         "NIL tax and are not deductee rows — Annexure I is a break-up of "
                         "TDS deducted, and there is nothing to break up."])
    writer.writerow([])

    writer.writerow([h for h, _k in CSV_COLUMNS])
    for d in src.deductees:
        writer.writerow([
            _rupees(getattr(d, key, 0)) if key in _CSV_MONEY
            else (getattr(d, key, "") or "")
            for _h, key in CSV_COLUMNS
        ])

    if src.deductees:
        totals = src.totals()
        row = ["" for _ in CSV_COLUMNS]
        row[0] = "TOTAL"
        row[CSV_COLUMNS.index(("Gross Salary", "payment_amount_paise"))] = \
            _rupees(totals["salary_paise"])
        row[CSV_COLUMNS.index(("TDS Deducted", "tds_deducted_paise"))] = \
            _rupees(totals["tds_paise"])
        writer.writerow(row)
        # The challan total is the OTHER side of the reconciliation a CA is
        # actually doing: tax deducted against tax deposited. Stating only the
        # first invites the return to be filed without the second being checked.
        writer.writerow([])
        writer.writerow([f"# TDS deducted   {_rupees(totals['tds_paise'])}"])
        writer.writerow([f"# Challans on file {_rupees(totals['challan_paise'])}"])

    # utf-8-sig: Excel opens a UTF-8 file as UTF-8 rather than the local code
    # page, which is where an employee's name turns into mojibake. This file is
    # a working paper opened in a spreadsheet — it is NOT the portal upload,
    # which is why the ECR and the ESIC return deliberately carry no BOM.
    return buf.getvalue().encode("utf-8-sig")

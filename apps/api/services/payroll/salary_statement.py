"""The quarter's salary TDS statement (24Q, Form 138 from tax year 2026-27) and its Annexure II."""

from fastapi import HTTPException
from core.authz import assert_client_access
from services import personal_data_access
from domain.tds import vocabulary as tds_vocabulary
from domain.payroll import annexure2 as annexure2_domain
from domain.payroll.annexure2 import build_annexure_ii
from domain.payroll import identity as identity_domain
from domain.payroll.form24q import build_24q_from_payroll, months_in_quarter, QUARTER_MONTHS, months_before as form24q_months_before
from domain.tds.tds_computer import TDSDeducteeRecord
from domain.payroll import settlement as settlement_domain
from dataclasses import replace as _replace
from core import db_provider
from domain.payroll import other_employer as other_employer_domain
from domain.income_tax.statutory_rates import rates_for
from models.fy import FYLabel
from services.payroll import client_payroll, slip_inputs

_db = db_provider.service_db


def _quarter_months_paid_before_the_product(positions: list[dict], months: list[str]) -> list[str]:
    """The months of a quarter that fall before the first month run here for an employee whose opening position says they were paid."""
    firsts = [str(p.get("first_month_here"))[:7] for p in positions if int(p.get("months_paid") or 0) > 0]
    return [m for m in months if any(m < first for first in firsts)]


def _assemble_24q_source(db, current_user: dict, client_id: str,
                         financial_year: str, quarter: str):
    """Everything a quarter's 24Q needs, assembled ONCE.

    Two endpoints render this — the JSON source a screen reads and the CSV
    working paper a CA keeps — and they must not be two assemblies. A second
    one would drift, and the drift would be invisible: both would look like a
    perfectly reasonable 24Q, and only one would carry the §206AA refusal.

    Returns (Form24QSource, months, deductor_block).
    """
    if quarter not in QUARTER_MONTHS:
        raise HTTPException(status_code=422,
                            detail=f"Quarter must be one of {sorted(QUARTER_MONTHS)}.")

    months = months_in_quarter(financial_year, quarter)
    # THE QUARTER'S OWN WAGE MONTHS AND THE THREE BEFORE (POST-A-745). Tax on salary is deducted when the salary is paid
    # (s.192(1)), so a month whose salary was paid in this quarter belongs here whatever its wage month: the builder decides each
    # slip by the day its run was paid (`services/salary_paid_on`), and a salary paid more than three months late is not looked for.
    candidates = form24q_months_before(months[0], 3) + months
    runs = (db.table("payroll_runs")
            .select("id, month, status")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .in_("month", candidates).execute().data) or []
    # Only finalised runs: a draft's figures can still change, and a return
    # built on them would be filed against numbers that later moved.
    usable = [r for r in runs if r.get("status") in ("finalized", "paid")]
    draft_months = sorted(r["month"] for r in runs if r not in usable and r.get("month") in months)
    from services.salary_paid_on import salary_paid_on_by_month
    paid_on_by_month = salary_paid_on_by_month(current_user["firm_id"], client_id, candidates, db=db)

    slips_by_month: dict = {}
    emp_ids: set = set()
    for run in usable:
        rows = (db.table("payroll_slips").select("*")
                .eq("run_id", run["id"]).execute().data) or []
        slips_by_month.setdefault(run["month"], []).extend(rows)
        emp_ids |= {r.get("employee_id") for r in rows if r.get("employee_id")}

    # ── A LEAVER'S SETTLEMENT IS A DEDUCTEE ROW TOO (PAY-14) ─────────────────
    # `record_settlement` computes §192 on the taxable part of a full and final,
    # deposits it and posts it to TDS Payable — and this assembled the quarter
    # from `payroll_runs` alone, so the deduction was on the challan and off the
    # statement. The annual Annexure II DOES read `payroll_settlements`, so the
    # two annexures disagreed by exactly the settlement TDS: Annexure II's total
    # larger than the four quarters of Annexure I, which TRACES reads as a
    # short-deduction default, while the employee gets no 26AS credit until the
    # Q4 filing.
    #
    # Emitted as a SLIP-SHAPED row into the same month bucket rather than
    # handled separately, so it goes through the identical PAN validation, the
    # identical §206AA refusal and the identical challan matching. A second
    # assembly path for the same statement is how the two annexures came to
    # disagree in the first place.
    settlements = (db.table("payroll_settlements")
                   .select("employee_id, leaving_date, later_payment_on, taxable_paise, tds_paise")
                   .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                   .in_("fy", [financial_year]).execute().data) or []
    for st in settlements:
        # The quarter is decided by the date the sum was PAID, which for a full
        # and final is the leaving date the settlement was computed on, and for
        # a payment made to somebody who had already left is its own day.
        paid_day = settlement_domain.paid_on(st)
        month = paid_day[:7]
        if month not in months:
            continue
        slips_by_month.setdefault(month, []).append({
            "employee_id": st.get("employee_id"),
            # §17(1) salary for the year of receipt. `taxable_paise` is what
            # §192 was charged on, which is the figure the deductee row reports
            # — not `gross_paise`, which includes the exempt part.
            "gross_paise": int(st.get("taxable_paise") or 0),
            "tds_paise": int(st.get("tds_paise") or 0),
            # The row is dated the day the money was paid (POST-A-745).
            "paid_on": paid_day,
        })
        if st.get("employee_id"):
            emp_ids.add(st.get("employee_id"))

    employees: list = []
    if emp_ids:
        employees = (db.table("payroll_employees").select("id, name, pan")
                     .eq("firm_id", current_user["firm_id"])
                     .in_("id", list(emp_ids)).execute().data) or []

    challans = (db.table("tds_challans")
                .select("challan_no, bsr_code, payment_date, section, tds_paise")
                .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                .eq("financial_year", financial_year).eq("quarter", quarter)
                .execute().data) or []

    src = build_24q_from_payroll(
        slips_by_month=slips_by_month,
        employees_by_id={e["id"]: e for e in employees},
        challans=challans,
        record_cls=TDSDeducteeRecord,
        financial_year=financial_year,
        quarter=quarter,
        paid_on_by_month=paid_on_by_month,
    )
    before_here = _quarter_months_paid_before_the_product(
        slip_inputs._opening_positions(db, current_user["firm_id"], client_id, financial_year), months)
    if before_here:
        src.notes.append(
            f"Salary for {', '.join(before_here)} was paid before this product ran the payroll (opening positions are recorded from a later "
            "month). A position is one total for those months, so their tax is not on this statement: add each employee's row for them "
            "from the old system, or the quarter is short.")
    if draft_months:
        src.problems.append(
            "Payroll for " + ", ".join(draft_months) + " is not finalised, so it is "
            "not in this return. Finalise those runs first, or the quarter will be "
            "short.")

    # The deductor header — the four fields routers/tds.py's Compute24QRequest
    # has always taken from the request BODY, because until migration 325 there
    # was nowhere to read them from. A CA re-keyed the TAN every quarter, for
    # every client, and one wrong character files the quarter against somebody
    # else's account.
    #
    # UNLIKE the ECR and ESIC identifiers, a missing TAN is a PROBLEM and
    # therefore clears `ready`: the TAN is IN the return (IT Act s.203A).
    client_row = (db.table("clients")
                  .select("client_name, legal_name, pan, address_line1, address_line2, "
                          "city, state, pincode")
                  .eq("id", client_id).eq("firm_id", current_user["firm_id"])
                  .maybe_single().execute().data) or {}
    identity, _pt = client_payroll._read_statutory_identity(db, current_user["firm_id"], client_id)
    deductor, deductor_problems = identity_domain.deductor_block(
        identity, client_row, financial_year=financial_year,
        form_no=tds_vocabulary.statement_form(tds_vocabulary.SALARY, fy_label=financial_year))
    src.problems.extend(deductor_problems)
    return src, months, deductor


def form_24q_from_payroll(*, client_id: str, financial_year: FYLabel, quarter: str, current_user: dict):
    """Assemble Form 24Q's deductee rows from finalised payroll.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    Until now routers/tds.py's compute_24q took every deductee from the request
    body, so a CA who had just run payroll re-keyed each employee's name, PAN,
    gross and tax by hand for all three months. Beyond the labour, that is where
    the return stops agreeing with the books — and the mismatch surfaces as a
    TRACES default months later.

    Nothing here computes tax. The TDS is what payroll deducted and what the
    ledger was credited; this only puts it in the shape 24Q wants.
    """
    assert_client_access(current_user, client_id)
    db = _db()

    src, months, deductor = _assemble_24q_source(
        db, current_user, client_id, financial_year, quarter)

    form_no = tds_vocabulary.statement_form(tds_vocabulary.SALARY, fy_label=financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what=f"each employee's Form {form_no} figures",
                                route="/api/payroll/24q-source", client_id=client_id)
    return {
        "deductor": deductor,
        "client_id": client_id,
        "financial_year": financial_year,
        "quarter": quarter,
        "months": months,
        "deductees": [d.__dict__ for d in src.deductees],
        "challans": src.challans,
        "problems": src.problems,
        "notes": src.notes,
        "employees_with_nil_tds": src.employees_with_nil_tds,
        "totals": src.totals(),
        "ready": src.is_ready,
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Review every row, "
                      "then file it yourself on the e-filing portal under the deductor's TAN.",
    }


def form_24q_csv(*, client_id: str, financial_year: FYLabel, quarter: str, current_user: dict):
    """The quarter's 24Q working paper, as a file.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working paper, not a return:
    # the FVU-validated file is deliberately not built (10-payroll.md,
    # "Deferred with reasons"). Nothing here transmits anything.

    THIS REPLACES A CSV THE BROWSER BUILT. `generateTds24QData` in
    apps/web/app/payroll/page.tsx assembled a 24Q from whatever payslips that
    screen had loaded, and disagreed with this module on the thing that matters:

      * it wrote "PAN NOT AVAILABLE" into the PAN column and carried on. §206AA
        requires tax at the HIGHER of the specified rate or 20% where PAN is not
        furnished, so a row declaring tax deducted at slab rates against no PAN
        declares a SHORT deduction — and the employer carries it, not the
        employee. domain/payroll/form24q refuses the row.
      * it never looked for a §192 challan, so it would produce a quarter's
        return with nothing showing the tax was deposited.
      * it never checked the runs were FINALISED, so a draft month's figures
        could be filed and then move.
      * it divided paise by 100 in floating point.

    A NOT-READY QUARTER STILL DOWNLOADS, and the reasons are IN the file. This
    is not the return — it is the working paper a CA checks BEFORE filing, and
    refusing to produce it is refusing to show them what is wrong. The refusals
    that matter are enforced where they bind: a deductee with no valid PAN is
    not a row at all, and the banner says the quarter is not ready.
    """
    assert_client_access(current_user, client_id)
    from fastapi.responses import Response
    from domain.payroll import form24q as form24q_domain

    db = _db()
    src, _months, _deductor = _assemble_24q_source(
        db, current_user, client_id, financial_year, quarter)
    blob = form24q_domain.to_csv(src, financial_year=financial_year, quarter=quarter)

    # The FILENAME carries the form number too, and it is on the artifact rather
    # than on a screen — a file called 24Q-2026-27-Q1.csv whose contents say
    # "Form 138" contradicts itself in the CA's downloads folder, months after
    # whatever produced it is gone.
    form_no = tds_vocabulary.statement_form(tds_vocabulary.SALARY,
                                            fy_label=financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what=f"each employee's Form {form_no} figures (CSV)",
                                route="/api/payroll/24q-source.csv", client_id=client_id)
    return Response(
        content=blob, media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="{form_no}-{financial_year}-{quarter}.csv"'},
    )


def _settlements_of_the_year(db, firm_id: str, client_id: str, financial_year: str) -> dict:
    """Each leaver's settlement of the year, and anything paid to them after they had left, by the line of the salary statement it belongs on.

    A settlement is salary of the year of receipt (§15) and belongs in the statement like any other month's pay. It is read as head-wise totals so the
    builder can put leave encashment (§17(1)(va)) on the salary line and gratuity and compensation (§17(3)) on their own. ADDED UP, because one person
    may have the settlement and a later payment in the same year (POST-B-166)."""
    out: dict = {}
    for row in ((db.table("payroll_settlements").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("fy", financial_year).execute().data) or []):
        parts = (db.table("payroll_settlement_components").select("*")
                 .eq("settlement_id", row["id"]).execute().data) or []
        earnings = [p for p in parts if p.get("kind") != "deduction"]
        so_far = out.setdefault(str(row.get("employee_id")), {"gross_17_1_paise": 0, "gross_17_3_paise": 0, "exempt_paise": 0, "tds_paise": 0})
        for key, head in (("gross_17_1_paise", settlement_domain.HEAD_17_1), ("gross_17_3_paise", settlement_domain.HEAD_17_3)):
            so_far[key] += sum(int(p.get("gross_paise") or 0) for p in earnings if p.get("tax_head") == head)
        so_far["exempt_paise"] += int(row.get("exempt_paise") or 0)
        so_far["tds_paise"] += int(row.get("tds_paise") or 0)
    return out


def _assemble_annexure_ii(current_user: dict, client_id: str,
                          financial_year: str) -> "annexure2_domain.AnnexureII":
    """The annual salary detail that TRACES turns into Form 16 Part B.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    THERE IS NO FORM 16 GENERATOR HERE, AND THERE SHOULD NOT BE. CBDT
    Notification 09/2019 requires Part B of the salary TDS certificate to be
    DOWNLOADED FROM TRACES for every deduction on or after 01-04-2018; Part A
    had been TRACES-only for years. An employer who prints their own Form 16 has
    issued nothing.

    TRACES builds Part B from one input — Annexure II of the Q4 24Q return, in
    the format Notification 36/2019 substituted. So this is the thing that
    actually produces Form 16, and it is what payroll can honestly supply.

    `gaps` names what payroll cannot know and the employee holds: §17(2)
    perquisites, exemptions under §10, Chapter VI-A. They do not block — an
    annexure with no Chapter VI-A is correct for someone who declared none — but
    they are stated rather than left as silent zeroes.
    """
    assert_client_access(current_user, client_id)
    db = _db()

    months = [m for q in ("Q1", "Q2", "Q3", "Q4")
              for m in months_in_quarter(financial_year, q)]
    runs = (db.table("payroll_runs").select("id, month, status")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .in_("month", months).execute().data) or []
    usable = [r for r in runs if r.get("status") in ("finalized", "paid")]

    slips: list = []
    emp_ids: set = set()
    for run in usable:
        rows = (db.table("payroll_slips").select("*")
                .eq("run_id", run["id"]).execute().data) or []
        slips.extend(rows)
        emp_ids |= {r.get("employee_id") for r in rows if r.get("employee_id")}

    # What this employer paid and deducted before the product ran its payroll (POST-A-082): the statement is the whole year's.
    # Read without a net: a failed read must stop the annexure, never leave those months out of it in silence.
    openings = {str(o["employee_id"]): o for o in slip_inputs._opening_positions(db, current_user["firm_id"], client_id, financial_year)}
    settlements = _settlements_of_the_year(db, current_user["firm_id"], client_id, financial_year)
    emp_ids |= set(openings) | set(settlements)

    employees: list = []
    if emp_ids:
        employees = (db.table("payroll_employees").select("id, name, pan, joining_date")
                     .eq("firm_id", current_user["firm_id"])
                     .in_("id", list(emp_ids)).execute().data) or []

    # Each employee's declaration for the year, so the annexure can carry the
    # regime they were withheld on and the reliefs their proofs supported. The
    # §10(13A) formula needs the employer's own figures, so the year's basic+DA
    # and HRA are totalled off the payslips and attached before the build.
    declarations = slip_inputs._declarations_for_run(
        db, current_user["firm_id"], client_id, financial_year)
    for emp_id, decl in declarations.items():
        emp_slips = [sl for sl in slips if sl.get("employee_id") == emp_id]
        declarations[emp_id] = _replace(
            decl,
            hra_basic_plus_da_paise=sum(int(sl.get("basic_paise") or 0)
                                        + int(sl.get("da_paise") or 0)
                                        for sl in emp_slips),
            hra_received_paise=sum(int(sl.get("hra_paise") or 0) for sl in emp_slips),
        )

    # §17(2) perquisites, valued under Rule 3 and recorded for the year
    # (migration 299). Read rather than recomputed: the annexure must agree with
    # what the CA reviewed, and two implementations of one valuation drift.
    perquisites: dict = {}
    for row in ((db.table("payroll_perquisites").select("*")
                 .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                 .eq("fy", financial_year).execute().data) or []):
        perquisites.setdefault(row.get("employee_id"), []).append(row)

    rates = rates_for(financial_year)
    ann = build_annexure_ii(
        slips=slips,
        employees_by_id={e["id"]: e for e in employees},
        financial_year=financial_year,
        # BOTH figures, because §16(ia) is not the same number under the two
        # regimes: Finance (No. 2) Act 2024 took the new regime's to ₹75,000 and
        # left the old regime's at ₹50,000. Passing only the new one gave every
        # old-regime employee ₹25,000 too much and understated income under the
        # head Salaries on the annexure TRACES builds Form 16 Part B from. The
        # builder selects per row on the regime the employee was withheld on.
        standard_deduction_paise=rates.new_regime_standard_deduction_paise,
        old_regime_standard_deduction_paise=rates.old_regime_standard_deduction_paise,
        months_expected=len(usable) or 12,
        declarations_by_employee=declarations,
        perquisites_by_employee=perquisites,
        settlements_by_employee=settlements,
        # Every record of the year, whichever month it was furnished in: the detail is the year's, and a record's own
        # validation keeps the day it was furnished inside the year. Read strictly, so a failed read is not a nil column.
        other_employer_by_employee=other_employer_domain.reported_for(
            slip_inputs._other_employer_records(db, current_user["firm_id"], client_id, financial_year), "9999-12"),
        opening_by_employee=openings,
    )
    ann.gaps.extend(annexure2_domain.months_not_run_gaps(
        sorted(set(months) - {r["month"] for r in usable}), openings,
        {str(e["id"]): e for e in employees}))

    return ann


def form_24q_annexure_ii(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """The annual salary detail that TRACES turns into Form 16 Part B.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    See _assemble_annexure_ii for why this is not a Form 16 generator.
    """
    ann = _assemble_annexure_ii(current_user, client_id, financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    heading = annexure2_domain.salary_detail_heading(financial_year)
    personal_data_access.record(current_user, kind="payroll", what=f"{heading} (each employee's year)",
                                route="/api/payroll/24q-annexure-ii", client_id=client_id)
    return {
        "client_id": client_id,
        "financial_year": financial_year,
        "rows": [{**r.__dict__,
                  "regime": "new" if r.uses_new_regime else "old",
                  "gross_salary_paise": r.gross_salary_paise,
                  "total_salary_paise": r.total_salary_paise,
                  "total_tds_paise": r.total_tds_paise,
                  "net_salary_paise": r.net_salary_paise,
                  "allowable_professional_tax_paise": r.allowable_professional_tax_paise,
                  "income_under_salaries_paise": r.income_under_salaries_paise}
                 for r in ann.rows],
        "problems": ann.problems,
        "gaps": ann.gaps,
        "totals": ann.totals(),
        "ready": ann.is_ready,
        # What the year's detail is called and what TRACES makes of it, by the year's Act (POST-A-629).
        "heading": heading,
        "note": annexure2_domain.salary_detail_note(financial_year),
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.",
    }


def form_24q_annexure_ii_csv(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """The same annexure, as the file the CA keys into the FVU utility.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    ONE ASSEMBLY, TWO RENDERINGS. The screen reads the JSON above and this
    writes the CSV, both from _assemble_annexure_ii — so what a CA approved on
    screen is what leaves in the file. A CSV built in the browser from the JSON
    would be a second answer to "what is income under the head Salaries", and
    the §16(iii) treatment alone (§115BAC(2)(i) allows clause (ia) and nothing
    else) is enough to make the two disagree.

    A NOT-READY YEAR STILL DOWNLOADS, and the reasons are IN the file — same
    rule as the 24Q working paper. This is what a CA checks BEFORE filing Q4,
    and refusing to produce it refuses to show them what is wrong.
    """
    from fastapi.responses import Response

    ann = _assemble_annexure_ii(current_user, client_id, financial_year)
    blob = annexure2_domain.to_csv(ann, financial_year=financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what=f"{annexure2_domain.salary_detail_heading(financial_year)} (CSV)",
                                route="/api/payroll/24q-annexure-ii.csv", client_id=client_id)
    return Response(
        content=blob, media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="annual-salary-detail-{financial_year}.csv"'},
    )

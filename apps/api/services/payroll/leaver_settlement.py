"""A leaver's full and final settlement, and a payment that comes after it."""

from fastapi import HTTPException
from typing import Optional
from datetime import date
import logging
from domain.day_text import day_text
from core.authz import assert_client_access
from core.ist_clock import ist_today
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import employer_nps_service, lwf_service, personal_data_access
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from domain.payroll import pay_heads
from domain.payroll import wage_base
from domain.payroll import lwf as lwf_domain
from domain.payroll import contribution_rate
from domain.payroll.contribution_rate import ClientPf
from domain.payroll import declarations as decl_domain
from domain.payroll import gratuity as gratuity_domain
from domain.payroll import bonus as bonus_domain
from domain.payroll import leave_encashment as leave_domain
from domain.payroll import settlement as settlement_domain
from domain.payroll import in_lieu
from core import db_provider
from domain.payroll import other_employer as other_employer_domain
from domain.money_sentence import rupee_text
from models.payroll_requests import AfterLeavingIn, InLieuIn, SettlementIn, SettlementRecordIn
from services.payroll import contributions, pay_revisions, payroll_scope, slip_inputs

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


def _parse_leaving_date(value: str) -> date:
    """Validated BEFORE the database is reached, in both settlement endpoints.

    Whether the input is well formed has nothing to do with whether there is a
    database behind it, and a malformed date that returns an empty result
    instead of a 422 tells the caller their request found nothing rather than
    that they asked wrongly.
    """
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError) as _cause:
        raise HTTPException(status_code=422,
                            detail="leaving_date must be ISO (YYYY-MM-DD)") from _cause


def _fixed_term_for_gratuity(emp: dict, on: date, stated_expired: bool = False) -> dict:
    """The two facts `gratuity.compute` takes about fixed-term employment, read off the employee row (POST-A-526).

    `fixed_term` is the record. `fixed_term_expired` is true only for a recorded fixed-term employee whose term has expired: stated by the
    person recording the settlement, or the contract's recorded end date reached on `on`. Both callers of the computation read it here so
    a third cannot forget one.
    """
    recorded = bool(emp.get("fixed_term_employment"))
    end = emp.get("fixed_term_end_date")
    try:
        end_date = date.fromisoformat(str(end)[:10]) if end else None
    except ValueError:
        # fixed_term_end_date is a DATE column; unreadable text is no recorded end date, so expiry rests on what the person stated.
        end_date = None
    return {
        "fixed_term": recorded,
        "fixed_term_expired": recorded and (bool(stated_expired) or gratuity_domain.fixed_term_has_expired(end_date, on)),
    }


def _leaver_on_the_pay_in_force(db, current_user: dict, emp: dict, body: "SettlementIn") -> tuple[dict, ClientPf]:
    """(the employee at the pay in force in the month they leave, what the client's settings decide of its provident fund).

    A salary revision is a row of its own and does not touch the employee's row, so reading the row alone settled a leaver on the pay they
    were FIRST given: gratuity, leave encashment and bonus all short after a raise (POST-A-805). The payroll run has read the revisions
    since migration 300, and this is the same merge for the same month. A failed read raises: see `_salary_in_force`."""
    month = _parse_leaving_date(body.leaving_date).isoformat()[:7]
    revisions = pay_revisions._salary_in_force(db, current_user["firm_id"], body.client_id, month, strict=True)
    emp = pay_revisions._with_the_months_own_items(db, current_user["firm_id"], body.client_id, month, [emp])[0]
    return pay_revisions._pay_in_force(emp, revisions), contributions._client_pf(db, current_user["firm_id"], body.client_id)


def _still_owed_on_loans(db, firm_id: str, client_id: str, employee_id: str) -> int:
    """What the client's own record of staff loans says this person still owes."""
    rows = (db.table("payroll_loans").select("outstanding_paise").eq("firm_id", firm_id).eq("client_id", client_id).eq("employee_id", employee_id)
            .is_("closed_on", "null").execute().data) or []
    return sum(max(0, int(r.get("outstanding_paise") or 0)) for r in rows)


def _gratuity(facts: dict, on_death_or_disablement: Optional[bool]) -> gratuity_domain.GratuityResult:
    """Section 53(1) waives the years of service on death or disablement, so which it was is asked where the years are short (POST-A-998)."""
    worked = gratuity_domain.compute(**facts, on_death_or_disablement=bool(on_death_or_disablement))
    if on_death_or_disablement is None and not worked.eligible:
        waived = gratuity_domain.compute(**facts, on_death_or_disablement=True)
        if waived.eligible:
            worked.questions.append(f"Did the employment end by death or disablement? After {worked.completed_years} completed year(s) of service gratuity is payable "
                                    f"only if it did, and it is then {rupee_text(waived.payable_paise)}.")
    return worked


def _compose_settlement(emp: dict, body: "SettlementIn", client_pf: ClientPf = contribution_rate.NOTHING_RECORDED, owed_on_loans_paise: int = 0):
    """(settlement, gratuity result, leaving date) from an employee and the facts.

    ONE computation path, shared by the preview and the recording. A second copy
    would drift, and the drift would be invisible: a CA would approve one set of
    figures on screen and a different set would reach the ledger.
    """
    leaving = _parse_leaving_date(body.leaving_date)

    joining = emp.get("joining_date")

    grat = _gratuity(dict(
        **contributions._gratuity_wages(emp, leaving, client_pf),
        joining=date.fromisoformat(str(joining)) if joining else None,
        leaving=leaving,
        covered_by_the_act=bool(emp.get("gratuity_act_covered", True)),
        **_fixed_term_for_gratuity(emp, leaving, body.fixed_term_contract_expired),
        one_year_before_expiry=body.fixed_term_one_year_though_left_early,
        amount_actually_paid_paise=body.gratuity_amount_actually_paid_paise,
        exemption_already_used_paise=body.gratuity_exemption_already_used_paise,
        average_last_ten_months_paise=body.average_last_ten_months_paise,
    ), body.on_death_or_disablement)

    leave = None
    if body.leave_encashment_paise or body.leave_days_encashed:
        leave = leave_domain.compute(
            amount_received_paise=body.leave_encashment_paise,
            average_monthly_salary_paise=body.average_last_ten_months_paise,
            completed_years_of_service=grat.completed_years,
            leave_days_encashed=body.leave_days_encashed,
            on_retirement=body.on_retirement,
            retired_on=leaving,
            is_government_employee=body.is_government_employee,
            exemption_already_used_paise=body.leave_exemption_already_used_paise,
        )

    bon = None
    bonus_waits: list[str] = []
    if body.bonus_accounting_year:
        bon, bonus_waits = _leavers_bonus(emp, body)

    other_lines, workings, notes, waits = _in_lieu_lines(body.in_lieu, in_lieu.AT_LEAVING, leaving)
    if owed_on_loans_paise and body.loans_outstanding_paise is None:
        waits = [*waits, f"How much of the staff loan is being recovered? The record shows {rupee_text(owed_on_loans_paise)} still owed. Enter 0 if none of it is."]
    _refuse_what_is_not_said([*grat.questions, *(leave.questions if leave else []), *bonus_waits, *waits])
    s_ = settlement_domain.build(
        salary_to_last_day_paise=body.salary_to_last_day_paise,
        gratuity=grat if (grat.eligible or grat.reasons) else None,
        leave=leave,
        bonus=bon,
        notice_pay_recovered_paise=body.notice_pay_recovered_paise,
        loans_outstanding_paise=body.loans_outstanding_paise or 0,
        other_recoveries_paise=body.other_recoveries_paise,
        left_on=leaving,
        in_lieu=other_lines,
    )
    s_.workings.extend(workings)
    s_.gaps.extend(notes)
    if bon is None:
        s_.gaps.append("No statutory bonus is in this settlement, because no accounting year is chosen for it. Where the year's bonus is still to be paid, choose the year.")
    # A gratuity that is simply not due yet is an answer, not a gap — but it has
    # to be visible, or a CA cannot tell "nil" from "not computed".
    if grat.reasons:
        s_.gaps.extend(grat.reasons)
    return s_, grat, leaving


def _refuse_what_is_not_said(questions: list[str]) -> None:
    """No settlement is worked out on a fact nobody gave (POST-A-998): what is paid or taxed turns on each of these. Said once each."""
    asked = list(dict.fromkeys(questions))
    if asked:
        raise HTTPException(status_code=422, detail="Say this first, because the settlement depends on it. " + " ".join(asked))


def _in_lieu_lines(asked: list[InLieuIn], kinds: dict, paid_on: date) -> tuple:
    """The lines a settlement or a later payment is made of, or a 422 naming each line that cannot be read."""
    payments = [x.payment() for x in asked]
    wrong = in_lieu.problems(payments, kinds)
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    return in_lieu.components(payments, paid_on=paid_on, fy=payroll_scope._fy_for_month(paid_on.isoformat()[:7]) or "", kinds=kinds)


def _leavers_bonus(emp: dict, body) -> tuple["bonus_domain.BonusResult", list[str]]:
    """A leaver's bonus for the year they name, under the law of that year (POST-A-666), and what it waits for.

    The months are the CA's own count at the pay in force now, because the last months have no payslip yet. For 2025-26 the law recorded on the
    bonus register is followed; with none recorded, and two different answers, it is asked (POST-A-998)."""
    basic = int(emp.get("basic_paise") or 0)
    da = contributions._percent_of(basic, emp.get("da_percent", 0))
    own = pay_heads.earned(pay_heads.held_by(emp))
    wages = {
        bonus_domain.ACT_1965: basic + da,
        bonus_domain.CODE_2019: wage_base.code_wages(
            wage_components_paise=basic + da + own.pf_wages_paise + sum(int(emp.get(k) or 0) for k in (
                "medical_paise", "special_allowance_paise", "other_allowances_paise")),
            excluded_components_paise=contributions._percent_of(basic, emp.get("hra_percent", 0)) + int(emp.get("lta_paise") or 0) + own.pf_excluded_paise).wages_paise,
    }
    year = body.bonus_accounting_year
    unsaid = [q for q, missing in (
        ("Bonus: How many months of the year was the employee paid for?", body.bonus_months_worked is None),
        ("Bonus: At what rate is the bonus of that year paid? 8.33 per cent. is due whatever the employer's surplus is, and more where the surplus supports it, up to "
         "20 (section 26(1) and (3) of the Code on Wages; sections 10 and 11 of the 1965 Act before 21-11-2025).", body.bonus_rate_bps is None)) if missing]
    if unsaid:
        return bonus_domain.BonusResult(accounting_year=year), unsaid
    laws = bonus_domain.governing_laws(year)
    recorded = None
    db = _db()
    if len(laws) > 1 and emp.get("client_id"):
        rows = (db.table("bonus_declarations").select("governing_law").eq("firm_id", emp.get("firm_id")).eq("client_id", emp["client_id"])
                .eq("accounting_year", year).limit(1).execute().data) or []
        recorded = rows[0].get("governing_law") if rows else None
    answer = bonus_domain.settle([bonus_domain.compute(
        accounting_year=year, law=law, monthly_salary_paise=wages[law], months_worked=body.bonus_months_worked,
        working_days_in_year=body.bonus_working_days, rate_bps=body.bonus_rate_bps,
        minimum_wage_monthly_paise=body.minimum_wage_monthly_paise) for law in laws], recorded)
    return answer.used, ["Bonus: " + q for q in bonus_domain.questions_of(answer)]


def _settlement_payload(employee_id: str, emp: dict, s, grat, body) -> dict:
    """The response shape, shared so a preview and a recording describe the same
    thing in the same words."""
    return {
        "employee_id": employee_id,
        "employee_name": emp.get("name"),
        "leaving_date": body.leaving_date,
        "components": [
            {"label": c.label, "gross_paise": c.gross_paise,
             "exempt_paise": c.exempt_paise, "taxable_paise": c.taxable_paise,
             "statute": c.statute, "tax_head": c.tax_head,
             "exempt_section": c.exempt_section,
             # The stored key in the words of the Act of the day they left (POST-A-899).
             "exempt_words": settlement_domain.exempt_words(c.exempt_section, body.leaving_date)}
            for c in s.components
        ],
        "deductions": [
            {"label": d.label, "gross_paise": d.gross_paise, "statute": d.statute}
            for d in s.deductions
        ],
        "totals": {
            "gross_paise": s.gross_paise,
            "exempt_paise": s.exempt_paise,
            # What belongs in the salary head for the year. Recoveries do not
            # reduce it — taking notice pay back does not un-earn the salary.
            "taxable_paise": s.taxable_paise,
            "deductions_paise": s.deductions_paise,
            "net_payable_paise": s.net_payable_paise,
            "gross_17_1_paise": s.gross_by_head(settlement_domain.HEAD_17_1),
            "gross_17_3_paise": s.gross_by_head(settlement_domain.HEAD_17_3),
        },
        "exempt_by_section": s.exempt_by_section(),
        "gratuity_detail": {
            "eligible": grat.eligible,
            "completed_years": grat.completed_years,
            "years_counted": grat.service_years_counted,
            "payable_paise": grat.payable_paise,
            "exempt_paise": grat.exempt_paise,
            "wages_paise": grat.wages_paise,
            "basis": grat.basis,
            "payable_on_basic_and_da_paise": grat.payable_on_basic_and_da_paise,
        },
        "workings": s.workings,
        "gaps": s.gaps,
        "problems": s.problems,
    }


def profits_in_lieu_kinds(*, current_user: dict):
    """The other payments a settlement may hold and what may be paid to somebody who has already left: what each is and where the Act says it.
    No table is read and no client is named; the list is the same for every firm."""
    return in_lieu.for_the_screen(ist_today())


def preview_settlement(*, employee_id: str, body: SettlementIn, current_user: dict):
    """What a leaver is owed — computed, not written.

    A leaver's last payment is not a payslip with a different date on it. It is
    a composition of separate entitlements, each with its own statute, its own
    base and its own tax treatment, netted against what the employee owes back.
    Each component is computed by the module that owns its statute
    (domain/payroll/gratuity.py, leave_encashment.py, bonus.py) and composed by
    settlement.py; nothing here re-derives any of them.

    Read-only on purpose. Recording it is a separate call, because settling an
    employee ends their employment, releases money, posts to the general ledger
    and fixes their §17(1) for the year — none of which should happen as a side
    effect of a preview.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    _parse_leaving_date(body.leaving_date)

    db = _db()

    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    emp, client_pf = _leaver_on_the_pay_in_force(db, current_user, emp, body)

    s, grat, leaving = _compose_settlement(emp, body, client_pf, _still_owed_on_loans(db, current_user["firm_id"], body.client_id, employee_id))
    s.gaps.extend(lwf_domain.of_a_leaver(emp, leaving=leaving, registrations=lwf_service.registrations(db, current_user["firm_id"], body.client_id)))
    payload = _settlement_payload(employee_id, emp, s, grat, body)
    payload["disclaimer"] = ("CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing "
                             "here is written, paid or filed.")
    return payload


def _tax_on_a_last_payment(db, current_user: dict, client_id: str, emp: dict, *, taxable_paise: int, fy: Optional[str], on: date, what: str) -> tuple:
    """(the §192 tax to deduct, a sentence about another employer's salary or None) on a settlement or on a payment made after leaving.

    Salary of the year of RECEIPT (§15). Added to what the year has already paid, by payslip, by settlement and by an earlier later payment, with the tax
    already deducted credited against it: §192(3)'s adjustment, exactly as a monthly run makes it. Floored at zero: §192 deducts tax, it does not refund it.

    A failed read of what the year has paid stops the act. It would otherwise be worked on this payment alone and deduct too little, and there is no later
    month to put it right."""
    firm_id, employee_id = current_user["firm_id"], str(emp["id"])
    ytd = slip_inputs._tds_already_deducted_this_fy(db, firm_id, client_id, "9999-99", fy)
    if getattr(ytd, "unread", False):
        raise HTTPException(status_code=503, detail="What this person was paid earlier in the year could not be read, so the tax cannot be worked out. "
                                                    "Nothing was recorded. Try again.")
    tds_paid, _months, gross_paid = ytd.get(employee_id, (0, 0, 0))
    for row in ((db.table("payroll_settlements").select("taxable_paise, tds_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("employee_id", employee_id).eq("fy", fy or "").execute().data) or []):
        gross_paid += int(row.get("taxable_paise") or 0)
        tds_paid += int(row.get("tds_paise") or 0)
    declarations = slip_inputs._declarations_for_run(db, firm_id, client_id, fy)
    # What the employer put into their NPS account in the year is salary of the year too, with its own deduction (POST-B-155).
    nps, nps_salary = employer_nps_service.of_the_released_months(db, firm_id, client_id, on.isoformat()[:7], before=False).get(employee_id, (0, 0))

    def tax(extra_salary_paise: int, extra_tds_paise: int) -> int:
        annual_tax = decl_domain.withholding_tax_paise(
            decl=declarations.get(employee_id), month=on.month,
            projected_annual_salary_paise=gross_paid + nps + taxable_paise + extra_salary_paise,
            employer_nps_paise=nps, salary_for_80ccd2_paise=nps_salary,
            fy=fy,
            # The end of the employment, so nothing is coming that could still be
            # proved. Only what was verified counts.
            verified_only=True,
            date_of_birth=emp.get("date_of_birth"),
        )
        return max(0, annual_tax - max(0, tds_paid) - extra_tds_paise)

    alone = tax(0, 0)
    # Salary the employee furnished from another employer in the year is taken into the last deduction as it is into a month's
    # (POST-A-084; s.192(2), s.392(4) of the 2025 Act), by the same rule for the year where the 2025 Act's s.392(4)(b) is open.
    # Read strictly: this releases money, and one worked without a record that exists is not put right by a later month.
    other = other_employer_domain.reported_for(
        slip_inputs._other_employer_records(db, firm_id, client_id, fy or ""), on.isoformat()[:7]).get(employee_id)
    if other is None:
        return alone, None
    taken = other_employer_domain.month_tax(
        with_particulars_paise=tax(max(0, other.salary_paise), max(0, other.tds_paise)), stand_alone_paise=alone, fy=fy)
    return taken.tds_paise, (
        other_employer_domain.held_sentence(emp.get("name") or "This employee", what, taken.with_particulars_paise, taken.stand_alone_paise)
        if taken.held_at_stand_alone else
        f"The tax on this {what} takes into account {rupee_text(other.salary_paise)} of salary and "
        f"{rupee_text(other.tds_paise)} of tax reported from another employer ({other_employer_domain.form_for(fy)[0]}).")


def _store_and_post(db, current_user: dict, client_id: str, emp: dict, s, *, fy: Optional[str], leaving: date, tds: int, net_paid: int, paid_on: str,
                    loan_recovery_paise: int = 0, cost_reductions_paise: int = 0, later_payment_on: Optional[date] = None) -> tuple:
    """(the stored row's id, its ledger entry or None): a settlement, or a payment to somebody who had already left, kept with its lines and posted.

    The row is kept before the posting. Rolling it back because the ledger refused would lose the computation a Partner just approved, and an unposted one is
    visible because `journal_entry_id` is null."""
    firm_id = current_user["firm_id"]
    row = (db.table("payroll_settlements").insert({
        "firm_id": firm_id,
        "client_id": client_id,
        "employee_id": emp["id"],
        "fy": fy or "",
        "leaving_date": leaving.isoformat(),
        "later_payment_on": later_payment_on.isoformat() if later_payment_on else None,
        "gross_paise": s.gross_paise,
        "exempt_paise": s.exempt_paise,
        "taxable_paise": s.taxable_paise,
        "deductions_paise": s.deductions_paise,
        "tds_paise": tds,
        "net_paid_paise": net_paid,
        "created_by": current_user.get("id"),
    }).execute().data or [{}])[0]
    settlement_id = row.get("id")
    for kind, lines in (("earning", s.components), ("deduction", s.deductions)):
        for c in lines:
            db.table("payroll_settlement_components").insert({
                "firm_id": firm_id,
                "settlement_id": settlement_id,
                "kind": kind,
                "label": c.label,
                "gross_paise": c.gross_paise,
                "exempt_paise": c.exempt_paise,
                "tax_head": c.tax_head,
                "exempt_section": c.exempt_section,
                "statute": c.statute,
            }).execute()

    journal_id = None
    try:
        from services.phase2_journal_service import Phase2JournalService
        journal_id = Phase2JournalService().journal_for_settlement(
            settlement={
                "id": settlement_id,
                "leaving_date": leaving.isoformat(),
                "payment_date": paid_on,
                "gross_paise": s.gross_paise,
                "tds_paise": tds,
                "net_paid_paise": net_paid,
                "loan_recovery_paise": loan_recovery_paise,
                "cost_reductions_paise": cost_reductions_paise,
                "employee_name": emp.get("name") or "",
                "cost_centre_id": emp.get("cost_centre_id"),
                "what": "Paid after leaving" if later_payment_on else "Full and final settlement",
            },
            firm_id=firm_id, client_id=client_id, created_by=current_user.get("id"))
        if journal_id:
            db.table("payroll_settlements").update(
                {"journal_entry_id": journal_id}).eq("id", settlement_id).execute()
    except Exception:
        # Kept above, and said to the person below: the row is retryable against the ledger and shows as unposted until then.
        _logger.exception("could not post the settlement journal for %s", settlement_id)
    return settlement_id, journal_id


#: How somebody can have left. The screen offered all four while the server and the database took the first and third (POST-B-166).
LEFT_STATUSES = ("resigned", "retired", "terminated", "deceased")


def record_settlement(*, employee_id: str, body: SettlementRecordIn, current_user: dict):
    """Record a leaver's settlement: store it, withhold on it, post it, close them.

    Until this existed the settlement was computed and NOTHING CONSUMED IT — no
    ledger entry, no withholding, and no §17(1) for the year, so a CA read the
    figures off a screen and re-entered the taxable part by hand before Q4.

    What this does, in the order it matters:

      1. COMPOSES the settlement through the same path the preview uses. One
         computation, so the figures a CA approved are the figures recorded.

      2. WITHHOLDS under §192. The taxable part is salary of the year of
         RECEIPT (§15), so it is added to the year's projected income and the
         tax already deducted is credited against it — §192(3)'s adjustment,
         the same one every month's payroll makes. Floored at zero: §192
         authorises deducting tax, not refunding it.

      3. POSTS to the general ledger, through the one posting kernel.

      4. MARKS the employee resigned or terminated with their leaving date, so
         no later run pays them again.

    Refused where the settlement has PROBLEMS — an employee owing more than the
    settlement covers has nothing to pay and a debt to collect separately, and
    posting a negative payment would be a fiction. A fact the
    settlement turns on and nobody gave is asked before anything is worked out
    (POST-A-998). A gap does not block: it says what a figure rests on.

    Guarded at payroll:finalize — Partner — because this releases money and ends
    an employment, which is the same weight as finalising a run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)

    if body.new_status not in LEFT_STATUSES:
        raise HTTPException(
            status_code=422,
            detail="Say how they left: resigned, retired, terminated or deceased.")
    if body.new_status == "deceased" and not body.on_death_or_disablement:
        raise HTTPException(status_code=422, detail="They are recorded as deceased. Answer Yes to \"Left by death or disablement\" and compute the settlement again.")
    _parse_leaving_date(body.leaving_date)

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)

    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    emp, client_pf = _leaver_on_the_pay_in_force(db, current_user, emp, body)

    s, grat, leaving = _compose_settlement(emp, body, client_pf, _still_owed_on_loans(db, current_user["firm_id"], body.client_id, employee_id))
    s.gaps.extend(lwf_domain.of_a_leaver(emp, leaving=leaving, registrations=lwf_service.registrations(db, current_user["firm_id"], body.client_id)))

    if s.problems:
        raise HTTPException(status_code=409, detail={"message": "The settlement was not recorded.", "problems": s.problems})

    already = (db.table("payroll_settlements").select("id, later_payment_on")
               .eq("firm_id", current_user["firm_id"])
               .eq("employee_id", employee_id)
               .eq("leaving_date", leaving.isoformat()).execute().data) or []
    if any(not a.get("later_payment_on") for a in already):
        raise HTTPException(
            status_code=409,
            detail="This departure has already been settled. Settling it twice "
                   "would double the gratuity, the ledger entry and the salary "
                   "figure — each of which looks correct on its own.")

    fy = payroll_scope._fy_for_month(leaving.isoformat()[:7])

    tds, other_employer_note = _tax_on_a_last_payment(db, current_user, body.client_id, emp, taxable_paise=s.taxable_paise, fy=fy, on=leaving, what="settlement")
    net_paid = max(0, s.net_payable_paise - tds)

    settlement_id, journal_id = _store_and_post(
        db, current_user, body.client_id, emp, s, fy=fy, leaving=leaving, tds=tds, net_paid=net_paid, paid_on=str(body.payment_date or leaving.isoformat()),
        loan_recovery_paise=max(0, body.loans_outstanding_paise or 0), cost_reductions_paise=max(0, body.notice_pay_recovered_paise) + max(0, body.other_recoveries_paise))

    # ── Close the employee ───────────────────────────────────────────────────
    db.table("payroll_employees").update({
        "status": body.new_status,
        "is_active": False,
    }).eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute()

    timeline_service.log(
        body.client_id, "work", "Settlement Recorded",
        f"{emp.get('name') or 'Employee'} settled on {day_text(leaving)} — "
        f"net {rupee_text(net_paid)}", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_settlement", entity_id=settlement_id,
        actor_id=current_user.get("auth_user_id"))

    payload = _settlement_payload(employee_id, emp, s, grat, body)
    payload.update({
        "settlement_id": settlement_id,
        "financial_year": fy,
        "tds_paise": tds,
        "net_paid_paise": net_paid,
        "journal_entry_id": journal_id,
        "posted": bool(journal_id),
        "employee_status": body.new_status,
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Recorded and "
                      "posted; nothing has been filed with any authority.",
    })
    if other_employer_note:
        payload["gaps"] = list(payload.get("gaps") or []) + [other_employer_note]
    if not journal_id:
        payload["problems"] = list(payload.get("problems") or []) + [
            "The settlement is recorded but its ledger entry did not post. It is "
            "retryable, and until it posts the salary cost is missing from the "
            "books — see the server log for why."
        ]
    return payload


def get_settlement(*, settlement_id: str, client_id: str, current_user: dict):
    """One RECORDED full-and-final settlement, as it was stored (POST-A-096).

    The ledger names a settlement's journal by `payroll_settlements.id`, and nothing could open that id: the leaver's drawer computes a NEW
    settlement and shows none that was recorded. This is the stored row with its components, the employee it settled and the member who
    recorded it, read under the firm AND the client the caller named, so a missing settlement and one of another client say the same words.

    The components are listed in the order they were recorded (`created_at`, then `id`), which is the order the computation produced them:
    earnings first, then the recoveries. Nothing here is recomputed: a settlement is stored precisely so the ledger, Annexure II and 24Q
    read one agreed figure."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    rows = (db.table("payroll_settlements").select("*")
            .eq("id", settlement_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Settlement not found")
    s = rows[0]
    components = (db.table("payroll_settlement_components")
                  .select("kind, label, gross_paise, exempt_paise, tax_head, exempt_section, statute, created_at, id")
                  .eq("settlement_id", s["id"]).eq("firm_id", firm_id)
                  .order("created_at").order("id").execute().data) or []
    emp = (db.table("payroll_employees").select("id, name, employee_code, status")
           .eq("id", s["employee_id"]).eq("firm_id", firm_id).eq("client_id", client_id)
           .limit(1).execute().data) or []
    recorder = None
    if s.get("created_by"):
        users = (db.table("users").select("full_name, email").eq("id", s["created_by"])
                 .eq("firm_id", firm_id).limit(1).execute().data) or []
        if users:
            recorder = users[0].get("full_name") or users[0].get("email")
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's final settlement",
                                route="/api/payroll/settlements/{settlement_id}", client_id=client_id)
    return {
        "settlement_id": s["id"],
        "employee_id": s["employee_id"],
        # None when the employee row cannot be read under this client: the settlement is still shown, and the screen says whose it is not known.
        "employee": ({"id": emp[0]["id"], "name": emp[0].get("name"), "employee_code": emp[0].get("employee_code"),
                      "status": emp[0].get("status")} if emp else None),
        "financial_year": s.get("fy"),
        "leaving_date": s.get("leaving_date"),
        # The day of a payment made to somebody who had already left; null for the settlement itself.
        "later_payment_on": s.get("later_payment_on"),
        "gross_paise": s.get("gross_paise"),
        "exempt_paise": s.get("exempt_paise"),
        "taxable_paise": s.get("taxable_paise"),
        "deductions_paise": s.get("deductions_paise"),
        "tds_paise": s.get("tds_paise"),
        "net_paid_paise": s.get("net_paid_paise"),
        "journal_entry_id": s.get("journal_entry_id"),
        "posted": bool(s.get("journal_entry_id")),
        "recorded_at": s.get("created_at"),
        "recorded_by": recorder,
        "components": [{**{k: c.get(k) for k in ("kind", "label", "gross_paise", "exempt_paise", "tax_head", "exempt_section", "statute")},
                        "head_words": settlement_domain.head_words(c.get("tax_head"), settlement_domain.paid_on(s)),
                        "exempt_words": settlement_domain.exempt_words(c.get("exempt_section"), settlement_domain.paid_on(s))}
                       for c in components],
    }


def _after_leaving(db, current_user: dict, emp: dict, body: AfterLeavingIn) -> tuple:
    """(the employee, the payment, the day they left, its day, its year, the tax, what is said about the tax): one computation for the preview and the record."""
    employee_id = str(emp["id"])
    if emp.get("status") not in LEFT_STATUSES:
        raise HTTPException(status_code=409, detail=f"{emp.get('name') or 'This employee'} is still on the payroll. Pay them through the month's run, or record their "
                                                    "full and final settlement first.")
    settled = (db.table("payroll_settlements").select("leaving_date, later_payment_on").eq("firm_id", current_user["firm_id"]).eq("client_id", body.client_id)
               .eq("employee_id", employee_id).order("leaving_date", desc=True).order("id").execute().data) or []
    day = next((str(r["leaving_date"])[:10] for r in settled if not r.get("later_payment_on")), None) or str(body.leaving_date or "")[:10]
    if not day:
        raise HTTPException(status_code=422, detail="No settlement of theirs is recorded here, so enter the day they left.")
    left, paid = date.fromisoformat(day), date.fromisoformat(str(body.paid_on)[:10])
    if paid <= left:
        raise HTTPException(status_code=422, detail=f"They left on {day_text(left)}. A payment made on or before that day belongs in their settlement.")
    if any(str(r.get("later_payment_on") or "")[:10] == paid.isoformat() for r in settled):
        raise HTTPException(status_code=409, detail=f"A payment to them on {day_text(paid)} is already recorded. Recording it again would double it in the ledger and in the "
                                                    "year's salary statement.")
    if not body.payments:
        raise HTTPException(status_code=422, detail="Enter what is being paid.")
    s = settlement_domain.Settlement()
    lines, workings, unknown, waits = _in_lieu_lines(body.payments, in_lieu.AFTER, paid)
    _refuse_what_is_not_said(waits)
    s.components, s.workings, s.gaps = lines, workings, unknown
    fy = payroll_scope._fy_for_month(paid.isoformat()[:7])
    tds, note = _tax_on_a_last_payment(db, current_user, body.client_id, emp, taxable_paise=s.taxable_paise, fy=fy, on=paid, what="payment")
    if note:
        s.gaps.append(note)
    return emp, s, left, paid, fy, tds


def _after_leaving_payload(employee_id: str, emp: dict, s, left: date, paid: date, fy: Optional[str], tds: int) -> dict:
    return {
        "employee_id": employee_id, "employee_name": emp.get("name"), "leaving_date": left.isoformat(), "paid_on": paid.isoformat(), "financial_year": fy,
        "components": [{"label": c.label, "gross_paise": c.gross_paise, "exempt_paise": c.exempt_paise, "taxable_paise": c.taxable_paise, "statute": c.statute,
                        "tax_head": c.tax_head, "exempt_section": c.exempt_section,
                        "exempt_words": settlement_domain.exempt_words(c.exempt_section, paid)} for c in s.components],
        "gross_paise": s.gross_paise, "taxable_paise": s.taxable_paise, "tds_paise": tds, "net_paid_paise": max(0, s.gross_paise - tds),
        "workings": s.workings, "gaps": s.gaps, "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here has been filed with any authority.",
    }


def preview_payment_after_leaving(*, employee_id: str, body: AfterLeavingIn, current_user: dict):
    """What a payment to a former employee comes to after tax. Computed and shown; nothing is written.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    return _after_leaving_payload(employee_id, *_after_leaving(db, current_user, emp, body))


def record_payment_after_leaving(*, employee_id: str, body: AfterLeavingIn, current_user: dict):
    """Keep a payment to a former employee, deduct its tax and post it. It goes on the quarter's TDS statement of the day it is paid and on the year's salary
    statement, as the settlement does. Finalize, as the settlement is: it releases money.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    _emp, s, left, paid, fy, tds = _after_leaving(db, current_user, emp, body)
    payload = _after_leaving_payload(employee_id, emp, s, left, paid, fy, tds)
    settlement_id, journal_id = _store_and_post(db, current_user, body.client_id, emp, s, fy=fy, leaving=left, tds=tds, net_paid=payload["net_paid_paise"],
                                                paid_on=paid.isoformat(), later_payment_on=paid)
    timeline_service.log(
        body.client_id, "work", "Payment After Leaving Recorded",
        f"{emp.get('name') or 'Former employee'} paid on {day_text(paid)}: net {rupee_text(payload['net_paid_paise'])}", "info",
        firm_id=current_user.get("firm_id", ""), entity_type="payroll_settlement", entity_id=settlement_id, actor_id=current_user.get("auth_user_id"))
    payload.update({"settlement_id": settlement_id, "journal_entry_id": journal_id, "posted": bool(journal_id), "problems": [] if journal_id else [
        "The payment is recorded but its ledger entry did not post. Until it does the cost is missing from the books: see the server log for why."]})
    return payload

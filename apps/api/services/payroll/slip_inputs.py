"""What a payslip is worked from, read once for the whole run: declarations, perquisites, openings, another employer's salary and tax."""

from typing import Optional
from datetime import date
import logging
from core.db_paging import fetch_all
from domain.payroll import declarations as decl_domain
from domain.payroll import opening_position as opening_domain
from domain.payroll import other_employer as other_employer_domain
from domain.payroll.run_status import PAYROLL_RELEASED as _PAYROLL_RELEASED
from services.payroll import payroll_scope

_logger = logging.getLogger("caflow.payroll")


def _months_employed_in_fy(joining_date, fy: Optional[str]) -> int:
    """How many months of THIS financial year this employee is paid for.

    §192(1) requires TDS on "the estimated income of the assessee under the head
    Salaries" FOR THAT FINANCIAL YEAR. For someone who joined on 1 October that
    estimate is six months of salary, not twelve — and projecting twelve
    over-deducts severely, because the excess cannot be recovered through §192(3)
    (the projection itself is what is wrong) and is refundable only on
    assessment, a year later.

    Measured at ₹1,00,000 a month: an October joiner earning ₹6,00,000 in the
    year owes nothing after the §16(ia) deduction and the §87A rebate, and a
    twelve-month projection withholds ₹1,46,250 from them.

    An unknown joining date returns 12. That is the pre-existing behaviour and
    the safe direction — §192(1) makes the EMPLOYER liable for an under-
    deduction — but it is also why the joining date is worth capturing: with it,
    the employee keeps their money.
    """
    if not joining_date or not fy:
        return 12
    try:
        joined = date.fromisoformat(str(joining_date)[:10])
        fy_start_year = int(str(fy)[:4])
    except (ValueError, TypeError) as unreadable:
        # A joining date or year that cannot be read keeps the twelve-month projection (the direction §192(1) leaves the employer safe in), and
        # says so: the employee keeps their money only when the date is readable (POST-A-505).
        from core.observability import capture_soft_failure
        capture_soft_failure(unreadable, operation="payroll.months_employed_unreadable", joining_date=str(joining_date)[:40], fy=str(fy)[:12])
        return 12
    fy_start = date(fy_start_year, 4, 1)
    if joined <= fy_start:
        return 12            # employed for the whole year
    if joined >= date(fy_start_year + 1, 4, 1):
        return 0             # joins after this year ends
    # Inclusive count of the months from the joining month to March.
    return 12 - ((joined.year - fy_start_year) * 12 + joined.month - 4)


def _perquisites_for_run(db, firm_id: str, client_id: str, fy: str) -> dict:
    """{employee_id: total §17(2) perquisite value for the year, in paise}.

    WHY §192 HAS TO SEE THESE (PAY-07). §17(1)(iv) makes "the value of any
    perquisite" part of salary, §17(2) says what a perquisite is, and §192(1)
    charges the employer to deduct on "the estimated income of the assessee
    under the head 'Salaries'". So a rent-free flat or a company car is salary
    the employer is estimating, and leaving it out under-withholds all year.
    §192(1A) — the employer's option to bear the tax on a NON-monetary
    perquisite itself — is an option somebody has to exercise, not the default,
    and nothing in this product exercises it.

    Until now `payroll_perquisites` was read by exactly one caller, the 24Q
    Annexure II builder, so a CA who valued a perquisite in the client
    workspace saw it confirmed, saw it on Form 16 Part B in May, and never saw
    it in a single month's deduction. The confirmation message read as
    reassurance.

    ONE QUERY FOR THE RUN, like the declarations beside it: the answer is
    bounded by headcount, and the alternative is a Singapore-to-Mumbai round
    trip per employee.

    Empty on failure. That is the pre-existing behaviour — no perquisite in the
    estimate — so a read failure cannot make a run worse than it was; and it is
    visible, because the figure is stated on the slip.
    """
    out: dict = {}
    try:
        for row in ((db.table("payroll_perquisites")
                     .select("employee_id, value_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("fy", fy).execute().data) or []):
            emp = row.get("employee_id")
            out[emp] = out.get(emp, 0) + max(0, int(row.get("value_paise") or 0))
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not read §17(2) perquisites for %s %s", client_id, fy)
        return {}
    return out


def _declarations_for_run(db, firm_id: str, client_id: str,
                          fy: Optional[str]) -> dict:
    """Every employee's §192 declaration for this financial year, by employee id.

    One query for the run rather than one per employee: the answer is bounded by
    headcount, not by transaction volume, and the alternative is N round trips
    to Mumbai from a service in Singapore (CLAUDE.md, "Reporting performance").

    A failure returns {} — no declarations, so everyone is withheld on the
    §115BAC(1A) default with only the standard deduction. That is the safe
    direction: it is what payroll did before declarations existed, and it
    over-deducts rather than under-deducts. An exception here must never stop a
    month's payroll running.
    """
    try:
        heads = (db.table("payroll_it_declarations").select("*")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("fy", fy).execute().data) or []
        if not heads:
            return {}
        items = (db.table("payroll_it_declaration_items").select("*")
                 .in_("declaration_id", [h["id"] for h in heads])
                 .execute().data) or []
        by_decl: dict = {}
        for it in items:
            by_decl.setdefault(it.get("declaration_id"), []).append(it)
        out: dict = {}
        for h in heads:
            # A draft is the employee still typing. It has no effect on payroll
            # until they submit it — withholding on a half-filled form would be
            # worse than withholding on the default.
            if h.get("status") == decl_domain.STATUS_DRAFT:
                continue
            out[h["employee_id"]] = _declaration_from_rows(h, by_decl.get(h["id"], []))
        return out
    except Exception:
        _logger.exception("could not read IT declarations for %s %s", client_id, fy)
        return {}


def _declaration_from_rows(head: dict, item_rows: list) -> "decl_domain.Declaration":
    """Map the two tables onto the domain object. Kept in one place so the
    endpoint and the payroll run cannot disagree about what a stored
    declaration means."""
    d = decl_domain.Declaration(
        employee_id=str(head.get("employee_id") or ""),
        fy=str(head.get("fy") or ""),
        regime=head.get("regime") or decl_domain.REGIME_NEW,
        status=head.get("status") or decl_domain.STATUS_DRAFT,
        rent_paid_declared_paise=int(head.get("rent_paid_declared_paise") or 0),
        rent_paid_verified_paise=int(head.get("rent_paid_verified_paise") or 0),
        landlord_name=head.get("landlord_name") or "",
        landlord_address=head.get("landlord_address") or "",
        landlord_pan=head.get("landlord_pan") or "",
        rent_is_metro=bool(head.get("rent_is_metro")),
        lta_declared_paise=int(head.get("lta_declared_paise") or 0),
        lta_verified_paise=int(head.get("lta_verified_paise") or 0),
        home_loan_interest_declared_paise=int(head.get("home_loan_interest_declared_paise") or 0),
        home_loan_interest_verified_paise=int(head.get("home_loan_interest_verified_paise") or 0),
        lender_name=head.get("lender_name") or "",
        lender_pan=head.get("lender_pan") or "",
        other_income_declared_paise=int(head.get("other_income_declared_paise") or 0),
        house_property_loss_declared_paise=int(head.get("house_property_loss_declared_paise") or 0),
        other_tds_declared_paise=int(head.get("other_tds_declared_paise") or 0),
        other_tcs_declared_paise=int(head.get("other_tcs_declared_paise") or 0),
        proofs_verified=bool(head.get("proofs_verified")),
    )
    for r in item_rows:
        d.items.append(decl_domain.DeclarationItem(
            section=r.get("section") or "",
            label=r.get("label") or "",
            amount_declared_paise=int(r.get("amount_declared_paise") or 0),
            amount_verified_paise=int(r.get("amount_verified_paise") or 0),
            status=r.get("status") or decl_domain.ITEM_DECLARED,
            proof_reference=r.get("proof_reference") or "",
            proof_attachments=r.get("proof_attachments") or [],
        ))
    return d


def _tds_already_deducted_this_fy(db, firm_id: str, client_id: str,
                                  month: str, fy: Optional[str]) -> dict:
    """TDS withheld so far this financial year, per employee.

    Returns {employee_id: (tds_paise, months_paid, gross_paise)}. §192(3) adjusts "any excess
    or deficiency arising out of any PREVIOUS deduction ... during the financial
    year", so the adjustment needs both halves: what was actually deducted in the
    FY's earlier months, and how many months those were. Not earlier years, and
    not this month, which is the one being computed.

    Empty on failure, which makes the month's tax the full annual figure spread
    over the remaining months. That over-deducts rather than under-deducts, and
    the employer's liability under §192(1) runs the other way.
    """
    try:
        # RELEASED RUNS ONLY (PAY-04). This is "what §192 tax has ALREADY BEEN
        # DEDUCTED this year", and a draft run has deducted none of it. Reading
        # drafts credits the employee with tax nobody withheld, so the month's
        # withholding comes out too SMALL — and §192(1) makes the EMPLOYER
        # liable for the shortfall, with §201(1A) interest at 1% a month on
        # top. The other readers of this table have filtered on
        # `_PAYROLL_RELEASED` since migration 323 made RLS agree; these two did
        # not, and there is no discard-and-recompute path (PAY-21), so a draft
        # left behind is permanent.
        runs = (db.table("payroll_runs").select("id, month, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("status", list(_PAYROLL_RELEASED))
                .execute().data) or []
        earlier = [r["id"] for r in runs
                   if r.get("month") and r["month"] < month
                   and payroll_scope._fy_for_month(r["month"]) == fy]
        if not earlier:
            return _with_opening_positions(db, firm_id, client_id, month, fy, {})
        # gross_paise IS SELECTED. It was not, and the accumulator two lines
        # below has always read `sl.get("gross_paise")` — which on a row that
        # never carried the column is None, so every month's
        # gross_already_paid_paise was zero. The §192 projection then estimated
        # the year as `gross * months_left` alone: a run for October with six
        # months already paid projected six months of income instead of twelve
        # and withheld tax at a slab the employee is not in. It fails in the
        # employee's favour and in the deductor's disfavour, which is why
        # nothing surfaced it — §192(1) makes the EMPLOYER liable for the
        # shortfall, and §201(1A) charges interest on it at 1% a month.
        #
        # PostgREST returns exactly the columns named, so a select list is a
        # contract with the code that reads the rows. This one was a select list
        # narrowed for performance while a reader of the dropped column stayed
        # behind. tests/test_backend_columns_exist_pg.py checks that a named
        # column EXISTS, not that every column read is named — the reverse
        # direction, which is why it stayed green.
        slips = (db.table("payroll_slips").select("employee_id, tds_paise, gross_paise, one_time_earnings_paise, one_time_taxable_paise, "
                                                  "own_earnings_paise, own_taxable_paise")
                 .in_("run_id", earlier).execute().data) or []
        out: dict = {}
        for sl in slips:
            tds, months, gross = out.get(sl["employee_id"], (0, 0, 0))
            out[sl["employee_id"]] = (tds + int(sl.get("tds_paise") or 0),
                                      months + 1,
                                      gross + _salary_paid(sl))
        return _with_opening_positions(db, firm_id, client_id, month, fy, out)
    except Exception:
        _logger.exception("could not read YTD TDS for %s %s", client_id, month)
        return _UnreadYtd()


def _salary_paid(slip: dict) -> int:
    """What a payslip paid that is salary for income tax: its gross less the money that is not (a reimbursement of what the person spent on the job)."""
    return (int(slip.get("gross_paise") or 0) - int(slip.get("one_time_earnings_paise") or 0) + int(slip.get("one_time_taxable_paise") or 0)
            - int(slip.get("own_earnings_paise") or 0) + int(slip.get("own_taxable_paise") or 0))


class _UnreadYtd(dict):
    """A year-to-date mapping that is not the whole answer, because a read behind it failed. It behaves as the dict every caller
    expects (empty, or the released runs without the opening positions), and `_opening_position_gap` reads the mark so a failed
    read is named as one and never reported as "nothing is on file" (POST-A-082)."""
    unread = True


def _employees_whose_opening_position_covers(db, firm_id: str, client_id: str, month: str, run_id: str) -> list[str]:
    """The names of the employees on run `run_id` whose opening position for the month's financial year starts AFTER `month`,
    so that the position already holds this month (POST-A-082). Read failures raise: the release door must not let a run
    through on a read it could not make, any more than it lets one through on a gap."""
    fy = payroll_scope._fy_for_month(month)
    if not fy:
        return []
    later = {str(r["employee_id"]) for r in _opening_positions(db, firm_id, client_id, fy)
             if str(r.get("first_month_here"))[:7] > month[:7]}
    if not later:
        return []
    on_run = {str(sl["employee_id"]) for sl in (db.table("payroll_slips").select("employee_id")
                                                 .eq("run_id", run_id).execute().data) or []}
    hit = on_run & later
    if not hit:
        return []
    names = {str(e["id"]): e.get("name") for e in (db.table("payroll_employees").select("id, name")
                                                    .eq("firm_id", firm_id).eq("client_id", client_id)
                                                    .in_("id", sorted(hit)).execute().data) or []}
    return sorted(names.get(i) or i for i in hit)


def _opening_positions(db, firm_id: str, client_id: str, fy: str) -> list[dict]:
    """The client's opening positions for a financial year (migration 641), through the API's privileged client."""
    return (db.table("payroll_opening_positions")
            .select("id, employee_id, first_month_here, financial_year, months_paid, gross_paise, tds_paise, pf_employee_paise, pf_employer_paise, esi_employee_paise, esi_employer_paise, pt_paise, esi_contributed_earlier_in_period, source_note")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", fy)
            .execute().data) or []


def _with_opening_positions(db, firm_id: str, client_id: str, month: str, fy: Optional[str], ytd: dict) -> dict:
    """`ytd` with each employee's opening position added on, for a run month on or after the position's first month (POST-A-082).

    A failed read leaves `ytd` as it was, which is the over-deducting direction (the whole year's tax is spread over the months
    left of twelve) and is logged: it must not fail a run, and it must not be mistaken for "there is no position"."""
    try:
        rows = [r for r in _opening_positions(db, firm_id, client_id, str(fy)) if opening_domain.applies(r, month)]
    except Exception:
        _logger.exception("could not read the opening positions for %s %s", client_id, fy)
        return _UnreadYtd(ytd)
    return opening_domain.add_to_ytd(ytd, {str(r["employee_id"]): opening_domain.as_opening(r) for r in rows})


def _other_employer_query(db, firm_id: str, client_id: str):
    """The one read of the table, under the firm and the client. Its columns are written in the query, where the test that asks the
    schema for every column a query names can read them."""
    return (db.table("payroll_other_employer_salary")
            .select("id, employee_id, financial_year, employer_name, employer_tan, period_from, period_to, salary_paise, tds_paise, "
                    "professional_tax_paise, furnished_on, proof_attachments, source_note, entered_by, created_at, updated_at")
            .eq("firm_id", firm_id).eq("client_id", client_id))


def _other_employer_records(db, firm_id: str, client_id: str, fy: str) -> list[dict]:
    """The client's records of salary from another employer for a financial year (migration 901, POST-A-084), through the API's
    privileged client, naming the firm and the client. A failed read raises: no caller may take it for "nothing was furnished"."""
    return fetch_all(
        lambda: _other_employer_query(db, firm_id, client_id).eq("financial_year", fy),
        "id", label="payroll_other_employer_salary", strict=True)


def _other_employer_reported(db, firm_id: str, client_id: str, month: str, fy: str) -> tuple[dict, bool]:
    """({employee id: Reported} over the records that count for the run month, whether the read FAILED).

    A draft run is not failed by a read that did not come back: the month is then worked on this employer's salary alone, which is
    what it was before the record existed, and the run names it so nobody takes the figure for one that took the record in."""
    try:
        return other_employer_domain.reported_for(_other_employer_records(db, firm_id, client_id, fy), month), False
    except Exception:
        _logger.exception("could not read the other-employer salary records for %s %s", client_id, fy)
        return {}, True


def _other_employer_gaps(slips: list[dict], names: dict, month: str, fy: str, reported: dict) -> list[str]:
    """What a run says about salary reported from another employer, read off the SLIPS so the draft and the release ask alike:
    a month held at this employer's own figure (the open reading of s.392(4)(b) of the 2025 Act), and a slip that did not take in
    a record that now counts for the month (recorded after the slip was computed)."""
    out: list[str] = []
    for slip in slips:
        emp_id = str(slip.get("employee_id"))
        who = names.get(emp_id) or "An employee"
        with_particulars, own = slip.get("tds_with_other_employer_paise"), slip.get("tds_on_own_salary_alone_paise")
        if with_particulars is None or own is None:
            if emp_id in reported:
                form = other_employer_domain.form_for(fy)[0]
                out.append(f"{who}: salary from another employer ({form}) is recorded for this year and this slip was computed "
                           f"without it. Recompute the run so the {month} tax takes it into account.")
            continue
        if other_employer_domain.floor_applies(fy) and int(with_particulars) < int(own):
            out.append(other_employer_domain.held_sentence(who, month, int(with_particulars), int(own)))
    return out

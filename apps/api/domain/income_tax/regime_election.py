"""
Choosing between the tax regimes — IT Act 1961, §115BAC(6) and Rule 21AGA.

Since AY 2024-25 the §115BAC regime is the DEFAULT. A taxpayer who wants the
old regime must opt out, and how they do that — and whether they may ever do it
again — depends entirely on one thing: whether they have income from business
or profession.

§115BAC(6) has two clauses, and they are not variations of one rule.

    CLAUSE (i) — a person WITH income from business or profession.
        The option is exercised in FORM 10-IEA (Rule 21AGA), on or before the
        due date under §139(1). Filed late, or not filed, the new regime
        applies whatever the return says.

        It "once exercised for any previous year can be withdrawn only once for
        a previous year other than the year in which it was exercised and
        thereafter, the person shall never be eligible to exercise the option
        under this sub-section" — except where they cease to have business or
        professional income, when clause (ii) becomes available instead.

        So a business taxpayer has, in effect, one return journey. Opting out,
        then going back to the new regime, closes the old regime to them for
        the rest of their working life.

    CLAUSE (ii) — a person WITHOUT such income.
        The option is exercised in the RETURN itself under §139(1). No form, no
        deadline beyond the return's own, and no lock-out: they may choose
        afresh every year.

WHY THIS IS MODELLED RATHER THAN LEFT TO THE CA

The consequence of getting clause (i) wrong is not a rounding difference. A
missed Form 10-IEA taxes a client on the new regime for a year they planned
around the old one, and it cannot be cured after the due date. A withdrawal
made without realising it is final closes an option worth lakhs over a career.
Neither failure is visible in the return — it computes cleanly either way.

WHAT IT IS TOLD, AND WHAT HAPPENS WHEN IT IS NOT

Prior-year elections are an INPUT (`prior_elections`): the CA records them per
client (`regime_elections`, migration 871), and when nothing is recorded the
result says the history is unknown rather than assuming the option is
available. Assuming availability is the dangerous direction: it would tell a CA
the old regime is open when the client spent it years ago.

THE OPTION CARRIES FORWARD (POST-B-130). "such option once exercised shall
apply to subsequent assessment years" (s.115BAC(6)(i); s.202(4)(a)(ii) of the
2025 Act says the same). So a client whose option is in force stays in the old
regime with NO new form, and it is going to the new regime that needs one: the
printed ITR-3 for AY 2026-27 asks "have you furnished form 10IEA for
re-entering in new tax regime", and where not, "then furnish ITR in old tax
regime" (item A19(b)(I)(A)(b)). Until 23-12-2026 this module asked for a fresh
form every year and told a client in the old regime that the new one needed no
option.

FROM TAX YEAR 2026-27, THE INCOME-TAX ACT 2025 (POST-A-725)

s.202(4) of the 2025 Act keeps the same two limbs: (a) with income from
business or profession, the option is exercised on or before the due date
under s.263(1), applies to later years, may be withdrawn only once, and after
that withdrawal is closed while such income lasts; (b) without it, the option
goes along with the return. Rule 136 of the Income-tax Rules 2026 puts every
s.202(4) option IN THE RETURN, business income included, so Form 10-IEA is a
1961-Act form and is not used for those years. s.536(2)(f) deems an option
exercised under the 1961 Act and in force on 1 April 2026 exercised under the
2025 Act, so earlier years' elections still count. Read 15-12-2026 from the
stored Act (s.202(4), s.536(2)(f)) and Rules (rule 136).

All monetary values elsewhere in this package are integer paise; this module
deals in dates and elections only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional
from domain.day_text import day_text

# What a taxpayer did in one earlier year, as the CA reports it.
#   "opted_out"  — exercised the clause (i) option and used the old regime
#   "withdrew"   — withdrew that option and returned to the new regime
#   "none_before" — made no option in any year before this one, which is a fact; recording nothing is not
ElectionAction = Literal["opted_out", "withdrew", "none_before"]

#: What each is called on a screen and in a refusal.
ACTION_WORDS: dict[str, str] = {
    "opted_out": "Opted out of the new regime", "withdrew": "Withdrew the option", "none_before": "No option before this year"}

#: s.115BAC(6) begins with the assessment year commencing on 1 April 2024. An option of an earlier year was s.115BAC(5)'s, INTO the new regime.
FIRST_YEAR = "2023-24"

#: The 31 March that ends FY 2020-21, the first year of s.115BAC(1).
FIRST_OPTION_YEAR_END = 2021

# How the election must be made. "in_the_return_by_due_date" is the 2025 Act's limb (a): in the return, on or before its due
# date, with the once-only withdrawal (s.202(4)(a) with rule 136, from tax year 2026-27). "form_10ie" is the option INTO the
# new regime, of the three years before it became the default.
ElectionRoute = Literal["form_10ie", "form_10iea", "in_the_return", "in_the_return_by_due_date"]

#: The 31 March that ends tax year 2026-27, the first year the Income-tax Act 2025 governs (s.536(2) speaks of tax years
#: beginning before 1 April 2026 as the repealed Act's).
FIRST_2025_ACT_YEAR_END = 2027


def under_the_2025_act(financial_year_end: int) -> bool:
    return int(financial_year_end) >= FIRST_2025_ACT_YEAR_END


@dataclass(frozen=True)
class PriorElection:
    fy: str
    action: ElectionAction
    #: When Form 10-IEA was filed for it, where one was (a 1961-Act year).
    form_filed_on: Optional[date] = None


@dataclass(frozen=True)
class RegimeElectionResult:
    regime: Literal["old", "new"]
    route: ElectionRoute
    form_10iea_required: bool
    due_date: Optional[date]
    # False when the old regime cannot be chosen at all — the option is spent,
    # or the form was filed late.
    election_is_available: bool
    # True when the product cannot tell, because prior-year history was not
    # supplied. Distinct from "unavailable": one is a fact, the other is a gap.
    history_unknown: bool
    reasons: tuple[str, ...]
    #: What to do, in a few words, where the plain cases of `headline` do not say it.
    said: Optional[str] = None


def headline(result: RegimeElectionResult) -> str:
    """The answer in one line. Where a date belongs to it, `due_date` carries the date and the screen writes it after these words."""
    if result.said:
        return result.said
    if not result.election_is_available:
        return "The old regime is not available this year"
    if result.form_10iea_required:
        return "Form 10-IEA is required"
    if result.route == "in_the_return":
        return "The choice is made in the return itself, with no separate form"
    if result.regime == "old":
        return "The option is made in the return itself" if result.route == "in_the_return_by_due_date" else "The old regime applies"
    return "No option is needed for the new regime"


def election_route(has_business_income: bool, financial_year_end: Optional[int] = None) -> ElectionRoute:
    """Which limb applies. The whole shape of the election — form, deadline, and whether it can ever be made again — follows
    from this one fact, and from the year: Form 10-IEA under §115BAC(6)(i) to tax year 2025-26, the return itself under
    s.202(4)(a) with rule 136 from tax year 2026-27."""
    if not has_business_income:
        return "in_the_return"
    if financial_year_end is not None and under_the_2025_act(financial_year_end):
        return "in_the_return_by_due_date"
    return "form_10iea"


def form_10iea_due_date(
    financial_year_end: int,
    *,
    is_audit: bool = False,
    has_transfer_pricing_report: bool = False,
) -> date:
    """Rule 21AGA ties Form 10-IEA to the §139(1) due date, so this defers to
    domain.compliance_engine.itr_due_date rather than restating it.

    The form is filed only by a person with income from business or profession
    (`election_route`), so an unaudited filer is row 3 of Explanation 2 as
    substituted by the Finance Act 2026: 31 August from FY 2025-26, not 31 July.

    CLAUDE.md names compliance_engine as the single source for every due date
    in the product; a second copy here would be the thing that drifts when a
    year's dates are extended by circular.
    """
    from domain.compliance_engine import itr_due_date
    return itr_due_date(financial_year_end, is_audit=is_audit,
                        has_transfer_pricing_report=has_transfer_pricing_report,
                        business_income_not_audited=not is_audit)


def history_problem(rows: list[PriorElection]) -> Optional[str]:
    """Why these years cannot all be true of one client, or None. Read in time order."""
    ordered = sorted(rows, key=lambda r: r.fy)
    withdrawn: Optional[str] = None
    for i, row in enumerate(ordered):
        if row.fy < FIRST_YEAR:
            return (f"The option to stay out of the new regime begins with FY {FIRST_YEAR} (AY 2024-25), so there is none to record for FY {row.fy}. "
                    "An option of an earlier year was to go INTO the new regime, and it does not count here.")
        if row.action == "none_before" and i > 0:
            return f"FY {ordered[0].fy} is already recorded, so it cannot be said that no option was made before FY {row.fy}."
        if row.action == "withdrew":
            if withdrawn:
                return f"The option can be withdrawn only once, and FY {withdrawn} already records it."
            if row.fy == FIRST_YEAR:
                return f"An option is withdrawn in a later year than the one it was made in, so FY {FIRST_YEAR}, the first year it could be made, cannot hold a withdrawal."
            withdrawn = row.fy
        if row.action == "opted_out" and withdrawn:
            return (f"The option was withdrawn in FY {withdrawn}, and after that it can never be made again while there is income from business or "
                    f"profession, so it cannot have been made in FY {row.fy}.")
    return None


def _option_is_spent(prior: list[PriorElection]) -> bool:
    """Whether clause (i)'s single withdrawal has already been used.

    The proviso bars a further election only after a WITHDRAWAL. Opting out
    repeatedly across years is not a withdrawal — the option stays exercised —
    so only "withdrew" consumes it.
    """
    return any(p.action == "withdrew" for p in prior)


def evaluate_election(**kwargs) -> RegimeElectionResult:
    """`_evaluate_election`'s answer, with one more reason where a recorded extension moved this year's RETURN date (POST-A-718).

    Rule 21AGA ties Form 10-IEA to the s.139(1) date, and CBDT Circular No. 07/2026 extends the AY 2026-27 return of a company or
    an audited assessee to 21-11-2026 without saying whether the form's date moves with it. The product does not choose: the
    rule's date stays the one this answer is judged by (the earlier, stricter one), and the reason says so in words, so a CA
    whose form was filed between the two dates is told why it reads late rather than being told nothing."""
    from dataclasses import replace
    from domain.compliance.due_date_extensions import return_date_extended_note
    result = _evaluate_election(**kwargs)
    if result.due_date is None:
        return result
    what = ("the date for Form 10-IEA" if result.route == "form_10iea"
            else "the date by which the return must carry the option")
    note = return_date_extended_note(kwargs["financial_year_end"], result.due_date, what)
    return replace(result, reasons=(*result.reasons, note)) if note else result


def _before_the_default(*, wants_old_regime: bool, has_business_income: bool, financial_year_end: int, is_audit: bool,
                        has_transfer_pricing_report: bool) -> RegimeElectionResult:
    """FY 2020-21 to FY 2022-23, whose option was INTO the new regime (s.115BAC(1) and (5)), and the years before it existed (POST-A-959)."""
    existed = financial_year_end >= FIRST_OPTION_YEAR_END
    if wants_old_regime or not existed:
        reason = ("Until FY 2022-23 the new regime was a person's own choice (section 115BAC(1)), so the old regime applies with nothing filed for it."
                  if existed else "The new regime did not exist in this year: section 115BAC's first year is FY 2020-21.")
        return RegimeElectionResult(regime="old", route="in_the_return", form_10iea_required=False, due_date=None, election_is_available=True,
                                    history_unknown=False, reasons=(reason,), said="The old regime applies with no option made")
    due = form_10iea_due_date(financial_year_end, is_audit=is_audit, has_transfer_pricing_report=has_transfer_pricing_report)
    reasons = [
        "Until FY 2022-23 the new regime was a person's own choice (section 115BAC(1)), made in Form 10-IE. "
        + (f"With income from business or profession it had to be made on or before the due date of the return under section 139(1), {day_text(due)}, "
           "applied to later years, and could be withdrawn once (section 115BAC(5)(i))." if has_business_income else
           "Without income from business or profession it had to be made along with the return given under section 139(1) (section 115BAC(5)(ii))."),
        "If it was not made then, the old regime applies: on those words a later return cannot make it for the first time."]
    return RegimeElectionResult(regime="new", route="form_10ie", form_10iea_required=False, due_date=due if has_business_income else None,
                                election_is_available=True, history_unknown=False, reasons=tuple(reasons),
                                said="The new regime needed its own option, Form 10-IE")


def _evaluate_election(
    *,
    wants_old_regime: bool,
    has_business_income: bool,
    financial_year_end: int,
    form_10iea_filed_on: Optional[date] = None,
    is_audit: bool = False,
    has_transfer_pricing_report: bool = False,
    prior_elections: Optional[list[PriorElection]] = None,
    business_income_ceased: bool = False,
) -> RegimeElectionResult:
    """What regime actually applies, and what the CA must do to get there.

    `form_10iea_filed_on` is the date the form was ACTUALLY filed; None means
    it has not been. A date after the due date does not merely warn — under
    clause (i) the option is exercised by filing on or before that date, so a
    late form is no election and the new regime applies.
    """
    if financial_year_end <= int(FIRST_YEAR[:4]):
        return _before_the_default(wants_old_regime=wants_old_regime, has_business_income=has_business_income,
                                   financial_year_end=financial_year_end, is_audit=is_audit,
                                   has_transfer_pricing_report=has_transfer_pricing_report)
    reasons: list[str] = []
    new_act = under_the_2025_act(financial_year_end)
    route = election_route(has_business_income, financial_year_end)
    due = (form_10iea_due_date(financial_year_end, is_audit=is_audit,
                               has_transfer_pricing_report=has_transfer_pricing_report)
           if route in ("form_10iea", "in_the_return_by_due_date") else None)

    # In the old regime already: the new one is not reached by doing nothing.
    in_force = [p.fy for p in prior_elections or [] if p.action == "opted_out"]
    if not wants_old_regime and has_business_income and in_force and not _option_is_spent(prior_elections or []):
        since = min(in_force)
        final = ("The withdrawal is allowed once. After it the old regime is closed to this client for every later year in which there is income "
                 "from business or profession.")
        if new_act:
            return RegimeElectionResult(
                regime="new", route=route, form_10iea_required=False, due_date=None, election_is_available=True, history_unknown=False,
                reasons=(f"The option exercised for FY {since} is still in force (s.202(4)(a)(ii), and s.536(2)(f) for one made under the 1961 Act), so the "
                         "new regime applies only if the option is withdrawn, which rule 136 of the Income-tax Rules 2026 puts in this year's return.",
                         final), said="The option is withdrawn in this year's return")
        filed = (f"Form 10-IEA withdrawing it was filed on {day_text(form_10iea_filed_on)}, so the new regime applies." if form_10iea_filed_on else
                 "It is withdrawn in Form 10-IEA. Until that is filed the old regime applies, and the return is furnished in the old regime (the printed "
                 "ITR-3 for AY 2026-27, item A19(b)).")
        return RegimeElectionResult(
            regime="new" if form_10iea_filed_on else "old", route=route, form_10iea_required=True, due_date=None,
            election_is_available=True, history_unknown=False,
            reasons=(f"The option exercised for FY {since} is still in force, because once exercised it applies to later years (s.115BAC(6)(i)). {filed}",
                     final, "The section gives no last date for the withdrawal itself, so none is shown here. File it before the return."),
            said="The option is withdrawn in Form 10-IEA")

    # The default. Everything below is about whether it can be displaced.
    if not wants_old_regime:
        reasons.append(
            "The new regime is the default under s.202(1) of the Income-tax Act 2025; no option is needed to remain in it."
            if new_act else
            "The §115BAC regime is the default since AY 2024-25; no election "
            "is needed to remain in it."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=False,
            due_date=due, election_is_available=True, history_unknown=False,
            reasons=tuple(reasons),
        )

    # ── Clause (ii): no business income — choose in the return, every year ───
    if route == "in_the_return":
        reasons.append(
            "With no income from business or profession, s.202(4)(b) of the Income-tax Act 2025 lets the option be exercised "
            "along with the return, and rule 136 of the Income-tax Rules 2026 puts it in the return itself. No form is filed "
            "and no once-only limit applies to it. It goes with the return furnished by its due date under s.263(1); the section "
            "gives no such choice in a return furnished later."
            if new_act else
            "With no income from business or profession, §115BAC(6)(ii) allows "
            "the old regime to be chosen in the return itself under §139(1). "
            "Form 10-IEA is not required, and the choice may be made afresh "
            "each year. It goes with the return furnished by its due date under "
            "§139(1); a return furnished later is under §139(4), and the section "
            "gives no such choice in it."
        )
        return RegimeElectionResult(
            regime="old", route=route, form_10iea_required=False,
            due_date=None, election_is_available=True, history_unknown=False,
            reasons=tuple(reasons),
        )

    # ── Clause (i): business income — Form 10-IEA (or, from tax year 2026-27, the return), once, on time ──
    prior = prior_elections if prior_elections is not None else []
    history_unknown = prior_elections is None
    if new_act:
        reasons.append(
            "An option exercised under the 1961 Act and in force on 1 April 2026 is deemed exercised under s.202(4) of the "
            "Income-tax Act 2025 (s.536(2)(f)), so the earlier years' elections count here."
        )

    if history_unknown:
        reasons.append(
            "Prior-year elections were not supplied, so whether this client has already withdrawn the option (under "
            "s.202(4) of the Income-tax Act 2025, or under §115BAC(6) before it) — which would close the old regime to them "
            "while they have business income — cannot be determined here. Confirm before relying on this."
            if new_act else
            "Prior-year elections were not supplied, so whether this client "
            "has already withdrawn the §115BAC(6) option — which would close "
            "the old regime to them permanently — cannot be determined here. "
            "Confirm before relying on this."
        )

    spent = _option_is_spent(prior)
    if spent and not business_income_ceased:
        reasons.append(
            "The option has already been withdrawn once. s.202(4)(a)(iv) of the Income-tax Act 2025 bars exercising it again, "
            "so the old regime is not available while the client has income from business or profession."
            if new_act else
            "The §115BAC(6) option has already been withdrawn once. The "
            "proviso bars exercising it again, so the old regime is not "
            "available while the client has income from business or "
            "profession."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=False,
            due_date=due, election_is_available=False,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )
    # "such option once exercised shall apply to subsequent assessment years": in force until it is withdrawn.
    exercised = [p.fy for p in prior if p.action == "opted_out"]
    if exercised and not spent:
        reasons.append(
            f"The option was exercised for FY {min(exercised)} and has not been withdrawn, and once exercised it applies to later years "
            f"({'s.202(4)(a)(ii) of the Income-tax Act 2025' if new_act else 's.115BAC(6)(i)'}). The old regime applies this year "
            f"{'with no new option' if new_act else 'without a new Form 10-IEA'}.")
        reasons.append(
            "It may be withdrawn only ONCE, and after that the old regime is closed while the client has income from business or profession.")
        return RegimeElectionResult(
            regime="old", route=route, form_10iea_required=False,
            due_date=None, election_is_available=True,
            history_unknown=False, reasons=tuple(reasons), said="The option made earlier still applies",
        )
    if spent and business_income_ceased:
        reasons.append(
            "The option was withdrawn once, but the client no longer has income from business or profession, so "
            "s.202(4)(a)(iv)'s exception applies and the option under s.202(4)(b) is available, in the return."
            if new_act else
            "The option was withdrawn once, but the client no longer has "
            "income from business or profession — the proviso's exception "
            "applies and the choice reverts to §115BAC(6)(ii), made in the "
            "return each year."
        )
        return RegimeElectionResult(
            regime="old", route="in_the_return", form_10iea_required=False,
            due_date=None, election_is_available=True,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    if route == "in_the_return_by_due_date":
        # s.202(4)(a) with rule 136: the option is in the return, furnished on or before the s.263(1) due date. Whether that
        # return was on time is a fact this rule is not given, so the deadline is stated, not judged.
        assert due is not None, "the route of s.202(4)(a) always has the return's due date"
        reasons.append(
            f"Under s.202(4)(a) of the Income-tax Act 2025 with rule 136 of the Income-tax Rules 2026, the option is exercised "
            f"in the return itself, furnished on or before the due date under s.263(1), {day_text(due)}. A return furnished "
            f"after that date carries no option, and the new regime applies. Form 10-IEA belongs to the 1961 Act and is not "
            f"used from tax year 2026-27."
        )
        if form_10iea_filed_on is not None:
            reasons.append("A Form 10-IEA date was given; from tax year 2026-27 the option is made in the return, so the "
                           "form's date decides nothing.")
        reasons.append(
            "Note for later years: the option may be withdrawn only ONCE, and after that withdrawal it is closed while the "
            "client has income from business or profession (s.202(4)(a)(iii) and (iv))."
        )
        return RegimeElectionResult(
            regime="old", route=route, form_10iea_required=False,
            due_date=due, election_is_available=True,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    if form_10iea_filed_on is None:
        reasons.append(
            f"Form 10-IEA has not been filed. Under §115BAC(6)(i) read with "
            f"Rule 21AGA it must be filed on or before {day_text(due)} for "
            f"the old regime to apply; without it the new regime applies "
            f"whatever the return says."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=True,
            due_date=due, election_is_available=True,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    if due is not None and form_10iea_filed_on > due:
        reasons.append(
            f"Form 10-IEA was filed on {day_text(form_10iea_filed_on)}, "
            f"after the §139(1) due date of {day_text(due)}. The option is "
            f"exercised by filing on or before that date, so this is no "
            f"election and the new regime applies. It cannot be cured now."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=True,
            due_date=due, election_is_available=False,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    reasons.append(
        f"Form 10-IEA filed on {day_text(form_10iea_filed_on)}, on or before "
        f"the due date of {day_text(due)}, so the old regime applies."
    )
    reasons.append(
        "Note for later years: this option may be withdrawn only ONCE, and "
        "after that withdrawal the old regime is closed permanently while the "
        "client has business or professional income."
    )
    return RegimeElectionResult(
        regime="old", route=route, form_10iea_required=True,
        due_date=due, election_is_available=True,
        history_unknown=history_unknown, reasons=tuple(reasons),
    )


def evaluate_recorded(rows: list[PriorElection], *, financial_year: str, **facts) -> RegimeElectionResult:
    """`evaluate_election` on a client's RECORDED years. What is recorded for the asked year itself is that year's own option or withdrawal,
    and only the years before it are its history. No year recorded at all is `history_unknown`, never "none"."""
    this = next((r for r in rows if r.fy == financial_year), None)
    earlier = [r for r in rows if r.fy < financial_year]
    # "No option before FY X" answers for every year before X as well.
    said_none = any(r.action == "none_before" and r.fy >= financial_year for r in rows)
    prior = earlier if earlier or this or said_none else None
    route = election_route(facts["has_business_income"], facts["financial_year_end"])
    if this and this.action != "none_before" and facts["has_business_income"]:
        in_form = f", in Form 10-IEA filed on {day_text(this.form_filed_on)}" if this.form_filed_on else ""
        if this.action == "withdrew" and not facts["wants_old_regime"]:
            return RegimeElectionResult(
                regime="new", route=route, form_10iea_required=False, due_date=None, election_is_available=False, history_unknown=False,
                reasons=(f"The option was withdrawn for this year{in_form}, so the new regime applies.",
                         "After a withdrawal the old regime is closed for every later year in which there is income from business or profession."),
                said="The option was withdrawn this year")
        if this.action == "opted_out" and not facts["wants_old_regime"]:
            return RegimeElectionResult(
                regime="old", route=route, form_10iea_required=False, due_date=None, election_is_available=True, history_unknown=False,
                reasons=(f"The option to stay out of the new regime is recorded as made for this year{in_form}, so the old regime applies.",
                         "It can be withdrawn only for a later year than the one it was made in. If it was not made, take it off the record below."),
                said="The old regime applies this year")
        if this.action == "withdrew":
            prior = [*earlier, this]
        elif this.form_filed_on:
            facts["form_10iea_filed_on"] = this.form_filed_on
    return evaluate_election(prior_elections=prior, **facts)
